"""단타 journal: 거래가 끝날 때마다, 진입하지 않은 후보마다 한 줄씩 덧붙인다 (JSON Lines, 기존 줄은 고치지 않음).

state/daytrade/journal.jsonl 이 원본. 대시보드에는 fill_price 만 뺀 공개본(JSON·CSV)이 올라간다:
금액·수량·계좌 정보는 처음부터 넣지 않고, 사유 글의 $ 금액·주 수는 가린다.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

_BASE = ("kind", "paper", "date", "symbol", "setup", "entry_time", "entry_evidence", "timemachine_odds", "timemachine_stats", "stop_rule",
          "target_r", "approved", "fill_price", "slippage", "exit_time", "exit_reason", "pnl_r", "mae_r", "mfe_r",
          "rule_violation", "reject_reason")
# 체결 실측 (검증용, 매매엔 안 씀). 모의(fill_measured False)의 미끄러짐은 지정가 그대로라 측정값이 아니다. CSV 에선 기존 칸 뒤(CTX 다음)에 붙는다
FILL = ("signal_bar", "signal_close", "order_limit", "order_time", "fill_time", "next_open", "planned_risk", "fill_measured",
        "slip_signal_bps", "slip_next_open_bps", "r_impact_signal", "r_impact_next_open")
FIELDS = _BASE + FILL
PRIVATE = ("fill_price", "signal_close", "order_limit", "next_open", "planned_risk")  # 가격 원값: 공개본엔 bps·R·시각만
# 손절 거래의 청산 정황 (장 마감 뒤 kind=context 줄로 덧붙고, 공개본·CSV 에서 그 거래 줄 뒤쪽 칸으로 합쳐진다). %·배수·있음/없음만
CTX = ("ctx_index", "ctx_index_pct", "ctx_exit_vol_x", "ctx_news")
EVIDENCE = ("bar", "pctOver", "tossPctOver", "volX", "minVolX")
STOP_SLIP_R = Decimal("-1.25")   # 손절인데 이보다 나쁘면 미끄러짐 위반
FLAT_GRACE_SEC = 120

HELD = "보유 종목"  # 이 사유로 건너뛴 후보는 공개본에서 뺀다: 사용자가 토스에서 직접 든 종목이 드러나지 않게
Q = Decimal("0.01")
# 탈락 사유는 ':' 앞 분류만 공개 (뒤에는 가격·수량·금액이 섞일 수 있음)


# 수량 단계(trader-budget·trader-kr-budget size.py) 거절 문구 → 공개해도 되는 분류. 가격·금액은 빼고 손익비 두 숫자만 나간다
SIZE_WHY = ((r"(?:손익비|reward:risk) (-?\d+\.\d+) .*?(?:최소|minimum) (\d+(?:\.\d+)?)", "손익비 부족 {} < {}"),
            (r"거래당 최대 손실|max loss per trade", "1주 손실이 한도 초과"),
            (r"1주가 .*한도를 넘|one share of .* costs", "1주 가격이 한도 초과"),
            (r"손절 때 비용", "수수료·세금이 너무 큼"),
            (r"최소 주문|minimum order", "최소 주문 금액 미달"))


def public_text(text) -> str | None:
    """공개해도 되는 글만. 탈락 사유는 분류만, timemachine 판정 첫 줄(영문, % 와 R 만)은 그대로."""
    t = str(text or "").strip()
    if not t:
        return None
    if t.startswith(("Close to", "Leans toward", "Strongly toward", "No replay")):  # timemachine 판정 첫 줄: % 와 R 만
        return t.splitlines()[0][:200]
    if t.startswith(("주문 없음:", "수량 0:")):
        for pat, label in SIZE_WHY:
            if m := re.search(pat, t):
                return f"{t.split(':', 1)[0]} · {label.format(*m.groups())}"
    return re.split(r"[:(]", t, maxsplit=1)[0].strip()[:60]


def vol_why(text) -> str | None:
    """'거래량 미달: 0.60배 < 1.5배' → '0.60배 < 1.5배' (대시보드 세부 줄용, 배수만). 다른 사유는 None."""
    m = re.fullmatch(r"거래량 미달: ([\d.]+배 < [\d.e+-]+배)", str(text or ""))
    return m[1] if m else None


# trader-risk BLOCK 사유의 분류 단어 (check.py 'stop: ...', 'loss: ...'). 이 목록 밖 글은 공개하지 않는다
RISK_KEYS = ("stop", "loss", "target", "reward", "daily loss", "trades", "daily limit", "pdt", "duplicate", "cash",
             "position", "size", "price", "blocked", "window", "asset", "short", "format")


# 국장 trader-kr-risk BLOCK 사유의 분류 단어 (check.py '손실: ...', '시간: ...'). 국장 엔진이 남기는 'BLOCK: ...' · '위험 점검 다시 BLOCK: ...' 에만 씀
KR_RISK_KEYS = ("상태 모름", "종목", "유의", "형식", "계획 날짜", "공매도", "가격", "차단 목록", "금액", "현금", "종목 한도", "손절",
                "비용", "손실", "목표", "손익비", "가격제한", "하루 손실", "거래 수", "중복", "하루 주문", "시간", "공시")
RISK_HEADS = (("risk BLOCK:", RISK_KEYS), ("위험 점검 다시 BLOCK:", KR_RISK_KEYS), ("BLOCK:", KR_RISK_KEYS))  # 미장 / 국장 (시장마다 제 목록만)


def risk_why(text) -> list[str]:
    """'risk BLOCK: loss: ...; reward:risk: ...' → ['loss', 'reward'] (국장 'BLOCK: 손실: ...' → ['손실']).
    분류 단어만 (금액·수량·종목 글은 안 나감), 모르면 ['other']."""
    t = str(text or "")
    head, keys = next(((h, k) for h, k in RISK_HEADS if t.startswith(h)), (None, None))
    if head is None:
        return []
    out = []
    for part in t[len(head):].split(";"):
        k = part.split(":", 1)[0].strip()
        k = k.lower() if keys is RISK_KEYS else k
        if k in keys and k not in out:
            out.append(k)
    return out or ["other"]


def _d(v) -> Decimal | None:
    try:
        return None if v in (None, "") else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def _q(v: Decimal | None) -> str | None:
    return None if v is None else str(v.quantize(Q))


def evidence(basis: dict | None) -> dict | None:
    """진입 근거에서 % 로 된 값만 (가격 없이)."""
    if not basis:
        return None
    out = {k: basis.get(k) for k in ("bar", "pctOver", "volX", "minVolX")}
    hi, close = _d(basis.get("tossOrHigh")), _d(basis.get("tossClose"))
    out["tossPctOver"] = _q((close / hi - 1) * 100) if hi and close else None
    return {k: out.get(k) for k in EVIDENCE}


def target_r(rule) -> float | None:
    try:
        return float(str(rule).strip().upper().rstrip("R"))
    except ValueError:
        return None


def fill_fields(trade: dict, entry, stop, signal) -> dict:
    """체결 실측 칸. trade["fill"] = {order_at, fill_at, limit, next_open, measured} (없으면 전부 빈 값, 옛 거래 그대로).
    미끄러짐은 신호 종가·다음 봉 시가 기준을 이름으로 나눠 bps, R 영향 = 체결가 차이 / 계획 위험(주문 지정가 - 손절)."""
    f = trade.get("fill") or {}
    limit, nxt = _d(f.get("limit")), _d(f.get("next_open"))
    risk = limit - stop if limit is not None and stop is not None else None
    bps = lambda ref: _q((entry / ref - 1) * 10000) if entry is not None and ref else None  # noqa: E731
    rr = lambda ref: _q((entry - ref) / risk) if entry is not None and ref and risk and risk > 0 else None  # noqa: E731
    return {"signal_bar": (trade.get("basis") or {}).get("bar"), "signal_close": _q(signal), "order_limit": _q(limit),
            "order_time": f.get("order_at"), "fill_time": f.get("fill_at"), "next_open": _q(nxt), "planned_risk": _q(risk),
            "fill_measured": f.get("measured"), "slip_signal_bps": bps(signal), "slip_next_open_bps": bps(nxt),
            "r_impact_signal": rr(signal), "r_impact_next_open": rr(nxt)}


def trade_row(trade: dict, *, ny_time, setup: str = "orb", flat_by: datetime | None = None,
              max_loss: Decimal | None = None, pnl: Decimal | None = None) -> dict:
    """끝난 거래 한 줄. trade 는 장부 기록(entry/exit/stop/basis/lo/hi/opened/closed ...), ny_time(iso)->'HH:MM'."""
    b = trade.get("basis") or {}
    entry, exit_, stop = _d(trade.get("entry")), _d(trade.get("exit")), _d(trade.get("stop"))
    risk = entry - stop if entry is not None and stop is not None else None
    r = (lambda p: _q((p - entry) / risk) if p is not None and risk and risk > 0 else None)
    signal = _d(b.get("close"))
    pnl_r = r(exit_)
    lo, hi = _d(trade.get("lo")), _d(trade.get("hi"))
    lo = min(x for x in (lo, exit_, entry) if x is not None) if entry is not None else lo
    hi = max(x for x in (hi, exit_, entry) if x is not None) if entry is not None else hi
    bad = []
    if not trade.get("basis"):
        bad.append("근거 없음 (재시작으로 이어받은 포지션)")
    if trade.get("reason") == "stop" and pnl_r is not None and Decimal(pnl_r) < STOP_SLIP_R:
        bad.append(f"손절 미끄러짐 ({pnl_r}R)")
    try:
        if flat_by and (datetime.fromisoformat(trade["closed"]) - flat_by).total_seconds() > FLAT_GRACE_SEC:
            bad.append("마감 정리 시각을 넘겨 청산")
    except (KeyError, TypeError, ValueError):
        pass
    if max_loss is not None and pnl is not None and pnl < -max_loss:
        bad.append("1회 손실 한도 초과")
    return {**fill_fields(trade, entry, stop, signal), "kind": "trade", "paper": trade.get("paper"), "date": trade.get("date"), "symbol": trade.get("symbol"), "setup": setup,
            "entry_time": ny_time(trade.get("opened")), "entry_evidence": evidence(trade.get("basis")),
            "timemachine_odds": (str(b.get("odds") or "").splitlines() or [None])[0], "stop_rule": b.get("stopRule"),
            "target_r": target_r(b.get("target")), "approved": True, "fill_price": _q(entry),
            "slippage": _q((entry / signal - 1) * 100) if entry is not None and signal else None,
            "exit_time": ny_time(trade.get("closed")), "exit_reason": trade.get("reason"), "pnl_r": pnl_r,
            "mae_r": r(lo), "mfe_r": r(hi), "rule_violation": "; ".join(bad), "reject_reason": None}


def candidate_row(*, date, symbol, entry_time, basis: dict | None, reason, params: dict, setup: str = "orb",
                  paper: bool | None = None) -> dict:
    """진입하지 않은 후보 한 줄 (탈락 사유와 함께)."""
    return {"kind": "candidate", "paper": paper, "date": date, "symbol": symbol, "setup": setup, "entry_time": entry_time,
            "entry_evidence": evidence(basis), "timemachine_odds": None, "stop_rule": params.get("stop"),
            "target_r": target_r(params.get("target")), "approved": False, "fill_price": None, "slippage": None,
            "exit_time": None, "exit_reason": None, "pnl_r": None, "mae_r": None, "mfe_r": None,
            "rule_violation": "", "reject_reason": str(reason or "")[:300]}


def whatif_row(cand: dict, w: dict) -> dict:
    """건너뛴 후보를 샀다면 (장 마감 뒤, 그날 실제 5분봉 재현). 후보 줄은 그대로 두고 따로 한 줄. 가격 없이 R 만."""
    return {**{k: cand.get(k) for k in FIELDS}, "kind": "whatif", "approved": False, "fill_price": None, "slippage": None,
            **{k: w.get(k) for k in ("exit_time", "exit_reason", "pnl_r", "mae_r", "mfe_r")}}


# 잠그는 바이트: 내용 밖(파일 끝 너머). Windows 잠금은 강제라 내용 바이트를 잠그면 그동안 대시보드 읽기가 실패한다
_LOCK_AT = 2**31 - 2


@contextmanager
def _locked(f):
    """다른 프로세스·스레드의 append 와 겹치지 않게 (Windows msvcrt 는 10초까지 기다린 뒤 OSError)."""
    if os.name == "nt":
        import msvcrt
        f.seek(_LOCK_AT)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            f.seek(_LOCK_AT)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def append(path: Path, row: dict, fields: tuple | None = FIELDS) -> None:
    """한 줄 덧붙이기 (기존 줄은 고치지 않음). 잠근 채 한 번에 쓰고 디스크까지 내린다(fsync): PC 가 꺼져도 앞 줄은 남고,
    앞서 죽으면서 반쯤 쓴 줄이 있으면 줄을 바꿔 새 줄이 그 뒤에 붙어 같이 깨지지 않게 한다 (반쪽 줄은 read 가 건너뜀)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = row if fields is None else {k: row.get(k) for k in fields}  # None: 그대로 (국장 주간 제안 같은 다른 기록)
    line = (json.dumps(doc, ensure_ascii=False) + "\n").encode("utf-8")
    with open(path, "a+b") as f, _locked(f):
        end = f.seek(0, os.SEEK_END)
        if end:
            f.seek(end - 1)
            if f.read(1) != b"\n":
                line = b"\n" + line
        f.write(line)  # "a" 모드라 위치와 상관없이 끝에 붙는다
        f.flush()
        os.fsync(f.fileno())


def read(path: Path) -> list[dict]:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")  # 정전으로 글자 중간에서 잘린 줄도 그 줄만 버리게
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue  # 죽으면서 반쯤 쓴 줄
    return out


def _ctx_key(r: dict) -> tuple:
    return r.get("date"), r.get("symbol"), r.get("entry_time")


def bar_ctx(bars: dict, entry_hm, exit_hm, open_min: int) -> tuple[str | None, str | None]:
    """(진입~청산 변화 %, 청산 직전 봉 거래량 배수). bars = {5분 슬롯: {"c", "v"}}. 직전 봉 = 그 시각에 이미 끝난 마지막 5분봉,
    배수 = 두 스킬의 진입 volume_x 와 같은 식 (그 봉 ÷ 처음 15분 봉 평균)."""
    def slot(hm):
        h, m = (int(x) for x in str(hm).split(":"))
        return (h * 60 + m - open_min) // 5 - 1
    a, b = slot(entry_hm), slot(exit_hm)
    pct = vol = None
    if a < b and a in bars and b in bars and bars[a]["c"]:  # 같은 봉 안에 끝난 거래는 변화를 모름
        pct = f"{(bars[b]['c'] / bars[a]['c'] - 1) * 100:.2f}"
    avg = sum(bars[i].get("v") or 0 for i in range(3)) / 3 if all(i in bars for i in range(3)) else 0
    if avg and b in bars:
        vol = f"{(bars[b].get('v') or 0) / avg:.2f}"
    return pct, vol


def add_context(path: Path, date: str, fetch, between=lambda: None) -> list[dict]:
    """그날 손절 거래마다 fetch(거래 줄) -> CTX 값 을 한 줄씩 덧붙인다 (한 번만). 못 구하면 빈 값."""
    rows = [r for r in read(path) if r.get("date") == date]
    seen = {_ctx_key(r) for r in rows if r.get("kind") == "context"}
    out = []
    for r in rows:
        if r.get("kind") != "trade" or r.get("exit_reason") != "stop" or _ctx_key(r) in seen:
            continue
        between()
        try:
            got = fetch(r)
        except Exception:  # noqa: BLE001 — 기록용
            got = {}
        row = {"kind": "context", "paper": r.get("paper"), "date": date, "symbol": r.get("symbol"),
               "entry_time": r.get("entry_time"), **{k: got.get(k) for k in CTX}}
        append(path, row, fields=None)
        seen.add(_ctx_key(r))
        out.append(row)
    return out


def public(rows: list[dict]) -> list[dict]:
    out = []
    ctx = {_ctx_key(r): r for r in rows if r.get("kind") == "context"}
    for r in rows:
        if str(r.get("reject_reason") or "").startswith(HELD) or r.get("kind") == "context":
            continue
        p = {k: (public_text(v) if k in ("reject_reason", "timemachine_odds") else v) for k, v in r.items() if k not in PRIVATE}
        if r.get("kind") == "trade" and r.get("exit_reason") == "stop" and (c := ctx.get(_ctx_key(r))):
            p.update({k: c.get(k) for k in CTX})
        why = risk_why(r.get("reject_reason"))
        if why:
            p["risk_why"] = why  # 화면이 '위험 점검에서 걸린 이유'를 쉬운 말로 보여 줌
        out.append(p)
    return out


def to_csv(rows: list[dict]) -> str:
    cols = [k for k in _BASE if k not in PRIVATE] + list(CTX) + [k for k in FILL if k not in PRIVATE]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(k) is None else json.dumps(r[k], ensure_ascii=False) if isinstance(r.get(k), dict)
                    else r[k] for k in cols])
    return buf.getvalue()


def stats(rows: list[dict]) -> dict:
    """거래 줄들의 표본 수·승률·평균 R."""
    rs = [float(r["pnl_r"]) for r in rows if r.get("kind") == "trade" and r.get("pnl_r") is not None]
    if not rs:
        return {"n": 0, "win": None, "avg_r": None}
    return {"n": len(rs), "win": sum(1 for x in rs if x > 0) / len(rs), "avg_r": sum(rs) / len(rs)}


SLIP_PCT = 0.30   # 신호 봉 종가보다 이만큼(%) 넘게 벗어나 체결되면 이상 거래
NEAR_STOP_R = -0.8  # 손절로 끝나지 않았는데 MAE 가 이만큼 내려갔으면 손절 근처
GIVEBACK_R = 1.0  # MFE 가 청산 R 보다 이만큼 크면 수익을 많이 돌려줌
REASON_KO = {"target": "목표가", "stop": "손절", "flat": "마감 정리", "manual": "전량 매도"}


def _f(v) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def recaps(rows: list[dict], paper: bool | None = None, limit: int = 30) -> list[dict]:
    """그날 journal 로 만든 규칙 기반 복기 (AI 없이), 최근 날짜 먼저. rows 는 공개본(금액·수량 없음)."""
    days: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("date") and (paper is None or r.get("paper") in (None, paper)):
            days.setdefault(r["date"], []).append(r)
    out = []
    for date in sorted(days, reverse=True)[:limit]:
        trades = [r for r in days[date] if r.get("kind") == "trade"]
        cands = [r for r in days[date] if r.get("kind") == "candidate"]
        rs = [x for x in (_f(t.get("pnl_r")) for t in trades) if x is not None]
        notes = []
        for t in trades:
            who = f"{t.get('symbol')} {t.get('entry_time') or ''}".strip()
            pnl, mae, mfe, slip = _f(t.get("pnl_r")), _f(t.get("mae_r")), _f(t.get("mfe_r")), _f(t.get("slippage"))
            if t.get("rule_violation"):
                notes.append(f"{who}: 규칙 위반 ({t['rule_violation']})")
            if slip is not None and abs(slip) >= SLIP_PCT:
                notes.append(f"{who}: 체결이 신호 종가보다 {slip:+.2f}%")
            if mae is not None and mae <= NEAR_STOP_R and t.get("exit_reason") != "stop":
                notes.append(f"{who}: 손절 근처까지 밀림 (MAE {mae:.2f}R)")
            if mfe is not None and pnl is not None and mfe >= GIVEBACK_R and mfe - pnl >= GIVEBACK_R:  # 수익권까지 갔다가 많이 돌려줌
                notes.append(f"{who}: 최대 +{mfe:.2f}R 까지 갔다가 {pnl:+.2f}R 로 끝남")
        reasons: dict[str, int] = {}
        for c in cands:
            k = public_text(c.get("reject_reason")) or "사유 없음"
            reasons[k] = reasons.get(k, 0) + 1
        top = sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        out.append({"date": date, "trades": len(trades), "wins": sum(1 for x in rs if x > 0), "losses": sum(1 for x in rs if x <= 0),
                    "totalR": None if not rs else f"{sum(rs):.2f}",
                    "list": [{"symbol": t.get("symbol"), "entry": t.get("entry_time"), "exit": REASON_KO.get(t.get("exit_reason"), t.get("exit_reason")),
                              "r": t.get("pnl_r")} for t in trades],
                    "notes": notes, "skipped": len(cands), "topReasons": [{"reason": k, "n": n} for k, n in top]})
    return out
