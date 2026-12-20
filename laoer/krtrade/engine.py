"""국장 단타 엔진 (python -m laoer krtrade). TECL 봇·미장 단타(laoer/daytrade)와 별도 프로세스·별도 상태.
2026-12-21 부터 기본은 코스닥150 갭 규칙만 ([krtrade] gap_follow=true, entry_mode="none", 기본 gap_fade=true 갭 2% 반대로, 사용자 결정, 아래 _gap_step).
entry_mode="first" 면 예전처럼 스킬 시초 돌파:

규칙은 vendor/day-trader-skill-kr 가 정한다 (CLAUDE.md: 국장은 국장 스킬 최우선, 미장 규칙을 섞지 않음):
today.py 가 스캔 → 진입 확인 → 청산 계획(호가 단위·±30% 가격제한·비용 뺀 손익비) → 수량(수수료·매도세 포함)
→ 위험 점검(09:15~14:50, 접속매매 안, 투자경고·VI·거래정지 차단) → 타임머신 을 돌리고, 이 엔진은 PASS 후보만
DART 공시 확인 → 위험 점검 다시 → 모의 체결 한다.

주문은 이 프로세스 안의 모의 체결뿐이다. 토스·한국투자증권으로 주문을 보내는 코드가 없다 (시세는 vendor 의
GET 전용 클라이언트). 실거래 스위치([krtrade] live_orders)는 false 만 허용된다.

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
from ..notify import Message
from . import skill as sk

log = logging.getLogger(__name__)

ORDER_PREFIX = "KR-"
STALE_MINUTES = 15          # 스킬 today.py 와 같음: 신호 뒤 15분이 지나면 늦은 진입
DAY_END = (15, 40)          # 장 마감(15:30) 뒤 하루 정리
WARN_EVERY = 1800           # 같은 경고는 30분에 한 번
# 코스닥150 갭 규칙 (2026-12-21 사용자 결정, [krtrade] gap_follow, 스킬 이탈). 근거 market-data analysis-kr-1m-gap-kosdaq-2026-12-21.txt
# gap_fade=true(기본, 2026-12-21 "갭 2% 이상이면 반대로"): 갭 ±gap_min_pct% 이상이면 반대쪽(위 갭 → 인버스, 아래 갭 → 레버리지),
# 손절 없이 15:18 정리. gap_fade=false: 갭 방향으로 사고 코스닥150 이 갭 절반 되돌리면 손절.
GAP_REF, GAP_LONG, GAP_SHORT = "229200", "233740", "251340"  # KODEX 코스닥150 / 레버리지 2배 / 인버스 1배
GAP_FROM, GAP_UNTIL, GAP_FLAT = "09:01", "09:10", "15:18"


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
        self.gate: aigate.Gate | None = None  # 사기 직전 AI 토론 (__main__ 이 붙인다. 국장은 모의 체결뿐)
        self._warned: dict[str, float] = {}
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
        return st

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

    def _warn(self, key: str, text: str) -> None:
        log.warning("%s", text)
        now = time.monotonic()
        if now - self._warned.get(key, -WARN_EVERY) >= WARN_EVERY:
            self._warned[key] = now
            self._send(Message("[국장] ⚠️ " + key, [text[:500]], "warn"))

    def equity(self) -> int:
        return int(self.st["cash"]) + sum(int(p["qty"]) * int(p["entry"]) for p in self.st["positions"])

    # ------------------------------------------------------------ 한 바퀴

    def tick(self) -> float:
        now = self.clock()
        self._new_day(now)
        self._watch(now)          # 손절 감시가 늘 먼저
        if self.kt.gap_follow:
            self._gap_step(now)
        self._poll_today(now)
        if self.kt.entry_mode != "none":  # "none" = 스킬 시초 돌파 진입 안 함 (갭 따라가기만)
            self._maybe_scan(now)
        self._maybe_close_day(now)
        self._maybe_week(now)
        self.save()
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
        for pos in list(self.st["positions"]):
            try:
                price = self.skill.price(pos["symbol"])
            except Exception as e:  # noqa: BLE001 — 한 종목 시세 실패가 다른 종목 감시를 막지 않게
                self._warn("시세 실패", f"{pos['symbol']} 현재가를 못 받았습니다 (손절 감시 중): {e}")
                continue
            if price is None:
                self._warn("시세 없음", f"{pos['symbol']} 현재가가 비어 있습니다 (손절 감시 중)")
                continue
            pos["last"], pos["last_at"] = int(price), now.isoformat(timespec="seconds")  # 화면 '현재가'용 (매매 판단엔 안 씀)
            pos["low"] = int(min(Decimal(pos.get("low", pos["entry"])), price))
            pos["high"] = int(max(Decimal(pos.get("high", pos["entry"])), price))
            flat = pos["date"] != now.date().isoformat() or now >= _at(now, pos["flat_by"])
            hit = price <= Decimal(pos["stop"])
            if ref := pos.get("ref"):  # 갭 따라가기: 손절은 KODEX 코스닥150 이 갭 절반 되돌릴 때 (못 받으면 ETF 환산 손절가로)
                try:
                    rp = self.skill.price(ref["symbol"])
                except Exception as e:  # noqa: BLE001
                    rp = None
                    self._warn("시세 실패", f"{ref['symbol']} 현재가를 못 받아 {pos['symbol']} 환산 손절가로 감시합니다: {e}")
                if rp is not None:
                    hit = rp <= Decimal(str(ref["level"])) if ref["side"] > 0 else rp >= Decimal(str(ref["level"]))
            if hit:
                self._exit(pos, "stop", sk.sell_fill(price), now)
            elif int(pos["target"]) and price >= Decimal(pos["target"]):
                self._exit(pos, "target", int(pos["target"]), now)  # 목표가 지정가 매도로 본다
            elif flat:
                self._exit(pos, "flat", sk.sell_fill(price), now)

    def _watch_every(self, sec: float) -> None:
        t = time.monotonic()
        if t - getattr(self, "_watched_mono", 0.0) >= sec:
            self._watched_mono = t
            self._watch(self.clock())

    def _exit(self, pos: dict, reason: str, fill: int, now: datetime) -> None:
        cfg = self.skill.config()
        qty, entry = int(pos["qty"]), int(pos["entry"])
        c = sk.krx.trade_costs(entry, fill, qty, cfg.get("commission_rate"), pos.get("sell_tax_rate", cfg.get("sell_tax_rate")))
        pnl = (fill - entry) * qty - c["total"]
        self.st["cash"] = int(self.st["cash"]) + fill * qty - c["sell_fee"] - c["sell_tax"]
        self.st["positions"].remove(pos)
        risk = Decimal(pos["risk_per_share"]) * qty
        r = lambda px: f"{((Decimal(px) - entry) * qty / risk):.2f}" if risk > 0 else None  # noqa: E731
        pnl_r = f"{(Decimal(pnl) / risk):.2f}" if risk > 0 else None
        self.st["orders"].append({"at": now.isoformat(timespec="seconds"), "date": now.date().isoformat(), "status": "placed",
                                  "symbol": pos["symbol"], "side": "sell", "kind": "exit", "qty": qty,
                                  "order_id": pos["id"] + "-X", "paper": True})
        self.st["closed"].append({"date": now.date().isoformat(), "symbol": pos["symbol"], "reason": reason, "pnl": pnl,
                                  "pnl_r": pnl_r, "id": pos["id"]})
        # 화면 '최근 거래'용 금액 기록 (비밀번호 안에서만 보임). closed 는 날이 바뀌면 지워져서 따로 둔다
        self.st["trades"] = (self.st.get("trades") or [])[-29:] + [{
            "date": now.date().isoformat(), "symbol": pos["symbol"], "qty": qty, "entry": entry, "exit": fill,
            "pnl": pnl, "reason": reason}]
        journal.append(self.journal_path, {
            "kind": "trade", "paper": True, "date": pos["date"], "symbol": pos["symbol"], "setup": pos.get("setup", "orb"),
            "entry_time": pos["entry_time"], "entry_evidence": pos.get("evidence"), "timemachine_odds": pos.get("odds"), "timemachine_stats": pos.get("tm"),
            "stop_rule": pos.get("stop_rule"), "target_r": pos.get("target_r"), "approved": True,
            "fill_price": str(entry), "slippage": pos.get("slippage"), "exit_time": now.strftime("%H:%M"),
            "exit_reason": reason, "pnl_r": pnl_r, "mae_r": r(pos.get("low", entry)), "mfe_r": r(pos.get("high", entry)),
            "rule_violation": "", "reject_reason": ""})
        self.save()
        what = {"stop": "손절", "target": "목표가", "flat": "청산 시각"}[reason]
        self._send(Message(f"[국장·모의] {pos['symbol']} {what} 매도", [
            f"{qty}주 {entry:,} → {fill:,}원, 손익 {pnl:+,}원 (수수료·매도세 {c['total']:,}원 포함, {pnl_r}R)",
            f"모의 장부 {self.equity():,}원"], "success" if pnl > 0 else "warn"))

    # ------------------------------------------------------------ 코스닥150 갭 따라가기 (gap_follow)

    def _gap_step(self, now: datetime) -> None:
        today = now.date().isoformat()
        if now.weekday() >= 5 or self.st.get("gap_day") == today or now < _at(now, GAP_FROM):
            return
        if now > _at(now, GAP_UNTIL):
            self.st["gap_day"], self.st["gap"] = today, {"date": today, "note": "늦음 (09:10 넘어 켜짐 또는 시세 없음)"}
            return
        try:
            sig = gap_signal(self.skill.bars_1m(GAP_REF), today)
        except Exception as e:  # noqa: BLE001 — 다음 바퀴(5초 뒤)에 다시
            self._warn("갭 시세 실패", f"{GAP_REF} 1분봉을 못 받았습니다: {e}")
            return
        if sig is None:
            return  # 아직 첫 체결 전 (또는 휴장) → 09:10 까지 다시
        self.st["gap_day"] = today  # 먼저 적는다: 도중에 죽었다 켜져도 같은 날 두 번 사지 않게
        info = self.st["gap"] = {"date": today, "open": sig["open"], "prevClose": sig["prevClose"], "gapPct": f"{sig['gap'] * 100:.2f}"}
        fade, th = self.kt.gap_fade, self.kt.gap_min_pct
        if abs(sig["gap"]) * 100 < th:
            info["note"] = f"갭 {sig['gap'] * 100:+.2f}% < ±{th:g}%, 안 삼"
            self.save()
            return
        gside = 1 if sig["gap"] > 0 else -1
        side = -gside if fade else gside  # 산 쪽: +1 레버리지, -1 인버스
        sym, mult = (GAP_LONG, 2) if side > 0 else (GAP_SHORT, 1)
        level = sig["prevClose"] + (sig["open"] - sig["prevClose"]) / 2
        try:
            ref, price = (None if fade else self.skill.price(GAP_REF)), self.skill.price(sym)
        except Exception as e:  # noqa: BLE001
            info["note"] = f"현재가 실패: {e}"[:200]
            self._warn("갭 시세 실패", info["note"])
            return
        if price is None or (ref is None and not fade):
            info["note"] = "현재가 없음"
            return
        if not fade and ((ref <= Decimal(str(level))) if side > 0 else (ref >= Decimal(str(level)))):
            info["note"] = f"진입 전에 이미 손절선({level:,.0f}) 밖, 안 삼"
            return
        cfg = self.skill.config()
        fill = sk.buy_fill(price)
        qty = int(Decimal(int(self.st["cash"])) / (fill * (1 + Decimal(str(cfg.get("commission_rate") or 0)))))
        buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
        while qty > 0 and fill * qty + buy_fee > int(self.st["cash"]):
            qty -= 1
            buy_fee = sk.krx.trade_costs(fill, fill, qty, cfg.get("commission_rate"), 0)["buy_fee"]
        if qty < 1:
            info["note"] = "모의 현금 부족"
            return
        # 따라가기: 표시·비상용 ETF 환산 손절가 / 반대로: 손절 없음 (0 = 안 닿음)
        stop = 0 if fade else sk.sell_fill(Decimal(fill) * (1 - Decimal(str(mult * abs(sig["gap"]) / 2))))
        date = now.date().isoformat()
        oid = order_id(date, sym, 1 + sum(1 for o in self.st["orders"] if o.get("kind") == "entry"))
        pos = {"id": oid, "symbol": sym, "name": "코스닥150 " + ("레버리지" if side > 0 else "인버스"), "date": date,
               "entry_time": now.strftime("%H:%M"), "qty": qty, "entry": fill, "stop": stop, "target": 0, "flat_by": GAP_FLAT,
               "risk_per_share": "0" if fade else str(fill - stop), "max_loss": qty * (fill - stop), "setup": "gap-fade" if fade else "gap",
               "sell_tax_rate": 0, "stop_rule": "손절 없음 (15:18 정리)" if fade else "코스닥150 갭 절반 되돌림", "target_r": None,
               "ref": None if fade else {"symbol": GAP_REF, "level": round(level, 2), "side": side},
               "basis": {"signal_time": sig["at"], "signal_price": sig["open"], "gap": info, "entryMode": "gap"}}
        info.update(side="위" if gside > 0 else "아래", symbol=sym, fade=fade, level=None if fade else round(level, 2))
        self.st["cash"] = int(self.st["cash"]) - fill * qty - buy_fee
        self.st["positions"].append(pos)
        self.st["orders"].append({"at": now.isoformat(timespec="seconds"), "date": date, "status": "placed", "symbol": sym,
                                  "side": "buy", "kind": "entry", "qty": qty, "max_loss": pos["max_loss"], "stop": stop,
                                  "order_id": oid, "paper": True})
        self.save()
        self._send(Message(f"[국장·모의] 갭 {'반대로' if fade else '따라가기'} {sym} {pos['name']} 매수", [
            f"KODEX 코스닥150 시가 {sig['open']:,.0f} (전날 {sig['prevClose']:,.0f}, 갭 {sig['gap'] * 100:+.2f}%)",
            f"{qty}주 @ {fill:,}원, " + (f"손절 없음, {GAP_FLAT} 정리" if fade else
                                       f"손절 = 코스닥150 {level:,.0f} 되돌리면 (ETF 환산 약 {stop:,}), {GAP_FLAT} 정리")], "info"))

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
        lines = [f"{x['symbol']} {x['reason']} {int(x['pnl']):+,}원 ({x['pnl_r']}R)" for x in closed] or ["거래 없음"]
        if (g := self.st.get("gap") or {}).get("date") == today and g.get("note"):
            lines.append(f"갭 따라가기: {g['note']}")
        lines.append(f"탈락 후보 {len(self.st['logged'])}건 (journal 에 사유)")
        lines.append(f"모의 장부 {self.equity():,}원 (예산 {self.kt.budget_krw:,}원)")
        self._send(Message(f"[국장·모의] {today} 하루 정리", lines, "info"))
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
        lines = [f"모의 장부 {self.equity():,}원 (현금 {int(self.st['cash']):,}, 예산 {self.kt.budget_krw:,})",
                 f"오늘 {self.st['day'] or '-'}: 진입 {sum(1 for o in self.st['orders'] if o.get('kind') == 'entry')}건, "
                 f"탈락 후보 {len(self.st['logged'])}건"]
        for p in self.st["positions"]:
            lines.append(f"보유 {p['symbol']} {p['qty']}주 @ {int(p['entry']):,} 손절 {int(p['stop']):,} "
                         + (f"목표 {int(p['target']):,} " if int(p['target']) else "목표 없음 ")
                         + 
                         f"{p['flat_by']} 정리 ({p['id']})")
        dart = "켜짐" if self.kt.dart_api_key else "꺼짐 → 진입 안 함 (DART 확인 실패로 탈락)"
        lines.append(f"주문: 모의만 (실거래 경로 없음). DART 키: {dart}")
        return Message("[국장] 단타 상태", lines, "info")

    def run_forever(self) -> None:
        self._send(Message("[국장] 단타 시작 (모의)", self.status().lines, "info"))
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
