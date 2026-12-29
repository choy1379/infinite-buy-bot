"""단타 엔진: 하루 흐름 (`DayTrader.tick`), 재시작 정리 (`reconcile`), 상시 루프 (`run_forever`).

tick 한 번 = 할 일을 하고 다음에 깨어날 때까지의 초를 돌려준다 (안에서 자지 않는다; 진입 주문
2분 대기와 청산 매도 확인은 broker 가 자기 sleep 으로 한다).
포지션을 든 동안 느린 외부 호출(스캔·timemachine·뉴스·AI·진입 체결 대기)은 `_guarded` 로 작업 스레드에서 돌리고, 그동안 이
스레드가 watch_sec 마다 손절·목표·청산 시각을 본다. 매도·상태 변경·저장은 이 스레드 하나만 한다.

순서: 열린 포지션·진입 주문 감시(5초) → 장 일정 → 끝난 날 결과·복기(하루 1번) → 토요일 KST 주간
조정(주 1번, 세션 밖에서만) → 새 세션 준비(감시 목록도 장 전에) → 5분봉이 닫히면 스캔 →
후보마다 exit→timemachine→size→risk→토스 1분봉 돌파 재확인→뉴스→AI→주문 직전 재확인(시간 창·현재가>손절·
돌파 유지·risk 다시)→enter→arm_target. timemachine 이 실패하면 사지 않는다 (뉴스 실패와 같은 규칙).

안전 규칙
- 감시가 먼저다. 스캔·일정·알림 오류가 손절 감시를 막지 않게 단계마다 예외를 따로 잡고, 느린 호출 중에도 감시가 돈다.
- 포지션은 여러 개 (daytrader 스킬엔 동시 보유 수 제한이 없음: 한도는 스킬 size·risk 가 거래당 손실·종목 비중·
  주문 금액·현금 여유·하루 손실·하루 진입 수로 잰다). 스캔과 AI 판단은 미확인 진입 주문이 없을 때만.
  이미 든 종목은 다시 사지 않는다 (손절·목표 주문이 종목 단위라 겹치면 수량이 꼬임).
- 단타는 자기 상태에 적힌 `dt-` 포지션만 사고판다. 재시작 때 토스 보유와 안 맞으면 알림만 하고 손대지 않는다.
- TECL 상태 파일은 읽기만 한다.
- 엔진 상태는 `state/daytrade_engine.json` (장부 `daytrade.json` 과 따로, 모의/실거래 키를 나눠), 저장은 원자적으로.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields, replace
from datetime import datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from laoer.bot import KST, keep_awake, parse_sessions
from laoer.notify import Message, Outage
from laoer.state import State
from laoer.toss import OPEN_STATUSES, TossError

from . import messages as M
from .broker import BrokerError, DtBroker, PaperBroker, Position, _date, _fees, _fill, client_id, triggered_orders
from .ledger import Ledger, available_cash
from .schedule import Window, window
from .skill import (GAP_LONG, GAP_MIN, GAP_REF, GAP_SHORT, LASTHOUR_SLOT, ExitPlan, Hit, Skill, SkillError, gap_signal,
                    lasthour_pick, orb_signal, regime_signal, retest_check, to_ny, tqqq_signal)
from . import journal as J
from .. import aigate
from .tuning import propose_week, record_change
from laoer.fsutil import replace_file

log = logging.getLogger(__name__)

ZERO = Decimal(0)
CENT = Decimal("0.01")
# 되돌림 진입 자동 복귀 (2026-12-19 사용자 결정): 누적 손실이 이보다 크거나, N건 이상에서 승률이 이보다 낮으면 원래 규칙으로
RETEST_GUARD_N, RETEST_GUARD_WIN, RETEST_GUARD_LOSS = 20, 0.5, Decimal(300)
RETEST_RETRY, RETEST_WAIT = 4, timedelta(seconds=25)  # 방금 봉이 야후에 없을 때 3초 간격 다시 받기 (봉 마감 뒤 25초까지)
BAR = timedelta(minutes=5)
BAR_GRACE = timedelta(seconds=5)       # 봉이 닫히고 야후에 실릴 때까지
SCAN_LATE = timedelta(seconds=60)      # 봉이 닫히고 이보다 늦게 깨면 그 봉은 건너뛴다 (늦은 진입은 다른 거래)
# 진입 전 뉴스에서 이 꼬리표가 있으면 사지 않는다 (trader-entry: /trader-news 먼저, trader-news: 실적·거래정지는 진입 전에)
NEWS_BLOCK = {"earnings": "실적", "halt": "거래정지"}
CANDIDATE_LATE = timedelta(seconds=120)  # 후보 처리(AI 판단 등)가 봉 종료 뒤 이만큼 지나면 그 봉은 끝
PREP_BEFORE_OPEN = timedelta(hours=2)  # 새 세션 준비(장부 재개 판단 등) 시작
ENTER_TRIES = 3                        # 같은 client id 로 (토스가 10분간 중복 제거)
EXTRA_N = 50                           # 포지션이 닫힌 뒤 늦게 체결된 진입분은 주문 ID 번호를 띄운다
SESSIONS_KEEP = 60
TARGET_LOOKUP_EVERY = timedelta(minutes=1)  # 목표 주문 ID 가 없을 때 미체결 목록에서 다시 찾는 간격
WATCHLIST_RETRY = 300.0                # 장 전 감시 목록 만들기가 실패하면 이 초 뒤 다시
MAX_WAIT = 1800.0
WATCHLIST_MAX = 60                     # 봉마다 스캔할 감시 목록 (거래대금 상위). 364종목은 스캔이 60초를 넘겨 매 봉을 버렸다
WATCH_MAX = WATCHLIST_MAX              # 감시 현황 카드 종목 수 = 감시 목록 전체 (종목마다 토스 1분봉 1회, 진입 판단 뒤에만, WATCH_BUDGET 안에서)
WATCH_BARS = 24                        # 감시 현황 작은 그래프: 최근 5분봉 2시간치 (레인지 고가 대비 %)
FAST_SEC = 60                          # 감시 현황 상위 종목 가격·배수 갱신 간격 (표시만)
WATCH_BUDGET = timedelta(seconds=60)   # 봉 종료 뒤 이 시간이 지나면 감시 현황 계산을 멈춘다 (다음 봉 스캔 보호)
TOSS_YAHOO_GAP = Decimal("0.005")      # 토스 5분 종가가 야후 종가와 이보다 벌어지면 진입하지 않는다
# 마지막 1시간 진입 (2026-12-20 사용자 결정, entry_mode="lasthour"): 15:00 매수 → 다음 거래일 시가 매도
LASTHOUR_AT = (15, 0)                  # 뉴욕 시각: 14:55 봉이 닫히는 때 한 번만 본다
LASTHOUR_DAY = timedelta(hours=6, minutes=30)  # 정규 길이 세션만 (조기 폐장일은 백테스트도 뺌)
LASTHOUR_PLAN_R = 2                    # 스킬 size·risk 용 이름뿐인 목표 (손익비 최소 1 을 넘기려고). 실제 목표 주문은 없음
# 갭 따라가기 (2026-12-20 사용자 결정, gap_follow=true): 09:31 SOXL/SOXS 매수, 손절 SOXX 갭 절반 되돌림, 15:58 정리
GAP_FLAT_BEFORE_CLOSE = timedelta(minutes=2)  # 갭 따라가기 정리 시각 = 마감 - 2분 (15:58, 실패 시 재시도 여유)
GAP_AT = timedelta(minutes=1)          # 개장 + 1분 (09:30 1분봉이 닫힌 때)
GAP_OPEN_TRIES = 6                     # 토스 09:30 1분봉을 5초 간격으로 이만큼 찾는다
GAP_FEE_ROOM = Decimal("0.997")        # 스위치 꺼짐(장부 현금 전부): 수수료 몫을 남겨 토스가 잔액 부족으로 거절하지 않게
# 모의 전용 gap_tqqq (2026-12-22): 갭 없는 날 QQQ 전날 -2% 이하·200일선 위 → TQQQ 장부 현금 전부, 5거래일째 15:58 정리, 갭 날엔 먼저 팜.
# 백테스트(시가 매수·종가 매도·갭 날 시가 매도)와 다른 점: 매수·갭 날 매도는 09:31 갭 판단 뒤 호가, 5일째는 15:58 호가.
TQQQ, TQQQ_REF, TQQQ_HOLD = "TQQQ", "QQQ", 5
# 모의 전용 gap_regime (2026-12-22): 오르는 장 QQQ 장부 전부 보유 · 횡보장 쉬기 · 내리는 장만 갭 규칙 (전날 QQQ 종가 기준).
# 백테스트와 다른 점: QQQ 매수·매도는 09:30 시가가 아니라 09:31 판단 뒤 호가, 정수 주만 (남는 현금은 쉼).
REGIME_REF = "QQQ"
REGIME_KO = {"up": "오르는 장", "down": "내리는 장", "side": "횡보장", None: "모름"}
# 모의 전용 gap_orb (2026-12-22): 갭 신호 없는 날 SOXX 첫 60분 돌파(14:00 전, 전날 MACD 같은 방향) → SOXL/SOXS 장부 전부,
# 손절 = 반대편·익절 = 손절폭 2배 (둘 다 SOXX 현재가로), 15:58 정리. 백테스트와 다른 점: 매수는 다음 1분 시가가 아니라 봉 마감 5초 뒤 호가,
# 손절·익절은 봉 고저 대신 watch_sec 마다 현재가.
ORB_FROM, ORB_UNTIL = 60, 270         # 개장 뒤 분: 돌파를 보는 1분봉 (10:30 ~ 13:59)
ORB_LAG = timedelta(seconds=30)        # 방금 마감한 봉이 토스에 없으면 이만큼까지 5초 간격으로 다시
GAP_ETF_X = 3                          # SOXL·SOXS 는 SOXX 의 3배: 손절선을 ETF 값으로 환산 (크기·기록용)
OPEN_SELL_DELAY = timedelta(seconds=10)  # 다음 거래일 개장 뒤 이만큼 지나 시장가 매도 (시계 차이 여유)
_DEC_FIELDS = {f.name for f in fields(Position) if f.type in ("Decimal", Decimal)}


def _iso(t: datetime) -> str:
    return t.isoformat()


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _secs(until: datetime, now: datetime) -> float:
    return max(1.0, (until - now).total_seconds())


def pos_to_json(p: Position) -> dict:
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(p).items()}


def pos_from_json(d: dict) -> Position:
    names = {f.name for f in fields(Position)}
    return Position(**{k: (Decimal(str(v)) if k in _DEC_FIELDS else v) for k, v in d.items() if k in names})


def entry_basis(h, plan, toss: tuple[Decimal, Decimal] | None, params: dict) -> dict:
    """진입 판단에 실제로 쓴 값 (거래 기록·알림·대시보드). 가격은 문자열, bar 는 돌파 5분봉이 시작한 뉴욕 시각."""
    b = {"bar": to_ny(h.bar_end - BAR).strftime("%H:%M"), "close": str(h.close), "orHigh": str(h.range_high),
         "orLow": str(h.range_low), "pctOver": str(((h.close / h.range_high - 1) * 100).quantize(CENT)),
         "stopRule": str(params.get("stop")), "target": str(params.get("target")),
         "minVolX": str(params.get("min_volume_x")),
         "volX": None if plan is None or plan.volume_x is None else str(plan.volume_x)}
    if params.get("entry_mode"):
        b["entryMode"] = params["entry_mode"]
    if toss:
        b["tossOrHigh"], b["tossClose"] = str(toss[0]), str(toss[1])
    return b


def watch_item(symbol: str, candles: list[dict], w, bar_end: datetime, min_volume_x) -> dict:
    """감시 현황 한 종목 (토스 1분봉, 표시용 근사): 마지막 5분봉 종가가 개장 15분 고가보다 몇 % 위/아래인지,
    그 5분봉 거래량이 개장 15분의 5분봉 평균의 몇 배인지. 가격·수량은 넣지 않는다 (% 와 배수만).
    매매 판단은 그대로 스킬(야후)·토스 재확인이 한다."""
    or_end = w.open + timedelta(minutes=15)
    hi, or_vol, five, vol, bars = [], Decimal(0), [], Decimal(0), {}
    for c in candles:
        t = _t(c["timestamp"])
        if not (w.open <= t < bar_end):
            continue
        if t < or_end:
            hi.append(Decimal(c["highPrice"]))
            or_vol += Decimal(c.get("volume") or 0)
        else:  # 5분봉 종가 = 그 5분의 마지막 1분봉 종가
            k = int((t - or_end) // BAR)
            if k not in bars or bars[k][0] < t:
                bars[k] = (t, Decimal(c["closePrice"]))
        if bar_end - BAR <= t:
            five.append((t, Decimal(c["closePrice"])))
            vol += Decimal(c.get("volume") or 0)
    if not hi or not five:
        return {"symbol": symbol, "error": "no_data"}
    close, top = max(five)[1], max(hi)
    vx = (vol / (or_vol / 3)).quantize(CENT) if or_vol > 0 else None  # 15분 = 5분봉 3개
    need = Decimal(str(min_volume_x or 0))
    closes = [bars[k][1] for k in sorted(bars)]
    pcts = [((c / top - 1) * 100).quantize(CENT) for c in closes]
    return {"symbol": symbol, "pctOver": str(((close / top - 1) * 100).quantize(CENT)),
            "volX": None if vx is None else str(vx), "needVolX": str(need) if need else None,
            "breakout": close > top, "volumeOk": not need or (vx is not None and vx >= need),
            # 스캐너 hit 은 레인지 고가 위로 처음 마감한 봉뿐: 앞 봉에서 이미 넘었으면 오늘은 대상 아님
            "spent": any(c > top for c in closes[:-1]), "bars": [str(p) for p in pcts[-WATCH_BARS:]]}


def _definite_reject(e: TossError) -> bool:
    """4xx (408/409/429 제외) = 토스가 확실히 거절. 그 밖(5xx·네트워크 0)은 접수됐을 수도 있다."""
    return 400 <= e.status < 500 and e.status not in (408, 409, 429)


class StartRefused(Exception):
    """다른 모드(모의/실거래) 상태에 포지션 등이 남아 있어 시작하지 않음."""


def _default_state() -> dict:
    return {"positions": [], "entry_watch": None, "pending_entry": None, "orphans": [],
            "day": None, "last_week": None, "universe_week": None, "sessions_seen": []}


def _migrate(st: dict) -> dict:
    """예전 상태 (포지션 하나: position + pos_flat_by) → positions 목록. 보유를 그대로 이어받는다."""
    old, fb = st.pop("position", None), st.pop("pos_flat_by", None)
    if old and not st.get("positions"):
        st["positions"] = [{**old, "flat_by": old.get("flat_by") or fb}]
    st.setdefault("positions", [])
    return st


class DayTrader:
    def __init__(self, cfg, toss, notifier, skill, ai, ledger: Ledger, broker, clock: Callable[[], datetime] | None = None,
                 sleep: Callable[[float], None] = time.sleep, *, awake: Callable[[bool], None] = keep_awake):
        self.cfg = cfg
        self.dt = cfg.daytrade
        self.toss = toss
        self.notifier = notifier
        self.skill = skill
        self.ai = ai
        self.ledger = ledger
        self.broker = broker
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sleep = sleep
        self.awake = awake
        self.paper = bool(self.dt.dry_run)
        self.path = Path(cfg.run.state_dir) / "daytrade_engine.json"
        self.journal_dir = Path(cfg.run.state_dir) / "daytrade" / "journal"
        self.journal_path = self.journal_dir.parent / "journal.jsonl"  # 거래·탈락 후보 한 줄씩 (덧붙이기만)
        self._hit = None  # 지금 처리 중인 후보 (탈락 기록에 근거를 붙이려고)
        self._scan: dict = {}
        self._fast_w, self._scanning = None, False
        self._error_sent: dict[str, datetime] = {}
        self._cal: list = []
        self._cal_at: datetime | None = None
        self._ai_on = bool(ai.available)
        self._tp_lookup_at: dict[str, datetime] = {}  # 종목별 목표 주문 다시 찾기 시각
        self._ref_fail: dict[str, datetime] = {}  # 갭 따라가기 손절 기준(SOXX) 가격 조회 실패 시작 시각
        self._outage = Outage()  # 보유 중 토스 가격 실패 → 1분 넘음 경고·복구 알림 (오류 한 건당 한 번씩)
        self._watched_at: datetime | None = None  # 마지막 포지션 감시 (스캔 중간 감시 간격용)
        self._ai_fail_bar: datetime | None = None
        self.gate: aigate.Gate | None = None  # 사기 직전 AI 토론 (create 가 붙인다. 모의·실거래 모두, 의견만)
        self._guard_poll = float(self.dt.watch_sec)  # 느린 호출 중 감시 간격 (실제 초, 테스트가 줄인다)
        self.state = self._load()
        self.positions: list[Position] = [pos_from_json(d) for d in self.state["positions"]]

    @classmethod
    def create(cls, cfg, toss, notifier, *, clock=None, sleep=time.sleep) -> "DayTrader":
        """설정으로 실제 부품을 만든다 (CLI 용). dry_run 이면 PaperBroker — 토스 주문 API 를 부르지 않는다."""
        from .ai import AI

        dt = cfg.daytrade
        clock = clock or (lambda: datetime.now(timezone.utc))
        state_dir = Path(cfg.run.state_dir)
        skill = Skill(state_dir / "daytrade")
        ledger = Ledger(state_dir / "daytrade.json", dt.budget_usd, dt.dry_run,
                        stop_equity_pct=dt.stop_equity_pct, pause_days=dt.pause_days,
                        full_cash=dt.gap_follow and dt.entry_mode == "none" and not dt.gap_risk_limits)
        broker = PaperBroker(toss, clock, sleep, realistic=getattr(cfg, "paper", None) is not None) if dt.dry_run else DtBroker(toss, clock, sleep)
        eng = cls(cfg, toss, notifier, skill, AI(dt.ai, now=clock), ledger, broker, clock, sleep)
        if getattr(cfg, "paper", None) is None:  # 모의 실험실은 AI 토론을 안 붙인다 (Claude 사용량)
            eng.gate = aigate.Gate("us", state_dir / "daytrade", notifier, paper=bool(dt.dry_run))
        return eng

    # ------------------------------------------------------------------ 상태 파일

    def _load(self) -> dict:
        st = _default_state()
        if self.path.exists():
            st.update(json.loads(self.path.read_text(encoding="utf-8")).get(self.ledger.key) or {})
        return _migrate(st)

    def other_mode_problem(self) -> str | None:
        """다른 모드(모의↔실거래) 상태에 포지션·확인 중인 주문·불일치 기록이 있으면 그 설명."""
        if not self.path.exists():
            return None
        other = "live" if self.ledger.key == "paper" else "paper"
        st = _migrate(json.loads(self.path.read_text(encoding="utf-8")).get(other) or {})
        what = []
        if st["positions"]:
            what.append(f"포지션 {', '.join(str(p.get('symbol')) for p in st['positions'])}")
        if st.get("entry_watch"):
            what.append(f"확인 중인 매수 주문 {st['entry_watch'].get('symbol')}")
        if st.get("pending_entry"):
            what.append(f"결과 모르는 진입 {st['pending_entry'].get('symbol')}")
        if st.get("orphans"):
            what.append(f"수량 불일치 기록 {', '.join(str(o.get('symbol')) for o in st['orphans'])}")
        if not what:
            return None
        return f"{'실거래' if other == 'live' else '모의'} 상태에 {' · '.join(what)} 이(가) 남아 있습니다"

    def refuse_if_other_mode(self) -> None:
        """시작 때 한 번: 다른 모드에 살아 있는 포지션이 있으면 알리고 StartRefused (모드를 바꿔 숨기지 않게)."""
        problem = self.other_mode_problem()
        if not problem:
            return
        mode = "모의" if self.paper else "실거래"
        msg = Message(f"[단타] 시작 거부 ({mode}) — {problem}", [
            "모드를 바꾸면 그쪽 포지션의 손절 감시가 멈춥니다.",
            "dry_run 을 원래대로 돌려 정리하거나, 토스 앱에서 확인·정리한 뒤 state/daytrade_engine.json 의 그 항목을 지우세요."],
            "error")
        log.error("%s", msg.title)
        try:
            self._send(msg)
        finally:
            raise StartRefused(msg.title)

    def save(self) -> None:
        self.state["positions"] = [pos_to_json(p) for p in self.positions]
        # shortcut: 예전 코드(재시작 전 TECL 프로세스의 대시보드·auto-deploy.ps1·stop-daytrade.cmd)가 읽는 단일 포지션 키를
        # 첫 포지션으로 같이 쓴다. 그쪽을 다 positions 로 바꾸고 TECL 도 재시작된 뒤 지울 것 (_migrate 가 읽을 땐 버림)
        first = self.state["positions"][0] if self.state["positions"] else None
        self.state["position"], self.state["pos_flat_by"] = first, first and first.get("flat_by")
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        data[self.ledger.key] = self.state
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_file(tmp, self.path)

    # ------------------------------------------------------------------ 알림

    def _send(self, msg: Message) -> None:
        self.notifier.send(msg)

    def _throttled(self, key: str) -> bool:
        """같은 key 는 1시간에 한 번. 보낼 차례면 True."""
        now = self.clock()
        last = self._error_sent.get(key)
        if last and now - last < timedelta(hours=1):
            return False
        self._error_sent[key] = now
        return True

    def _notify_error(self, err: Exception, what: str = "") -> None:
        key = re.sub(r" \(requestId=[^)]*\)", "", f"{what}{err}")[:200]
        log.error("단타 오류: %s", key)
        if self._throttled(key):
            self._send(Message("[단타] 오류", [key, "다음 확인 때 다시 시도합니다."], "error"))

    def _check_ai(self) -> None:
        if self._ai_on and not self.ai.available:
            self._ai_on = False
            self._send(Message(f"[단타] AI 꺼짐 ({self.ai.unavailable_reason}) — 스킬 규칙만으로 계속합니다", [], "warn"))

    def _rule_lines(self) -> list[str]:
        """지금 실제로 도는 진입 규칙 (시작 알림·상태 화면이 같이 쓴다)."""
        cap = self._limits().max_loss_per_trade
        lines = ["다른 진입 없음 (entry_mode=none)" if self.dt.entry_mode == "none" else M._safe_rules(self.params(), cap)]
        if self.dt.gap_follow:
            if self.dt.gap_orb:
                lines.append("갭 신호 없는 날: SOXX 첫 60분 돌파(14:00 전, 전날 MACD 같은 방향), 손절 반대편·익절 2배, 15:58 정리")
            lines.append("갭 따라가기 켜짐: 09:31 SOXX 갭 ±2%·MACD 같은 방향이면 SOXL/SOXS, 손절 갭 절반 되돌림, 15:58 정리 · "
                         + (f"스킬 위험 한도 (1회 손실 {M.usd(cap)})" if self.dt.gap_risk_limits else "장부 현금 전부 (1회 손실 한도 안 씀)"))
        return lines

    def announce_start(self) -> Message:
        mode = "모의" if self.paper else "실거래"
        ai = "AI 켜짐" if self.ai.available else f"AI 꺼짐 ({self.ai.unavailable_reason})"
        p = self.params()
        # 사용자가 config.toml 규칙을 바꿨으면 직전 값을 장부에 남긴다 (--revert 로 확인). 실제 시작 때만: --status 가 장부를 쓰지 않게
        change = record_change(self.ledger, p, self.clock().astimezone(KST).date().isoformat())
        lines = [f"장부 {M.usd(self.ledger.equity())} (예산 {M.usd(self.dt.budget_usd)}) · 상태 {self.ledger.mode}", *self._rule_lines(), ai]
        if change:
            lines.append(f"설정 바뀜: {change} (직전 값 기록, --revert 로 확인)")
        for p in self.positions:
            lines.append(f"보유 {p.symbol} {p.qty - p.exit_qty}주 감시 중")
        msg =Message(f"[단타] 시작 · {mode}", lines, "info")
        self._send(msg)
        return msg

    def status(self) -> Message:
        day = self.state.get("day") or {}
        return M.state_msg(paper=self.paper, equity=self.ledger.equity(), mode=self.ledger.mode,
                           positions=[{**pos_to_json(p), "qty": p.qty - p.exit_qty} for p in self.positions], ai_on=self.ai.available,
                           ai_reason=self.ai.unavailable_reason, entries_today=len(day.get("entries") or []),
                           max_trades=self.dt.max_trades_per_day, entry_blocked=bool(day.get("entry_blocked")),
                           rules=self._rule_lines(), full_cash=self.ledger.full_cash)

    # ------------------------------------------------------------------ 설정·현금

    def retest_on(self) -> bool:
        """되돌림 진입이 켜져 있나 (config entry_mode=retest, 자동 복귀 안 됨)."""
        return self.dt.entry_mode == "retest" and not self.state.get("retest_off")

    def lasthour_on(self) -> bool:
        return self.dt.entry_mode == "lasthour"

    def params(self) -> dict:
        # 매매 규칙은 config.toml 만 따른다 (주간 단계는 제안만 하고 ledger.params 에 적용하지 않음)
        if self.lasthour_on():
            return {"stop": "day-low", "target": "next-open", "min_volume_x": 0, "entry_mode": "lasthour"}
        if self.retest_on():  # 손절은 그대로, 목표·거래량(첫 돌파 봉 기준)만 되돌림 설정
            return {"stop": self.dt.stop, "target": self.dt.retest_target,
                    "min_volume_x": self.dt.retest_min_volume_x, "entry_mode": "retest"}
        return {"stop": self.dt.stop, "target": self.dt.target, "min_volume_x": self.dt.min_volume_x}

    def _window(self, s) -> Window:
        """그날 창. 되돌림 진입이면 진입 마감을 retest_until 로 당긴다 (조기 폐장일은 더 이른 쪽)."""
        w = window(s)
        if self.lasthour_on():  # 15:00 한 번 (늦게 깨면 2분까지). 조기 폐장일은 진입 없음
            at = w.open.replace(hour=LASTHOUR_AT[0], minute=LASTHOUR_AT[1])
            end = min(w.entry_end, at + CANDIDATE_LATE) if w.close - w.open == LASTHOUR_DAY else w.open
            return replace(w, scan_start=at, entry_end=end)
        if not self.retest_on():
            return w
        hh, mm = map(int, self.dt.retest_until.split(":"))
        return replace(w, entry_end=min(w.entry_end, w.open.replace(hour=hh, minute=mm)))

    def _limits(self):
        # 되돌림 목표 0.5R 은 스킬의 최소 손익비 1 에 늘 막힌다 → 모의에서만 끔 (2026-12-23 사용자 결정, 실거래는 스킬 그대로)
        return replace(self.dt.limits(), max_loss_per_trade=self.ledger.loss_limit(self.dt.max_loss_per_trade),
                       min_reward_risk=0 if self.paper and self.retest_on() else None)

    def _tecl_reserve(self) -> tuple[Decimal, Decimal]:
        """(TECL 사이클 잔여 예산, 이미 걸린 TECL 매수 주문 금액). TECL 상태는 읽기만."""
        cycle = State(Path(self.cfg.run.state_dir) / "state.json").cycle
        left = ZERO
        if cycle:
            h = self.toss.holding(self.cfg.symbol)
            qty, avg = (h.qty, h.avg) if h else (ZERO, ZERO)
            left = max(ZERO, Decimal(str(cycle.get("seed") or 0)) - qty * avg)
        open_buy = ZERO
        for o in self.toss.open_orders(self.cfg.symbol):
            if str(o.get("side") or "").upper() == "BUY":
                try:
                    open_buy += Decimal(str(o.get("price") or 0)) * Decimal(str(o.get("quantity") or o.get("qty") or 0))
                except ArithmeticError:
                    pass
        return left, open_buy

    def _invested(self) -> Decimal:
        """들고 있는 포지션의 남은 매수 금액 (진입가 기준)."""
        return sum((p.entry * (p.qty - p.exit_qty) for p in self.positions), ZERO)

    def cash(self) -> Decimal:
        """새 진입에 쓸 현금: 장부에서 이미 든 포지션 금액을 뺀다 (실거래는 토스 매수가능도 같이 본다)."""
        equity = max(ZERO, self.ledger.equity() - self._invested())
        if self.paper:
            return available_cash(equity, ZERO, ZERO, ZERO, True)
        left, open_buy = self._tecl_reserve() if self.dt.reserve_tecl else (ZERO, ZERO)
        return available_cash(equity, self.toss.buying_power("USD"), left, open_buy, False)

    def blocked(self) -> set[str]:
        """진입 후보에서 뺄 종목: TECL + 토스 보유 전부(사용자가 직접 든 것) + 이미 든 단타 포지션."""
        out = {self.cfg.symbol.upper()} | {p.symbol.upper() for p in self.positions}
        for it in self.toss.holdings_all().get("items") or []:
            sym = str(it.get("symbol") or "").upper()
            if sym:
                out.add(sym)
        return out

    # ------------------------------------------------------------------ 일정

    def _sessions(self) -> list:
        now = self.clock()
        if self._cal_at is None or now - self._cal_at > timedelta(minutes=20) or \
                not any(s.end > now for s in self._cal):
            self._cal = parse_sessions(self.toss.market_calendar_us())
            self._cal_at = now
        return self._cal

    def _remember_sessions(self, sessions, now: datetime) -> None:
        seen = set(self.state.get("sessions_seen") or [])
        new = {s.date for s in sessions if s.start <= now} - seen
        if new:
            self.state["sessions_seen"] = sorted(seen | new)[-SESSIONS_KEEP:]
            self.save()

    def _days_since_fn(self, today: str) -> Callable[[str], int]:
        """paused_until(정지 시작일) 다음부터 오늘 전까지 쉰 정규장 수 (본 적 있는 세션 날짜로 센다)."""
        seen = set(self.state.get("sessions_seen") or [])
        return lambda start: sum(1 for d in seen if start < d < today)

    # ------------------------------------------------------------------ tick

    def unsettled(self) -> bool:
        """결과를 아직 모르는 진입 주문이 있음: 이게 풀릴 때까지 새 스캔·진입은 하지 않는다."""
        return self.state.get("entry_watch") is not None or self.state.get("pending_entry") is not None

    def busy(self) -> bool:
        """감시할 게 있음 (포지션 또는 미확인 진입): watch_sec 마다 깨고 절전을 막는다."""
        return bool(self.positions) or self.unsettled()

    def tick(self) -> float:
        """할 일을 하고 다음에 깨어날 때까지의 초를 돌려준다."""
        self._stage(self._check_ai)
        if self.busy():
            self._stage(self._watch)
            if self.unsettled():
                return float(self.dt.watch_sec)
        wait = self._stage(self._flat_step)  # 보유 중에도 스캔·진입 (스킬 기준)
        if self.busy():
            return float(self.dt.watch_sec) if wait is None else min(float(self.dt.watch_sec), wait)
        return min(MAX_WAIT, wait if wait is not None else 300.0)

    def _stage(self, fn, *args):
        try:
            return fn(*args)
        except SkillError as e:  # 야후 429·빈 데이터 등: 예상된 실패
            log.warning("단타 %s 실패: %s", getattr(fn, "__name__", fn), e)
            self._notify_error(e)
            return None
        except Exception as e:  # noqa: BLE001 — 한 단계의 오류가 감시·다음 tick 을 막지 않게
            log.exception("단타 %s 실패", getattr(fn, "__name__", fn))
            self._notify_error(e)
            return None

    def _flat_step(self) -> float:
        now = self.clock()
        sessions = self._sessions()
        self._remember_sessions(sessions, now)
        day = self.state.get("day")
        # 하루 결과·복기(AI)와 주간 조정(느림)은 다 판 뒤에: 그동안 손절 감시가 멈추고, 결과도 청산 전에 나가지 않게
        if day and not day.get("reviewed") and now >= _t(day["close"]) and self._all_quiet(now):
            self._close_day()
        if self._no_session_in_progress(sessions, now) and self._all_quiet(now):
            self._stage(self._maybe_week)
        s = next((s for s in sessions if s.end > now), None)
        if s is None:
            return MAX_WAIT
        if now < s.start - PREP_BEFORE_OPEN:
            return _secs(s.start - PREP_BEFORE_OPEN, now)
        w = self._window(s)
        if (self.state.get("day") or {}).get("date") != w.date:
            self._new_day(w)
        gap_wait = self._gap_step(now, w) if self.dt.gap_follow else None
        orb_wait = self._orb_step(self.clock(), w) if self.dt.gap_orb else None
        gap_soon = gap_wait is not None and gap_wait < 600  # 갭 진입 10분 전부터는 몇 분 걸리는 목록 만들기를 미룬다
        prepped = True if gap_soon else self._prep_watchlist(w, now)
        wait = self._session_step(self.clock(), w)  # 목록 만들기가 몇 분 걸렸을 수 있다
        wait = min([wait, *(x for x in (gap_wait, orb_wait) if x is not None)])
        return wait if prepped else min(wait, WATCHLIST_RETRY)

    @staticmethod
    def _quiet(pos: Position, now: datetime) -> bool:
        """밤샘 보유 중 손절 감시가 끝났고(stop_until) 다음 거래일 시가 매도(flat_by) 전: 할 일이 없다 (백테스트와 같게)."""
        return bool(pos.stop_until) and _t(pos.stop_until) <= now < _t(pos.flat_by)

    def _all_quiet(self, now: datetime) -> bool:
        """포지션이 없거나 모두 밤샘 대기: 하루 마감 복기·주간 단계를 돌려도 된다 (예전엔 포지션 없음만)."""
        return all(self._quiet(p, now) for p in self.positions)

    def _no_session_in_progress(self, sessions, now: datetime) -> bool:
        """주간 조정은 세션 밖에서만: 어떤 세션의 (개장 − 준비) ~ 마감 사이도 아니고, 끝난 날 복기도 끝났을 때."""
        day = self.state.get("day")
        if day and not day.get("reviewed"):
            return False
        return not any(s.start - PREP_BEFORE_OPEN <= now < s.end for s in sessions)

    def _prep_watchlist(self, w: Window, now: datetime) -> bool:
        """장 전 준비: 그날 감시 목록을 스캔 시작 전에 만든다 (scan daily 는 몇 분 걸림). 실패하면 다음 tick 에 다시,
        끝내 없으면 첫 스캔 때 만든다. 만들 필요가 없거나 다 됐으면 True."""
        day = self.state["day"]
        if self.dt.entry_mode == "none" or day.get("watchlist") is not None or now >= w.entry_end or day.get("entry_blocked") \
                or not self.ledger.can_enter():
            return True
        t0 = time.monotonic()
        wl = self._stage(self._watchlist, w)
        if wl is None:
            return False
        log.info("감시 목록 %d종목 준비 (%.0f초)", len(wl), time.monotonic() - t0)
        return True

    def _session_step(self, now: datetime, w: Window) -> float:
        after_close = w.close + timedelta(minutes=1)
        if self.dt.entry_mode == "none":  # 갭 따라가기만 (09:31 깨우기는 _flat_step 의 gap_wait)
            return _secs(after_close, now)
        if now >= w.entry_end or not self.ledger.can_enter():
            W = self.state["day"].get("watch")
            if now >= w.entry_end and W and W.get("until") != _iso(w.entry_end):
                # 진입 마감이 당겨졌으면(되돌림 12:00 설정·재시작) 감시 현황의 마감도 맞춰 둔다: 예전 15:30 이 남으면 대시보드가 '멈춘 듯'
                W["until"] = _iso(w.entry_end)
                self.save()
            return _secs(after_close, now)
        if now < w.scan_start:
            return _secs(w.scan_start + BAR_GRACE, now)
        if self.lasthour_on():
            return self._lasthour_step(now, w)
        bar_end = w.open + ((now - w.open) // BAR) * BAR
        last = self.state["day"].get("last_bar")
        if bar_end >= w.scan_start and (last is None or bar_end > _t(last)):
            if now < bar_end + BAR_GRACE:
                return _secs(bar_end + BAR_GRACE, now)
            self.state["day"]["last_bar"] = _iso(bar_end)
            self.save()
            if now - bar_end <= SCAN_LATE:
                self._fast_w, self._scanning = w, True  # 5분 스캔 중엔 1분 갱신이 토스를 안 부른다
                try:
                    self._scan_bar(w, bar_end)
                finally:
                    self._scanning = False
                self._live_whatif_async()
            else:
                log.info("%s 봉은 %d초 늦어 건너뜀", bar_end.strftime("%H:%M"), (now - bar_end).total_seconds())
        # 스캔(AI 판단 포함)이 오래 걸렸을 수 있으니 시계를 다시 읽는다 — 다음 봉을 늦게 깨 건너뛰지 않게
        return _secs(min(bar_end + BAR + BAR_GRACE, w.entry_end), self.clock())

    # ------------------------------------------------------------------ 하루 시작·끝

    def _new_day(self, w: Window) -> None:
        notes = self.ledger.on_new_session(w.date, self._days_since_fn(w.date))
        self.state["day"] = {"date": w.date, "close": _iso(w.close), "flat_by": _iso(w.flat_by), "entries": [],
                             "skipped": [], "watchlist": None, "universe_tried": False, "last_bar": None,
                             "reviewed": False}
        seen = self.state.get("sessions_seen") or []
        for p in self.positions:  # gap_tqqq: 산 날을 1일째로 세어 5일째면 그날 15:58 에 판다
            frm = (p.basis or {}).get("holdFrom") if (p.basis or {}).get("entryMode") == "tqqq" else None
            if frm and 1 + sum(1 for d in seen if frm <= d < w.date) >= TQQQ_HOLD:
                p.flat_by = min(p.flat_by, _iso(w.close - GAP_FLAT_BEFORE_CLOSE))  # 이미 시가 매도로 당겨졌으면 그대로
        self.save()
        for n in notes:
            self._send(Message(n, [], "info"))

    def _close_day(self) -> None:
        day = self.state["day"]
        date = day["date"]
        # 그날 산 거래 + 그날 판 밤샘 거래 (전날 산 것을 오늘 시가에 판 건 오늘 보고에)
        trades = [t for t in self.ledger.trades if t.get("date") == date
                  or (t.get("closed") and to_ny(_t(t["closed"])).date().isoformat() == date)]
        review = ""
        if self.ai.available:
            skipped = []
            for s in day.get("skipped") or []:
                after = None
                try:
                    after = str(self.toss.price(s["symbol"]))
                except Exception:  # noqa: BLE001 — 복기용 참고값일 뿐
                    pass
                skipped.append({**s, "price_after_close": after})
            review = self.ai.review({"date": date, "trades": trades, "entries": day.get("entries") or [],
                                     "skipped": skipped, "equity": str(self.ledger.equity()),
                                     "mode": self.ledger.mode, "params": self.params(), "paper": self.paper})
            if review:
                self._write_journal(date, review)
        try:
            self._whatif(date)
            self.journal_path.with_name("whatif-live.json").unlink(missing_ok=True)  # 마감 뒤엔 확정 기록(위)이 대신: 어제 '장중' 표가 남지 않게
        except Exception as e:  # noqa: BLE001 — 복기용 기록이 마감 처리(reviewed 저장)를 막지 않게
            log.warning("샀다면 기록 실패: %s", e)
        try:  # 손절 복기용 정황 (기록만). 다 판 뒤라 청산을 늦추지 않는다
            J.add_context(self.journal_path, date, self.skill.stop_context)
        except Exception as e:  # noqa: BLE001
            log.warning("손절 정황 기록 실패: %s", e)
        day["reviewed"] = True
        self.save()
        self._send(M.day_msg(date, trades, self.ledger.equity(), review, self.ai.cost_usd_today,
                             ai_on=self.ai.available, mode=self.ledger.mode, paper=self.paper,
                             full_cash=self.ledger.full_cash))

    def _whatif(self, date: str) -> int:
        """그날 건너뛴 후보마다 '샀다면'을 journal 에 (학습 표본 늘리기, 판단·주문·규칙엔 안 씀). 실패해도 마감 처리는 계속."""
        rows = J.read(self.journal_path)
        seen = {(r.get("symbol"), r.get("entry_time")) for r in rows if r.get("kind") == "whatif" and r.get("date") == date}
        n = 0
        for r in rows:
            key = (r.get("symbol"), r.get("entry_time"))
            if r.get("kind") != "candidate" or r.get("date") != date or r.get("paper", self.paper) != self.paper \
                    or key in seen or not r.get("entry_time") or str(r.get("reject_reason") or "").startswith(J.HELD):
                continue  # 보유 종목은 공개본에서 빠지므로 샀다면도 안 남김
            seen.add(key)
            try:
                w = self.skill.whatif(r["symbol"], date, r["entry_time"], r.get("stop_rule") or "",
                                      float(r.get("target_r") or 0), self.dt.entry_slip_pct)
            except Exception as e:  # noqa: BLE001 — 복기용
                log.warning("샀다면 재현 실패 %s %s: %s", r["symbol"], r["entry_time"], e)
                continue
            if w:
                J.append(self.journal_path, J.whatif_row(r, w))
                n += 1
        if n:
            log.info("건너뛴 후보 %d건 '샀다면' 기록", n)
        return n

    live_whatif_on = True  # 시험은 끔: 스레드가 임시 폴더를 붙들지 않게

    def _live_whatif_async(self) -> None:
        """장중 '샀다면' (표시용): 별도 스레드에서 돌려 매매·손절 감시를 안 막는다. 이전 계산이 안 끝났으면 이번 봉은 건너뜀."""
        if getattr(self, "_lw_busy", False) or not self.live_whatif_on:
            return
        self._lw_busy = True

        def run():
            try:
                self.live_whatif()
            except Exception:  # noqa: BLE001 — 표시용
                log.exception("장중 샀다면 계산 실패")
            finally:
                self._lw_busy = False
        threading.Thread(target=run, daemon=True, name="live-whatif").start()

    def live_whatif(self) -> int:
        """오늘 건너뛴 후보를 지금까지 끝난 5분봉으로 '샀다면' 계산해 state/daytrade/whatif-live.json 에 덮어쓴다.
        journal(kind whatif, 학습·주간 제안에 쓰임)에는 안 쓴다: 마감 뒤 확정 값만 거기 간다. 보유 종목(HELD)은 뺀다."""
        date = self.state["day"]["date"]
        seen, out, charts = set(), [], {}
        for r in J.read(self.journal_path):
            key = (r.get("symbol"), r.get("entry_time"))
            if r.get("kind") != "candidate" or r.get("date") != date or r.get("paper", self.paper) != self.paper \
                    or key in seen or not r.get("entry_time") or str(r.get("reject_reason") or "").startswith(J.HELD):
                continue
            seen.add(key)
            try:
                w = self.skill.whatif(r["symbol"], date, r["entry_time"], r.get("stop_rule") or "",
                                      float(r.get("target_r") or 0), self.dt.entry_slip_pct, live=charts)
            except Exception as e:  # noqa: BLE001
                log.warning("장중 샀다면 실패 %s %s: %s", r["symbol"], r["entry_time"], e)
                continue
            if w:
                vx = (r.get("entry_evidence") or {}).get("volX") or (m[1] if (m := re.search(r"on ([\d.]+)x", str(r.get("reject_reason") or ""))) else None)
                out.append({"symbol": r["symbol"], "entry_time": r["entry_time"], "volX": vx,
                            "reject_reason": J.public_text(r.get("reject_reason")), **{k: w.get(k) for k in
                            ("exit_reason", "exit_time", "pnl_r", "mae_r", "mfe_r")}})
        path = self.journal_path.with_name("whatif-live.json")
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"date": date, "at": _iso(self.clock()), "rows": out}, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, path)
        return len(out)

    def fast_refresh(self) -> int:
        """감시 현황 상위 fast_watch_n 종목(사는 가격에 가장 가까운 순, 이미 돌파한 종목 제외)만 1분봉으로 가격·거래량 배수를
        다시 계산해 watch-fast.json 에 덮어쓴다. 표시 전용: 진입·주문·상태 저장은 안 건드린다. 보유·미확인 진입·5분 스캔 중엔
        토스를 안 부르고, 429 등 실패하면 이번 분은 그대로 건너뛴다."""
        n, W, w, now = self.dt.fast_watch_n, (self.state.get("day") or {}).get("watch"), self._fast_w, self.clock()
        if n <= 0 or not W or w is None or self.positions or self.unsettled() or self._scanning or now >= _t(W["until"]):
            return 0
        top = sorted((it for it in W.get("items") or [] if not it.get("error") and not it.get("spent")),
                     key=lambda it: Decimal(it["pctOver"]), reverse=True)[:n]
        mvx, bar_end, out = self.params().get("min_volume_x"), now.replace(second=0, microsecond=0), []
        for it in top:
            if self.positions or self._scanning:  # 도는 사이 포지션이 생겼거나 스캔이 시작되면 그만
                return 0
            try:
                f = watch_item(it["symbol"], self.toss.candles_1m(it["symbol"], since=w.open), w, bar_end, mvx)
            except TossError as e:
                log.info("1분 갱신 %s 실패, 이번 분 건너뜀: %s", it["symbol"], e)
                return 0
            except (KeyError, TypeError, ValueError, ArithmeticError):
                continue
            if not f.get("error"):
                out.append({k: f[k] for k in ("symbol", "pctOver", "volX", "breakout", "volumeOk")})
        path = self.journal_path.with_name("watch-fast.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"date": self.state["day"]["date"], "at": _iso(self.clock()), "items": out},
                                  ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, path)
        return len(out)

    def _fast_loop(self) -> None:
        while True:
            time.sleep(FAST_SEC - time.time() % FAST_SEC + 3)  # 매 분 3초 뒤: 막 닫힌 1분봉이 올라온 뒤
            try:
                self.fast_refresh()
            except Exception:  # noqa: BLE001 — 표시용
                log.exception("1분 갱신 실패")

    def _write_journal(self, date: str, text: str) -> None:
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        path = self.journal_dir / f"{date}.md"
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(f"# 단타 복기 {date}\n\n{text}\n", encoding="utf-8")
        replace_file(tmp, path)

    def _maybe_week(self) -> None:
        k = self.clock().astimezone(KST)
        if k.weekday() != 5:  # 토요일 KST
            return
        y, wk, _ = k.isocalendar()
        key = f"{y}-W{wk:02d}"
        if self.state.get("last_week") == key:
            return
        self.state["last_week"] = key  # 먼저 적어 둔다: 도중에 죽어도 같은 주에 두 번 돌지 않게
        self.save()
        trades = self.ledger.trades[-40:]
        day = self.state.get("day") or {}
        symbols = sorted({str(t.get("symbol")) for t in trades if t.get("symbol")} | set(day.get("watchlist") or []))[:10]
        rows = [r for r in J.read(self.journal_path) if r.get("paper", self.paper) == self.paper]  # 모의·실거래 섞지 않게
        notes = propose_week(self.params(), lambda p: self.skill.replay_rule(p, symbols), rows)
        try:  # 대시보드 '주간 규칙 제안' 카드용. 기록 실패가 알림을 막지 않게
            J.append(self.journal_path.parent / "proposals.jsonl",
                     {"week": key, "at": _iso(self.clock()), "notes": notes, "applied": False}, fields=None)
        except Exception:  # noqa: BLE001
            log.exception("주간 제안 기록 실패")
        self._send(M.week_msg(notes))

    # ------------------------------------------------------------------ 스캔·진입

    def _watchlist(self, w: Window) -> list[str]:
        day = self.state["day"]
        if day.get("watchlist") is not None:
            return day["watchlist"]
        y, wk, _ = _t(w.date + "T00:00:00").isocalendar()
        key = f"{y}-W{wk:02d}"
        if self.state.get("universe_week") != key and not day.get("universe_tried"):
            day["universe_tried"] = True  # 하루 한 번만 시도 (실패해도 예전 universe 로 계속)
            self.save()
            try:
                self._guarded(self.skill.refresh_universe)  # 몇 분 걸림: 밤샘 포지션 시가 매도를 막지 않게
                self.state["universe_week"] = key
                self.save()
            except SkillError as e:
                self._notify_error(e, "universe 갱신 실패: ")
        wl = [s.upper() for s in self._guarded(self.skill.daily_watchlist)]  # 몇 분 걸림: 밤샘 포지션 시가 매도를 막지 않게
        day["watchlist"] = wl
        self.save()
        return wl

    def _scan_bar(self, w: Window, bar_end: datetime) -> None:
        day = self.state["day"]
        self._scan = {"until": _iso(w.entry_end)}  # 감시 현황에 같이 남김: 스캔이 언제까지 도는지·이번 스캔 걸린 초
        if self.unsettled() or not self.ledger.can_enter() or day.get("entry_blocked"):
            return self._set_watch(bar_end, "pending" if self.unsettled() else "paused")
        # 스킬 risk 전에 엔진에서도 막는다. 다 써도 스캔은 돌려 돌파 후보를 사유와 함께 journal 에 남긴다 (trader-risk: BLOCK 은 사유와 함께)
        full = len(day["entries"]) >= self.dt.max_trades_per_day
        if full and self.positions:  # 진입 못 할 기록용 스캔은 보유 중엔 안 한다 (토스·야후 호출을 감시 몫으로)
            return self._set_watch(bar_end, "max_trades")
        wl = self._watchlist(w)[:WATCHLIST_MAX]  # daily_watchlist 는 거래대금 순
        if not wl:  # orb_hits([]) 는 스킬 기본 목록을 쓰므로 부르지 않는다
            log.info("감시 목록이 비어 스캔 건너뜀")
            return self._set_watch(bar_end, "no_watchlist")
        blocked = self.blocked()
        if self.retest_on():
            return self._scan_retest(w, bar_end, wl, blocked, full)
        t0 = time.monotonic()
        self._watch_due()
        hits = self._guarded(self.skill.orb_hits, wl)  # 스캔(보통 20~60초) 동안에도 든 포지션 감시
        scan_sec = round(time.monotonic() - t0, 1)
        log.info("orb 스캔 %d종목 %.1f초", len(wl), scan_sec)
        self._scan["scanSec"] = scan_sec
        late_sec = (self.clock() - bar_end).total_seconds()
        late = self.clock() - bar_end > SCAN_LATE
        cands = []
        for h in (h for h in hits if h.bar_end == bar_end):
            if h.symbol.upper() in blocked:  # 공개 journal 에는 안 나간다 (사용자 보유 종목이 드러나지 않게)
                self._skip_hit(h, J.HELD + " (이미 보유 중이라 진입 안 함)")
            elif late:  # 스캔이 늦게 끝났다: 그 봉의 진입은 이미 다른 거래
                self._skip_hit(h, f"스캔 늦음 (봉 마감 {late_sec:.0f}초 뒤)")
            elif full:
                self._skip_hit(h, f"하루 진입 수 한도 ({self.dt.max_trades_per_day}건 다 씀)")
            else:
                cands.append(h)
        if late or full:
            log.info("%s 봉 %s, 후보 건너뜀", bar_end.strftime("%H:%M"), f"스캔 늦음 {late_sec:.0f}초" if late else "진입 수 한도")
            return self._set_watch(bar_end, "late" if late else "max_trades")
        log.info("%s 봉: hit %d, 후보 %s", bar_end.strftime("%H:%M"), len(hits), [h.symbol for h in cands])
        for i, h in enumerate(cands):
            self._watch_due()  # 후보 처리(AI 등) 동안 든 포지션의 손절·목표 확인이 밀리지 않게
            now = self.clock()
            if now >= w.entry_end or now - bar_end > CANDIDATE_LATE:
                log.info("후보 처리 시간 초과 — 남은 후보 %s 건너뜀", [c.symbol for c in cands[i:]])
                for c in cands[i:]:
                    self._skip_hit(c, "처리 못 함: 앞 후보 처리 중 시간 초과")  # "후보 처리 시간 초과"(점검 다 통과)와 구분
                break
            # 바로 위 감시에서 손실 청산으로 장부가 멈췄거나, 앞 후보 진입으로 하루 진입 수를 다 썼으면 그만
            why = f"하루 진입 수 한도 ({self.dt.max_trades_per_day}건 다 씀)" \
                if len(day["entries"]) >= self.dt.max_trades_per_day else \
                "진입 멈춤 (손실 한도 또는 정리 안 된 주문)" \
                if self.unsettled() or not self.ledger.can_enter() or day.get("entry_blocked") else None
            if why:
                for c in cands[i:]:
                    self._skip_hit(c, why)
                break
            if self._try(h, w) == "stop":  # _try 가 이 후보는 기록했다
                for c in cands[i + 1:]:
                    self._skip_hit(c, "처리 못 함: 앞 후보 처리 중 시간 초과")
                break
        if self.unsettled():
            return self._set_watch(bar_end, "pending")
        held = {p.symbol.upper() for p in self.positions}  # 방금 산 종목도 빼고 (보유 카드에 따로 나옴)
        self._watch_status(w, bar_end, [s for s in wl if s.upper() not in blocked | held])

    def _scan_retest(self, w: Window, bar_end: datetime, wl: list[str], blocked: set[str], full: bool) -> None:
        """되돌림 진입 봉 처리 (스킬 이탈). 진입이 늦지 않게 먼저 앞 봉들에서 모아 둔 대기 종목의 되돌림을 확인해 사고,
        그다음 orb 스캔으로 새 첫 돌파 종목을 대기 목록에 더한다 (첫 돌파 봉은 사지 않고 기록만: '샀다면' 비교용)."""
        day = self.state["day"]
        if not full:
            stop = False
            for h in self._retests(w, bar_end, blocked):
                if stop:  # 앞 후보가 시간 초과로 이 봉을 끝냈다 (첫 돌파 경로와 같게)
                    self._skip_hit(h, "처리 못 함: 앞 후보 처리 중 시간 초과")
                    continue
                now = self.clock()
                why = "후보 처리 시간 초과" if now >= w.entry_end or now - bar_end > CANDIDATE_LATE else \
                    f"하루 진입 수 한도 ({self.dt.max_trades_per_day}건 다 씀)" \
                    if len(day["entries"]) >= self.dt.max_trades_per_day else \
                    "진입 멈춤 (손실 한도 또는 정리 안 된 주문)" \
                    if self.unsettled() or not self.ledger.can_enter() or day.get("entry_blocked") else None
                if why:
                    self._skip_hit(h, why)
                    continue
                self._watch_due()
                stop = self._try(h, w) == "stop"
                log.info("%s 되돌림 처리 끝: 봉 마감 뒤 %.0f초", h.symbol, (self.clock() - bar_end).total_seconds())
        t0 = time.monotonic()
        self._watch_due()
        hits = self._guarded(self.skill.orb_hits, wl)
        self._scan["scanSec"] = round(time.monotonic() - t0, 1)
        pend, done = day.setdefault("retest_pend", {}), set(day.setdefault("retest_done", []))
        for h in hits:
            sym = h.symbol.upper()
            if h.bar_end == bar_end and sym not in blocked:
                self._skip_hit(h, "되돌림 기다림 (첫 돌파 봉은 진입 안 함)")
            if h.bar_end <= bar_end and sym not in done:
                pend.setdefault(sym, [str(h.range_high), str(h.range_low)])
        self.save()
        log.info("%s 봉(되돌림): hit %d, 대기 %d", bar_end.strftime("%H:%M"), len(hits), len(pend))
        if self.unsettled():
            return self._set_watch(bar_end, "pending")
        if full:
            return self._set_watch(bar_end, "max_trades")
        held = {p.symbol.upper() for p in self.positions}
        self._watch_status(w, bar_end, [s for s in wl if s.upper() not in blocked | held])

    def _retests(self, w: Window, bar_end: datetime, blocked: set[str]) -> list:
        """대기 종목(앞 봉에서 첫 돌파) 중 첫 돌파 봉 거래량이 retest_min_volume_x 이상이고 방금 끝난 봉이 첫 되돌림 확인 봉인 것.
        종목마다 하루 한 번만 판단(무효·늦음·거래량 미달·후보가 되면 대기에서 뺌). 방금 봉이 야후에 아직 없으면 몇 초 뒤 다시."""
        day = self.state["day"]
        pend, done = day.setdefault("retest_pend", {}), day.setdefault("retest_done", [])
        took = {str(e.get("symbol")).upper() for e in day["entries"]}
        syms = [s for s in pend if s not in took | blocked]
        j = int((bar_end - BAR - w.open) / BAR)

        def get(sym):
            try:
                return self.skill.today_bars(sym)
            except SkillError as e:
                log.info("되돌림 확인 실패 %s", e)
                return None

        def fetch(names):
            with ThreadPoolExecutor(8) as ex:
                return dict(zip(names, ex.map(get, names)))
        got = self._guarded(fetch, syms) if syms else {}
        for _ in range(RETEST_RETRY):  # 봉 마감 직후라 야후에 방금 봉이 아직 없을 수 있다
            late = [s for s, D in got.items() if D and j not in D]
            if not late or self.clock() + timedelta(seconds=3) - bar_end > RETEST_WAIT:  # 새로 받기는 25초 안에만 시작
                break
            self._watch_due()  # 기다리는 동안 든 포지션 손절·목표 확인이 밀리지 않게
            self.sleep(3)
            self._watch_due()
            got.update(self._guarded(fetch, late))
        out = []
        for sym, D in got.items():
            if not D:
                continue
            verdict, k, vx = retest_check(D, j)
            low_vol = k is not None and (vx is None or vx < float(self.dt.retest_min_volume_x))
            if verdict == "wait" and not low_vol:
                continue
            done.append(sym)
            hi, lo = pend.pop(sym)
            if verdict == "enter" and not low_vol:
                out.append(Hit(sym, bar_end, Decimal(str(round(D[j]["c"], 2))), Decimal(hi), Decimal(lo),
                               known_vx=round(vx, 2)))
        self.save()
        log.info("%s 봉 되돌림 확인 %d종목 → 후보 %s (봉 마감 뒤 %.0f초)", bar_end.strftime("%H:%M"), len(syms),
                 [h.symbol for h in out], (self.clock() - bar_end).total_seconds())
        return out

    # ------------------------------------------------------------------ 갭 따라가기 (gap_follow=true)

    def _gap_step(self, now: datetime, w: Window) -> float | None:
        """09:31 에 하루 한 번. 그 전이면 깰 때까지의 초, 했거나 지났으면 None."""
        day = self.state["day"]
        if day.get("gap_done"):
            return None
        at = w.open + GAP_AT
        if now < at + BAR_GRACE:
            return _secs(at + BAR_GRACE, now)
        day["gap_done"] = True  # 먼저 적는다: 도중에 죽었다 켜져도 같은 날 두 번 사지 않게
        self.save()
        if now - at > CANDIDATE_LATE:
            log.info("갭 따라가기: %d초 늦게 깨어 오늘은 건너뜀", (now - at).total_seconds())
            day["gap"] = {"note": "late"}
            self.save()
            return None
        self._stage(self._scan_gap, w, at)
        return None

    def _gap_open(self, w: Window) -> Decimal | None:
        """토스 1분봉에서 SOXX 09:30 봉 시가 (프리마켓 봉은 시각으로 거른다). 못 찾으면 None."""
        for i in range(GAP_OPEN_TRIES):
            try:
                for c in self.toss.candles_1m(GAP_REF, since=w.open):
                    if _t(c["timestamp"]) == w.open:
                        return Decimal(str(c["openPrice"]))
            except (TossError, KeyError, TypeError, ValueError, ArithmeticError) as e:
                log.warning("SOXX 1분봉 실패: %s", e)
            if i < GAP_OPEN_TRIES - 1:
                self._watch_due()  # 기다리는 동안에도 든 포지션 감시
                self.sleep(5)
        return None

    def _gap_daily(self, *sym: str) -> list:
        """야후 일봉. 429·시간 초과는 3초 뒤 두 번 더 (그날 신호를 한 번의 실패로 잃지 않게)."""
        for i in range(3):
            try:
                return self._guarded(self.skill.gap_daily, *sym)
            except SkillError as e:
                if i == 2:
                    raise
                log.warning("갭 따라가기 일봉 실패 (%d/3): %s", i + 1, e)
                self._watch_due()
                self.sleep(3)

    def _scan_gap(self, w: Window, at: datetime) -> None:
        """SOXX 09:30 시가·전날 종가·전날 일봉 MACD 로 gap_signal, 신호면 SOXL(위)·SOXS(아래) 를 지정가로 산다."""
        day = self.state["day"]
        info = day["gap"] = {}
        self._hit = None  # 건너뜀 기록에 어제 후보 근거가 붙지 않게
        prev = max((d for d in self.state.get("sessions_seen") or [] if d < w.date), default=None)
        # 모의 gap_regime: QQQ 파는 일은 아래 진입 가드에 막히면 안 돼서 먼저 한다
        rg = self._regime_step(w, prev) if self.dt.gap_regime else "down"
        if self.unsettled() or not self.ledger.can_enter() or day.get("entry_blocked"):
            info["note"] = "paused"
            return self.save()
        if len(day["entries"]) >= self.dt.max_trades_per_day:
            info["note"] = "max_trades"
            return self.save()
        if rg != "down":
            info["note"] = f"장 상태 {REGIME_KO[rg]}: 갭 거래 안 함"
            return self.save()
        open_ = self._gap_open(w)
        if open_ is None:
            info["note"] = "no_open"
            self.save()
            return self._skip(GAP_REF, "갭 따라가기: 토스 09:30 1분봉 없음")
        try:
            daily = self._gap_daily()
            sig = gap_signal(daily, w.date, float(open_))
        except (SkillError, ValueError) as e:
            info["note"] = "no_daily"
            self.save()
            return self._skip(GAP_REF, f"갭 따라가기: {e}")
        info.update({"gapPct": f"{sig['gap'] * 100:.2f}", "macd": sig["macd"], "side": sig["side"],
                     "prevDate": sig["prevDate"]})
        self.save()
        log.info("갭 따라가기: SOXX 시가 %s · 전날(%s) 종가 %.2f · 갭 %+.2f%% · MACD %s → %s", open_, sig["prevDate"],
                 sig["prevClose"], sig["gap"] * 100, "위" if sig["macd"] > 0 else "아래",
                 {1: GAP_LONG, -1: GAP_SHORT}.get(sig["side"], "신호 없음"))
        if prev and sig["prevDate"] != prev:  # 야후 일봉이 전날 장을 아직 안 실었다: 그저께 종가로 갭을 재면 안 됨
            return self._skip(GAP_REF, f"갭 따라가기: 야후 일봉 마지막 {sig['prevDate']} ≠ 전 거래일 {prev}")
        if abs(sig["gap"]) * 100 > self.dt.gap_max_pct:  # 시세 이상 의심: 갭·TQQQ·첫 60분 돌파 모두 오늘 새로 안 산다
            info["note"] = f"갭 {sig['gap'] * 100:+.2f}% 가 상한 ±{self.dt.gap_max_pct:g}% 를 넘음 (시세 이상 의심)"
            self.save()
            log.warning("갭 따라가기: %s", info["note"])
            self._send(Message("[단타] ⚠️ 갭이 너무 커서 오늘 진입 안 함", [
                f"SOXX 시가 {open_} · 전날 종가 {sig['prevClose']:.2f} · {info['note']}", "실제 급변인지 토스 앱에서 확인하세요."], "warn"))
            return
        if self.dt.gap_tqqq:
            self._tqqq_step(w, sig["side"], prev)
        if not sig["side"]:
            why = f"갭 {sig['gap'] * 100:+.2f}% (기준 ±2% 미만)" if abs(sig["gap"]) < GAP_MIN else \
                f"갭 {sig['gap'] * 100:+.2f}% 와 전날 MACD 방향({'위' if sig['macd'] > 0 else '아래'})이 달라"
            info["note"] = why
            if self.dt.gap_orb:
                day["orb"] = {"macd": sig["macd"], "done": False, "gapPct": info["gapPct"], "prevClose": sig["prevClose"]}
            self.save()
            self._send(Message("[단타] 오늘 갭 신호 없음", [f"SOXX 시가 {open_} · 전날 종가 {sig['prevClose']:.2f} · {why}"], "info"))
            return
        self._try_gap(w, at, sig)

    def _orb_step(self, now: datetime, w: Window) -> float | None:
        """gap_orb (모의 전용): 갭 신호 없는 날 1분봉이 닫힐 때마다 첫 돌파를 본다. 다음에 깰 때까지의 초, 끝났으면 None."""
        orb = self.state["day"].get("orb")
        if not orb or orb["done"]:
            return None
        minute = timedelta(minutes=1)
        t = int((now - BAR_GRACE - w.open) // minute) - 1  # 마감한 마지막 1분봉
        if t < ORB_FROM:
            return _secs(w.open + (ORB_FROM + 1) * minute + BAR_GRACE, now)
        last = min(t, ORB_UNTIL - 1)
        bars = self._stage(self._orb_bars, w, last)
        sig = orb_signal(bars, orb["macd"]) if bars else None
        late = now - (w.open + (last + 1) * minute)
        if sig is None:
            if (not bars or bars[-1][0] < last) and late < ORB_LAG:
                return 5.0
            if t < ORB_UNTIL - 1 or (late < CANDIDATE_LATE and (not bars or bars[-1][0] < ORB_UNTIL - 1)):
                return _secs(w.open + (t + 2) * minute + BAR_GRACE, now)
        orb["done"] = True  # 먼저 적는다: 도중에 죽었다 켜져도 같은 날 두 번 사지 않게
        self.save()
        if sig is None:
            log.info("첫 60분 돌파: 14:00 전 돌파 없음")
            return None
        at = w.open + (sig["t"] + 1) * minute
        hhmm = to_ny(w.open + sig["t"] * minute).strftime("%H:%M")
        log.info("첫 60분 돌파: %s 봉 종가 %.2f · 범위 %.2f~%.2f · MACD %s → %s", hhmm, sig["ref"], sig["orLow"], sig["orHigh"],
                 "위" if orb["macd"] > 0 else "아래", {1: GAP_LONG, -1: GAP_SHORT}.get(sig["side"], "MACD 반대라 오늘 끝"))
        if not sig["side"]:
            return None
        if now - at > CANDIDATE_LATE:
            log.info("첫 60분 돌파: %d초 늦게 봐서 건너뜀", (now - at).total_seconds())
            return None
        if self.unsettled() or not self.ledger.can_enter() or self.state["day"].get("entry_blocked") \
                or len(self.state["day"]["entries"]) >= self.dt.max_trades_per_day:
            return None
        self._hit = None
        side = sig["side"]
        self._try_gap(w, at, {"side": side, "level": sig["level"], "gap": float(orb["gapPct"]) / 100,
                              "prevClose": orb["prevClose"], "macd": orb["macd"]},
                      {"bar": hhmm, "entryMode": "orb", "stopRule": "soxx-range", "target": "2R",
                       "refTarget": f"{sig['target']:.4f}", "orHigh": f"{sig['orHigh']:.2f}", "orLow": f"{sig['orLow']:.2f}",
                       "close": f"{sig['ref']:.2f}"})
        return None

    def _orb_bars(self, w: Window, last: int) -> list[tuple[int, float, float, float]]:
        """SOXX 정규장 1분봉 [(개장 뒤 분, 고, 저, 종)] 0 ~ last (마감한 것만). 09:30 봉까지 못 받았으면 빈 목록."""
        rows = {}
        for c in self.toss.candles_1m(GAP_REF, since=w.open):
            i = int((_t(c["timestamp"]) - w.open) // timedelta(minutes=1))
            if 0 <= i <= last:
                rows[i] = (i, float(c["highPrice"]), float(c["lowPrice"]), float(c["closePrice"]))
        return [rows[i] for i in sorted(rows)] if 0 in rows else []

    def _try_gap(self, w: Window, at: datetime, sig: dict, extra: dict | None = None) -> None:
        side = sig["side"]
        sym = GAP_LONG if side > 0 else GAP_SHORT
        level = Decimal(str(sig["level"])).quantize(Decimal("0.0001"))
        if sym in self.blocked():
            return self._skip(sym, J.HELD + " (이미 보유 중이라 진입 안 함)")
        for i in range(3):  # 조회 하나가 최대 10초로 짧아서(READ_LIMITS) 몇 번 더 본다
            try:
                ref, price = self.toss.price(GAP_REF), self.toss.price(sym)
                break
            except Exception as e:  # noqa: BLE001
                if i == 2:
                    return self._skip(sym, f"토스 현재가 조회 실패: {e}"[:300])
                self.sleep(3)
        if (ref - level) * side <= 0:
            return self._skip(sym, f"SOXX 현재가 {ref} 가 이미 손절선 {level} 을 넘음")
        limit = (price * (1 + self.dt.entry_slip_pct / 100)).quantize(CENT)
        stop = (limit * (1 - GAP_ETF_X * abs(level / ref - 1))).quantize(CENT, ROUND_FLOOR)
        risk = limit - stop
        if risk <= 0:
            return self._skip(sym, "손절 폭 0")
        plan = ExitPlan(sym, limit, stop, limit + risk * LASTHOUR_PLAN_R, risk, date=w.date, stop_rule=(extra or {}).get("stopRule", "soxx-half-gap"))
        cash = self.cash()
        if self.dt.gap_risk_limits:  # 스킬 위험 한도 그대로, 진입 시작 시각만 09:30 (사용자 결정)
            limits = replace(self._limits(), no_entries_before="09:30")
            try:
                qty = int(self.skill.size(plan, cash, limits, budget=self.ledger.equity()))
            except SkillError as e:
                return self._skip(sym, f"size 실패: {e}")
            if qty <= 0:
                why = getattr(self.skill, "refusal", None)
                return self._skip(sym, f"수량 0: {why}"[:300] if why else "수량 0")
            qty = min(qty, int(limits.max_loss_per_trade / risk))  # 스킬 계산과 별개로 1회 손실 한도 ÷ 손절 폭을 넘지 않게
            if qty <= 0:
                return self._skip(sym, f"1회 손실 한도 {M.usd(limits.max_loss_per_trade)} 로는 1주도 못 삼 (손절 폭 {M.usd(risk)})")
            why, _ = self._risk(sym, plan, qty, cash, limits)
            if why:
                return self._skip(sym, why)
        else:  # 스위치 꺼짐: 그때 단타 장부 현금 전부 (스킬 size·risk 안 거침)
            qty = int(cash * GAP_FEE_ROOM / limit)
            if qty <= 0:
                return self._skip(sym, f"현금 부족 ({M.usd(cash)})")
        if self.clock() - at > CANDIDATE_LATE:
            return self._skip(sym, "후보 처리 시간 초과")
        basis = {"bar": "09:30", "entryMode": "gap", "movePct": f"{sig['gap'] * 100:.2f}", "stopRule": "soxx-half-gap",
                 "target": "close", "refSymbol": GAP_REF, "refStop": str(level), "refSide": side,
                 "prevClose": f"{sig['prevClose']:.2f}", "macd": sig["macd"],
                 "riskLimits": self.dt.gap_risk_limits, **(extra or {})}
        # 정리·손절 감시 끝 = 마감 2분 전 (2026-12-20 사용자 결정, 백테스트 15:57~15:59 정리가 거의 같아 재시도 여유를 둠). 다른 진입 방식은 그대로 15:55
        self._enter(sym, qty, replace(plan, target=ZERO), replace(w, flat_by=w.close - GAP_FLAT_BEFORE_CLOSE), None, basis)

    def _tqqq_step(self, w: Window, side: int, prev: str | None) -> None:
        """gap_tqqq (모의 전용): 갭 날이면 든 TQQQ 를 먼저 판다 (그 현금으로 갭 거래, 새로 안 삼).
        갭 없는 날·TQQQ 없음이면 QQQ 신호를 보고 장부 현금 전부로 산다. 든 동안 온 신호는 무시 (보유 연장 없음)."""
        # shortcut: 갭 판단 자체가 실패한 날(늦게 깸·09:30 봉 없음·야후 일봉 지연)은 여기 안 옴 → 든 TQQQ 는 그대로 보유, 새로 안 삼
        held = [p for p in self.positions if (p.basis or {}).get("entryMode") == "tqqq"]
        if side:
            for p in held:
                try:
                    price = self.broker.flatten(p, "gapday")
                except (BrokerError, TossError) as e:
                    self._notify_error(e, f"{p.symbol} 청산 실패: ")
                    continue
                finally:
                    self.save()
                self._close(p, "gapday", price)
            return
        if held or self.unsettled():
            return
        try:
            sig = tqqq_signal(self._guarded(self.skill.gap_daily, TQQQ_REF), w.date)
        except (SkillError, ValueError) as e:
            return self._skip(TQQQ, f"TQQQ 반등: {e}")
        self.state["day"]["tqqq"] = {"prevRetPct": f"{sig['prevRet'] * 100:.2f}", "buy": sig["buy"], "prevDate": sig["prevDate"]}
        self.save()
        log.info("TQQQ 반등: QQQ 전날(%s) %+.2f%% · 200일 평균 %.2f → %s", sig["prevDate"], sig["prevRet"] * 100, sig["sma200"],
                 "매수" if sig["buy"] else "신호 없음")
        if prev and sig["prevDate"] != prev:
            return self._skip(TQQQ, f"TQQQ 반등: 야후 QQQ 일봉 마지막 {sig['prevDate']} ≠ 전 거래일 {prev}")
        if not sig["buy"]:
            return
        try:
            price = self.toss.price(TQQQ)
        except Exception as e:  # noqa: BLE001
            return self._skip(TQQQ, f"토스 현재가 조회 실패: {e}"[:300])
        limit = (price * (1 + self.dt.entry_slip_pct / 100)).quantize(CENT)
        qty = int(self.cash() * GAP_FEE_ROOM / limit)
        if qty <= 0:
            return self._skip(TQQQ, f"현금 부족 ({M.usd(self.cash())})")
        plan = ExitPlan(TQQQ, limit, ZERO, ZERO, ZERO, date=w.date, stop_rule="none")
        basis = {"bar": "09:30", "entryMode": "tqqq", "holdFrom": w.date, "target": "5d", "stopRule": "none",
                 "movePct": f"{sig['prevRet'] * 100:.2f}", "sma200": f"{sig['sma200']:.2f}"}
        # 정리 시각은 _new_day 가 5거래일째에 그날 15:58 로 바꾼다. 그 전까지는 손절·목표 없이 대기 (멀리 둔 값)
        self._enter(TQQQ, qty, plan, replace(w, flat_by=w.close + timedelta(days=30)), None, basis)
        for p in self.positions:  # 손절이 없으니 산 뒤로 가격 감시도 안 함 (토스 호출 아낌): 정리 시각까지 대기
            if (p.basis or {}).get("entryMode") == "tqqq":
                p.stop_until = p.opened
        self.save()

    def _regime_step(self, w: Window, prev: str | None) -> str | None:
        """gap_regime (모의 전용): 오늘 장 상태를 돌려주고 QQQ 를 맞춘다 (오르는 장이면 삼·아니면 팜). None = 모름 (QQQ 그대로, 거래 안 함)."""
        # shortcut: 09:31 을 놓친 날은 여기 안 옴 → QQQ 는 다음 거래일 09:31 에 맞춘다
        try:
            sig = regime_signal(self._gap_daily(REGIME_REF), w.date)
        except (SkillError, ValueError) as e:
            self._skip(REGIME_REF, f"장 상태: {e}"[:300])
            return None
        if prev and sig["prevDate"] != prev:
            self._skip(REGIME_REF, f"장 상태: 야후 QQQ 일봉 마지막 {sig['prevDate']} ≠ 전 거래일 {prev}")
            return None
        state = sig["state"]
        sold_all = True
        self.state["day"]["regime"] = {"state": state, "prevDate": sig["prevDate"]}
        self.save()
        log.info("장 상태: QQQ 전날(%s) 수정종가 %.2f · 50일 %.2f · 200일 %.2f → %s", sig["prevDate"], sig["close"], sig["sma50"],
                 sig["sma200"], REGIME_KO[state])
        held = [p for p in self.positions if (p.basis or {}).get("entryMode") == "regime"]
        if state != "up":
            for p in held:
                try:
                    price = self.broker.flatten(p, "regime")
                except (BrokerError, TossError) as e:
                    self._notify_error(e, f"{p.symbol} 청산 실패: ")
                    sold_all = False
                    continue
                finally:
                    self.save()
                self._close(p, "regime", price)
            return state if sold_all else None  # 못 팔았으면 갭 거래도 안 함
        if held or self.unsettled() or not self.ledger.can_enter() or self.state["day"].get("entry_blocked"):
            return state
        try:
            price = self.toss.price(REGIME_REF)
        except Exception as e:  # noqa: BLE001
            self._skip(REGIME_REF, f"토스 현재가 조회 실패: {e}"[:300])
            return state
        limit = (price * (1 + self.dt.entry_slip_pct / 100)).quantize(CENT)
        qty = int(self.cash() * GAP_FEE_ROOM / limit)
        if qty <= 0:
            self._skip(REGIME_REF, f"현금 부족 ({M.usd(self.cash())})")
            return state
        plan = ExitPlan(REGIME_REF, limit, ZERO, ZERO, ZERO, date=w.date, stop_rule="none")
        basis = {"bar": "09:30", "entryMode": "regime", "target": "regime", "stopRule": "none",
                 "close": f"{sig['close']:.2f}", "sma50": f"{sig['sma50']:.2f}", "sma200": f"{sig['sma200']:.2f}"}
        # 파는 건 장 상태가 바뀌는 날 위에서만: 정리 시각은 안 닿게 멀리 둔다
        self._enter(REGIME_REF, qty, plan, replace(w, flat_by=w.close + timedelta(days=3650)), None, basis)
        for p in self.positions:  # 손절이 없으니 가격 감시도 안 함 (토스 호출 아낌)
            if (p.basis or {}).get("entryMode") == "regime":
                p.stop_until = p.opened
        self.save()
        return state

    def _ref_exit(self, pos: Position) -> str | None:
        """SOXX 기준 포지션: 손절선을 넘었으면 "stop", 익절선(gap_orb 만)에 닿았으면 "target". 가격을 못 읽으면 None
        (다음 감시에 다시, 60초 넘으면 경고)."""
        try:
            ref = self.toss.price(pos.ref_symbol)
        except Exception as e:  # noqa: BLE001
            now = self.clock()
            since = self._ref_fail.setdefault(pos.ref_symbol, now)
            log.warning("%s 가격 조회 실패: %s", pos.ref_symbol, e)
            if now - since < timedelta(seconds=60):
                return None
            try:  # 기준 가격이 끊기면 든 종목 가격 × 환산 손절로 대신 지킨다
                return "stop" if self.toss.price(pos.symbol) <= pos.stop else None
            except Exception:  # noqa: BLE001
                return None
        self._ref_fail.pop(pos.ref_symbol, None)
        if (ref - Decimal(pos.ref_stop)) * pos.ref_side <= 0:
            log.info("%s 손절 판정: %s 현재가 %s, 손절선 %s (방향 %s)", pos.symbol, pos.ref_symbol, ref, pos.ref_stop, pos.ref_side)
            return "stop"
        target = (pos.basis or {}).get("refTarget")
        if target and (ref - Decimal(target)) * pos.ref_side >= 0:
            log.info("%s 익절 판정: %s 현재가 %s, 익절선 %s (방향 %s)", pos.symbol, pos.ref_symbol, ref, target, pos.ref_side)
            return "target"
        return None

    # ------------------------------------------------------------------ 마지막 1시간 진입 (entry_mode="lasthour")

    def _lasthour_step(self, now: datetime, w: Window) -> float:
        """15:00 (14:55 봉 마감) 에 하루 한 번만 고르고 산다. 결과와 상관없이 그날은 다시 안 본다."""
        day = self.state["day"]
        if not day.get("lasthour_done"):
            day["lasthour_done"] = True  # 먼저 적는다: 도중에 죽었다 켜져도 같은 날 두 번 사지 않게
            self.save()
            self._fast_w, self._scanning = w, True
            try:
                self._scan_lasthour(w, w.scan_start)
            finally:
                self._scanning = False
        return _secs(w.close + timedelta(minutes=1), self.clock())

    def _bars_with(self, names: list[str], j: int, bar_end: datetime) -> dict:
        """종목마다 오늘 5분봉 (야후, 병렬 8). 방금 끝난 봉 j 가 아직 없으면 봉 마감 뒤 25초 안에서 3초 간격으로 다시."""
        def get(sym):
            try:
                return self.skill.today_bars(sym)
            except SkillError as e:
                log.info("5분봉 실패 %s", e)
                return None

        def fetch(syms):
            with ThreadPoolExecutor(8) as ex:
                return dict(zip(syms, ex.map(get, syms)))
        got = self._guarded(fetch, names)
        for _ in range(RETEST_RETRY):
            late = [s for s, D in got.items() if D and j not in D]
            if not late or self.clock() + timedelta(seconds=3) - bar_end > RETEST_WAIT:
                break
            self.sleep(3)
            got.update(self._guarded(fetch, late))
        return got

    def _scan_lasthour(self, w: Window, bar_end: datetime) -> None:
        """감시 목록(스킬 scan daily, 거래대금 상위 60)과 QQQ 의 오늘 5분봉으로 lasthour_pick 하나를 골라 산다.
        백테스트(market-data analysis-lasthour-extend-2026-12-20)와 같게 그 하나가 걸러지면 그날은 거래 없음."""
        day = self.state["day"]
        self._scan = {"until": _iso(w.entry_end)}
        if self.unsettled() or not self.ledger.can_enter() or day.get("entry_blocked"):
            return self._set_watch(bar_end, "pending" if self.unsettled() else "paused")
        if len(day["entries"]) >= self.dt.max_trades_per_day:
            return self._set_watch(bar_end, "max_trades")
        wl = self._watchlist(w)[:WATCHLIST_MAX]
        if not wl:
            return self._set_watch(bar_end, "no_watchlist")
        t0 = time.monotonic()
        got = self._bars_with(list(dict.fromkeys(["QQQ", *wl])), LASTHOUR_SLOT, bar_end)
        self._scan["scanSec"] = round(time.monotonic() - t0, 1)
        pick = lasthour_pick({s: got[s] for s in wl if got.get(s)}, got.get("QQQ") or {})
        log.info("마지막 1시간: 5분봉 %d/%d종목 %.1f초 → %s", sum(1 for s in wl if got.get(s)), len(wl),
                 self._scan["scanSec"], pick[0] if pick else "신호 없음")
        if pick is None:
            return self._set_watch(bar_end, "no_signal")
        sym, sig = pick
        h = self._hit = Hit(sym, bar_end, Decimal(str(sig["close"])), Decimal(str(sig["high"])), Decimal(str(sig["low"])))
        if sym in self.blocked():
            self._skip(sym, J.HELD + " (이미 보유 중이라 진입 안 함)")
        else:
            self._try_lasthour(h, w, sig)
        self._set_watch(bar_end, None)

    def _try_lasthour(self, h: Hit, w: Window, sig: dict) -> None:
        """size → risk → 뉴스 → 주문 직전 재확인 → 지정가 매수. 손절 = 그날 저점(센트 내림), 목표 주문 없음,
        flat_by = 다음 거래일 개장 + 10초 (그때 시장가 매도). 손절 감시는 그날 15:55 까지 (_open 이 stop_until 에 적음)."""
        sym, p = h.symbol, self.params()
        limit = (h.close * (1 + self.dt.entry_slip_pct / 100)).quantize(CENT)
        stop = h.range_low.quantize(CENT, ROUND_FLOOR)
        risk = limit - stop
        nxt = next((s for s in self._sessions() if s.start > w.close), None)
        why = "종가 $5 미만" if h.close < 5 else \
            "손절 폭 너무 좁음 (진입가의 0.05% 미만)" if risk <= 0 or risk < limit * Decimal("0.0005") else \
            "다음 거래일 일정을 몰라 밤샘 보유 안 함" if nxt is None else None
        if why:
            return self._skip(sym, why)
        plan = ExitPlan(sym, limit, stop, limit + risk * LASTHOUR_PLAN_R, risk, date=w.date, stop_rule="day-low")
        cash, limits = self.cash(), self._limits()
        try:
            qty = int(self.skill.size(plan, cash, limits, budget=self.ledger.equity()))
        except SkillError as e:
            return self._skip(sym, f"size 실패: {e}")
        if qty <= 0:
            why = getattr(self.skill, "refusal", None)
            return self._skip(sym, f"수량 0: {why}"[:300] if why else "수량 0")
        why, _ = self._risk(sym, plan, qty, cash, limits)
        if why:
            return self._skip(sym, why)
        try:  # 실적·거래정지 꼬리표는 밤샘 보유 전에 거른다 (스킬 trader-entry/news 규칙, 백테스트엔 없음)
            news = self._guarded(self.skill.news, sym)
        except SkillError as e:
            self._news_skip(sym, "fail", f"뉴스 확인 실패 ({e})")
            return
        for it in news:
            tag = next((t for t in NEWS_BLOCK if t in (it.get("tags") or [])), None)
            if tag:
                self._news_skip(sym, tag, f"뉴스 {NEWS_BLOCK[tag]} 꼬리표 ({tag}: {it.get('title')})")
                return
        if self.clock() - h.bar_end > CANDIDATE_LATE:
            return self._skip(sym, "후보 처리 시간 초과")
        why = self._recheck(sym, plan, qty, h, None)
        if why:
            return self._skip(sym, f"주문 직전 재확인: {why}")
        basis = entry_basis(h, plan, None, p)
        basis["movePct"] = f"{sig['move'] * 100:.2f}"
        self._enter(sym, qty, replace(plan, target=ZERO), replace(w, flat_by=nxt.start + OPEN_SELL_DELAY), None, basis)

    def _set_watch(self, bar_end: datetime, note: str | None, items: list | None = None) -> None:
        """단타 탭 '감시 현황' (공개, 금액 없음): 마지막 확인 시각·봉, 못 본 이유(note), 종목별 남은 조건."""
        try:
            self.state["day"]["watch"] = {"at": _iso(self.clock()), "bar": to_ny(bar_end - BAR).strftime("%H:%M"),
                                          "note": note, "items": items or [], **self._scan}
            self.save()
        except Exception:  # noqa: BLE001 — 표시용이라 매매 루프로 나가지 않게
            log.exception("감시 현황 저장 실패")

    def _watch_status(self, w: Window, bar_end: datetime, symbols: list[str], note: str | None = None,
                      deadline: datetime | None = None) -> None:
        """진입 판단이 끝난 뒤(또는 보유 중 표시용으로)만 부른다. 실패해도 매매에는 영향 없음."""
        items, deadline = [], deadline or bar_end + WATCH_BUDGET
        try:
            mvx = self.params().get("min_volume_x")
            for sym in symbols[:WATCH_MAX]:
                if self.clock() > deadline:
                    break
                self._watch_due()  # 종목마다 1분봉을 받는 동안 든 포지션 확인이 밀리지 않게
                try:
                    items.append(watch_item(sym, self.toss.candles_1m(sym, since=w.open), w, bar_end, mvx))
                except TossError as e:  # 한도 초과·장애: 남은 종목은 이번 봉엔 안 본다 (주문용 호출 몫을 남김)
                    # shortcut: 429 재시도(Retry-After)는 toss._call 안이라 한 호출이 길어질 수 있음, 문제 되면 재시도 없는 조회로
                    log.info("감시 현황 %s 실패, 이번 봉 중단: %s", sym, e)
                    items.append({"symbol": sym, "error": "fetch"})
                    break
                except (KeyError, TypeError, ValueError, ArithmeticError) as e:
                    log.info("감시 현황 %s 실패: %s", sym, e)
                    items.append({"symbol": sym, "error": "fetch"})
            news = self.state["day"].get("news") or {}
            for it in items:
                if it["symbol"] in news:
                    it["news"] = news[it["symbol"]]
            self._set_watch(bar_end, note, items)
        except Exception:  # noqa: BLE001 — 표시용이라 매매를 막지 않게
            log.exception("감시 현황 계산 실패")

    def _skip(self, symbol: str, reason: str, vol_x: float | None = None) -> None:
        if not str(reason).startswith(J.HELD):  # 'skipped' 는 대시보드 공개본에 종목명째 나간다: 사용자 보유 종목은 journal 원본에만
            self.state["day"]["skipped"].append({"symbol": symbol, "reason": str(reason)[:300],
                                                 "at": _iso(self.clock())})
            self.save()
        h = self._hit if self._hit is not None and self._hit.symbol.upper() == symbol else None
        p = self.params()
        try:
            J.append(self.journal_path, J.candidate_row(
                date=self.state["day"]["date"], symbol=symbol,
                entry_time=to_ny(h.bar_end - BAR).strftime("%H:%M") if h else None,
                basis={**entry_basis(h, None, None, p), **({"volX": str(vol_x)} if vol_x is not None else {})} if h else None,
                reason=reason, params=p, paper=self.paper))
        except Exception:  # noqa: BLE001 — 기록 실패가 매매를 막지 않게
            log.exception("journal 기록 실패")

    def _skip_hit(self, h, reason: str) -> None:
        self._hit = h
        self._skip(h.symbol.upper(), reason)

    def _news_skip(self, symbol: str, code: str, reason: str) -> str:
        """뉴스로 건너뜀: 감시 현황에 꼬리표(earnings/halt/fail)만, 사유는 저널·건너뛴 후보에."""
        self.state["day"].setdefault("news", {})[symbol] = code
        self._skip(symbol, reason)
        return "next"

    def _record_entry(self, symbol: str, qty: int, plan, status: str) -> None:
        self.state["day"]["entries"].append({
            "symbol": symbol, "qty": int(qty), "max_loss": str(plan.risk_per_share * qty), "stop": str(plan.stop),
            "date": self.state["day"]["date"], "at": _iso(self.clock()), "status": status})
        self.save()

    def _try(self, h, w: Window) -> str:
        """후보 하나. "next" = 다음 후보로, "stop" = 이 봉은 끝."""
        sym = h.symbol.upper()
        self._hit = h
        p = self.params()
        limit = (h.close * (1 + self.dt.entry_slip_pct / 100)).quantize(CENT)
        try:  # trader-exit 는 실제 진입가(지정가)로: 위험 = 지정가 - 손절, 목표 = 지정가 + R x 위험
            plan = self.skill.exit_plan(h, p["stop"], p["target"], float(p["min_volume_x"]), entry=limit,
                                       rvol_days=self.dt.rvol_days if self.dt.volume_basis == "rvol" else 0)
        except SkillError as e:
            self._skip(sym, f"exit 실패: {e}")
            return "next"
        if plan is None:
            vx = getattr(self.skill, "rejected_volume_x", None)
            if vx is not None:  # 거래량에 걸린 후보도 배수를 남겨 '샀다면'으로 0·1.5·2 를 같은 기준으로 비교
                self._skip(sym, f"거래량 미달: {vx:.2f}배 < {float(p['min_volume_x']):g}배", vol_x=vx)
            else:
                self._skip(sym, getattr(self.skill, "rejected_reason", None) or "스킬 진입 조건 미달")
            return "next"
        try:  # 스킬 순서(exit→timemachine→budget)의 한 단계: 확인 못 한 채 사지 않는다 (뉴스 실패와 같은 규칙)
            verdict = self._guarded(self.skill.timemachine, plan)
        except SkillError as e:
            self._skip(sym, f"timemachine 실패: {e}"[:300])
            return "next"
        limits = self._limits()
        cash = self.cash()
        try:
            # 스킬 정의대로 budget = 장부 전체(비중 75%·현금 여유 10%의 기준), cash = 든 포지션을 뺀 현금(상한)
            qty = int(self.skill.size(plan, cash, limits, budget=self.ledger.equity()))
        except SkillError as e:
            self._skip(sym, f"size 실패: {e}")
            return "next"
        if qty <= 0:
            why = getattr(self.skill, "refusal", None)
            self._skip(sym, f"수량 0: {why}"[:300] if why else "수량 0")
            return "next"
        entries = self.state["day"]["entries"]
        why, _ = self._risk(sym, plan, qty, cash, limits)
        if why:
            self._skip(sym, why)
            return "next"
        why, toss = self._toss_breakout(h, w)
        if why:
            log.info("%s 토스 재확인 실패: %s", sym, why)
            self._skip(sym, why)
            return "next"
        try:  # 최근 24시간 야후 헤드라인 (SEC 안 씀). 못 받으면 확인 못 한 채 사지 않는다
            news = self._guarded(self.skill.news, sym)
        except SkillError as e:
            log.info("%s 뉴스 확인 실패: %s", sym, e)
            return self._news_skip(sym, "fail", f"뉴스 확인 실패 ({e})")
        for it in news:
            tag = next((t for t in NEWS_BLOCK if t in (it.get("tags") or [])), None)
            if tag:
                log.info("%s 뉴스 %s: %s", sym, tag, it.get("title"))
                return self._news_skip(sym, tag, f"뉴스 {NEWS_BLOCK[tag]} 꼬리표 ({tag}: {it.get('title')})")
        self.state["day"].get("news", {}).pop(sym, None)  # 앞 봉의 실패·꼬리표가 감시 현황에 남지 않게
        if self.gate is not None:
            try:  # 의견 준비가 실패해도 매수는 그대로
                facts = {"breakout_time_ny": to_ny(h.bar_end).strftime("%H:%M"),
                         "pct_over_opening_high": str(((h.close / h.range_high - 1) * 100).quantize(CENT)),
                         "volume_x": None if plan.volume_x is None else str(plan.volume_x),
                         "stop_rule": p["stop"], "target": p["target"],
                         "timemachine": (str(verdict or "").splitlines() or [""])[0][:300],
                         "news": [{"title": str(it.get("title") or "")[:200], "tags": it.get("tags")} for it in news[:8]]}
                self.gate.review(self.state["day"]["date"], sym, facts)  # 기다리지 않음: 의견만 기록
            except Exception:  # noqa: BLE001
                log.exception("%s AI 토론 준비 실패", sym)
        reason = None
        if self.ai.available:
            ctx = {"symbol": sym, "bar_end": _iso(h.bar_end), "bar_close": str(h.close),
                   "opening_range": {"high": str(h.range_high), "low": str(h.range_low)},
                   "plan": {"entry": str(plan.entry), "stop": str(plan.stop), "target": str(plan.target),
                            "risk_per_share": str(plan.risk_per_share), "qty": qty,
                            "max_loss": str(plan.risk_per_share * qty)},
                   "timemachine": verdict, "news": json.dumps(news, ensure_ascii=False)[:4000], "params": p,
                   "today": {"entries": len(entries), "equity": str(self.ledger.equity())}}
            d = self._guarded(self.ai.decide, ctx)
            self._check_ai()
            if not d.go:
                self._skip(sym, f"AI: {d.reason}")
                if not str(d.reason).startswith("AI 응답 없음"):
                    self._send(M.skip_msg(sym, d.reason))
                elif self._ai_fail_bar != h.bar_end:  # AI 가 안 될 때는 봉마다 한 번만
                    self._ai_fail_bar = h.bar_end
                    self._send(M.skip_msg(sym, d.reason))
                return "next"
            reason = d.reason
        try:  # 기록용: 실패해도 진입은 그대로
            basis = entry_basis(h, plan, toss, p)
            basis["odds"] = str(verdict).splitlines()[0][:200] if verdict else None
        except Exception:  # noqa: BLE001
            log.exception("진입 근거 계산 실패")
            basis = None
        now = self.clock()  # 토스 재확인·뉴스·AI 가 오래 걸렸으면 늦은 진입이 되지 않게 다시 본다
        if now >= w.entry_end or now - h.bar_end > CANDIDATE_LATE:
            self._skip(sym, "후보 처리 시간 초과")
            return "stop"
        why = self._recheck(sym, plan, qty, h, toss)
        if why:
            log.info("%s 주문 직전 재확인 실패: %s", sym, why)
            self._skip(sym, f"주문 직전 재확인: {why}")
            return "next"
        return self._enter(sym, qty, plan, w, reason, basis)

    def _risk(self, sym: str, plan, qty: int, cash: Decimal, limits) -> tuple[str | None, Decimal | None]:
        """스킬 risk. (건너뛸 이유 또는 None, 토스 현재가 또는 None)."""
        # 스킬 risk 가 계좌 전체(현금 + 든 포지션)로 종목 비중·현금 여유를 재도록 지금 보유도 같이 넘긴다
        held = [{"symbol": p.symbol, "qty": p.qty - p.exit_qty, "entry": p.entry, "date": _date(p)}
                for p in self.positions if p.qty > p.exit_qty]
        prices = {p.symbol: Decimal(p.last) for p in self.positions if p.last}
        price = None
        try:
            price = prices[sym] = self.toss.price(sym)
        except Exception:  # noqa: BLE001 — 없으면 계획가로 잰다
            pass
        try:
            self.skill.write_state(self.state["day"]["entries"], held, cash, prices)
            ok, reasons = self.skill.risk_check(plan, qty, limits)
        except SkillError as e:
            return f"risk 실패: {e}", price
        if not ok:
            log.info("%s risk BLOCK: %s", sym, reasons)
            return "risk BLOCK: " + "; ".join(reasons), price
        return None, price

    def _recheck(self, sym: str, plan, qty: int, h, toss) -> str | None:
        """주문 직전: 뉴스·AI 를 기다리는 동안 바뀐 것. 감시가 다른 포지션을 손실로 닫아 진입이 멈췄는지, 스킬 risk 를
        지금 현금·보유·현재가로 다시, 토스 현재가가 손절 위이고 레인지 고가 위(돌파 유지)인지. 건너뛸 이유 또는 None."""
        if self.unsettled() or not self.ledger.can_enter() or self.state["day"].get("entry_blocked"):
            return "진입 멈춤 (손실 한도 또는 정리 안 된 주문)"
        why, price = self._risk(sym, plan, qty, self.cash(), self._limits())
        if why:
            return why
        if price is None:
            return "토스 현재가 조회 실패"
        if price <= plan.stop:
            return f"현재가 {price} ≤ 손절 {plan.stop}"
        if self.lasthour_on():  # 마지막 1시간은 돌파 진입이 아니다
            return None
        range_high = toss[0] if toss else h.range_high
        if price <= range_high:
            return f"돌파 깨짐: 현재가 {price} ≤ 레인지 고가 {range_high}"
        return None

    def _toss_breakout(self, h, w: Window) -> tuple[str | None, tuple[Decimal, Decimal] | None]:
        """야후로 잡은 돌파를 토스 정규장 1분봉으로 다시 본다. (None, (토스 레인지 고가, 5분 종가)) = 확인,
        아니면 (건너뛸 이유, None).
        거래 없는 분은 봉이 없으니 있는 봉으로 고가·종가를 낸다. 창에 봉이 하나도 없거나 오류면 사지 않는다."""
        or_end = w.open + timedelta(minutes=15)
        try:
            rng, five = [], []
            for c in self.toss.candles_1m(h.symbol.upper(), since=w.open):
                t = _t(c["timestamp"])
                if w.open <= t < or_end:
                    rng.append(Decimal(c["highPrice"]))
                if h.bar_end - BAR <= t < h.bar_end:
                    five.append((t, Decimal(c["closePrice"])))
            if not rng or not five:
                return "토스 1분봉 빠짐", None
            range_high = max(rng)
            close5 = max(five)[1]
        except (TossError, KeyError, TypeError, ValueError, ArithmeticError) as e:
            return f"토스 1분봉 실패: {e}"[:300], None
        if close5 <= range_high:
            return f"토스 돌파 아님: 5분 종가 {close5} ≤ 레인지 고가 {range_high}", None
        if abs(close5 - h.close) / h.close > TOSS_YAHOO_GAP:
            return f"토스·야후 가격 차이: 토스 {close5} · 야후 {h.close}", None
        return None, (range_high, close5)

    def _enter(self, sym: str, qty: int, plan, w: Window, reason: str | None, basis: dict | None = None) -> str:
        n = len(self.state["day"]["entries"]) + 1
        date = self.state["day"]["date"]
        before = self._held_qty(sym)  # 주문 상태를 모를 때 보유 증가분으로 확인
        # 진입 대기(최대 2분) 중에 프로세스가 죽어도 재시작 때 찾도록 주문 전에 적어 둔다. 결과를 알면 지운다.
        self.state["pending_entry"] = {"cid": client_id(date, sym, n, "buy"), "symbol": sym, "n": n, "date": date,
                                       "qty": int(qty), "limit": str(plan.entry), "stop": str(plan.stop),
                                       "target": str(plan.target), "flat_by": _iso(w.flat_by), "before": before,
                                       "at": _iso(self.clock()), "basis": basis}
        self.save()
        threading.Thread(target=self._book_note, args=(sym, qty, plan, n, date), daemon=True).start()  # 429 대기가 주문을 밀지 않게
        out = self._enter_order(sym, qty, plan, w, reason, n, date, before, basis)
        if out != "pending":
            self.state["pending_entry"] = None  # 예외·"pending" 이면 남겨 둔다: 다음 감시(_settle_pending)가 토스에서 찾는다
        self.save()
        return "stop" if out == "pending" else out

    def _book_note(self, sym: str, qty: int, plan, n: int, date: str) -> None:
        """진입 주문 직전 1호가·잔량을 state/daytrade/book.jsonl 에 덧붙임 (백테스트 체결 가정 점검용). 실패해도 매매엔 영향 없음."""
        try:
            bk = self.toss.orderbook(sym)
            ask, bid = (bk.get("asks") or [{}])[0], (bk.get("bids") or [{}])[0]
            row = {"at": _iso(self.clock()), "date": date, "n": n, "symbol": sym, "qty": int(qty), "limit": str(plan.entry),
                   "client_id": client_id(date, sym, n, "buy"), "ask": ask.get("price"), "ask_vol": ask.get("volume"), "bid": bid.get("price"), "bid_vol": bid.get("volume")}
            with open(self.journal_path.with_name("book.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as e:  # shortcut: 호가 기록은 덤, 어떤 오류도 삼킴
            log.debug("호가 기록 실패 %s: %s", sym, e)

    def _enter_order(self, sym: str, qty: int, plan, w: Window, reason: str | None, n: int, date: str,
                     before: int | None, basis: dict | None = None) -> str:
        pos = None
        ambiguous: TossError | None = None
        for attempt in range(ENTER_TRIES):
            try:
                pos = self._guarded(self.broker.enter, sym, qty, plan.entry, self.dt.entry_timeout_sec, date, n)
                break
            except BrokerError as e:
                self._record_entry(sym, qty, plan, "unknown")
                if not e.order_id:
                    self._notify_error(e, f"{sym} 진입 확인 실패: ")
                    return "stop"
                self.state["entry_watch"] = {"order_id": e.order_id, "symbol": sym, "n": n, "date": date,
                                             "stop": str(plan.stop), "target": str(plan.target),
                                             "flat_by": _iso(w.flat_by), "qty_known": 0, "amount_known": "0",
                                             "adopted": False, "basis": basis}
                self.state["pending_entry"] = None
                self.save()
                self._send(Message(f"[단타] {sym} 진입 주문 확인 실패 — 체결분을 계속 확인합니다", [str(e)[:200]], "warn"))
                self._watch_entry_order()
                return "stop"
            except TossError as e:
                if attempt == 0 and _definite_reject(e):  # 첫 시도의 확정 거절만 '안 들어감'으로 본다
                    self._skip(sym, f"토스 거절: {e}")
                    self._send(Message(f"[단타] 토스 주문 거절 {sym} — 다음 후보", [str(e)[:200]], "warn"))
                    return "next"
                ambiguous = e
                log.warning("%s 진입 주문 오류 (%d/%d): %s", sym, attempt + 1, ENTER_TRIES, e)
                if _definite_reject(e):  # 재시도에서 거절: 앞 시도가 접수됐을 수 있다
                    break
            except Exception as e:  # noqa: BLE001 — 예상 못 한 오류: 접수됐을 수 있으니 토스에서 찾는다
                log.exception("%s 진입 주문 중 오류", sym)
                ambiguous = e
                break
        if pos is None and ambiguous is not None:
            self._record_entry(sym, qty, plan, "unknown")  # 접수됐을 수도 있으니 거래 수에 넣는다
            self._skip(sym, f"주문 상태 모름: {ambiguous}")
            return "stop" if self._resolve_ambiguous(sym, plan, w.flat_by, n, date, before, ambiguous, qty, basis) else "pending"
        self._record_entry(sym, qty, plan, "filled" if pos else "unfilled")
        if pos is None:
            self._skip(sym, "미체결 취소")
            return "stop"
        self.state["pending_entry"] = None
        info = getattr(self.broker, "last_entry_info", None)  # 모의 실험실: 호가 기준 체결 정보 (대기 초·첫 매도 호가·체결 수량)
        if info:
            basis = {**(basis or {}), "paperFill": info}
        pos = self._arm(self._open(replace(pos, stop=plan.stop, target=plan.target, basis=basis), w.flat_by))
        self._send(M.entry_msg(sym, pos.qty, pos.entry, plan.stop, plan.target,
                               (pos.entry - plan.stop) * pos.qty, reason, self.paper, basis))
        return "next"  # 같은 봉의 다음 후보도 스킬 risk 를 거쳐 들어갈 수 있다 (동시 보유 제한 없음)

    def _held_qty(self, sym: str) -> int | None:
        try:
            h = self.toss.holding(sym)
        except Exception as e:  # noqa: BLE001
            log.warning("%s 보유 조회 실패: %s", sym, e)
            return None
        return int(h.qty) if h else 0

    @staticmethod
    def _same_order(r: dict, side: str, qty, price) -> bool:
        if str(r.get("side") or "").upper() != side or str(r.get("orderType") or "LIMIT").upper() != "LIMIT":
            return False
        try:
            return Decimal(str(r.get("quantity"))) == Decimal(qty) and Decimal(str(r.get("price"))) == Decimal(price)
        except ArithmeticError:
            return False

    def _block_today(self, date: str) -> None:
        day = self.state.get("day")
        if day and day.get("date") == date:
            day["entry_blocked"] = True
        self.save()

    def _resolve_ambiguous(self, sym: str, plan, flat_by: datetime, n: int, date: str, before: int | None,
                           err, qty: int, basis: dict | None = None) -> bool:
        """접수 여부를 모르는 매수: 미체결 목록(clientOrderId) → 보유 증가분 순으로 찾는다. 못 찾으면 알림 + 오늘 진입 중단.
        False = 토스 조회가 안 돼 아직 모름 (pending_entry 를 남겨 다음 감시에서 다시)."""
        cid = client_id(date, sym, n, "buy")
        lookup_failed = False
        try:
            rows = self.toss.open_orders(sym)
        except Exception as e:  # noqa: BLE001
            log.warning("%s 미체결 조회 실패: %s", sym, e)
            rows, lookup_failed = [], True
        oid = next((str(r.get("orderId")) for r in rows if r.get("clientOrderId") == cid and r.get("orderId")), None)
        if oid is None:  # 목록에 clientOrderId 가 없으면: 같은 종목·수량·지정가의 열린 매수
            oid = next((str(r["orderId"]) for r in rows if r.get("orderId") and self._same_order(r, "BUY", qty, plan.entry)),
                       None)
        if oid:
            self.state["entry_watch"] = {"order_id": oid, "symbol": sym, "n": n, "date": date,
                                         "stop": str(plan.stop), "target": str(plan.target),
                                         "flat_by": _iso(flat_by), "qty_known": 0, "amount_known": "0",
                                         "adopted": False, "basis": basis}
            self.state["pending_entry"] = None
            self.save()
            self._send(Message(f"[단타] {sym} 매수 주문 확인 ({oid}) — 체결분을 계속 확인합니다", [str(err)[:200]], "warn"))
            self._watch_entry_order()
            return True
        after = self._held_qty(sym)
        if before is not None and after is not None and after > before:
            new = after - before
            self.state["pending_entry"] = None
            self._arm(self._open(Position(sym, new, plan.entry, plan.stop, plan.target, None, _iso(self.clock()), None,
                                          n, date=date, basis=basis), flat_by))
            lines = [f"주문 응답은 못 받음 ({str(err)[:150]})", f"진입가는 지정가 {M.usd(plan.entry)} 로 가정",
                     f"손절 {M.usd(plan.stop)} · 목표 {M.usd(plan.target)}"]
            if lookup_failed:  # 남은 매수 주문을 못 봤다: 더 체결될 수 있으니 오늘은 더 안 들어간다
                self._block_today(date)
                lines += ["매수 주문이 아직 남아 있을 수 있음, 토스 앱 확인", "오늘은 더 진입하지 않습니다."]
            self._send(Message(f"[단타] {sym} 보유 {new}주 확인 — 단타 포지션으로 감시합니다", lines, "warn"))
            return True
        if after is None or lookup_failed:  # 샀을 수도 있다: '없음' 으로 닫으면 손절 없이 남는다
            self._notify_error(err if isinstance(err, Exception) else TossError(0, "lookup", str(err)),
                               f"{sym} 매수 주문이 어떻게 됐는지 토스에서 아직 못 봤습니다 (토스 앱에서도 확인): ")
            return False
        self.state["pending_entry"] = None
        self._block_today(date)
        self._send(Message(f"[단타] 매수 주문 확인 불가 {sym}: 토스 앱 확인",
                           [str(err)[:200], "오늘은 더 진입하지 않습니다."], "error"))
        return True

    def _open(self, pos: Position, flat_by: datetime) -> Position:
        pos.flat_by = _iso(flat_by)
        su = pos.stop_until or (self.state.get("day") or {}).get("flat_by")  # 그날 15:55
        pos.stop_until = su if su and _t(su) <= flat_by else pos.flat_by  # 늦게 들인 체결: 매도 시각을 넘기지 않게
        b = pos.basis or {}
        if b.get("entryMode") in ("gap", "orb"):  # 갭 따라가기·첫 60분 돌파는 15:58 정리까지 손절 감시 (그날 15:55 가 아니라)
            pos.stop_until = pos.flat_by
        if b.get("refSymbol"):  # 갭 따라가기: SOXX 손절선 (basis 가 없는 재확인 경로면 stop 의 3배 환산값으로 판다)
            pos.ref_symbol, pos.ref_stop, pos.ref_side = b["refSymbol"], b["refStop"], int(b["refSide"])
        self.positions.append(pos)
        self.save()
        self.awake(True)
        return pos

    def _swap(self, old: Position, new: Position) -> Position:
        """broker 가 돌려준 새 Position 으로 목록의 그 자리를 바꾼다."""
        self.positions = [new if p is old else p for p in self.positions]
        return new

    def _arm(self, pos: Position) -> Position:
        """목표 지정가 매도. 네트워크 오류는 같은 -tp ID 로 재시도(토스 중복 제거), 그래도 모르면 미체결 목록에서 찾는다.
        끝내 없으면 목표 주문 없이 둔다: 가격 감시가 목표가에서 팔고, flatten 도 묶인 수량이 없다.
        목록에 들어 있는 (바뀐) Position 을 돌려준다. 목표가 0 (마지막 1시간 진입)이면 아무 주문도 안 건다: 손절은 봇 감시가
        15:55 까지만 한다 (토스 조건주문은 만료가 날짜 단위라 밤샘·시간외에 발동할 수 있어 백테스트와 달라짐)."""
        if pos.target <= 0:
            return pos
        err: Exception | None = None
        for attempt in range(ENTER_TRIES):
            try:
                pos = self._swap(pos, self.broker.arm_target(pos))
                self.save()
                if pos.target_order_id and not pos.oco_id and hasattr(self.toss, "place_oco"):
                    self._send(Message(f"[단타] {pos.symbol} 증권사 손절을 못 걸었습니다 (토스 거절)",
                                       ["목표 주문만 걸림. 손절은 봇이 켜져 있는 동안만 됩니다."], "warn"))
                return pos
            except TossError as e:
                err = e
                log.warning("%s 목표 주문 오류 (%d/%d): %s", pos.symbol, attempt + 1, ENTER_TRIES, e)
                if _definite_reject(e):
                    break
            except Exception as e:  # noqa: BLE001
                err = e
                break
        if not (isinstance(err, TossError) and _definite_reject(err)):
            pos.oco_id = self.broker.find_oco(pos)
            if pos.oco_id:
                self.save()
                return pos
            oid = self._find_target(pos)
            if oid:
                pos.target_order_id = oid
                self.save()
                return pos
        self.save()
        self._notify_error(err, f"{pos.symbol} 목표 주문 실패 (가격 감시로 대신): ")
        return pos

    def _find_target(self, pos: Position) -> str | None:
        cid = client_id(pos.date or pos.opened[:10], pos.symbol, pos.n, "tp")
        try:
            rows = self.toss.open_orders(pos.symbol)
        except Exception as e:  # noqa: BLE001
            log.warning("%s 미체결 조회 실패: %s", pos.symbol, e)
            return None
        want_qty = pos.qty - pos.exit_qty
        for r in rows:
            if str(r.get("side") or "").upper() != "SELL" or not r.get("orderId"):
                continue
            if r.get("clientOrderId") == cid:
                return str(r["orderId"])
            if self._same_order(r, "SELL", want_qty, pos.target):
                return str(r["orderId"])
        return None

    # ------------------------------------------------------------------ 감시

    def _watch_due(self) -> None:
        """스캔·후보 처리 중간에: 마지막 감시에서 watch_sec 이 지났으면 든 포지션을 한 번 확인."""
        if self.positions and (self._watched_at is None
                               or (self.clock() - self._watched_at).total_seconds() >= self.dt.watch_sec):
            self._stage(self._watch)

    def _guarded(self, fn, *args):
        """fn(*args) 를 부르되, 든 포지션이 있으면 작업 스레드에서 돌리고 끝날 때까지 이 스레드가 watch_sec 마다
        포지션만 감시한다 (손절·목표·청산 시각). fn 은 엔진 상태를 바꾸지 않는 외부 호출만 넘긴다: 매도·상태 저장은
        이 스레드 하나만 하니 같은 포지션을 두 번 팔거나 상태 파일이 꼬이지 않는다. 진입 대기 중 미확인 진입
        정리(_settle_pending)는 돌리지 않는다 (그 주문이 지금 작업 스레드에서 진행 중)."""
        if not self.positions:
            return fn(*args)
        out: dict = {}

        def run():
            try:
                out["v"] = fn(*args)
            except BaseException as e:  # noqa: BLE001 — 호출한 쪽에서 그대로 다시 던진다
                out["e"] = e

        t = threading.Thread(target=run, name="dt-slow", daemon=True)
        t.start()
        while t.is_alive():
            t.join(self._guard_poll)
            if t.is_alive():
                self._stage(self._watch_positions)
        if "e" in out:
            raise out["e"]
        return out.get("v")

    def _watch(self) -> None:
        self._watched_at = self.clock()
        if self.state.get("pending_entry"):
            self._settle_pending()
        if self.state.get("entry_watch"):
            self._watch_entry_order()
        self._watch_positions()

    def _watch_positions(self) -> None:
        self._watched_at = self.clock()
        for pos in list(self.positions):  # 한 종목의 오류가 다른 종목 감시를 막지 않게
            try:
                self._watch_pos(pos)
            except Exception as e:  # noqa: BLE001
                log.exception("%s 감시 실패", pos.symbol)
                self._notify_error(e, f"{pos.symbol} 감시 실패: ")
        self._outage_note()

    def _outage_note(self) -> None:
        now = self.clock()
        live = [p for p in self.positions if not self._quiet(p, now)]  # 밤샘 대기는 가격을 안 읽으니 남은 실패 기록으로 판정하지 않음
        if not live:  # 감시할 게 없으면 '감시 정상' 이라 하지 않고 조용히 리셋
            self._outage = Outage()
            return
        syms = {p.symbol for p in live} | {p.ref_symbol for p in live if p.ref_symbol}
        bad = sorted(s for s in {*self._ref_fail, *getattr(self.broker, "_fail_since", {})} if s in syms)
        ev = self._outage.update(bool(bad), now)
        if ev and ev[0] == "long":
            self._send(Message("[단타] ⚠️ 토스 가격 1분 넘게 실패", [
                f"{ev[1].astimezone(KST):%H:%M:%S} 부터 {', '.join(bad)} 가격을 못 받음 — 손절·정리 주문도 못 나갈 수 있음, 토스 앱에서 직접 매도 검토"], "warn"))
        elif ev:
            self._send(Message("[단타] ✅ 가격 복구", [f"{ev[1].astimezone(KST):%H:%M:%S} 오류 → {now.astimezone(KST):%H:%M:%S} 복구, 감시 정상"], "success"))

    def _watch_pos(self, pos: Position) -> None:
        flat_by = _t(pos.flat_by)
        if (pos.basis or {}).get("entryMode") == "tqqq" and self.clock() >= flat_by + GAP_FLAT_BEFORE_CLOSE:
            # 5일째 15:58 을 놓쳤다 (꺼져 있다 장 마감 뒤 켜짐): 시간외 가격으로 팔지 않고 다음 거래일 시가에
            nxt = next((s for s in self._sessions() if s.start > self.clock()), None)
            if nxt:
                pos.flat_by = _iso(nxt.start + OPEN_SELL_DELAY)
                self.save()
                return
        if self._quiet(pos, self.clock()):  # 밤샘 대기: 가격도 안 읽는다 (시간외 가격으로 팔지 않게)
            return
        self._relook_target(pos, flat_by)
        why = ("stop" if pos.exit_order_id else self._ref_exit(pos)) if pos.ref_symbol and self.clock() < flat_by else None
        if why:
            try:
                price = self.broker.flatten(pos, why)
            except (BrokerError, TossError) as e:
                self._notify_error(e, f"{pos.symbol} 청산 실패: ")
                return
            finally:
                self.save()  # flatten 은 pos 를 제자리에서 바꾼다
            return self._close(pos, why, price)
        self.broker.last_price, self.broker.stale = None, False  # 앞 종목 가격·상태가 섞이지 않게
        try:
            res = self.broker.check(pos, flat_by)
        except (BrokerError, TossError) as e:
            self._notify_error(e, f"{pos.symbol} 청산 실패: ")
            return
        finally:
            seen = getattr(self.broker, "last_price", None)
            if seen is not None:  # 보유 중 본 최저·최고가 (journal MAE·MFE)
                pos.lo = str(min(seen, Decimal(pos.lo))) if pos.lo else str(seen)
                pos.hi = str(max(seen, Decimal(pos.hi))) if pos.hi else str(seen)
                pos.last, pos.last_at = str(seen), getattr(self.broker, "last_at", None)
            self.save()  # check/flatten 은 pos 를 제자리에서 바꾼다 — 어떤 예외든 저장
        if res:
            self._close(pos, *res)

    def _relook_target(self, pos: Position, flat_by: datetime) -> None:
        """목표 주문 ID 가 없는 실거래 포지션: 1분에 한 번 미체결 목록에서 이 포지션의 목표 주문을 다시 찾는다
        (접수됐는데 응답을 못 받은 주문이 수량을 묶어 손절을 막지 않게)."""
        now = self.clock()
        if self.paper or pos.oco_id or pos.target_order_id or pos.exit_order_id or now >= flat_by or pos.target <= 0:
            return
        last = self._tp_lookup_at.get(pos.symbol)
        if last and now - last < TARGET_LOOKUP_EVERY:
            return
        self._tp_lookup_at[pos.symbol] = now
        pos.oco_id = self.broker.find_oco(pos)
        if pos.oco_id:
            self.save()
            log.warning("%s 조건주문 %s 를 미체결 목록에서 찾아 다시 연결", pos.symbol, pos.oco_id)
            return
        oid = self._find_target(pos)
        if oid:
            pos.target_order_id = oid
            self.save()
            log.warning("%s 목표 주문 %s 를 미체결 목록에서 찾아 다시 연결", pos.symbol, oid)

    def _settle_pending(self) -> None:
        """결과를 모르는 진입(주문 대기 중 프로세스가 죽음): 미체결 목록(clientOrderId) → 보유 증가분 순으로 찾아
        감시에 들이거나, 못 찾으면 알림 + 그날 진입 중단."""
        pe = self.state["pending_entry"]
        sym, date = pe["symbol"], pe["date"]
        ew = self.state.get("entry_watch")
        if any(p.symbol == sym and _date(p) == date for p in self.positions) \
                or (ew and ew.get("symbol") == sym and ew.get("date") == date):
            self.state["pending_entry"] = None  # 결과는 이미 상태에 있다 (지우기 직전에 멈췄던 것)
            self.save()
            return
        day = self.state.get("day")
        if day and day.get("date") == date and len(day.get("entries") or []) < int(pe["n"]):
            # 같은 n 을 다시 쓰면 같은 주문 ID 라 토스가 옛 주문을 돌려준다 → 거래 수에 넣어 둔다
            day["entries"].append({"symbol": sym, "qty": int(pe["qty"]),
                                   "max_loss": str((Decimal(pe["limit"]) - Decimal(pe["stop"])) * int(pe["qty"])),
                                   "stop": pe["stop"], "date": date, "at": pe.get("at") or _iso(self.clock()),
                                   "status": "unknown"})
        if self.paper:
            self.state["pending_entry"] = None
            self.save()
            self._send(Message(f"[단타] {sym} 모의 진입 결과를 모름 (진입 중 멈춤) — 버립니다", [], "warn"))
            return
        if not pe.get("told"):  # 조회가 될 때까지 되풀이되니 알림은 한 번
            pe["told"] = True
            self._send(Message(f"[단타] {sym} 진입 주문 결과를 모름 — 토스에서 찾습니다",
                               [f"주문 ID {pe['cid']} · {pe['qty']}주 지정가 {M.usd(pe['limit'])}"], "warn"))
        self.save()
        plan = SimpleNamespace(entry=Decimal(pe["limit"]), stop=Decimal(pe["stop"]), target=Decimal(pe["target"]))
        if self._resolve_ambiguous(sym, plan, _t(pe["flat_by"]), int(pe["n"]), date, pe.get("before"),
                                   "진입 주문 응답을 못 받음", int(pe["qty"]), pe.get("basis")):
            self.state["pending_entry"] = None
            self.save()

    def _watch_entry_order(self) -> None:
        """확정 못 한 진입 주문: 체결분을 포지션으로 들이고, 열려 있으면 취소, 닫히면 목표 주문."""
        ew = self.state["entry_watch"]
        try:
            od = self.toss.get_order(ew["order_id"])
        except Exception as e:  # noqa: BLE001
            self._notify_error(e, f"{ew['symbol']} 진입 주문 조회 실패: ")
            return
        filled, amount = _fill(od)
        new = filled - int(ew["qty_known"])
        if new > 0:
            add = amount - Decimal(ew["amount_known"])
            fee = _fees(od) - Decimal(ew.get("fees_known") or "0")
            adopted_before = bool(ew.get("adopted"))
            ew["qty_known"], ew["amount_known"], ew["adopted"] = filled, str(amount), True
            ew["fees_known"] = str(_fees(od))
            self.save()  # 알림·포지션 생성 전에 반영: 도중에 죽어도 같은 체결을 두 번 들이지 않게
            pos = self._by_entry(ew["order_id"])
            if pos:
                total = pos.qty + new
                pos.entry = (pos.entry * pos.qty + add) / total
                pos.qty = total
                pos.fees += fee
                self.save()
            else:
                n = ew["n"] + (EXTRA_N if adopted_before else 0)
                pos = Position(ew["symbol"], new, add / new, Decimal(ew["stop"]), Decimal(ew["target"]), None,
                               _iso(self.clock()), ew["order_id"], n, date=ew["date"], fees=fee, basis=ew.get("basis"))
                self._open(pos, _t(ew["flat_by"]))
                self._send(Message(f"[단타] {pos.symbol} 체결 {new}주 확인 — 감시 시작",
                                   [f"@ {M.usd(pos.entry)} · 손절 {M.usd(pos.stop)} · 목표 {M.usd(pos.target)}"], "warn"))
        if od.get("status") in OPEN_STATUSES:
            try:
                self.toss.cancel_order(ew["order_id"])
            except Exception as e:  # noqa: BLE001 — 다음 확인 때 다시
                log.warning("진입 주문 %s 취소 실패: %s", ew["order_id"], e)
            return
        self.state["entry_watch"] = None
        self.save()
        pos = self._by_entry(ew["order_id"])
        if pos and pos.target_order_id is None and pos.oco_id is None and pos.exit_qty == 0 and pos.exit_order_id is None \
                and self.clock() < _t(pos.flat_by):
            self._arm(pos)

    def _by_entry(self, order_id: str) -> Position | None:
        return next((p for p in self.positions if p.entry_order_id == order_id), None)

    def _close(self, pos: Position, reason: str, price: Decimal) -> None:
        price = Decimal(str(price))
        if reason == "flat" and pos.stop_until and _t(pos.stop_until) < _t(pos.flat_by) and (pos.basis or {}).get("entryMode") not in ("tqqq", "regime"):
            reason = "open"  # 밤샘 보유를 다음 거래일 시가에 판 것
        gross = (price - pos.entry) * pos.qty
        if self.paper:  # 모의: 매수·매도 금액에 paper_fee_pct(한쪽 %) 씩
            fees = (pos.entry + price) * pos.qty * Decimal(str(self.dt.paper_fee_pct)) / 100
        else:  # 실거래: 토스 체결의 수수료+세금 (매수·매도 모두)
            fees = pos.fees
        fees = fees.quantize(CENT)
        pnl = (gross - fees).quantize(CENT)
        trade = {"date": pos.date or self.state["day"]["date"], "symbol": pos.symbol, "qty": int(pos.qty),
                 "entry": str(pos.entry.quantize(CENT)), "exit": str(price.quantize(CENT)), "stop": str(pos.stop),
                 "target": str(pos.target), "reason": reason, "opened": pos.opened, "closed": _iso(self.clock()),
                 "n": pos.n, "paper": self.paper, "gross": str(gross.quantize(CENT)), "fees": str(fees),
                 "basis": pos.basis, "lo": pos.lo, "hi": pos.hi}
        notes = self.ledger.record_exit(trade, pnl)
        log.info("%s 청산 기록: 사유 %s, 진입 %s → 청산 %s × %s주, 수수료 %s, 손익 %s (%s)", pos.symbol, reason, trade["entry"],
                 trade["exit"], trade["qty"], fees, pnl, "모의" if self.paper else "실거래")
        try:
            fb = pos.flat_by
            row = J.trade_row(
                trade, ny_time=lambda t: to_ny(_t(t)).strftime("%H:%M") if t else None,
                flat_by=_t(fb) if fb else None, max_loss=Decimal(str(self._limits().max_loss_per_trade)), pnl=gross)
            if getattr(self.cfg, "paper", None):  # 모의 실험실: 어느 규칙인지 + 이론가(결정 순간 가격) 대비 체결 차이
                theory = getattr(self.broker, "last_theory_exit", None)
                pf = (pos.basis or {}).get("paperFill") or {}
                row.update(rule=self.cfg.paper.name, entry_wait_sec=pf.get("waitSec"), entry_ask0=pf.get("ask0"),
                           exit_theory=None if theory is None else str(theory),
                           exit_diff_pct=None if not theory else str(((price / Decimal(str(theory)) - 1) * 100).quantize(Decimal("0.001"))),
                           fee_pct=str(self.dt.paper_fee_pct))
            J.append(self.journal_path, row)
        except Exception:  # noqa: BLE001 — 기록 실패가 장부·알림을 막지 않게
            log.exception("journal 기록 실패")
        self.positions = [p for p in self.positions if p is not pos]
        if (pos.basis or {}).get("entryMode") == "retest" and not getattr(self.cfg, "paper", None):  # 모의 실험실은 끝까지 재서 판정한다 (자동 복귀 없음)
            self._retest_guard(pnl)
        self.save()
        self.awake(self.busy())
        self._send(M.exit_msg(pos.symbol, reason, pnl, self.ledger.equity(), pos.qty, price, self.paper, fees=fees))
        for n in notes:
            self._send(Message(n, [], "warn"))

    def _retest_guard(self, pnl: Decimal) -> None:
        """되돌림 진입 거래가 끝날 때마다: 누적 손실 > $300 이거나 20건 이상에서 승률 < 50% 면 원래 규칙으로 자동 복귀."""
        st = self.state.setdefault("retest_stats", {"n": 0, "wins": 0, "pnl": "0"})
        st["n"] += 1
        st["wins"] += int(pnl > 0)
        st["pnl"] = str(Decimal(st["pnl"]) + pnl)
        total = Decimal(st["pnl"])
        why = f"되돌림 진입 누적 손실 ${-total} (한도 ${RETEST_GUARD_LOSS})" if total < -RETEST_GUARD_LOSS else \
            f"되돌림 진입 {st['n']}건 승률 {st['wins'] / st['n'] * 100:.0f}% (기준 {RETEST_GUARD_WIN * 100:.0f}%)" \
            if st["n"] >= RETEST_GUARD_N and st["wins"] / st["n"] < RETEST_GUARD_WIN else None
        if why and not self.state.get("retest_off"):
            self.state["retest_off"] = {"at": _iso(self.clock()), "why": why, **st}
            self._send(Message(f"[단타] {why} → 원래 규칙(첫 돌파·{self.dt.target}·거래량 {self.dt.min_volume_x}배·15:30)으로 "
                               "자동 복귀. 다시 켜려면 상태 파일의 retest_off 를 지우고 재시작", [], "warn"))

    # ------------------------------------------------------------------ 재시작

    def reconcile(self) -> None:
        """시작 때 한 번: 상태의 포지션을 토스 보유와 맞춘다. 맞으면 감시 재개(청산 시각이 지났으면 다음 tick 에 바로 매도),
        안 맞으면 알림만 하고 손대지 않는다 (포지션을 orphans 로 옮겨 사고팔지 않음)."""
        if self.state.get("pending_entry"):
            self._settle_pending()
        ew = self.state.get("entry_watch")
        if ew:
            self._send(Message(f"[단타] 재시작: {ew['symbol']} 진입 주문 확인을 이어갑니다", [], "warn"))
        for pos in list(self.positions):
            self._reconcile_pos(pos, ew)
        if self.positions:
            self.awake(True)

    def _reconcile_pos(self, pos: Position, ew: dict | None) -> None:
        remaining = pos.qty - pos.exit_qty
        # 체결을 아직 확인 중인 진입 주문의 포지션은 보유 수량이 바뀌는 중이라 맞춰 보지 않는다
        if not self.paper and not (ew and ew.get("order_id") == pos.entry_order_id):
            try:
                h = self.toss.holding(pos.symbol)
                held = int(h.qty) if h else 0
                unrecorded = 0
                triggered = []  # 꺼져 있는 동안 조건주문(손절·목표)이 발동해 팔렸을 수 있다
                if pos.oco_id:
                    try:
                        triggered = triggered_orders(self.toss.get_conditional(pos.oco_id))
                    except TossError as err:
                        if err.status != 404:
                            raise
                for oid in (pos.target_order_id, pos.exit_order_id, *triggered):
                    if oid:
                        unrecorded += _fill(self.toss.get_order(oid))[0]
            except Exception as e:  # noqa: BLE001 — 확인 못 하면 감시는 이어간다 (손절이 우선)
                self._notify_error(e, f"재시작 확인 실패 ({pos.symbol} 감시는 계속): ")
                held = unrecorded = None
            if held is not None and held != remaining - unrecorded:
                self.state["orphans"].append({**pos_to_json(pos), "held": held, "at": _iso(self.clock())})
                self.positions = [p for p in self.positions if p is not pos]
                self.save()
                lines = [f"상태 {remaining - unrecorded}주, 토스 보유 {held}주",
                         "토스 앱에서 직접 확인·정리하세요. 이 종목은 단타 대상에서 빠집니다."]
                if pos.target_order_id:
                    lines.append(f"목표 지정가 매도 주문 {pos.target_order_id} 가 토스에 남아 있을 수 있음 — 직접 취소하세요")
                if pos.oco_id:
                    lines.append(f"목표·손절 조건주문 {pos.oco_id} 가 토스에 남아 있을 수 있음 — 직접 취소하세요")
                self._send(Message(f"[단타] 재시작: {pos.symbol} 수량 불일치 — 손대지 않습니다", lines, "warn"))
                return
        flat = self.clock() >= _t(pos.flat_by)
        what = "청산 시각이 지나 바로 매도합니다" if flat else "감시 재개"
        self._send(Message(f"[단타] 재시작: {pos.symbol} {remaining}주 {what}",
                           [f"손절 {M.usd(pos.stop)} · 목표 {M.usd(pos.target)}"], "warn"))

    # ------------------------------------------------------------------ 전량 매도

    def sell_all(self) -> list[str]:
        """단타 봇이 멈춘 상태에서: 이 모드의 단타 포지션만 걸린 주문을 취소하고 시장가로 판다. 문제 목록을 돌려준다 (없으면 []).
        파는 종목·수량은 엔진 상태에서만 온다 (계좌 보유를 훑지 않음) — TECL 과 사용자가 든 종목은 대상이 아니다."""
        problems = [p] if (p := self.other_mode_problem()) else []
        if not self.paper and self.busy():
            now = self.clock()
            if not any(s.start <= now < s.end for s in self._sessions()):
                # 시장가는 정규장에서만 된다. 손절 조건주문을 먼저 걷고 못 팔면 더 나쁘니 아무것도 건드리지 않는다
                return problems + ["미국 정규장이 아니라 시장가로 못 팝니다. 아무것도 건드리지 않았습니다 (걸린 손절도 그대로)."]
        self.reconcile()
        if self.state.get("entry_watch"):
            self._watch_entry_order()
        if self.state.get("day"):
            self.state["day"]["entry_blocked"] = True  # 오늘 다시 켜도 새로 사지 않는다
            self.save()
        for pos in list(self.positions):
            if pos.symbol.upper() == self.cfg.symbol.upper():
                problems.append(f"{pos.symbol}: TECL 봇 종목이라 팔지 않습니다 — 상태 파일 확인")
                continue
            try:
                price = self.broker.flatten(pos, "manual")
            except Exception as e:  # noqa: BLE001 — 한 종목 실패가 나머지 매도를 막지 않게
                log.exception("%s 전량 매도 실패", pos.symbol)
                problems.append(f"{pos.symbol}: 못 팔았습니다 ({e}) — 손절 주문이 풀렸을 수 있음, 토스 앱 확인")
                continue
            finally:
                self.save()
            self._close(pos, "manual", price)
        if self.state.get("entry_watch") or self.state.get("pending_entry"):
            problems.append("확인이 안 끝난 매수 주문이 있습니다 — 토스 앱 확인")
        for o in self.state.get("orphans") or []:
            problems.append(f"{o.get('symbol')}: 수량 불일치 기록이라 손대지 않았습니다 — 토스 앱 확인")
        return problems

    # ------------------------------------------------------------------ 루프

    def _beat_sleep(self, wait: float) -> None:
        """1분씩 나눠 자며 살아 있음을 남긴다 (대시보드가 켜진 채 멈춘 봇을 알아보게). 주 루프에서만 부른다."""
        end = time.time() + wait  # PC 절전에서 깨면 남은 조각을 마저 자지 않는다
        while True:
            try:
                (Path(self.cfg.run.state_dir) / "daytrade.beat").touch()
            except OSError:  # 표시를 못 남겨도 매매는 계속
                pass
            self.sleep(min(wait, 60.0))
            wait = min(wait - 60.0, end - time.time())
            if wait <= 0:
                return

    def run_forever(self) -> None:
        self.refuse_if_other_mode()  # StartRefused: 다른 모드에 살아 있는 포지션 — 감시를 숨기지 않게 시작 안 함
        self._stage(self.reconcile)
        self._stage(self.announce_start)
        if self.dt.fast_watch_n > 0:
            threading.Thread(target=self._fast_loop, daemon=True, name="dt-fast").start()
        try:
            while True:
                self.awake(True)
                try:
                    wait = self.tick()
                except Exception as e:  # noqa: BLE001 — tick 은 단계별로 잡지만 마지막 안전망
                    log.exception("단타 tick 실패")
                    self._notify_error(e)
                    wait = 60.0
                finally:
                    self.awake(self.busy())  # 포지션을 들고 있는 동안만 절전 막음
                wait = min(max(wait, 1.0), MAX_WAIT)
                log.debug("단타 다음 확인까지 %.0f초", wait)
                self._beat_sleep(wait)
        except KeyboardInterrupt:
            log.info("단타 사용자 중지")
            self._send(Message("[단타] 종료", ["사용자가 단타 봇을 멈췄습니다."] +
                               ([f"{', '.join(p.symbol for p in self.positions)} 포지션이 남아 있습니다 — "
                                 "다시 켜면 감시를 이어갑니다."] if self.positions else []), "warn"))
