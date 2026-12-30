"""국장 단타 엔진 (python -m laoer krtrade). TECL 봇·미장 단타(laoer/daytrade)와 별도 프로세스·별도 상태.
2026-12-21 부터 기본은 코스닥150 갭 따라가기만 ([krtrade] gap_follow=true, entry_mode="none", gap_fade=false, 갭 1.5%, 사용자 결정, 아래 _gap_step).
entry_mode="first" 면 예전처럼 스킬 시초 돌파:

규칙은 vendor/day-trader-skill-kr 가 정한다 (CLAUDE.md: 국장은 국장 스킬 최우선, 미장 규칙을 섞지 않음):
today.py 가 스캔 → 진입 확인 → 청산 계획(호가 단위·±30% 가격제한·비용 뺀 손익비) → 수량(수수료·매도세 포함)
→ 위험 점검(09:15~14:50, 접속매매 안, 투자경고·VI·거래정지 차단) → 타임머신 을 돌리고, 이 엔진은 PASS 후보만
DART 공시 확인 → 위험 점검 다시 → 모의 체결 한다.

주문은 기본이 이 프로세스 안의 모의 체결이다. [krtrade] live_orders = true (2026-12-21 사용자 결정, 갭 따라가기만)면
__main__ 이 붙여 주는 self.broker(미장과 같은 daytrade.broker.DtBroker, 같은 토스 계좌·원화)로 실제 주문을 낸다.
이 파일은 토스 주문 클라이언트를 직접 만들거나 import 하지 않는다 (시세는 vendor 의 GET 전용 클라이언트).

state/krtrade/: engine.json(상태), journal.jsonl(거래·탈락 후보, 미장과 같은 append-only 형식), proposals.jsonl(주간
제안, 적용 안 함), trader-kr/(스킬 작업 폴더), home/(스킬 토큰). 주문 번호는 KR- 로 시작한다 (미장은 DT-).
"""
from __future__ import annotations

import importlib.util
import json
import logging
import re
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from .. import aigate
from ..daytrade import journal
from ..daytrade.tuning import skip_proposals
from ..fsutil import replace_file
from ..notify import Message, Outage
from . import skill as sk

log = logging.getLogger(__name__)

ORDER_PREFIX = "KR-"
STALE_MINUTES = 15          # 스킬 today.py 와 같음: 신호 뒤 15분이 지나면 늦은 진입
DAY_END = (15, 40)          # 장 마감(15:30) 뒤 하루 정리
WARN_EVERY = 1800           # 같은 경고는 30분에 한 번
LIVE_SLIP = Decimal("0.005")  # 실거래 매수 지정가 = 현재가 +0.5% (호가 올림): 시장가처럼 바로 차게
LIVE_ENTRY_SEC = 20         # 그 안에 다 안 차면 남은 것 취소, 찬 만큼만 보유
LIVE_RETRY_MIN = 8          # 매수 상태를 못 정하면 같은 주문 ID 로 이 시간 안에서만 다시 확인 (토스 멱등 10분)
LIVE_RETRY_SEC = 30         # 그 다시 확인 간격
# 코스닥150 갭 규칙 (2026-12-21 사용자 결정, [krtrade] gap_follow, 스킬 이탈). 근거 market-data analysis-kr-1m-gap-kosdaq-2026-12-21.txt
# gap_fade=false(기본, 2026-12-21 최종 결정): 갭 ±gap_min_pct% 이상이면 갭 방향으로 사고 코스닥150 이 갭 절반 되돌리면 손절.
# gap_stop_back=0(모의만, 2026-12-30 사용자 결정): 갭 따라가기인데 손절 없이 15:18 정리.
# gap_fade=true(모의만): 반대쪽(위 갭 → 인버스, 아래 갭 → 레버리지)을 사고 손절 없이 15:18 정리.
GAP_REF, GAP_LONG, GAP_SHORT = "229200", "233740", "251340"  # KODEX 코스닥150 / 레버리지 2배 / 인버스 1배
GAP_FROM, GAP_UNTIL, GAP_FLAT = "09:01", "09:10", "15:18"
GAP_TRIES, GAP_TRY_SEC = 5, 30   # 진입 직전 시세·잔고 조회 실패: 5번 또는 30초까지 다시, 그래도 안 되면 그날은 안 산다
REF_GRACE = 30              # 코스닥150 시세가 이만큼(초) 이어서 안 와야 ETF 환산 손절가로 넘어간다 (한 번 실패로 팔지 않게)
BLIND_SEC = 300             # 실전: ETF·코스닥150 시세가 둘 다 이만큼(초) 이어서 안 오면 손절을 볼 수 없으니 시장가로 정리
GONE_SEC = 60               # 실전: 봇 몫이 계좌에 하나도 없는 상태가 이만큼(초) 이어지면 직접 판 것으로 본다
OPEN, AUCTION, CLOSE = "09:00", "15:20", "15:30"
EXIT_MAX, EXIT_WAIT_MAX = 12, 300  # 매도 거절: 5·10·20…초로 늘려 최대 5분 간격 12번(약 30분, 서킷브레이커 20+10분을 넘김) 뒤 멈추고 알림


def traded_today(candles: list[dict], today: str) -> bool:
    """오늘 체결된 1분봉이 있나. 첫 체결 전에는 토스가 전날 종가를 현재가·봉으로 준다 (거래량 0)."""
    return any(c["timestamp"][:10] == today and float(c.get("volume") or 0) > 0 for c in candles)


def gap_signal(candles: list[dict], today: str) -> dict | None:
    """토스 1분봉(최신순)에서 오늘 첫 체결 봉 시가 vs 전날 마지막 체결 봉 종가(15:30 단일가).
    거래량 0 봉은 토스가 직전 가격(첫 체결 전은 전날 종가)으로 채운 것이라 뺀다. 오늘 첫 체결이 아직이면 None."""
    rows = sorted((c for c in candles if float(c.get("volume") or 0) > 0), key=lambda c: c["timestamp"])
    now = [c for c in rows if c["timestamp"][:10] == today]
    before = [c for c in rows if c["timestamp"][:10] < today]
    if not now or not before:
        return None
    o, pc = float(now[0]["openPrice"]), float(before[-1]["closePrice"])
    return {"open": o, "prevClose": pc, "gap": o / pc - 1, "at": now[0]["timestamp"][11:16]}

# 스킬 exit.py 거절 문구 → '계획 없음' 세부 분류. ':' 앞이라 공개본에 그대로 나가므로 고정 문구와 상한가 건의 가격 두 개만
PLAN_WHY = ((r"목표가 ([\d,]+) 가 오늘 상한가 ([\d,]+) 보다 높아", "상한가 {} {}"),
            (r"손절이 진입가보다 [\d,.]+원 아래뿐", "손절 폭"),
            (r"손절은 시가 범위", "범위 없음"))


def plan_head(text: str) -> str:
    for pat, label in PLAN_WHY:
        if m := re.search(pat, text):
            return f"계획 없음 · {label.format(*m.groups())}"
    return "계획 없음"


def _hm(text: str) -> tuple[int, int]:
    h, m = str(text).split(":")[:2]
    return int(h), int(m)


def _at(now: datetime, text: str) -> datetime:
    h, m = _hm(text)
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


def order_id(date: str, symbol: str, n: int) -> str:
    return f"{ORDER_PREFIX}{date.replace('-', '')}-{symbol}-{n}"


def _review(x: dict) -> list[str]:
    """거래한 날의 복기 줄 (사실만). 새 필드가 없는 옛 기록은 결과 한 줄만."""
    out = [f"{x['symbol']} {x['reason']} {int(x['pnl']):+,}원 ({x['pnl_r']}R)"]
    if x.get("peak") is None:
        return out
    mfe, mae, bs, ss = (None if x.get(k) is None else float(x[k]) for k in ("mfe_r", "mae_r", "buy_slip", "sell_slip"))
    if mfe is not None:
        out.append(f"최고 대비 되돌림: 장중 최고 {x['peak']:+,}원({mfe:+.2f}R) → 마감 {int(x['pnl']):+,}원({x['pnl_r']}R)")
    near = None if mae is None else max(0.0, -mae) * 100
    if near is not None:
        out.append(f"손절선 근접: 장중 최저 {x['trough']:+,}원({mae:+.2f}R), 손절선까지 거리의 {near:.0f}%")
    if bs is not None or ss is not None:
        out.append("체결 차이(신호 시점 가격 대비): " + " · ".join(f"{n} {v:+.2f}%" for n, v in (("매수", bs), ("매도", ss)) if v is not None))
    why = ([f"장중 최고 {mfe:+.2f}R 였으나 손실 마감"] if mfe is not None and mfe >= 1 and int(x["pnl"]) < 0 else []) \
        + ([f"손절선 거리의 {near:.0f}%까지 내려감"] if near is not None and near >= 80 else []) \
        + [f"{n} 체결 차이 {v:+.2f}%" for n, v in (("매수", bs), ("매도", ss)) if v is not None and abs(v) > 0.3]
    return out + ([f"아쉬운 점: {' · '.join(why)}"] if why else [])


class KrTrader:
    def __init__(self, kt, skill: sk.KrSkill, notifier, state_dir: Path, *, clock=sk.kst_now, sleep=time.sleep):
        self.kt = kt
        self.skill = skill
        self.notifier = notifier
        self.dir = Path(state_dir) / "krtrade"
        self.clock = clock
        self.sleep = sleep
        self.today_proc = None
        self.today_started: datetime | None = None
        self.today_t0 = 0.0         # 감시 현황: 이번 스캔이 본 캐시 파일을 가려내는 벽시계
        self.lab_proc = None
        self.gate: aigate.Gate | None = None  # 사기 직전 AI 토론 (__main__ 이 붙인다. 스킬 시초 돌파 모의에만 쓴다)
        self._warned: dict[str, float] = {}
        self._outage = Outage()     # 손절 감시 중 토스 시세 실패 → 1분 넘음 경고·복구 알림
        self._fails: dict[str, tuple[datetime, int]] = {}  # _down: 이어진 실패의 (시작, 횟수)
        self._matched: set[str] = set()  # 켠 뒤 계좌와 맞춰 본 실전 포지션
        self.broker = None          # 실거래 (live_orders=true 일 때 __main__ 이 DtBroker 를 붙인다)
        self.st = self._load()

    # ------------------------------------------------------------ 상태

    @property
    def state_path(self) -> Path:
        return self.dir / "engine.json"

    @property
    def journal_path(self) -> Path:
        return self.dir / "journal.jsonl"

    def _load(self) -> dict:
        try:
            st = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = {}
        st.setdefault("cash", self.kt.budget_krw)
        for k in ("positions", "orders", "closed", "logged"):
            st.setdefault(k, [])
        st.setdefault("day", None)
        mode = "live" if self.kt.live_orders else "paper"
        if st.get("mode", "paper") != mode and not st["positions"] and not st.get("live_entry"):
            st["cash"] = self.kt.live_budget_krw if mode == "live" else self.kt.budget_krw  # 모의↔실전 장부를 섞지 않는다
            st["mode"] = mode
        return st

    @property
    def live(self) -> bool:
        return self.st.get("mode") == "live"

    @property
    def tag(self) -> str:
        return "[국장·실전]" if self.live else "[국장·모의]"

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_file(tmp, self.state_path)

    def _send(self, msg: Message) -> None:
        try:
            self.notifier.send(msg)
        except Exception as e:  # noqa: BLE001 — 알림 실패가 손절 감시를 멈추지 않게
            log.warning("알림 실패: %s", e)

    def _warn(self, key: str, text: str) -> bool:
        log.warning("%s", text)
        now = time.monotonic()
        if now - self._warned.get(key, -WARN_EVERY) >= WARN_EVERY:
            self._warned[key] = now
            self._send(Message("[국장] ⚠️ " + key, [text[:500]], "warn"))
            return True
        return False

    def _down(self, key: str, now: datetime, ok: bool) -> tuple[float, int]:
        """이어진 실패의 (초, 횟수). 한 번이라도 되면 0 부터."""
        if ok:
            self._fails.pop(key, None)
            return 0.0, 0
        since, n = self._fails.get(key, (now, 0))
        self._fails[key] = since, n + 1
        return (now - since).total_seconds(), n + 1

    def equity(self) -> int:
        return int(self.st["cash"]) + sum(int(p["qty"]) * int(p["entry"]) for p in self.st["positions"])

    # ------------------------------------------------------------ 한 바퀴

    def tick(self) -> float:
        now = self.clock()
        self._new_day(now)
        self._watch(now)          # 손절 감시가 늘 먼저
        if self.st.get("live_entry"):
            self._live_enter(now)  # 매수 상태를 못 정한 채 멈췄던 것 (재시작 포함)
        if self.kt.gap_follow:
            self._gap_step(now)
        self._poll_today(now)
        if self.kt.entry_mode != "none":  # "none" = 스킬 시초 돌파 진입 안 함 (갭 따라가기만)
            self._maybe_scan(now)
        self._maybe_close_day(now)
        self._maybe_week(now)
        try:
            self.save()
            self._down("저장", now, True)
        except OSError as e:  # 바퀴 끝 저장만: 다음 바퀴에 다시. 주문 앞뒤의 저장은 실패하면 그대로 멈춰야 한다
            log.warning("상태 저장 실패, 다음 바퀴에 다시: %s", e)
            if self._down("저장", now, False)[0] >= 60:
                self._warn("저장 실패", f"1분 넘게 상태를 저장하지 못함: {e}")
        return self.kt.watch_sec

    def _new_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        if self.st["day"] != today:
            self.st["day"] = today
            self.st["logged"] = []
            self.st["orders"] = [o for o in self.st["orders"] if o.get("date") == today]
            self.st["closed"] = [c for c in self.st["closed"] if c.get("date") == today]

    # ------------------------------------------------------------ 손절 감시 (모의 체결)

    def _watch(self, now: datetime) -> None:
        failed = told = False
        for pos in list(self.st["positions"]):
            f, t = self._watch_pos(pos, now)
            failed, told = failed or f, told or t
        self._outage_note(failed, now, told)  # 예외로 끝난 바퀴는 복구로 치지 않음

    def _outage_note(self, failed: bool, now: datetime, told: bool) -> None:
        if not self.st["positions"]:  # 감시할 게 없으면 '감시 정상' 이라 하지 않고 조용히 리셋
            self._outage = Outage()
            return
        ev = self._outage.update(failed, now, told)
        if ev and ev[0] == "long":
            self._send(Message("[국장] ⚠️ 토스 시세 1분 넘게 실패", [
                f"{ev[1]:%H:%M:%S} 부터 계속 실패 — 손절·정리 주문도 못 나갈 수 있음, 토스 앱에서 직접 매도 검토"], "warn"))
        elif ev:
            self._send(Message("[국장] ✅ 시세 복구", [f"{ev[1]:%H:%M:%S} 오류 → {now:%H:%M:%S} 복구, 감시 정상"], "success"))

    def _watch_pos(self, pos: dict, now: datetime) -> tuple[bool, bool]:
        """한 포지션 감시. (시세 실패했나, 그 경고를 보냈나)."""
        failed = told = False
        if pos.get("live") and pos["id"] not in self._matched and self._missing(pos, now):
            return False, False  # 재시작 대조: 꺼진 동안 직접 다 팔아 봇 몫이 없다
        try:
            price = self.skill.price(pos["symbol"])
        except Exception as e:  # noqa: BLE001 — 한 종목 시세 실패가 다른 종목 감시를 막지 않게
            price, failed = None, True
            told = self._warn("시세 실패", f"{pos['symbol']} 현재가를 못 받았습니다 (손절 감시 중): {e}")
        else:
            if price is None:
                failed, told = True, self._warn("시세 없음", f"{pos['symbol']} 현재가가 비어 있습니다 (손절 감시 중)")
        if price is not None:  # 못 받아도 아래로 간다: 코스닥150 손절과 정리 시각 매도(시장가)는 이 가격이 없어도 된다
            pos["last"], pos["last_at"] = int(price), now.isoformat(timespec="seconds")  # 화면 '현재가'용 (매매 판단엔 안 씀)
            pos["low"] = int(min(Decimal(pos.get("low", pos["entry"])), price))
            pos["high"] = int(max(Decimal(pos.get("high", pos["entry"])), price))
        flat = pos["date"] != now.date().isoformat() or now >= _at(now, pos["flat_by"])
        hit = price is not None and price <= Decimal(pos["stop"])
        rp = None
        if ref := pos.get("ref"):  # 갭 따라가기: 손절은 KODEX 코스닥150 이 갭 절반 되돌릴 때 (REF_GRACE 넘게 못 받으면 ETF 환산 손절가로)
            why = "값이 비어 있음"
            try:
                rp = self.skill.price(ref["symbol"])
            except Exception as e:  # noqa: BLE001
                why = e
            sec, n = self._down("ref " + pos["id"], now, rp is not None)
            if rp is None:
                failed = True
                hit = hit and sec >= REF_GRACE and n >= 3
                told = self._warn("시세 실패", f"{ref['symbol']} 현재가를 못 받았습니다. {REF_GRACE}초 넘게 이어지면 {pos['symbol']} "
                                  f"환산 손절가({int(pos['stop']):,}원)로 감시합니다: {why}") or told
            else:
                hit = rp <= Decimal(str(ref["level"])) if ref["side"] > 0 else rp >= Decimal(str(ref["level"]))
        if hit and not pos.get("exit_reason"):
            log.info("%s 손절 판정: 현재가 %s, 손절가 %s%s", pos["symbol"], price, pos["stop"],
                     f" · {ref['symbol']} 현재가 {rp}, 손절선 {ref['level']}" if rp is not None else "")
        target = price is not None and int(pos["target"]) and price >= Decimal(pos["target"])
        reason = "stop" if hit else "target" if target else "flat" if flat else None
        sec, n = self._down("blind " + pos["id"], now, price is not None or rp is not None)
        if pos.get("live") and int(pos["stop"]) and sec >= BLIND_SEC and n >= 10 and not reason and not pos.get("exit_reason"):
            reason = "flat"
            self._send(Message(f"{self.tag} ⚠️ {pos['symbol']} 시세 {BLIND_SEC // 60}분 끊김: 시장가 정리", [
                "손절을 볼 수 없어 먼저 팝니다. 토스 앱에서도 확인하세요."], "error"))
        reason = pos.get("exit_reason") or reason  # 실거래 매도를 시작했으면 가격이 돌아와도 끝까지 판다
        if reason and price is not None:
            pos.setdefault("exit_px", str(price))  # 매도 결정 시점 가격 (하루 정리 체결 차이용)
        if reason and pos.get("live"):
            self._live_exit(pos, reason, now)
        elif reason and price is not None:  # 모의: 손절·청산은 현재가 호가 내림(가격이 없으면 다음 바퀴), 목표는 목표가 지정가 매도로 본다
            self._exit(pos, reason, int(pos["target"]) if reason == "target" else sk.sell_fill(price), now)
        return failed, told

    def _watch_every(self, sec: float) -> None:
        t = time.monotonic()
        if t - getattr(self, "_watched_mono", 0.0) >= sec:
            self._watched_mono = t
            self._watch(self.clock())

    def _exit(self, pos: dict, reason: str, fill: int, now: datetime, real: dict | None = None) -> None:
        """real = 실거래 체결 {pnl, cash_in, fees} (토스 체결 금액·수수료·세금). 없으면 모의 비용 계산."""
        cfg = self.skill.config()
        qty, entry = int(pos["qty"]), int(pos["entry"])
        if real:
            c, pnl = {"total": real["fees"]}, real["pnl"]
            self.st["cash"] = int(self.st["cash"]) + real["cash_in"]
        else:
            c = sk.krx.trade_costs(entry, fill, qty, cfg.get("commission_rate"), pos.get("sell_tax_rate", cfg.get("sell_tax_rate")))
            pnl = (fill - entry) * qty - c["total"]
            self.st["cash"] = int(self.st["cash"]) + fill * qty - c["sell_fee"] - c["sell_tax"]
        self.st["positions"].remove(pos)
        risk = Decimal(pos["risk_per_share"]) * qty
        r = lambda px: f"{((Decimal(px) - entry) * qty / risk):.2f}" if risk > 0 else None  # noqa: E731
        pnl_r = f"{(Decimal(pnl) / risk):.2f}" if risk > 0 else None
        self.st["orders"].append({"at": now.isoformat(timespec="seconds"), "date": now.date().isoformat(), "status": "placed",
                                  "symbol": pos["symbol"], "side": "sell", "kind": "exit", "qty": qty,
                                  "order_id": pos["id"] + "-X", "paper": not pos.get("live")})
        self.st["closed"].append({"date": now.date().isoformat(), "symbol": pos["symbol"], "reason": reason, "pnl": pnl,
                                  "pnl_r": pnl_r, "id": pos["id"], "peak": (int(pos.get("high", entry)) - entry) * qty,
                                  "trough": (int(pos.get("low", entry)) - entry) * qty, "mfe_r": r(pos.get("high", entry)),
                                  "mae_r": r(pos.get("low", entry)), "buy_slip": pos.get("slippage"),
                                  "sell_slip": f"{(Decimal(fill) / Decimal(pos['exit_px']) - 1) * 100:.2f}" if Decimal(pos.get("exit_px") or 0) else None})
        # 화면 '최근 거래'용 금액 기록 (비밀번호 안에서만 보임). closed 는 날이 바뀌면 지워져서 따로 둔다
        self.st["trades"] = (self.st.get("trades") or [])[-29:] + [{
            "date": now.date().isoformat(), "symbol": pos["symbol"], "qty": qty, "entry": entry, "exit": fill,
            "pnl": pnl, "reason": reason}]
        journal.append(self.journal_path, {
            "kind": "trade", "paper": not pos.get("live"), "date": pos["date"], "symbol": pos["symbol"], "setup": pos.get("setup", "orb"),
            "entry_time": pos["entry_time"], "entry_evidence": pos.get("evidence"), "timemachine_odds": pos.get("odds"), "timemachine_stats": pos.get("tm"),
            "stop_rule": pos.get("stop_rule"), "target_r": pos.get("target_r"), "approved": True,
            "fill_price": str(entry), "slippage": pos.get("slippage"), "exit_time": now.strftime("%H:%M"),
            "exit_reason": reason, "pnl_r": pnl_r, "mae_r": r(pos.get("low", entry)), "mfe_r": r(pos.get("high", entry)),
            "rule_violation": "", "reject_reason": ""})
        self.save()
        log.info("%s 청산 기록: 사유 %s, %s → %s × %s주, 손익 %+d원 (수수료·세금 %s원, %s)", pos["symbol"], reason, f"{entry:,}", f"{fill:,}", qty, pnl,
                 c["total"], "실전" if pos.get("live") else "모의")
        what = {"stop": "손절", "target": "목표가", "flat": "청산 시각"}[reason]
        self._send(Message(f"{self.tag} {pos['symbol']} {what} 매도", [
            f"{qty}주 {entry:,} → {fill:,}원, 손익 {pnl:+,}원 (수수료·세금 {c['total']:,}원 포함, {pnl_r}R)",
            f"{'실전' if self.live else '모의'} 장부 {self.equity():,}원"], "success" if pnl > 0 else "warn"))

    # ------------------------------------------------------------ 코스닥150 갭 따라가기 (gap_follow)

    def _note(self, info: dict, text: str, level: str = "info") -> None:
        """오늘은 안 산다: 이유를 장부·로그에 적고 바로 알린다 (안 사는 날은 마감 요약이 안 나감)."""
        self.st["gap_day"] = info["date"]
        info["note"] = text
        log.info("갭 메모: %s", text)
        lines = [f"{GAP_REF} 시가 {info['open']:,.0f} · 전날 종가 {info['prevClose']:,.0f}"] if "open" in info else []
        self._send(Message(f"{self.tag} 오늘 갭 매매 안 함", lines + [text], level))
        self.save()

    def _gap_retry(self, info: dict, now: datetime, text: str) -> None:
        """진입 직전 조회 실패: 다음 바퀴(5초 뒤)에 다시, GAP_TRIES 번이나 GAP_TRY_SEC 초가 되면 오늘은 안 산다."""
        sec, n = self._down("gap " + info["date"], now, False)
        if n < GAP_TRIES and sec < GAP_TRY_SEC:
            log.warning("갭 진입 조회 실패 %d번째, 곧 다시: %s", n, text)
            return
        self._note(info, f"{text} ({n}번 실패, 안 삼)"[:200], "warn")

    def _etf_stop(self, fill, mult: int, gap: float) -> int:
        """코스닥150 이 갭을 gap_stop_back 만큼 되돌릴 때의 ETF 값 (체결가에서 환산)."""
        return sk.sell_fill(Decimal(str(fill)) * (1 - Decimal(str(mult * abs(gap) * self.kt.gap_stop_back))))

    def _held(self, sym: str, enough: int | None = None) -> int:
        """계좌 실보유. 보유 조회가 비거나 enough 보다 적으면 매도가능 수량도 본다 (한쪽 응답이 빠져 '없음' 으로 읽지 않게)."""
        h = self.broker.toss.holding(sym)
        held = int(h.qty) if h else 0
        return held if enough is not None and held >= enough else max(held, int(self.broker.toss.sellable_quantity(sym)))

    def _gap_step(self, now: datetime) -> None:
        today = now.date().isoformat()
        if now.weekday() >= 5 or self.st.get("gap_day") == today or now < _at(now, GAP_FROM):
            return
        if self.st.get("live_entry"):
            return  # 전날 매수를 아직 확정 못 함: 새 매수로 덮어쓰면 그 주식을 잃어버린다
        if now > _at(now, GAP_UNTIL):
            self.st["gap"] = {"date": today}
            self._note(self.st["gap"], "늦음 (09:10 넘어 켜짐, 또는 그때까지 시세·첫 체결 없음)")
            return
        if self.live and self.st["positions"]:
            return  # 전날 못 판 것부터 판다
        try:
            sig = gap_signal(self.skill.bars_1m(GAP_REF), today)
        except Exception as e:  # noqa: BLE001 — 다음 바퀴(5초 뒤)에 다시
            self._warn("갭 시세 실패", f"{GAP_REF} 1분봉을 못 받았습니다: {e}")
            return
        if sig is None:
            return  # 아직 첫 체결 전 (또는 휴장) → 09:10 까지 다시
        info = {"date": today, "open": sig["open"], "prevClose": sig["prevClose"], "gapPct": f"{sig['gap'] * 100:.2f}"}
        fade, th, top = self.kt.gap_fade, self.kt.gap_min_pct, self.kt.gap_max_pct
        nostop = fade or not self.kt.gap_stop_back
        if info != self.st.get("gap"):  # 아래 조회를 다시 하는 바퀴에는 또 적지 않는다
            log.info("갭 판정: %s 시가 %s · 전날 종가 %s · 갭 %+.2f%% (기준 ±%g%%) · %s", GAP_REF, sig["open"], sig["prevClose"],
                     sig["gap"] * 100, th, "반대로" if fade else "따라가기")
        self.st["gap"] = info
        if abs(sig["gap"]) * 100 < th:
            self._note(info, f"갭 {sig['gap'] * 100:+.2f}% < ±{th:g}%, 안 삼")
            return
        if abs(sig["gap"]) * 100 > top:
            self._note(info, f"⚠️ 갭 {sig['gap'] * 100:+.2f}% 가 상한 ±{top:g}% 를 넘음 (시세 이상 의심), 안 삼", "warn")
            return
        gside = 1 if sig["gap"] > 0 else -1
        if gside < 0 and self.kt.gap_long_only:
            self._note(info, f"갭 {sig['gap'] * 100:+.2f}% 내린 날, 안 삼")
            return
        side = -gside if fade else gside  # 산 쪽: +1 레버리지, -1 인버스
        sym, mult = (GAP_LONG, 2) if side > 0 else (GAP_SHORT, 1)
        level = sig["prevClose"] + (sig["open"] - sig["prevClose"]) * (1 - self.kt.gap_stop_back)
        if self.live and self.broker is None:
            self._note(info, "실전인데 주문 연결 없음, 안 삼", "warn")
            return
        cash, before = int(self.st["cash"]), 0
        try:
            if not traded_today(self.skill.bars_1m(sym), today):
                return  # 살 ETF 가 오늘 아직 체결 전 = 현재가가 전날 종가일 수 있다 → 09:10 까지 기다림
            ref, price = (None if nostop else self.skill.price(GAP_REF)), self.skill.price(sym)
            if price is None or (ref is None and not nostop):
                raise ValueError("현재가 없음")
            if self.live:  # before = 봇이 사기 전에 계좌에 있던 수량: 봇 몫과 섞지 않는다
                cash, before = min(cash, int(self.broker.toss.buying_power("KRW"))), self._held(sym)
        except Exception as e:  # noqa: BLE001
            self._gap_retry(info, now, f"시세·잔고 조회 실패: {e}")
            return
        if not nostop and ((ref <= Decimal(str(level))) if side > 0 else (ref >= Decimal(str(level)))):
            self._note(info, f"진입 전에 이미 손절선({level:,.0f}) 밖, 안 삼")
            return
        fill = sk.buy_fill(price * (1 + LIVE_SLIP) if self.live else price)  # 실전은 지정가 상한
        cfg = self.skill.config()
        qty = int(Decimal(cash) / (fill * (1 + Decimal(str(cfg.get("commission_rate") or 0)))))
        buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
        while qty > 0 and fill * qty + buy_fee > cash:
            qty -= 1
            buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
        if qty < 1:
            self._note(info, "현금 부족")
            return
        cap = self.kt.skill.get("max_loss_per_trade_krw")  # 설정에 적어 둔 1회 손실 한도. 손절이 없으면 못 잰다
        if cap and not nostop:
            at_stop = price * (1 - mult * abs(Decimal(str(level)) / ref - 1))  # 지금 코스닥150 이 손절선까지 갔을 때의 ETF 값
            risk = fill - min(at_stop, self._etf_stop(fill, mult, sig["gap"]))
            most = int(Decimal(str(cap)) / risk) if risk > 0 else qty
            if most < qty:
                log.info("1회 손실 한도 %s원 ÷ 손절 폭 %.0f원 → %s주에서 %s주로 줄임", f"{cap:,}", risk, qty, most)
                qty = most
                buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
            if qty < 1:
                self._note(info, f"1회 손실 한도 {cap:,}원으로는 1주도 못 삼 (손절 폭 {risk:,.0f}원)")
                return
        info.update(side="위" if gside > 0 else "아래", symbol=sym, fade=fade, level=None if nostop else round(level, 2))
        e = {"date": now.date().isoformat(), "at": now.isoformat(timespec="seconds"), "symbol": sym,
             "n": 1 + sum(1 for o in self.st["orders"] if o.get("kind") == "entry"), "qty": qty, "limit": fill, "mult": mult,
             "gap": sig["gap"], "level": None if nostop else round(level, 2), "side": side, "fade": fade,
             "signal_time": sig["at"], "signal_price": sig["open"], "prevClose": sig["prevClose"], "px": str(price), "before": before}
        log.info("갭 진입 결정: %s %s주 지정가 상한 %s, 손절선 %s (%s), %s", sym, qty, fill, "없음" if nostop else round(level, 2), GAP_REF,
                 "실전" if self.live else "모의")
        self.st["gap_day"] = today  # 주문·포지션과 같이 저장된다: 도중에 죽었다 켜져도 같은 날 두 번 사지 않게
        if self.live:
            self.st["live_entry"] = e
            self.save()  # 주문 전에 남긴다: 접수 뒤 죽어도 같은 주문 ID 로 이어서 확인
            self._live_enter(now)
        else:
            self._gap_hold(now, e, fill, qty, Decimal(buy_fee))

    def _gap_hold(self, now: datetime, e: dict, fill, qty: int, buy_fee: Decimal, live: dict | None = None) -> None:
        """갭 진입 체결을 장부·포지션에 적고 알린다. fill = 평균 체결가(실거래는 소수), live = 실거래 주문 정보."""
        sym, side, fade, level = e["symbol"], e["side"], e.get("fade", False), e["level"]
        entry = int(Decimal(str(fill)).quantize(Decimal(1)))
        amount = Decimal(str(fill)) * qty
        # 따라가기: 표시·비상용 ETF 환산 손절가 / 반대로·gap_stop_back=0: 손절 없음 (0 = 안 닿음)
        back, before = self.kt.gap_stop_back, int(e.get("before") or 0)
        nostop = fade or level is None  # 산 때의 규칙대로 (매수 확인 중에 설정이 바뀌어도)
        stop = 0 if nostop else self._etf_stop(fill, e["mult"], e["gap"])
        date = e["date"]
        oid = order_id(date, sym, e["n"])
        pos = {"id": oid, "symbol": sym, "name": "코스닥150 " + ("레버리지" if side > 0 else "인버스"), "date": date,
               "entry_time": now.strftime("%H:%M"), "qty": qty, "entry": entry, "stop": stop, "target": 0, "flat_by": GAP_FLAT,
               "risk_per_share": "0" if nostop else str(entry - stop), "max_loss": qty * (entry - stop), "setup": "gap-fade" if fade else "gap",
               "sell_tax_rate": 0, "slippage": f"{(Decimal(str(fill)) / Decimal(e['px']) - 1) * 100:.2f}" if Decimal(e.get("px") or 0) else None,
               "stop_rule": "손절 없음 (15:18 정리)" if fade else "손절 없음 (코스닥150 갭 따라가기, 15:18 정리)" if nostop else "코스닥150 갭 전부 되돌림" if back == 1 else "코스닥150 갭 절반 되돌림", "target_r": None,
               "ref": None if nostop else {"symbol": GAP_REF, "level": level, "side": side},
               "basis": {"signal_time": e["signal_time"], "signal_price": e["signal_price"], "gap": self.st.get("gap"), "entryMode": "gap"}}
        if live:
            self._matched.add(oid)
            pos.update(live=True, entry_amount=str(amount), buy_fees=str(buy_fee), fees=str(buy_fee), n=e["n"], exit_qty=0,
                       exit_amount="0", exit_order_id=None, exit_attempt=0, before=before, **live)
        self.st["cash"] = int(self.st["cash"]) - int((amount + buy_fee).to_integral_value())
        self.st["positions"].append(pos)
        self.st["orders"].append({"at": now.isoformat(timespec="seconds"), "date": date, "status": "filled" if live else "placed",
                                  "symbol": sym, "side": "buy", "kind": "entry", "qty": qty, "max_loss": pos["max_loss"], "stop": stop,
                                  "order_id": oid, "paper": not live})
        self.save()  # 체결을 먼저 남긴다 (알림 실패·재시작에도 포지션이 감시되게)
        self._send(Message(f"{self.tag} 갭 {'반대로' if fade else '따라가기'} {sym} {pos['name']} 매수", [
            f"KODEX 코스닥150 시가 {e['signal_price']:,.0f} (전날 {e['prevClose']:,.0f}, 갭 {e['gap'] * 100:+.2f}%)",
            f"{qty}주 @ {entry:,}원" + (f" (지정가 상한 {int(e['limit']):,}원, 수수료 {buy_fee:,.0f}원)" if live else "") + ", "
            + (f"손절 없음, {GAP_FLAT} 정리" if nostop else f"손절 = 코스닥150 {level:,.0f} 되돌리면 (ETF 환산 약 {stop:,}), {GAP_FLAT} 정리"),
            *([f"원래 있던 {before}주는 봇이 팔지 않습니다."] if before else [])], "info"))

    # ------------------------------------------------------------ 실거래 (live_orders = true, 갭 따라가기만)

    def _live_enter(self, now: datetime) -> None:
        """지정가 매수(현재가 +0.5%, 20초, 남은 것 취소). 상태를 못 정하면 같은 주문 ID(토스 멱등 10분)로 8분 안에서만 다시 낸다.
        거절되거나 8분이 지나면 더 내지 않고 _live_settle 이 주문·보유를 보고 확정한다."""
        e = self.st["live_entry"]
        info = self.st.get("gap") if (self.st.get("gap") or {}).get("date") == e["date"] else {}
        if e.get("next_try") and now < datetime.fromisoformat(e["next_try"]):
            return
        e["next_try"] = (now + timedelta(seconds=LIVE_RETRY_SEC)).isoformat(timespec="seconds")
        late = (now - datetime.fromisoformat(e["at"])).total_seconds() > LIVE_RETRY_MIN * 60
        if late and not e.get("tries"):  # 한 번도 안 보냄 (주문 직전 꺼졌다 늦게 켜짐): 그냥 안 산다
            self.st["live_entry"] = None
            info["note"] = "늦게 켜져 주문 안 냄"
            self.save()
            return
        if late or e.get("rejected"):
            self._live_settle(now, e, info)
            self.save()
            return
        e["tries"] = e.get("tries", 0) + 1
        self.save()
        try:
            p = self.broker.enter(e["symbol"], int(e["qty"]), Decimal(str(e["limit"])), LIVE_ENTRY_SEC, e["date"], int(e["n"]))
        except Exception as err:  # noqa: BLE001
            status = getattr(err, "status", None)
            e["order_id"] = getattr(err, "order_id", None) or e.get("order_id")
            if isinstance(status, int) and 400 <= status < 500 and status not in (408, 409, 429):
                e["rejected"] = str(err)[:300]  # 앞서 보낸 것(토스 클라이언트의 자동 재시도 포함)이 접수됐을 수 있다: 확인 뒤에 닫는다
                self._live_settle(now, e, info)
            else:
                self._warn("실전 매수 확인 중", f"{e['symbol']} 매수 상태를 못 정했습니다 ({err}). 같은 주문 ID 로 다시 확인합니다.")
            self.save()
            return
        self.st["live_entry"] = None
        if p is None:
            info["note"] = f"지정가 {int(e['limit']):,}원에 {LIVE_ENTRY_SEC}초 안에 안 참, 안 삼"
            self._send(Message(f"{self.tag} {e['symbol']} 매수 안 됨", [info["note"]], "info"))
            self.save()
            return
        self._gap_hold(now, e, p.entry, int(p.qty), p.fees, live={"entry_order_id": p.entry_order_id, "opened": p.opened})

    def _live_settle(self, now: datetime, e: dict, info: dict) -> None:
        """결과를 모르는 매수 확정: 주문을 찾아 살아 있으면 취소하고 최종 체결분만 포지션으로 넣는다. 체결분이 안 보이면 계좌 보유가
        사기 전(before)보다 늘었는지 본다 (늘었으면 그만큼만 지정가 상한을 매수가로 어림해 편입, 원래 있던 주식은 안 넣음).
        조회·취소 확인이 안 되면 닫지 않고 LIVE_RETRY_SEC 마다 다시 본다."""
        date, n, p, new, before = e["date"], int(e["n"]), None, 0, int(e.get("before") or 0)
        try:
            e["order_id"] = e.get("order_id") or self.broker.find_entry(e["symbol"], int(e["qty"]), Decimal(str(e["limit"])), date, n)
            if e["order_id"]:
                p = self.broker.settle_entry(e["symbol"], e["order_id"], date, n)
            if p is None:
                new = self._held(e["symbol"]) - before
        except Exception as err:  # noqa: BLE001
            self._warn("실전 매수 확인 필요", f"{e['symbol']} 매수 주문이 어떻게 됐는지 아직 못 봤습니다 ({err}). {LIVE_RETRY_SEC}초마다 다시 봅니다. "
                       f"계속되면 토스 앱에서 {e['symbol']} 보유·미체결을 확인하세요.")
            return
        self.st["live_entry"] = None
        if p:
            self._gap_hold(now, e, p.entry, int(p.qty), p.fees, live={"entry_order_id": p.entry_order_id, "opened": p.opened})
            return
        if new <= 0:
            own = [f"계좌의 {before}주는 이 매수 전부터 있던 것이라 봇 것으로 넣지 않습니다."] if before else []
            if e.get("rejected"):
                info["note"] = f"매수 거절: {e['rejected']}"[:200]
                self._send(Message(f"{self.tag} {e['symbol']} 매수 거절", [e["rejected"], *own], "warn"))
            else:
                info["note"] = "매수 확인 결과 체결 0주, 안 삼"
                self._send(Message(f"{self.tag} {e['symbol']} 매수 안 됨 (확인)", [info["note"], *own], "warn"))
            return
        qty = min(new, int(e["qty"]))
        info["note"] = f"매수 상태 확인 실패, 계좌에서 늘어난 {new}주 중 {qty}주를 지정가 상한 {int(e['limit']):,}원으로 어림해 편입"
        self._send(Message(f"{self.tag} ⚠️ {e['symbol']} 보유 편입 (어림값)", [info["note"], "손익은 토스 앱 기록이 정확합니다."], "warn"))
        self._gap_hold(now, e, Decimal(str(e["limit"])), qty, Decimal(0), live={"entry_order_id": None, "opened": now.isoformat()})

    def _lost_sell(self, pos: dict, now: datetime) -> str | None:
        """접수 응답을 못 받은 봇 매도 주문의 ID (다음에 쓸 주문 번호가 이미 토스에 있으면 그것)."""
        from ..daytrade.broker import client_id
        toss, sym = self.broker.toss, pos["symbol"]
        cid = client_id(pos["date"], sym, int(pos["n"]), f"x{int(pos['exit_attempt']) + 1}")
        rows = toss.open_orders(sym) + toss.closed_orders(symbol=sym, start=pos["date"], end=now.date().isoformat())
        return next((str(r["orderId"]) for r in rows if r.get("clientOrderId") == cid), None)

    def _missing(self, pos: dict, now: datetime) -> bool:
        """팔 봇 몫이 계좌에 하나도 없나 (켠 뒤 한 번, 그리고 매도 직전마다). 봇 몫 = 계좌 보유 - 사기 전부터 있던 수량(before).
        일부만 없으면(직접 일부 매도) 있는 만큼은 바로 팔게 하고, 없는 수량은 broker.lack 에 적어 사용자 주식을 대신 팔지 않는다.
        하나도 없는 상태가 GONE_SEC 이어지면 장부에서 빼 orphans 로 옮긴다."""
        if self.broker is None:
            return False
        self.broker.lack = 0
        if pos.get("exit_order_id"):
            return False  # 걸어 둔 매도의 체결분이 아직 장부에 없다: flatten 이 그 주문부터 정산한다
        if int(pos["exit_qty"]) >= int(pos["qty"]):
            return False  # 다 팔았는데 기록 전(저장 실패): '직접 판 것'으로 빼지 말고 _live_exit 이 기록하게
        sym, before, left, sure = pos["symbol"], int(pos.get("before") or 0), int(pos["qty"]) - int(pos["exit_qty"]), True
        try:
            try:
                held = self._held(sym, before + left)
            except Exception:  # noqa: BLE001 — 보유 조회만 실패: 매도가능 수량은 보유보다 클 수 없다
                held, sure = int(self.broker.toss.sellable_quantity(sym)), False
            avail = held - before
            if avail < left and (lost := self._lost_sell(pos, now)):
                pos.update(exit_order_id=lost, exit_attempt=int(pos["exit_attempt"]) + 1)  # flatten 이 실제 체결분으로 정산
                return False
        except Exception as err:  # noqa: BLE001
            log.warning("%s 계좌 보유 확인 실패: %s", sym, err)
            if before:
                self._warn("계좌 보유 확인 실패", f"{sym} 은 원래 있던 {before}주와 섞여 있어, 계좌 확인이 될 때까지 매도를 미룹니다 ({err}). 계속되면 토스 앱에서 직접 파세요.")
            return before > 0  # 사용자 주식과 섞여 있으면 확인될 때까지 안 판다. 봇 몫뿐이면 손절이 우선
        if sure and avail > 0:
            self._matched.add(pos["id"])
        if avail < left:
            self._warn("보유 수량 불일치", f"{sym} 장부는 {before + left}주인데 계좌는 {held}주입니다 (직접 파셨나요?). 남은 봇 몫 {max(avail, 0)}주만 손절·정리합니다.")
        if avail > 0 or not sure:
            self._down("gone " + pos["id"], now, True)
            self.broker.lack = max(0, left - avail)
            return avail <= 0
        sec, n = self._down("gone " + pos["id"], now, False)
        if n < 3 or sec < GONE_SEC:
            return True
        est = int(Decimal(pos.get("last") or pos["entry"]) * left + Decimal(pos["exit_amount"]) - Decimal(pos["fees"]) + Decimal(pos["buy_fees"]))
        self.st["cash"] = int(self.st["cash"]) + est
        self.st["positions"].remove(pos)
        self.st["orphans"] = [*(self.st.get("orphans") or []), {**pos, "held": held, "at": now.isoformat(timespec="seconds")}][-10:]
        self.save()
        self._send(Message(f"{self.tag} ⚠️ {sym} 봇 몫이 계좌에 없어 장부에서 뺍니다", [
            f"장부 {left}주, 토스 보유 {held}주" + (f" (봇이 사기 전부터 있던 {before}주 포함)" if before else "") + ". 직접 파신 것으로 봅니다.",
            f"봇은 이 종목을 더 팔지 않습니다. 장부 현금은 마지막 가격으로 어림해 {est:,}원 돌려놓았습니다."], "error"))
        return True

    def _may_sell(self, pos: dict, now: datetime) -> bool:
        """지금 매도를 내도 되나: 거절이 EXIT_MAX 번 안이고 쉬는 시간이 지났나. _exit_stage 가 바뀌면 처음부터 다시."""
        f = pos.get("exit_fail") or {}
        if f.get("stage") != self._exit_stage(pos, now):
            pos.pop("exit_fail", None)
            return True
        return f["n"] < EXIT_MAX and now >= datetime.fromisoformat(f["next"])

    @staticmethod
    def _exit_stage(pos: dict, now: datetime) -> str:
        return f"{now.date()} {'장중' if now < _at(now, pos['flat_by']) else '정리' if now < _at(now, AUCTION) else '단일가'}"

    def _exit_failed(self, pos: dict, err: Exception, now: datetime) -> None:
        """매도가 안 끝남: 확정 거절이면 간격을 늘리고 EXIT_MAX 번에서 멈춘다. 응답 끊김 등은 다음 바퀴(5초)에 바로 다시."""
        from ..daytrade.broker import BrokerError
        status = getattr(err, "status", None)
        refused = 400 <= status < 500 and status not in (401, 408, 409, 429) if isinstance(status, int) \
            else isinstance(err, BrokerError) and err.order_id is None
        text = f"{pos['symbol']} {pos['exit_reason']} 매도를 못 끝냈습니다 ({err})."
        if not refused:
            self._warn("실전 매도 실패", f"{text} 5초마다 다시 합니다. 계속되면 토스 앱에서 직접 파세요.")
            return
        stage, f = self._exit_stage(pos, now), pos.get("exit_fail") or {}
        n = (f["n"] if f.get("stage") == stage else 0) + 1
        wait = min(5 * 2 ** (n - 1), 10 if stage.endswith("정리") else EXIT_WAIT_MAX)  # 15:18~15:20 은 2분뿐이라 10초를 안 넘긴다
        pos["exit_fail"] = {"stage": stage, "n": n, "next": (now + timedelta(seconds=wait)).isoformat(timespec="seconds")}
        if n >= EXIT_MAX:
            self._send(Message(f"{self.tag} ⛔ {pos['symbol']} 매도 {n}번 거절, 멈춤", [
                text, f"정리 시각({pos['flat_by']})·종가 단일가({AUCTION})·다음 거래일에 다시 냅니다. 지금 토스 앱에서 직접 파세요."], "error"))
        else:
            self._warn("실전 매도 거절", f"{text} 간격을 늘려 가며 최대 {EXIT_MAX}번까지 다시 합니다.")

    def _live_exit(self, pos: dict, reason: str, now: datetime) -> None:
        """남은 수량 시장가 매도 (DtBroker.flatten). 일부만 팔리면 남은 수량을 곧바로 다시 내고 (15:20 동시호가 전에 끝나게),
        실패하면 진행 상태를 pos 에 남기고 다음 바퀴(5초)에 그 주문부터 다시. 정규장(09:00~15:30) 밖에는 새 매도를 내지 않는다."""
        from ..daytrade.broker import Position  # 실거래일 때만
        pos["exit_reason"] = pos.get("exit_reason") or reason
        reason = pos["exit_reason"]
        is_open = lambda t: t.weekday() < 5 and _at(t, OPEN) <= t < _at(t, CLOSE)  # noqa: E731
        if not is_open(now) and not pos.get("exit_order_id") and int(pos["qty"]) > int(pos["exit_qty"]):
            if not pos.get("exit_wait"):  # 한 번만 알린다 (다음 정규장에 풀림)
                pos["exit_wait"] = True
                self._send(Message(f"{self.tag} ⚠️ {pos['symbol']} 매도 대기", [
                    f"정규장이 아니라 남은 {int(pos['qty']) - int(pos['exit_qty'])}주를 못 팝니다. 다음 정규장 {OPEN} 에 시장가로 팝니다."], "warn"))
            return
        pos.pop("exit_wait", None)
        if not self._may_sell(pos, now) or self._missing(pos, now):
            return
        p = Position(pos["symbol"], int(pos["qty"]), Decimal(pos["entry_amount"]) / int(pos["qty"]), Decimal(0), Decimal(0), None,
                     pos["opened"], pos["entry_order_id"], int(pos["n"]), exit_qty=int(pos["exit_qty"]),
                     exit_amount=Decimal(pos["exit_amount"]), date=pos["date"], exit_order_id=pos.get("exit_order_id"),
                     exit_attempt=int(pos["exit_attempt"]), fees=Decimal(pos["fees"]))

        def keep(p):
            pos.update(exit_qty=p.exit_qty, exit_amount=str(p.exit_amount), exit_order_id=p.exit_order_id,
                       exit_attempt=p.exit_attempt, fees=str(p.fees))
            self.save()

        while True:
            t, sold, err = self.clock(), p.exit_qty, None
            try:
                self.broker.on_sell = keep
                # 15:20 전엔 5초 안에 안 차면 취소하고 새 시장가로, 그 뒤엔 종가 단일가(15:30) 체결까지 기다린다 (취소하면 그 체결을 놓친다)
                self.broker.sell_wait_sec = 5 if t < _at(t, AUCTION) else max(5, (_at(t, CLOSE) - t).total_seconds() + 20)
                if not is_open(t):
                    if p.exit_order_id:  # 다 판 뒤 기록만 남았으면 없다
                        self.broker._settle_exit(p, reason)  # 걸어 둔 매도의 체결분만 반영
                    if p.exit_qty < p.qty:
                        return keep(p)  # 남은 수량은 다음 바퀴에 '매도 대기' 로 알리고 다음 정규장에 판다
                avg = self.broker.flatten(p, reason)
            except Exception as e:  # noqa: BLE001
                err = e
            keep(p)
            if err is None:
                break
            if not (sold < p.exit_qty < p.qty and is_open(self.clock())):
                self._exit_failed(pos, err, self.clock())
                self.save()
                return
        sell_fees = p.fees - Decimal(pos["buy_fees"])
        pnl = p.exit_amount - Decimal(pos["entry_amount"]) - p.fees
        self._exit(pos, reason, int(avg.quantize(Decimal(1))), self.clock(),
                   real={"pnl": int(pnl.to_integral_value()), "cash_in": int((p.exit_amount - sell_fees).to_integral_value()),
                         "fees": int(p.fees.to_integral_value())})

    # ------------------------------------------------------------ 스캔 (today.py)

    def _maybe_scan(self, now: datetime) -> None:
        if self.today_proc is not None or now.weekday() >= 5:
            return
        cfg = self.skill.config()
        if not (_at(now, cfg["no_entries_before"]) <= now <= _at(now, cfg["no_entries_after"])):
            return
        last = self.st.get("last_scan")
        if last and (now - datetime.fromisoformat(last)).total_seconds() < self.kt.scan_sec:
            return
        self._write_inputs(now)
        self.today_t0 = time.time()
        self.today_proc = self.skill.start_today()
        self.today_started = now
        self.st["last_scan"] = now.isoformat(timespec="seconds")

    def _write_inputs(self, now: datetime) -> None:
        self.skill.write_inputs(int(self.st["cash"]),
                                [{"symbol": p["symbol"], "qty": p["qty"], "avg_price": p["entry"]} for p in self.st["positions"]],
                                [o for o in self.st["orders"] if o.get("date") == now.date().isoformat()])

    def _poll_today(self, now: datetime) -> None:
        p = self.today_proc
        if p is None:
            return
        if p.poll() is None:
            if (now - self.today_started).total_seconds() > sk.TODAY_TIMEOUT:
                sk.kill_tree(p)
                self.today_proc = None
                self._warn("스캔 시간 초과", f"today.py 가 {sk.TODAY_TIMEOUT}초를 넘어 멈췄습니다 (이번 스캔은 건너뜀)")
            return
        self.today_proc = None
        try:
            doc = self.skill.read_today()
        except sk.SkillError as e:
            self._warn("스캔 실패", str(e))
            return
        if doc.get("phase") == "entries" and "scan" not in doc:  # today.py 가 스캔을 못 함 (토스 키·연결)
            self._warn("스캔 실패", "today.py 가 시가 범위 스캔을 못 했습니다: state/krtrade/trader-kr/today/report.md 확인")
        # 화면에 종목명(코드)로 보이게 이름만 기억 (매매 판단엔 안 씀). today.json 은 스캔마다 덮어써져서 여기 남긴다
        self.st.setdefault("names", {}).update(
            {c["symbol"]: c["name"] for c in doc.get("candidates") or [] if c.get("symbol") and isinstance(c.get("name"), str)})
        for c in doc.get("candidates") or []:
            self._watch(self.clock())  # 후보마다 DART·위험 점검이 길 수 있어, 그 사이에도 보유 종목 손절을 본다
            try:
                self._candidate(c, now)
            except Exception as e:  # noqa: BLE001 — 후보 하나의 오류가 다른 후보·감시를 막지 않게
                log.exception("후보 처리 오류")
                self._reject(c, f"처리 오류: {type(e).__name__}: {e}")
        if doc.get("phase") == "entries":
            self._watch_board(now)

    def _watch_board(self, now: datetime) -> None:
        """화면 '감시 현황' (표시 전용, % 와 배수만). 실패해도 매매에는 영향 없음."""
        try:
            items, names = self.skill.watch_rows(self.today_t0)
            held = {p["symbol"] for p in self.st["positions"]}
            items = [i for i in items if i["symbol"] not in held]
            known = self.st.setdefault("names", {})
            known.update(names)
            missing = [i["symbol"] for i in items if i["symbol"] not in known]
            if missing:
                known.update(self.skill.names(missing))
            self.st["watch"] = {"at": self.today_started.isoformat(timespec="seconds"),
                                "scanSec": round((now - self.today_started).total_seconds()),
                                "until": _at(now, self.skill.config()["no_entries_after"]).isoformat(timespec="seconds"),
                                "items": items}
        except FileNotFoundError as e:
            if not str(e.filename or "").endswith("watchlist.json"):  # 다른 파일이 없는 건 진짜 오류
                log.exception("감시 현황 계산 실패")
                return
            log.info("감시 현황: 오늘 감시 목록 파일이 아직 없음")  # 스캔이 쓰기 전 (장 시작 직후): 이전 현황을 두고 조용히 건너뜀
        except Exception:  # noqa: BLE001
            log.exception("감시 현황 계산 실패")

    def _reject(self, c: dict, reason: str) -> None:
        """탈락 후보 한 줄 (같은 신호·같은 분류는 하루 한 번)."""
        key = f"{c.get('symbol')}|{c.get('signal_time')}|{reason.split(':')[0].split(' · ')[0]}"
        if key in self.st["logged"]:
            return
        self.st["logged"].append(key)
        plan = c.get("plan") or {}
        rr = (c.get("size") or {}).get("reward_risk_net")  # 스킬 판정과 같은 순서: 비용 뺀 손익비, 0 도 그대로 (None 일 때만 plan)
        if rr is None:
            rr = plan.get("reward_risk_net")
        journal.append(self.journal_path, {
            "kind": "candidate", "paper": True, "date": self.st["day"], "symbol": c.get("symbol"), "setup": "orb",
            "entry_time": c.get("signal_time"), "entry_evidence": self._evidence(c),
            "timemachine_odds": (c.get("sim") or {}).get("verdict"), "timemachine_stats": self._tm_stats(c),
            "stop_rule": plan.get("stop_label"),
            "target_r": plan.get("target_r"), "approved": False, "reject_reason": reason[:300],
            "age_min": c["age"] if isinstance(c.get("age"), int) else None,  # 거절 시점 신호 경과 분 (모르면 None, 0 아님)
            "rr_net": rr if isinstance(rr, (int, float)) and not isinstance(rr, bool) else None},
            fields=journal.FIELDS + ("age_min", "rr_net"))  # append 는 FIELDS 밖 키를 버린다: 국장 거절 줄에만 넓힘 (미장 CSV 칸 불변)

    def _evidence(self, c: dict) -> dict | None:
        """진입 근거 중 % 값만 (공개본에 가격이 나가지 않게)."""
        try:
            e = json.loads((Path(self.skill.workdir) / c["dir"] / "entry.json").read_text(encoding="utf-8"))
            hi, close = Decimal(str(e["opening_range"]["high"])), Decimal(str(e["price"]))
            return {"bar": e.get("time"), "pctOver": f"{(close / hi - 1) * 100:.2f}"}
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            return {"bar": c.get("signal_time"), "pctOver": None}

    def _tm_stats(self, c: dict) -> dict | None:
        """타임머신 결과 중 횟수·비율·R 만. 이 dict 는 그대로 공개되므로 가격이 든 키는 넣지 않는다."""
        if not (c.get("sim") or {}).get("verdict"):
            return None
        try:
            t = json.loads((Path(self.skill.workdir) / c["dir"] / "timemachine.json").read_text(encoding="utf-8"))
            if (t["plan"]["date"], t["plan"]["entry_time"]) != (self.st["day"], c.get("signal_time")):
                return None  # 종목 폴더는 스캔마다 다시 쓴다: 앞 신호의 결과
            m, h = t["mc"], t.get("history") or {}
            out = {"sessions": int(m["pool_sessions"]), "replays": int(m["replays"]), "r": float(m["r_at_target"]),
                   **{k: float(m[k]) for k in ("p_target", "p_stop", "p_neither")}}
            if h.get("rule"):
                out["hist"] = {k: int(h[k]) for k in ("sessions", "triggered", "target", "stop", "close")}
            return out
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def _candidate(self, c: dict, now: datetime) -> None:
        sym, verdict = c.get("symbol"), c.get("verdict")
        if verdict != "PASS":
            why = '; '.join(c.get('reasons') or [])
            self._reject(c, f"{plan_head(why) if verdict == '계획 없음' else verdict or '판정 없음'}: {why}")
            return
        if any(p["symbol"] == sym for p in self.st["positions"]) or any(
                o["symbol"] == sym and o.get("kind") == "entry" for o in self.st["orders"]):
            self._reject(c, "오늘 이미 거래")
            return
        if c.get("age") is None or c["age"] > STALE_MINUTES:
            self._reject(c, f"늦은 신호: 신호 뒤 {c.get('age')}분 (스킬 기준 {STALE_MINUTES}분)")
            return
        sim = c.get("sim") or {}
        if not sim.get("verdict"):
            self._reject(c, f"타임머신 실패: {sim.get('error') or '결과 없음'}")
            return
        if "손절 쪽" in sim["verdict"]:
            self._reject(c, f"타임머신 손절 쪽: {sim['verdict']}")
            return
        try:
            items = self.skill.news(sym)
        except sk.SkillError as e:
            self._reject(c, f"DART 확인 실패: {e}")
            return
        hot = [i for i in items if i.get("hot")]
        if hot:
            self._reject(c, f"DART 주요 공시: {hot[0].get('report')} ({hot[0].get('rcept_no')})")
            return
        if self.gate is not None:
            plan = c.get("plan") or {}
            facts = {"name": c.get("name"), "signal_time_seoul": c.get("signal_time"),
                     "pct_over_opening_high": (self._evidence(c) or {}).get("pctOver"),
                     "stop_rule": plan.get("stop_label"), "target_r": plan.get("target_r"),
                     "timemachine": sim.get("verdict"), "timemachine_stats": self._tm_stats(c),
                     "disclosures": [str(i.get("report") or "")[:200] for i in items[:8]]}
            self.gate.review(self.st["day"], sym, facts)  # 기다리지 않음: 의견만 기록
        self._write_inputs(now)
        ok, reasons, warnings = self.skill.risk_again(c["dir"])
        if not ok:
            self._reject(c, f"위험 점검 다시 BLOCK: {'; '.join(reasons)}")
            return
        now = self.clock()
        cfg = self.skill.config()
        if not (_at(now, cfg["no_entries_before"]) <= now <= _at(now, cfg["no_entries_after"])):
            self._reject(c, "진입 시간 밖")
            return
        price = self.skill.price(sym)
        plan, size = c.get("plan") or {}, c.get("size") or {}
        if price is None:
            self._reject(c, "현재가 없음")
            return
        fill, stop, qty = sk.buy_fill(price), int(Decimal(str(plan["stop"]))), int(size["qty"])
        if fill <= stop:
            self._reject(c, "현재가가 손절가 이하")
            return
        max_loss = qty * (fill - stop) + sk.costs(fill, stop, qty, cfg)
        cap = cfg.get("max_loss_per_trade_krw")
        if cap and max_loss > cap:
            self._reject(c, f"가격이 올라 손실 한도 초과: {max_loss:,} > {int(cap):,}원")
            return
        buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
        if fill * qty + buy_fee > int(self.st["cash"]):
            self._reject(c, "모의 현금 부족")
            return
        self._enter(c, now, fill, qty, stop, max_loss, buy_fee, warnings)

    def _enter(self, c: dict, now: datetime, fill: int, qty: int, stop: int, max_loss: int, buy_fee: int,
               warnings: list[str]) -> None:
        sym, plan, sim = c["symbol"], c.get("plan") or {}, c.get("sim") or {}
        date = now.date().isoformat()
        n = 1 + sum(1 for o in self.st["orders"] if o.get("kind") == "entry")
        oid = order_id(date, sym, n)
        signal = c.get("signal_price")
        pos = {"id": oid, "symbol": sym, "name": c.get("name"), "date": date, "entry_time": now.strftime("%H:%M"),
               "qty": qty, "entry": fill, "stop": stop, "target": int(Decimal(str(plan["target"]))),
               "flat_by": plan.get("flat_by") or self.skill.config()["flat_by"],
               "risk_per_share": str(fill - stop), "max_loss": max_loss,
               "stop_rule": plan.get("stop_label"), "target_r": plan.get("target_r"),
               "odds": sim.get("verdict"), "tm": self._tm_stats(c), "evidence": self._evidence(c),
               "slippage": f"{(Decimal(fill) / Decimal(str(signal)) - 1) * 100:.2f}" if signal else None,
               "basis": {"signal_time": c.get("signal_time"), "signal_price": signal, "plan": plan,
                         "size": c.get("size"), "sim": sim, "risk_warnings": warnings + list(c.get("warnings") or [])}}
        self.st["cash"] = int(self.st["cash"]) - fill * qty - buy_fee
        self.st["positions"].append(pos)
        self.st["orders"].append({"at": now.isoformat(timespec="seconds"), "date": date, "status": "placed", "symbol": sym,
                                  "side": "buy", "kind": "entry", "qty": qty, "max_loss": max_loss, "stop": stop,
                                  "order_id": oid, "paper": True})
        self.save()  # 체결을 먼저 남긴다 (알림 실패·재시작에도 포지션이 감시되게)
        self._send(Message(f"[국장·모의] {sym} {c.get('name') or ''} 매수".strip(), [
            f"{qty}주 @ {fill:,}원 (신호 {c.get('signal_time')} {signal}), 손절 {stop:,} / 목표 {pos['target']:,} / {pos['flat_by']} 정리",
            f"손절 때 손실 {max_loss:,}원 (수수료·매도세 포함), 타임머신: {sim.get('verdict')}",
            *(f"경고: {w}" for w in pos["basis"]["risk_warnings"][:3])], "info"))

    # ------------------------------------------------------------ 하루 정리 · 주간 제안 (적용 안 함)

    def _maybe_close_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        if now.weekday() >= 5 or self.st.get("summary_sent") == today or (now.hour, now.minute) < DAY_END:
            return
        self.st["summary_sent"] = today
        closed = [x for x in self.st["closed"] if x["date"] == today]
        if not closed and not self.st["positions"] and not self.st["logged"]:
            return  # 휴장이거나 후보도 없던 날
        lines = [l for x in closed for l in _review(x)] or ["거래 없음"]
        if (g := self.st.get("gap") or {}).get("date") == today and g.get("note"):
            lines.append(f"갭 따라가기: {g['note']}")
        lines.append(f"탈락 후보 {len(self.st['logged'])}건 (journal 에 사유)")
        budget = self.kt.live_budget_krw if self.live else self.kt.budget_krw
        lines.append(f"{'실전' if self.live else '모의'} 장부 {self.equity():,}원 (예산 {budget:,}원)")
        self._send(Message(f"{self.tag} {today} 하루 정리", lines, "info"))
        try:
            self._whatif(today)
        except Exception:  # noqa: BLE001 — 기록용이라 실패해도 봇은 계속
            log.exception("샀다면 기록 실패")
        try:  # 손절 복기용 정황 (기록만). 장 마감 뒤라 청산을 늦추지 않는다
            rows = journal.add_context(self.journal_path, today, self.skill.stop_context, lambda: self._watch(self.clock()))
            for row in rows:
                for x in self.st["closed"]:
                    if x["date"] == today and x["symbol"] == row["symbol"] and x["reason"] == "stop":
                        x.update({f: row[f] for f in journal.CTX})
        except Exception:  # noqa: BLE001
            log.exception("손절 정황 기록 실패")

    def _whatif(self, date: str) -> None:
        """그날 건너뛴 후보(종목·신호 시각마다 한 번)를 샀다면 journal 에 한 줄. 기록·표시 전용, 판단·주문에 안 씀."""
        rows = [r for r in journal.read(self.journal_path) if r.get("date") == date]
        seen = {(r.get("symbol"), r.get("entry_time")) for r in rows if r.get("kind") == "whatif"}
        cands: dict[tuple, dict] = {}
        for r in rows:
            key = (r.get("symbol"), r.get("entry_time"))
            if r.get("kind") == "candidate" and r.get("symbol") and key not in seen:
                if key not in cands or not cands[key].get("stop_rule"):  # 같은 신호가 두 줄이면 계획이 있는 줄로
                    cands[key] = r
        for (sym, at), r in cands.items():
            self._watch(self.clock())
            try:
                w = self.skill.whatif(sym, date, at, r.get("stop_rule"), r.get("target_r"))
            except Exception as e:  # noqa: BLE001 — 시세 실패는 줄을 안 남김 ('계산 불가'와 다름)
                log.warning("샀다면 재현 실패 %s %s: %s", sym, at, e)
                continue
            journal.append(self.journal_path, journal.whatif_row(r, w))

    def _week_key(self, now: datetime) -> str:
        y, w, _ = now.isocalendar()
        return f"{y}-W{w:02d}"

    def _maybe_week(self, now: datetime) -> None:
        """토요일: 최근 2주 journal 종목으로 스킬 실험실(lab)을 돌려 규칙 수정안을 '제안만' 한다. 설정은 바꾸지 않는다."""
        if self.lab_proc is not None:
            if self.lab_proc.poll() is None:
                if (now - self.lab_started).total_seconds() <= sk.LAB_TIMEOUT:
                    return
                sk.kill_tree(self.lab_proc)
                self.lab_proc = None
                self._propose(now, self.st.get("week_symbols") or [], f"실험실 시간 초과 ({sk.LAB_TIMEOUT // 3600}시간)", None)
                return
            self.lab_proc = None
            self._finish_week(now)
            return
        if getattr(self.skill, "paper_lab", False):
            return  # 모의 실험실은 스킬 실험실(lab)을 안 돌린다 (vendor 클라이언트가 토큰을 새로 받으면 실전 토큰이 무효)
        week = self._week_key(now)
        if now.weekday() != 5 or now.hour < 9 or self.st.get("week") == week or self.st["positions"]:
            return
        self.st["week"] = week
        since = (now.date() - timedelta(days=14)).isoformat()
        rows = [r for r in journal.read(self.journal_path) if str(r.get("date") or "") >= since]
        syms = list(dict.fromkeys(r["symbol"] for r in rows if r.get("symbol")))[:5]
        self.st["week_rows"] = journal.stats(rows)
        if not syms:
            self._propose(now, [], "최근 2주 후보·거래가 없어 검증할 종목이 없습니다.", None)
            return
        self.st["week_symbols"] = syms
        self._write_inputs(now)
        self.lab_proc = self.skill.start_lab(syms)
        self.lab_started = now  # shortcut: 도는 중 재시작하면 그 주 제안은 건너뜀 (week 를 먼저 적어서), 다음 주에 다시

    def _finish_week(self, now: datetime) -> None:
        syms = self.st.get("week_symbols") or []
        try:
            res = self.skill.read_lab()
            text = _lab().verdict(res)
            o = res.get("oos") or {}
            sig = any((r.get("p_holm") or 1) < 0.05 for r in res.get("table") or [])
            picked = [f["rule"] for f in res.get("folds") or [] if f.get("rule")]
            proposal = (f"검토 제안: 워크포워드 마지막 선택 규칙 '{picked[-1]}' (적용 안 함, 승인 뒤 [krtrade.skill] 에서 직접)"
                        if o.get("ci") and o["ci"][0] > 0 and sig and picked else None)
        except Exception as e:  # noqa: BLE001
            text, proposal = f"실험실 실패: {e}"[:300], None
        self._propose(now, syms, text, proposal)

    def _propose(self, now: datetime, syms: list[str], text: str, proposal: str | None) -> None:
        st = self.st.get("week_rows") or {}
        head = f"journal 거래 {st.get('n', 0)}건" + (f", 평균 {st['avg_r']:+.2f}R" if st.get("avg_r") is not None else "")
        try:
            skips = skip_proposals(journal.read(self.journal_path), "kr")
        except Exception:  # noqa: BLE001 — 통계 실패가 주간 기록·알림을 막지 않게
            log.exception("건너뛴 후보 제안 계산 실패")
            skips = []
        found = [*([proposal] if proposal else []), *skips]
        journal.append(self.dir / "proposals.jsonl", {
            "week": self._week_key(now), "at": now.isoformat(timespec="seconds"), "symbols": syms, "journal": st,
            "lab": text, "proposal": proposal, "notes": [head, *(found or ["제안 없음 (항목별 30건 이상이면서 뚜렷이 나은 조건 없음)"])],
            "applied": False}, fields=None)
        self._send(Message("[국장] 주간 규칙 점검 (제안만, 적용 안 함)", [head, text[:600], *(found or ["제안 없음"])], "info"))

    # ------------------------------------------------------------ 시작 · 상태

    def status(self) -> Message:
        budget = self.kt.live_budget_krw if self.live else self.kt.budget_krw
        lines = [f"{'실전' if self.live else '모의'} 장부 {self.equity():,}원 (현금 {int(self.st['cash']):,}, 예산 {budget:,})",
                 f"오늘 {self.st['day'] or '-'}: 진입 {sum(1 for o in self.st['orders'] if o.get('kind') == 'entry')}건, "
                 f"탈락 후보 {len(self.st['logged'])}건"]
        for p in self.st["positions"]:
            lines.append(f"보유 {p['symbol']} {p['qty']}주 @ {int(p['entry']):,} 손절 {int(p['stop']):,} "
                         + (f"목표 {int(p['target']):,} " if int(p['target']) else "목표 없음 ")
                         + 
                         f"{p['flat_by']} 정리 ({p['id']})")
        for p in self.st.get("orphans") or []:
            lines.append(f"장부에서 뺌 {p['symbol']} (장부 {int(p['qty']) - int(p['exit_qty'])}주, {p['at'][:16]} 토스 보유 {p['held']}주): 토스 앱에서 확인")
        dart = "켜짐" if self.kt.dart_api_key else "꺼짐 → 진입 안 함 (DART 확인 실패로 탈락)"
        lines.append(("주문: 실전 (갭 따라가기만, 토스 원화)" if self.live else "주문: 모의") + f". DART 키: {dart}")
        return Message("[국장] 단타 상태", lines, "info")

    def run_forever(self) -> None:
        self._send(Message(f"[국장] 단타 시작 ({'실전' if self.live else '모의'})", self.status().lines, "info"))
        while True:
            try:
                wait = self.tick()
            except Exception as e:  # noqa: BLE001 — 한 바퀴 오류로 프로세스가 죽어 손절 감시가 멈추지 않게
                log.exception("국장 단타 tick 오류")
                self._warn("오류", f"{type(e).__name__}: {e}")
                wait = self.kt.watch_sec
            self.sleep(wait)


def _lab():
    """vendor lab.py 의 verdict() (판정 문구는 스킬 것을 그대로)."""
    import sys
    if "kr_lab" not in sys.modules:
        spec = importlib.util.spec_from_file_location("kr_lab", sk.VENDOR / "trader-kr-lab" / "lab.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["kr_lab"] = mod
    return sys.modules["kr_lab"]
