"""day-trader-skill 어댑터: vendor/ 의 스크립트를 서브프로세스로 부르고 JSON 을 읽는다.

봇의 나머지는 이 파일만 거쳐 스킬을 쓴다. vendor 파일은 절대 고치지 않는다
(원본: github.com/jakeschincariol/day-trader-skill @ vendor/day-trader-skill/VERSION).
모든 스크립트는 cwd=workdir 로 돌아서 기본 경로 trader/... 가 workdir/trader/... 가 된다.
스크립트들은 tzdata 없이 뉴욕 시각을 직접 계산한다 (이 파일도 마찬가지).

스크립트 CLI · 출력 (이 어댑터가 쓰는 것만)

| 메서드 | 명령 | 출력 / 종료 코드 |
| --- | --- | --- |
| refresh_universe | scan.py universe --json | trader/universe.txt (`SYM\\|Name` 한 줄씩) 를 쓰고 stdout `{count, rows, dropped, out}`. 0=성공, 1=ScanError(stderr) |
| daily_watchlist | scan.py daily --json --no-write --quiet [--now] | stdout `{mode:"daily", as_of, hits:[{symbol, price, rsi, setups}]}` (거래대금 순). 0=hit 있음, 1=없음(JSON 있음) 또는 오류(stderr) |
| orb_hits | scan.py orb --watchlist trader/dt-symbols.txt --json --no-write [--now] | stdout `{mode:"orb", as_of:"YYYY-MM-DD HH:MM ET", hits:[{symbol, price, at:"10:15 AM", bar_start:"HH:MM", bar_index, or_high, or_low, pct_over}]}` (봉 종료 시각, 종목 순). 0/1 같은 규칙. 09:50 전·장 끝·no_entries_after 뒤에는 오류 1 |
| exit_plan (min_volume_x>0) | entry.py check SYM --min-volume-x X --json [--now] | stdout `{status: waiting/triggered/expired/no-data, trigger:{bar_index, bar_start, price, volume_x}, opening_range}`. 0=triggered, 1=그 밖(JSON 있음) |
| exit_plan | exit.py plan --symbol S --entry P --or-high H --or-low L --setup orb --date D --time "10:15 AM" --entry-bar K --stop or-mid\\|or-low\\|atr:K --target 2R --json [--now] | stdout plan `{symbol, date, entry, entry_time, entry_bar, opening_range, stop, stop_rule, target, target_r, risk_per_share, reward_risk, flat_by, warnings}`. 1 + stderr `exit.py: <이유>` = 거부 |
| timemachine | timemachine.py run --symbol S --date D --entry P --stop P --target P --entry-time "10:15 AM" --stop-rule auto\\|or_mid\\|or_low [--until HH:MM] --json [--now] | stdout `{plan, mc:{p_target, p_stop, p_neither, avg_R, pool_from, pool_to}, history:{sessions, triggered, avg_R, trades:[{date, R, outcome}]}, verdict, verdict_notes}`. 1 + stderr = 거부(세션 20개 미만, 진입 봉 없음 등). Yahoo 60d 5분봉 고정 |
| size | size.py --plan trader/plan.json --config trader/config.json --budget EQUITY --portfolio trader/size-portfolio.json --json [--now] (budget = 장부 전체, size-portfolio.json 의 cash = 남은 현금 상한) | stdout `{sizing:{qty, bound_by, limits, refusal, ...}, orders:[bracket], notes}`. 0=주문 있음, 1=거부(JSON 있음, sizing.refusal) 또는 오류(stderr) |
| risk_check | check.py --orders trader/orders.json --config trader/config.json --json --no-write [--now] | stdout `{results:[{verdict:PASS\\|BLOCK, reasons:[...], warnings, max_loss, reward_risk}], pass, block, today:{entries_placed, loss_at_risk}}`. 0=전부 PASS, 1=BLOCK(JSON 있음) 또는 오류(stderr) |
| news | news.py --tickers S --no-sec --no-moves --all --hours 24 --dry-run --json [--now] | stdout `{checked, moves:[], items:[{ticker, title, link, time, tags:[earnings, halt, ...]}], notes:[...]}`. 0=소식 있음, 1=없음 (둘 다 JSON). 야후 실패는 notes 의 `headlines for S: ...` (SkillError 로 바꿈). SEC 는 항상 끔 (User-Agent 신원 안 씀) |

입력 파일 (workdir/trader/)

| 파일 | 쓰는 쪽 | 형식 |
| --- | --- | --- |
| config.json | size / risk_check | `max_loss_per_trade_usd, max_daily_loss_usd, max_trades_per_day, max_order_usd, max_position_pct, cash_buffer_pct` (+ size 때 `budget`). 나머지는 스크립트 기본값 (min_reward_risk 1.0, no_entries_before 09:45, no_entries_after 15:30, flat_by 15:55, max_orders_per_day 10) |
| plan.json | size | exit.py plan 형식: `symbol, side:"buy", date, setup:"orb", entry, stop, target, risk_per_share, entry_time, flat_by` |
| orders.json | risk_check | `{"orders":[{symbol, side:"buy", qty:"8", type:"market", time_in_force:"day", order_class:"bracket", take_profit_limit_price:"370.04", stop_loss_stop_price:"358.32", plan:{entry, stop, target, risk_per_share, max_loss}}]}` (size.py 가 쓰는 모양) |
| state/broker.json | check.py | `{"orders":[{at, date:"YYYY-MM-DD"(뉴욕), status:"placed", symbol, side:"buy", kind:"entry", qty, max_loss, stop}]}`. 오늘(date) placed 인 entry 수 = trades/day, max_loss 합 = daily loss, (symbol, side) = 중복 |
| portfolio.json | check.py (size 는 size-portfolio.json 을 따로 읽음) | `{"cash": 5000.0, "positions":[{ticker, shares, lots:[{id, date, shares, cost}]}]}`. 없으면 config.budget 으로 시작한 새 계좌 |
| prices.json | check.py / size.py | `{as_of:"...Z", prices:{SYM: 364.18}, detail:{SYM:{time, fetched, source}}}`. 15분 안 가격이 계획 진입가보다 높으면 그 가격으로 위험을 잰다 |
"""

from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from pathlib import Path
from laoer.fsutil import replace_file

VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "day-trader-skill"
SCRIPTS = {
    "scan": "trader-scanner/scan.py",
    "entry": "trader-entry/entry.py",
    "exit": "trader-exit/exit.py",
    "timemachine": "trader-timemachine/timemachine.py",
    "size": "trader-budget/size.py",
    "risk": "trader-risk/check.py",
    "news": "trader-news/news.py",
}
OPEN = _dt.time(9, 30)
OR_MINUTES = 15
REPLAY_UNTIL = "15:55"
RUN_TIMEOUT = 180          # 스크립트 한 번 (초). 넘으면 SkillError
WATCHLIST_TIMEOUT = 900    # scan daily (실측 364종목 228초) — 장 전 준비 때라 넉넉히
UNIVERSE_TIMEOUT = 600
REPLAY_TIMEOUT = 1800      # 주간 재현 (장 밖)
VOLX_REJECT_MAX = 3      # 한 봉에서 거래량 탈락 후보 배수를 더 읽는 최대 횟수
VOLX_TIMEOUT = 8           # journal 용 거래량 배수 (판단에는 안 씀)
NEWS_TIMEOUT = 8           # 진입 직전 뉴스 확인 (후보 하나). 넘으면 SkillError → 그 종목은 건너뜀


# 진입 조건 미달 사유 (기록 전용). 공개본(journal.public_text)은 첫 ':'·'(' 앞 분류만 나가니, 가격·시각·스킬 원문은 ':' 뒤에만.
SKIP_HEAD = "스킬 진입 조건 미달"
EXIT_WHY = (("is at or above the entry", "손절이 진입가 이상"), ("too tight", "손절 폭 너무 좁음"),
            ("is at or below the entry", "목표가 진입가 이하"), ("at or after your flat-by", "정리 시각 이후"),
            ("an atr stop needs", "ATR 봉 부족"), ("Yahoo", "야후 데이터 문제"))


ENTRY_WHY = (("under your", "거래량 기준 미달"), ("no entries before", "진입 시작 시각 전"), ("last close", "고점 위 종가 없음"),
             ("range bars closed", "범위 형성 중"), ("opens at 9:30", "장 시작 전"), ("no close above", "마감까지 돌파 없음"),
             ("Yahoo sent no bars", "야후 봉 없음"), ("NYSE is closed", "휴장"))


def _entry_why(doc: dict, trig: dict, bar: int) -> str:
    status, detail = doc.get("status"), str(doc.get("reason") or "")
    if status == "triggered":
        k = trig.get("bar_index")
        label = "첫 돌파 봉 아님" if isinstance(k, int) and k < bar else "돌파 봉 다름"
        detail = "trigger bar_index %s, 이 봉 %s, 시작 %s" % (k, bar, trig.get("bar_start"))
    else:
        label = "진입 미발동 · %s" % status
        label += next((" · " + ko for en, ko in ENTRY_WHY if en in detail), "")
    return "%s · %s: %s" % (SKIP_HEAD, label, detail[:150])


def _exit_why(stderr: str) -> str:
    detail = " ".join(stderr.strip().removeprefix("exit.py:").split())
    label = next((ko for en, ko in EXIT_WHY if en in detail), "기타")
    return "%s · 계획 거부 · %s: %s" % (SKIP_HEAD, label, detail[:150])


# 스킬 trader-news KEYWORDS 의 earnings 와 같은 단어
EARNINGS_TITLE = re.compile(r"\b(?:earnings|results|EPS|guidance|forecast)\b", re.I)


class SkillError(Exception):
    """A vendor script failed (non-zero exit without its normal JSON answer)."""


@dataclass(frozen=True)
class Hit:
    symbol: str
    bar_end: _dt.datetime
    close: Decimal
    range_high: Decimal
    range_low: Decimal
    known_vx: float | None = None  # 되돌림 진입: 거래량은 첫 돌파 봉으로 이미 봤다 (exit_plan 이 다시 안 봄)


def or_mid(oh, ol) -> Decimal:
    """스킬 trader-exit 의 or-mid 손절가: 범위 고가·저가를 센트로 반올림해 평균, 센트 내림."""
    c = Decimal("0.01")
    return ((Decimal(str(oh)).quantize(c, ROUND_HALF_UP) + Decimal(str(ol)).quantize(c, ROUND_HALF_UP)) / 2).quantize(c, ROUND_FLOOR)


def retest_check(D: dict, j: int, n_range: int = 3) -> tuple[str, int | None, float | None]:
    """되돌림 진입 판정 (스킬 이탈). D = 오늘 5분봉 {slot: {h,l,c,v}}, j = 방금 끝난 봉 slot.
    첫 돌파 봉 k(범위 고가 위 종가 첫 봉) 뒤, 저가 <= 범위 고가 이고 종가 > 범위 고가인 첫 봉이 j 면 "enter".
    그 사이(j 포함) 저가가 or-mid 이하면, 또는 그런 봉이 j 전에 이미 있었으면(늦은 진입) "done". 아직이면 "wait".
    -> (판정, k, 첫 돌파 봉 거래량 ÷ 범위 봉 평균)."""
    if any(i not in D for i in range(n_range)):
        return "done", None, None
    oh = max(D[i]["h"] for i in range(n_range))
    ol = min(D[i]["l"] for i in range(n_range))
    k = next((i for i in sorted(D) if n_range <= i <= j and D[i]["c"] > oh), None)
    if k is None:
        return "wait", None, None
    avg = sum(D[i]["v"] for i in range(n_range)) / n_range
    vx = D[k]["v"] / avg if avg else None
    if j == k:
        return "wait", k, vx
    if j not in D:  # 방금 봉이 아직 안 들어옴: 이번 봉은 판단 안 함 (다음 봉에서 지난 봉으로 보고 '늦음' 처리)
        return "wait", k, vx
    mid = or_mid(oh, ol)
    for i in range(k + 1, j + 1):
        b = D.get(i)
        if b is None:
            continue
        if Decimal(str(b["l"])) <= mid:
            return "done", k, vx
        if b["l"] <= oh and b["c"] > oh:
            return ("enter" if i == j else "done"), k, vx
    return "wait", k, vx


LASTHOUR_SLOT = 65  # 14:55 5분봉 (15:00 에 닫힘). 마지막 1시간 진입은 이 봉 종가를 본다


def lasthour_pick(bars: dict[str, dict], qqq: dict, j: int = LASTHOUR_SLOT) -> tuple[str, dict] | None:
    """마지막 1시간 진입 종목 (스킬 이탈, 2026-12-20 사용자 결정). market-data scripts/analysis-fewbig-2026-12-19.py 의
    후보 2·3 선택과 같다: QQQ 가 그날 시가 위이고, 종목은 60~j 봉이 다 있고 시가 대비 +2% 이상, 종가가 그날 범위 위 25% 안.
    그중 상승률이 가장 큰 하나 (같으면 종목명 앞). bars = {종목: 오늘 5분봉 {slot: {o,h,l,c}}}.
    -> (종목, {close, high, low, move}) 또는 None. 하나만 고른다: 그 종목이 뒤에서 걸러지면 그날은 거래 없음 (백테스트와 같게)."""
    q0, qj = qqq.get(0), qqq.get(j)
    if not q0 or not qj or not qj["c"] > q0["o"]:
        return None
    found = []
    for sym, D in bars.items():
        if not D.get(0) or any(i not in D for i in range(60, j + 1)):
            continue
        hi = max(D[i]["h"] for i in D if i <= j)
        lo = min(D[i]["l"] for i in D if i <= j)
        c, mv = D[j]["c"], D[j]["c"] / D[0]["o"] - 1
        if mv >= 0.02 and c >= hi - 0.25 * (hi - lo):
            found.append((-mv, sym, {"close": c, "high": hi, "low": lo, "move": mv}))
    if not found:
        return None
    _, sym, sig = min(found)
    return sym, sig


# 갭 따라가기 (스킬 이탈, 2026-12-20 사용자 결정). 근거 market-data analysis-soxl-daytrade-1m-2026-12-20.txt (E6 +MACD방향)
GAP_REF, GAP_LONG, GAP_SHORT = "SOXX", "SOXL", "SOXS"
GAP_MIN = 0.02
GAP_DAILY_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=2y&interval=1d"


def _ema(xs: list[float], n: int) -> list[float]:
    out, a = [xs[0]], 2 / (n + 1)
    for x in xs[1:]:
        out.append(out[-1] + a * (x - out[-1]))
    return out


def gap_signal(daily: list[tuple[str, float, float]], today: str, open_: float) -> dict:
    """daily = [(뉴욕 날짜, 종가, 수정종가)] 오름차순, open_ = 오늘 SOXX 09:30 1분봉 시가.
    백테스트와 같게: 갭 = 시가 ÷ 전날 종가 − 1, |갭| ≥ 2% 이고 전날 일봉 MACD(12,26,9, 수정종가) 방향(MACD > 시그널 = 위)과
    같은 쪽이면 side=+1(SOXL)·-1(SOXS), 손절선 = 전날 종가 × (1 + 갭/2). 오늘 행(장중 값)은 안 쓴다.
    -> {side(0=신호 없음), gap, prevClose, prevDate, macd(+1/-1), level}"""
    rows = [r for r in daily if r[0] < today]
    if len(rows) < 60:
        raise ValueError(f"일봉이 {len(rows)}개뿐 (60개 이상 필요)")
    ac = [r[2] for r in rows]
    m = [a - b for a, b in zip(_ema(ac, 12), _ema(ac, 26))]
    macd = 1 if m[-1] > _ema(m, 9)[-1] else -1
    pc = rows[-1][1]
    g = open_ / pc - 1
    side = (1 if g > 0 else -1) if abs(g) >= GAP_MIN else 0
    return {"side": side if side == macd else 0, "gap": g, "prevClose": pc, "prevDate": rows[-1][0], "macd": macd,
            "level": pc * (1 + g / 2)}


def orb_signal(bars: list[tuple[int, float, float, float]], macd: int) -> dict | None:
    """모의 전용 gap_orb: 갭 없는 날 첫 60분 돌파 (market-data analysis-regime-mix-2026-12-22.py 의 sig_orb(60, 270) + '기본+익절').
    bars = SOXX 마감한 1분봉 [(개장 뒤 분, 고, 저, 종)] 오름차순. 09:30~10:29 고가·저가를 14:00 전 종가가 처음 벗어난 봉 하나만 본다.
    -> None(아직 돌파 없음) 또는 {t, side(0 = 전날 MACD 와 반대라 그날 끝), ref(돌파 종가), level(손절 = 반대편), target(손절폭 2배),
    orHigh, orLow}"""
    first = [b for b in bars if b[0] < 60]
    if not first:
        return None
    hi, lo = max(b[1] for b in first), min(b[2] for b in first)
    for t, _, _, c in bars:
        if 60 <= t < 270 and (c > hi or c < lo):
            side = 1 if c > hi else -1
            stop = lo if side > 0 else hi
            return {"t": t, "side": side if side == macd else 0, "ref": c, "level": stop, "target": c + 2 * (c - stop),
                    "orHigh": hi, "orLow": lo}
    return None


def tqqq_signal(daily: list[tuple[str, float, float]], today: str) -> dict:
    """모의 전용 TQQQ 반등 (market-data analysis-gap-complement-2026-12-22.py 의 'QQQ 전날 -2% 이하 반등(200일선 위)').
    daily = QQQ [(뉴욕 날짜, 종가, 수정종가)]. 오늘 전 행의 수정종가로: 전날 수익률 ≤ -2% 이고 전날 수정종가 > 200일 평균(전날 포함)이면 buy.
    -> {buy, prevRet, sma200, prevDate}"""
    rows = [r for r in daily if r[0] < today]
    if len(rows) < 201:
        raise ValueError(f"QQQ 일봉이 {len(rows)}개뿐 (201개 이상 필요)")
    ac = [r[2] for r in rows]
    ret, sma = ac[-1] / ac[-2] - 1, sum(ac[-200:]) / 200
    return {"buy": ret <= -0.02 and ac[-1] > sma, "prevRet": ret, "sma200": sma, "prevDate": rows[-1][0]}


def regime_signal(daily: list[tuple[str, float, float]], today: str) -> dict:
    """모의 전용 장 상태 (market-data analysis-regime-flip-2026-12-22.py). daily = QQQ [(뉴욕 날짜, 종가, 수정종가)]. 오늘 전 수정종가만:
    up = 200일 평균 +3% 이상 그리고 50일 평균 > 200일 평균 / down = 200일 평균 -3% 이하 / side = 나머지. -> {state, close, sma50, sma200, prevDate}"""
    rows = [r for r in daily if r[0] < today]
    if len(rows) < 200:
        raise ValueError(f"QQQ 일봉이 {len(rows)}개뿐 (200개 이상 필요)")
    ac = [r[2] for r in rows]
    c, s50, s200 = ac[-1], sum(ac[-50:]) / 50, sum(ac[-200:]) / 200
    state = "up" if c >= s200 * 1.03 and s50 > s200 else "down" if c <= s200 * 0.97 else "side"
    return {"state": state, "close": c, "sma50": s50, "sma200": s200, "prevDate": rows[-1][0]}


def parse_daily(chart: dict) -> list[tuple[str, float, float]]:
    """야후 일봉 chart 응답 → [(뉴욕 날짜, 종가, 수정종가)]. 빈 값(휴장·장중 미확정)은 뺀다."""
    r = chart["chart"]["result"][0]
    q = r["indicators"]["quote"][0]["close"]
    ac = ((r["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or q
    out = []
    for ts, c, a in zip(r.get("timestamp") or [], q, ac):
        if c is not None and a is not None:
            d = to_ny(_dt.datetime.fromtimestamp(ts, _dt.timezone.utc)).date().isoformat()
            out.append((d, float(c), float(a)))
    return out


@dataclass(frozen=True)
class ExitPlan:
    symbol: str
    entry: Decimal
    stop: Decimal
    target: Decimal
    risk_per_share: Decimal
    # exit.py 가 같이 주는 값 (timemachine / size 가 쓴다)
    date: str = ""
    entry_time: str = ""
    stop_rule: str = ""
    target_r: float = 0.0
    flat_by: str = ""
    volume_x: float | None = None  # min_volume_x 를 쓸 때 돌파 봉 거래량 배수 (entry.py check 값)


@dataclass(frozen=True)
class Limits:
    max_loss_per_trade: Decimal
    max_daily_loss: Decimal
    max_trades_per_day: int
    max_order_usd: Decimal
    max_position_pct: int
    cash_buffer_pct: int
    no_entries_before: str | None = None  # 갭 따라가기만 "09:30" (스킬 기본 09:45, 사용자 결정 예외)
    min_reward_risk: int | None = None  # 모의 되돌림만 0 = 끔 (스킬 기본 1, 사용자 결정 예외)


# ---------------------------------------------------------------- New York time without tzdata

def _nth_sunday(year: int, month: int, n: int) -> _dt.date:
    d = _dt.date(year, month, 1)
    d += _dt.timedelta(days=(6 - d.weekday()) % 7)
    return d + _dt.timedelta(weeks=n - 1)


def _ny_offset(utc_naive: _dt.datetime) -> int:
    """-4 in daylight time (2nd Sunday of March 2:00 to 1st Sunday of November 2:00), else -5."""
    y = utc_naive.year
    start = _dt.datetime.combine(_nth_sunday(y, 3, 2), _dt.time(7, 0))
    end = _dt.datetime.combine(_nth_sunday(y, 11, 1), _dt.time(6, 0))
    return -4 if start <= utc_naive < end else -5


def _utc_naive(t: _dt.datetime) -> _dt.datetime:
    if t.tzinfo is None:
        return t
    return t.astimezone(_dt.timezone.utc).replace(tzinfo=None)


def to_ny(t: _dt.datetime) -> _dt.datetime:
    """Aware (or naive UTC) -> aware New York time with a fixed offset."""
    u = _utc_naive(t)
    off = _ny_offset(u)
    return (u + _dt.timedelta(hours=off)).replace(tzinfo=_dt.timezone(_dt.timedelta(hours=off)))


def ny_aware(local: _dt.datetime) -> _dt.datetime:
    """Naive New York wall time -> aware with its offset."""
    for off in (-4, -5):
        if _ny_offset(local - _dt.timedelta(hours=off)) == off:
            return local.replace(tzinfo=_dt.timezone(_dt.timedelta(hours=off)))
    return local.replace(tzinfo=_dt.timezone(_dt.timedelta(hours=-5)))


def _ampm(t: _dt.datetime) -> str:
    return "%d:%02d %s" % (t.hour % 12 or 12, t.minute, "AM" if t.hour < 12 else "PM")


def _num(x):
    """Decimal/int/float -> int when whole, else float (JSON-friendly)."""
    f = float(x)
    return int(f) if f == int(f) else f


def _dec(x) -> Decimal:
    return Decimal(str(x))


def _timemachine():
    """trader-timemachine 모듈 (차트 받기·봉 정리·opening range·손절 반올림을 그대로 쓴다)."""
    spec = importlib.util.spec_from_file_location("dt_timemachine", VENDOR / SCRIPTS["timemachine"])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- the adapter

class Skill:
    def __init__(self, workdir: Path, python: str = sys.executable, runner=subprocess.run, *,
                 clock=None, offline: dict | None = None):
        """clock: () -> aware datetime; when given, every script gets --now (replays, tests).
        offline: {"scan"|"entry"|"exit"|"timemachine"|"news": path} -> that script's --offline (tests)."""
        self.workdir = Path(workdir)
        self.python = python
        self.runner = runner
        self.clock = clock
        self.offline = {k: str(v) for k, v in (offline or {}).items()}
        self._charts: dict = {}
        self._volx_reads: dict = {}  # 봉(bar_end) → 거래량 탈락 후보 배수를 더 읽은 횟수 (지금 봉 하나만 보관)

    # -------------------------------------------------- plumbing

    @property
    def trader(self) -> Path:
        return self.workdir / "trader"

    def _now(self) -> _dt.datetime:
        return self.clock() if self.clock else _dt.datetime.now(_dt.timezone.utc)

    def _now_args(self) -> list[str]:
        if not self.clock:
            return []
        return ["--now", _utc_naive(self.clock()).strftime("%Y-%m-%dT%H:%M:%SZ")]

    def _offline_args(self, key: str) -> list[str]:
        return ["--offline", self.offline[key]] if key in self.offline else []

    def _run(self, key: str, args: list[str], timeout: float = RUN_TIMEOUT) -> subprocess.CompletedProcess:
        self.workdir.mkdir(parents=True, exist_ok=True)
        cmd = [self.python, str(VENDOR / SCRIPTS[key]), *args]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        try:
            return self.runner(cmd, cwd=str(self.workdir), capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise SkillError("%s: 시간 초과 (%ss)" % (key, timeout)) from e

    @staticmethod
    def _json(cp: subprocess.CompletedProcess):
        out = (cp.stdout or "").strip()
        if not out.startswith("{"):
            return None
        try:
            return json.loads(out)
        except ValueError:
            return None

    @staticmethod
    def _fail(key: str, cp: subprocess.CompletedProcess) -> SkillError:
        msg = (cp.stderr or "").strip() or (cp.stdout or "").strip() or "exit code %s" % cp.returncode
        return SkillError("%s: %s" % (key, msg))

    def _answer(self, key: str, args: list[str], timeout: float = RUN_TIMEOUT) -> dict:
        """Scripts that answer in JSON even when they say no (exit 1): JSON or SkillError."""
        cp = self._run(key, args, timeout)
        doc = self._json(cp)
        if doc is None:
            raise self._fail(key, cp)
        return doc

    def _write(self, rel: str, doc) -> Path:
        path = self.trader / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        replace_file(tmp, path)
        return path

    def _write_config(self, limits: Limits, budget: Decimal | None = None) -> None:
        cfg = {
            "max_loss_per_trade_usd": _num(limits.max_loss_per_trade),
            "max_daily_loss_usd": _num(limits.max_daily_loss),
            "max_trades_per_day": int(limits.max_trades_per_day),
            "max_order_usd": _num(limits.max_order_usd),
            "max_position_pct": _num(limits.max_position_pct),
            "cash_buffer_pct": _num(limits.cash_buffer_pct),
        }
        if budget is not None:
            cfg["budget"] = _num(budget)
        if limits.no_entries_before:
            cfg["no_entries_before"] = limits.no_entries_before
        if limits.min_reward_risk is not None:
            cfg["min_reward_risk"] = limits.min_reward_risk
        self._write("config.json", cfg)

    def _plan_doc(self, plan: ExitPlan) -> dict:
        doc = {"created_by": "laoer-daytrade", "symbol": plan.symbol, "side": "buy", "setup": "orb",
               "entry": float(plan.entry), "stop": float(plan.stop), "target": float(plan.target),
               "risk_per_share": float(plan.risk_per_share), "entry_time": plan.entry_time or None,
               "interval": "5m"}
        if plan.date:
            doc["date"] = plan.date
        if plan.flat_by:
            doc["flat_by"] = plan.flat_by
        return doc

    # -------------------------------------------------- scanner

    def refresh_universe(self) -> None:
        cp = self._run("scan", ["universe", "--json", *self._offline_args("universe")], UNIVERSE_TIMEOUT)
        if cp.returncode != 0:
            raise self._fail("scan universe", cp)

    def daily_watchlist(self) -> list[str]:
        doc = self._answer("scan", ["daily", "--json", "--no-write", "--quiet", *self._now_args(),
                                    *self._offline_args("daily")], WATCHLIST_TIMEOUT)
        return [str(h["symbol"]) for h in doc.get("hits", [])]

    def orb_hits(self, symbols: list[str]) -> list[Hit]:
        args = ["orb", "--json", "--no-write", "--quiet"]
        if symbols:
            path = self.trader / "dt-symbols.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(s.upper() + "\n" for s in symbols), encoding="utf-8")
            args += ["--watchlist", "trader/dt-symbols.txt"]
        doc = self._answer("scan", args + self._now_args() + self._offline_args("scan"))
        day = _dt.date.fromisoformat(str(doc["as_of"])[:10])
        hits = []
        for h in doc.get("hits", []):
            start = _dt.datetime.combine(day, _dt.time.fromisoformat(h["bar_start"]))
            hits.append(Hit(str(h["symbol"]), ny_aware(start + _dt.timedelta(minutes=5)), _dec(h["price"]),
                            _dec(h["or_high"]), _dec(h["or_low"])))
        return hits

    # -------------------------------------------------- entry / exit

    def exit_plan(self, hit: Hit, stop: str, target: str, min_volume_x: float,
                  entry: Decimal | None = None, rvol_days: int = 0) -> ExitPlan | None:
        """entry = 실제 진입가(지정가). 없으면 돌파 봉 종가. rvol_days>0 이면 거래량 배수를 스킬(개장 15분 평균) 대신
        지난 rvol_days 세션의 같은 시각 5분봉 평균 기준으로 본다 (스킬 이탈, 옵션)."""
        end = to_ny(hit.bar_end).replace(tzinfo=None)
        bar = int((end - _dt.datetime.combine(end.date(), OPEN)).total_seconds() // 300) - 1
        self.rejected_volume_x = self.rejected_reason = None
        if hit.known_vx is not None:  # 되돌림 진입: 거래량 조건은 엔진이 첫 돌파 봉으로 이미 확인
            volume_x = hit.known_vx
        elif rvol_days:
            if min_volume_x and self._bar_volume_x(hit, bar) is None:  # open 모드와 같게: 첫 돌파 봉인지 스킬 entry check 로 확인
                self.rejected_reason = "첫 돌파 봉 아님 또는 확인 불가"
                return None
            volume_x = self._rvol(hit, bar, rvol_days)
            if min_volume_x and (volume_x is None or volume_x < float(min_volume_x)):  # 값이 없으면 안전하게 건너뜀
                self.rejected_reason = "RVOL 계산 불가" if volume_x is None else None
                self.rejected_volume_x = volume_x
                return None
        elif min_volume_x:
            doc = self._answer("entry", ["check", hit.symbol, "--min-volume-x", str(min_volume_x), "--json",
                                         *self._now_args(), *self._offline_args("entry")])
            trig = doc.get("trigger") or {}
            if doc.get("status") != "triggered" or trig.get("bar_index") != bar:
                self.rejected_reason = _entry_why(doc, trig, bar)
                # journal·'샀다면' 비교용: 거래량에 걸린 거면 그 배수를 남긴다. 한 봉에 VOLX_REJECT_MAX 번까지만 더 불러
                # 같은 봉 뒤 후보가 늦음(CANDIDATE_LATE)으로 빠지지 않게.
                # shortcut: 넘친 후보는 배수 없이 기록됨, 표본이 모자라면 첫 check 응답에서 배수를 받는 쪽으로
                n = self._volx_reads.get(hit.bar_end, 0)
                self._volx_reads = {hit.bar_end: n + 1}
                vx = self._bar_volume_x(hit, bar) if n < VOLX_REJECT_MAX else None
                if vx is not None and vx < float(min_volume_x):
                    self.rejected_volume_x = vx
                return None
            volume_x = trig.get("volume_x")
        else:  # 거래량 조건을 안 써도 journal 용으로 돌파 봉 배수만 읽는다. 판단에는 안 쓰고, 실패해도 그냥 없음
            volume_x = self._bar_volume_x(hit, bar)
        args = ["plan", "--symbol", hit.symbol, "--entry", str(hit.close if entry is None else entry), "--or-high", str(hit.range_high),
                "--or-low", str(hit.range_low), "--setup", "orb", "--date", end.date().isoformat(),
                "--time", _ampm(end), "--entry-bar", str(bar), "--stop", stop, "--target", target, "--json",
                *self._now_args(), *self._offline_args("exit")]
        cp = self._run("exit", args)
        doc = self._json(cp) if cp.returncode == 0 else None
        if doc is None:
            if cp.returncode == 1 and (cp.stderr or "").lstrip().startswith("exit.py:"):
                self.rejected_reason = _exit_why(cp.stderr)
                return None  # the skill refused the plan (stop above entry, too tight, after flat-by ...)
            raise self._fail("exit", cp)
        return ExitPlan(doc["symbol"], _dec(doc["entry"]), _dec(doc["stop"]), _dec(doc["target"]),
                        _dec(doc["risk_per_share"]), date=doc.get("date") or "",
                        entry_time=doc.get("entry_time") or "", stop_rule=doc.get("stop_rule") or "",
                        target_r=float(doc.get("target_r") or 0), flat_by=doc.get("flat_by") or "",
                        volume_x=None if volume_x is None else float(volume_x))

    def _rvol(self, hit: Hit, bar: int, days: int) -> float | None:
        """돌파 봉 거래량 ÷ 지난 days 세션의 같은 시각 5분봉 평균 (그 시각 봉이 80% 이상 있어야 함). 실패하면 None."""
        try:
            tm = _timemachine()
            off = self.offline.get("timemachine")
            chart = tm.read_offline(off, hit.symbol) if off else tm.fetch_chart(hit.symbol)
            D = tm.split_sessions(tm.parse_bars(tm.chart_result(chart, hit.symbol), _utc_naive(self._now()))[1])
            today = to_ny(hit.bar_end).date().isoformat()
            if bar not in D.get(today, {}):
                return None
            past = [D[d][bar]["v"] for d in sorted(D) if d < today and bar in D[d]][-days:]
            past = [v for v in past if v]
            return D[today][bar]["v"] / (sum(past) / len(past)) if len(past) >= 0.8 * days else None
        except Exception:  # noqa: BLE001
            return None

    def gap_daily(self, symbol: str = GAP_REF) -> list[tuple[str, float, float]]:
        """야후 일봉 2년 [(뉴욕 날짜, 종가, 수정종가)] (갭 따라가기 MACD·전날 종가). 실패하면 SkillError."""
        import urllib.request
        try:
            if "gapdaily" in self.offline:
                return parse_daily(json.loads(Path(self.offline["gapdaily"]).read_text(encoding="utf-8")))
            req = urllib.request.Request(GAP_DAILY_URL.format(symbol), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return parse_daily(json.load(r))
        except Exception as e:  # noqa: BLE001
            raise SkillError(f"{symbol} 일봉 실패: {e}"[:300]) from e

    def today_bars(self, symbol: str) -> dict:
        """오늘 끝난 정규장 5분봉 {slot: bar} (야후, 스킬 timemachine 파서). 실패하면 SkillError."""
        try:
            tm = _timemachine()
            off = self.offline.get("timemachine")
            chart = tm.read_offline(off, symbol) if off else tm.fetch_chart(symbol)
            D = tm.split_sessions(tm.parse_bars(tm.chart_result(chart, symbol), _utc_naive(self._now()))[1])
        except Exception as e:  # noqa: BLE001
            raise SkillError(f"{symbol} 5분봉 실패: {e}"[:300]) from e
        return D.get(to_ny(self._now()).date().isoformat(), {})

    def _bar_volume_x(self, hit: Hit, bar: int) -> float | None:
        """돌파 봉 거래량 배수 (journal 용, 판단에는 안 씀). 실패하거나 첫 돌파 봉이 아니면 None."""
        if "entry" not in self.offline and self.offline:
            return None
        try:
            doc = self._answer("entry", ["check", hit.symbol, "--min-volume-x", "0.01", "--json",
                                         *self._now_args(), *self._offline_args("entry")],
                               timeout=VOLX_TIMEOUT)  # 후보 처리 시간(2분)을 잡아먹지 않게 짧게
            trig = doc.get("trigger") or {}
            return float(trig["volume_x"]) if trig.get("bar_index") == bar and trig.get("volume_x") is not None else None
        except Exception:  # noqa: BLE001
            return None

    # -------------------------------------------------- what if (장 마감 뒤 복기용)

    def whatif(self, symbol: str, date: str, bar: str, stop_rule: str, target_r: float, slip_pct: Decimal,
               until: str = REPLAY_UNTIL, live: dict | None = None) -> dict | None:
        """건너뛴 후보를 그 봉(bar = 뉴욕 봉 시작 HH:MM) 종가 + slip_pct% 지정가에 샀다면 (모의처럼 바로 체결).
        그날 실제 5분봉으로 trader-timemachine history 재현과 같은 규칙: 손절·목표가 한 봉에 같이 닿으면 손절,
        아니면 until 에 정리. live(dict, 호출한 쪽이 봉마다 새로 주는 차트 보관함)를 주면 장중용: 지금까지 끝난 봉까지만 보고
        손절·목표에 안 닿았으면 exit_reason 'open'(미결), 별도 보관함이라 마감 복기의 차트 보관함과 안 섞인다. 목표 = 진입가 + R × 위험 (trader-exit). 학습 표본용이며 판단·주문에는 안 쓴다.
        atr 손절·가격 목표는 재현 규칙이 없어 None. 데이터가 없거나 장이 덜 끝났어도 None."""
        rule = str(stop_rule or "").strip().lower().replace("-", "_")
        if rule not in ("or_mid", "or_low") or not target_r or target_r <= 0:
            return None
        tm = _timemachine()
        charts = self._charts if live is None else live
        if live is None and charts.get("date") != date:  # 한 번 마감 복기에서 종목마다 야후 한 번
            charts = self._charts = {"date": date}
        if symbol not in charts:
            off = self.offline.get("timemachine")
            charts[symbol] = None  # 실패도 기억: 같은 종목 다음 후보마다 야후를 다시 기다리지 않게
            charts[symbol] = tm.read_offline(off, symbol) if off else tm.fetch_chart(symbol)
        if charts[symbol] is None:
            return None
        _, bars, _ = tm.parse_bars(tm.chart_result(charts[symbol], symbol), _utc_naive(self._now()))
        D = tm.split_sessions(bars).get(date) or {}
        hh, mm = (int(x) for x in bar.split(":"))
        k = (hh * 60 + mm - (OPEN.hour * 60 + OPEN.minute)) // 5
        uh, um = (int(x) for x in until.split(":"))
        last = (uh * 60 + um - (OPEN.hour * 60 + OPEN.minute)) // 5 - 1  # until 에 끝나는 봉
        n = OR_MINUTES // 5
        if live is not None:  # 지금까지 빠짐없이 끝난 마지막 봉
            have = 0
            while have in D and have <= last:
                have += 1
            last = have - 1
        if not (n <= k < last) or any(i not in D for i in range(last + 1)):
            return None
        oh, ol = tm.opening_range(D, n)
        entry = (Decimal(str(D[k]["c"])) * (1 + Decimal(slip_pct) / 100)).quantize(Decimal("0.01"))
        stop = Decimal(str(tm.rule_stop({"stop_rule": rule}, oh, ol, float(entry), True)))
        risk = entry - stop
        if risk <= 0:
            return None
        target = (entry + Decimal(str(target_r)) * risk).quantize(Decimal("0.01"), "ROUND_HALF_UP")
        lo = hi = entry
        out, at = None, last
        for i in range(k + 1, last + 1):
            b = D[i]
            lo, hi = min(lo, max(Decimal(str(b["l"])), stop)), max(hi, min(Decimal(str(b["h"])), target))
            if Decimal(str(b["l"])) <= stop:
                out, at = "stop", i
                break
            if Decimal(str(b["h"])) >= target:
                out, at = "target", i
                break
        px = stop if out == "stop" else target if out == "target" else Decimal(str(D[last]["c"]))
        end = OPEN.hour * 60 + OPEN.minute + 5 * (at + 1)
        r2 = lambda x: f"{(x - entry) / risk:.2f}"
        return {"exit_reason": out or ("open" if live is not None else "flat"), "exit_time": f"{end // 60:02d}:{end % 60:02d}",
                "pnl_r": r2(px), "mae_r": r2(lo), "mfe_r": r2(hi)}

    def stop_context(self, row: dict) -> dict:
        """손절 거래(journal 줄)의 청산 정황: QQQ 변화 %, 직전 봉 거래량 배수, 그날 야후 뉴스 유무. 장 마감 뒤 기록용, 못 구한 값은 없음."""
        from .journal import bar_ctx
        sym, date = row["symbol"], row["date"]
        tm = _timemachine()

        def bars(s: str) -> dict:
            off = self.offline.get("timemachine")
            chart = tm.read_offline(off, s) if off else tm.fetch_chart(s)
            return tm.split_sessions(tm.parse_bars(tm.chart_result(chart, s), _utc_naive(self._now()))[1]).get(date) or {}

        def get(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001 — 하나가 실패해도 나머지는 남긴다
                return None

        def news():
            if to_ny(self._now()).date().isoformat() != date:  # 24시간 조회라 지난 날은 알 수 없음
                return None
            times = [_dt.datetime.fromisoformat(str(i["time"]).replace("Z", "+00:00")) for i in self.news(sym) if i.get("time")]
            return "있음" if any(to_ny(t).date().isoformat() == date for t in times) else "없음"

        hm = (row.get("entry_time"), row.get("exit_time"), OPEN.hour * 60 + OPEN.minute)
        return {"ctx_index": "QQQ", "ctx_index_pct": get(lambda: bar_ctx(bars("QQQ"), *hm)[0]),
                "ctx_exit_vol_x": get(lambda: bar_ctx(bars(sym), *hm)[1]), "ctx_news": get(news)}

    # -------------------------------------------------- time machine

    def _tm(self, symbol: str, date: str, entry, stop, target, entry_time: str, stop_rule: str,
            extra: list[str], timeout: float = RUN_TIMEOUT) -> subprocess.CompletedProcess:
        args = ["run", "--symbol", symbol, "--date", date, "--entry", str(entry), "--stop", str(stop),
                "--target", str(target), "--entry-time", entry_time, "--stop-rule", stop_rule, "--json",
                *extra, *self._now_args(), *self._offline_args("timemachine")]
        return self._run("timemachine", args, timeout)

    def timemachine(self, plan: ExitPlan) -> str:
        if not plan.entry_time:
            raise SkillError("timemachine: the plan has no entry_time")
        date = plan.date or to_ny(self._now()).date().isoformat()
        rule = plan.stop_rule if plan.stop_rule in ("or_mid", "or_low") else "auto"
        extra = ["--until", plan.flat_by] if plan.flat_by else []
        cp = self._tm(plan.symbol, date, plan.entry, plan.stop, plan.target, plan.entry_time, rule, extra)
        doc = self._json(cp) if cp.returncode == 0 else None
        if doc is None:
            raise self._fail("timemachine", cp)
        return "\n".join([doc["verdict"]] + list(doc.get("verdict_notes") or []))

    def replay_rule(self, params: dict, symbols: list[str], days: int = 60) -> tuple[float, int]:
        """(mean R, trades) of the rule on each symbol's past sessions: timemachine's history replay
        (the plan's own opening range, stop rule and target R on every full session in Yahoo's 60 days).
        Limits of that replay: atr stops have no history rule -> (0.0, 0); min_volume_x is not applied;
        an entry can come up to the 15:55 bar (no 15:30 cut); at most 60 days."""
        stop = str(params.get("stop", "or-mid")).strip().lower().replace("-", "_")
        if stop not in ("or_mid", "or_low"):
            return 0.0, 0
        r = float(str(params.get("target", "2R")).strip().upper().rstrip("R"))
        today = to_ny(self._now()).date()
        rs: list[float] = []
        ok, last_err = 0, None
        for sym in symbols:
            d, tries = today, 0
            while tries < 5:
                if d.weekday() >= 5:
                    d -= _dt.timedelta(days=1)
                    continue
                tries += 1
                # a stand-in plan on a session that has its 9:45 bar; only the rule matters to the history
                cp = self._tm(sym, d.isoformat(), 100, 99, round(100 + r, 4), "9:50 AM", stop,
                              ["--until", REPLAY_UNTIL, "--replays", "1"], REPLAY_TIMEOUT)
                doc = self._json(cp) if cp.returncode == 0 else None
                if doc is not None:
                    ok += 1
                    rs += [t["R"] for t in self._recent(doc, days)]
                    break
                last_err = self._fail("timemachine", cp)
                err = cp.stderr or ""
                if "not in the data" not in err and "--until" not in err:
                    break
                d -= _dt.timedelta(days=1)
        if symbols and not ok and last_err:
            raise last_err
        if not rs:
            return 0.0, 0
        return sum(rs) / len(rs), len(rs)

    @staticmethod
    def _recent(doc: dict, days: int) -> list[dict]:
        trades = (doc.get("history") or {}).get("trades") or []
        last = (doc.get("mc") or {}).get("pool_to")
        if days <= 0:
            return []
        if days >= 60 or not last:
            return trades
        d, n = _dt.date.fromisoformat(last), 0
        while True:  # the last `days` weekdays up to the newest session in the pool
            if d.weekday() < 5:
                n += 1
                if n == days:
                    break
            d -= _dt.timedelta(days=1)
        return [t for t in trades if t["date"] >= d.isoformat()]

    # -------------------------------------------------- budget / risk

    def size(self, plan: ExitPlan, cash: Decimal, limits: Limits, budget: Decimal | None = None) -> int:
        """budget = 계좌(장부) 전체: 종목 비중·현금 여유를 이것으로 잰다 (trader-budget SKILL.md 77~80줄).
        cash = 지금 쓸 수 있는 현금: 이보다 많이는 안 산다 (스킬은 portfolio.json 의 cash 로 읽음)."""
        budget = cash if budget is None else budget
        self._write_config(limits, budget=budget)
        self._write("plan.json", self._plan_doc(plan))
        pf = self._write("size-portfolio.json", {"cash": _num(cash)})  # 다른 파일: check.py 용 portfolio.json 은 그대로
        doc = self._answer("size", ["--plan", "trader/plan.json", "--config", "trader/config.json",
                                    "--budget", str(budget), "--portfolio", str(pf), "--json", *self._now_args()])
        self.refusal = (doc.get("sizing") or {}).get("refusal")  # 수량 0 일 때 기록에 남길 이유
        if not doc.get("orders"):
            return 0
        return int(doc["sizing"]["qty"])

    def risk_check(self, plan: ExitPlan, qty: int, limits: Limits) -> tuple[bool, list[str]]:
        self._write_config(limits)
        order = {"symbol": plan.symbol, "side": "buy", "qty": str(int(qty)), "type": "market",
                 "time_in_force": "day", "order_class": "bracket",
                 "take_profit_limit_price": "%.2f" % plan.target, "stop_loss_stop_price": "%.2f" % plan.stop,
                 "plan": {"entry": float(plan.entry), "stop": float(plan.stop), "target": float(plan.target),
                          "risk_per_share": float(plan.risk_per_share),
                          "max_loss": float(plan.risk_per_share * int(qty))}}
        self._write("orders.json", {"created_by": "laoer-daytrade", "orders": [order]})
        doc = self._answer("risk", ["--orders", "trader/orders.json", "--config", "trader/config.json",
                                    "--json", "--no-write", *self._now_args()])
        res = (doc.get("results") or [{}])[0]
        return res.get("verdict") == "PASS", [str(x) for x in res.get("reasons", [])]

    # -------------------------------------------------- news

    def news(self, symbol: str, timeout: float = NEWS_TIMEOUT) -> list[dict]:
        """최근 24시간 야후 헤드라인 (꼬리표 tags 포함). 야후 조회가 안 되면 SkillError.
        스킬은 설명문까지 보고 꼬리표를 달아서, 제목에 실적 단어가 없으면 earnings 는 뺀다 (halt 등은 그대로)."""
        sym = symbol.upper()
        doc = self._answer("news", ["--tickers", sym, "--no-sec", "--no-moves", "--all", "--hours", "24", "--dry-run",
                                    "--json", *self._now_args(), *self._offline_args("news")], timeout)
        bad = [str(n) for n in doc.get("notes") or [] if str(n).startswith("headlines for")]
        if bad:
            raise SkillError("news: " + "; ".join(bad))
        items = [it for it in doc.get("items") or [] if isinstance(it, dict)]
        for it in items:
            if "earnings" in (it.get("tags") or []) and not EARNINGS_TITLE.search(str(it.get("title") or "")):
                it["tags"] = [t for t in it["tags"] if t != "earnings"]
        return items

    # -------------------------------------------------- state for check.py

    def write_state(self, entries_today: list[dict], positions: list[dict], cash: Decimal,
                    prices: dict[str, Decimal]) -> None:
        """entries_today: [{symbol, qty, max_loss, stop?, side?, date?, at?}] placed today (New York date).
        positions: [{symbol, qty, entry, date?}]. Writes broker.json, portfolio.json and prices.json."""
        now = self._now()
        ny = to_ny(now)
        today = ny.date().isoformat()
        stamp = ny.replace(microsecond=0).isoformat()
        utc = _utc_naive(now).strftime("%Y-%m-%dT%H:%M:%SZ")
        orders = []
        for e in entries_today:
            rec = {"at": e.get("at") or stamp, "date": e.get("date") or today, "status": "placed",
                   "symbol": str(e["symbol"]).upper(), "side": e.get("side", "buy"), "kind": "entry",
                   "qty": str(e.get("qty", ""))}
            if e.get("max_loss") is not None:
                rec["max_loss"] = round(float(e["max_loss"]), 2)
            if e.get("stop") is not None:
                rec["stop"] = float(e["stop"])
            orders.append(rec)
        self._write("state/broker.json", {"orders": orders})
        pos = []
        for p in positions:
            sym, qty = str(p["symbol"]).upper(), _num(p["qty"])
            cost = round(float(_dec(p["entry"]) * _dec(p["qty"])), 2)
            pos.append({"ticker": sym, "shares": qty,
                        "lots": [{"id": "%s-1" % sym, "date": p.get("date") or today, "shares": qty,
                                  "cost": cost}]})
        self._write("portfolio.json", {"cash": round(float(cash), 2), "positions": pos})
        self._write("prices.json", {
            "as_of": utc, "source": "laoer-daytrade",
            "prices": {str(s).upper(): float(v) for s, v in prices.items()},
            "detail": {str(s).upper(): {"time": utc, "fetched": utc, "source": "toss"} for s in prices}})
