"""단타 journal: 거래가 끝날 때마다, 진입하지 않은 후보마다 한 줄씩 덧붙인다 (JSON Lines, 기존 줄은 고치지 않음).

state/daytrade/journal.jsonl 이 원본. 대시보드에는 fill_price 만 뺀 공개본(JSON·CSV)이 올라간다:
금액·수량·계좌 정보는 처음부터 넣지 않고, 사유 글의 $ 금액·주 수는 가린다.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

FIELDS = ("kind", "date", "symbol", "setup", "entry_time", "entry_evidence", "timemachine_odds", "stop_rule",
          "target_r", "approved", "fill_price", "slippage", "exit_time", "exit_reason", "pnl_r", "mae_r", "mfe_r",
          "rule_violation", "reject_reason")
PRIVATE = ("fill_price",)
EVIDENCE = ("bar", "pctOver", "tossPctOver", "volX", "minVolX")
STOP_SLIP_R = Decimal("-1.25")   # 손절인데 이보다 나쁘면 미끄러짐 위반
FLAT_GRACE_SEC = 120

Q = Decimal("0.01")
# 시세(종목 가격)만 담는 탈락 사유: 글 그대로 공개. 나머지(risk·AI·토스 오류 등)는 수량·금액이 섞일 수 있어 ':' 앞 분류만
MARKET_ONLY = ("토스 돌파 아님", "토스·야후 가격 차이", "토스 1분봉 빠짐", "수량 0", "후보 처리 시간 초과", "미체결 취소",
               "스킬 진입 조건 미달")


def public_text(text) -> str | None:
    """공개해도 되는 글만 (허용 목록). 탈락 사유와 timemachine 판정(영문, % 만)."""
    t = str(text or "").strip()
    if not t:
        return None
    if t.startswith(MARKET_ONLY):
        return t[:200]
    if t.startswith(("Close to", "Leans toward", "Strongly toward", "No replay")):  # timemachine 판정 첫 줄: % 와 R 만
        return t.splitlines()[0][:200]
    return re.split(r"[:(]", t, maxsplit=1)[0].strip()[:60]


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
    return {"kind": "trade", "date": trade.get("date"), "symbol": trade.get("symbol"), "setup": setup,
            "entry_time": ny_time(trade.get("opened")), "entry_evidence": evidence(trade.get("basis")),
            "timemachine_odds": (str(b.get("odds") or "").splitlines() or [None])[0], "stop_rule": b.get("stopRule"),
            "target_r": target_r(b.get("target")), "approved": True, "fill_price": _q(entry),
            "slippage": _q((entry / signal - 1) * 100) if entry is not None and signal else None,
            "exit_time": ny_time(trade.get("closed")), "exit_reason": trade.get("reason"), "pnl_r": pnl_r,
            "mae_r": r(lo), "mfe_r": r(hi), "rule_violation": "; ".join(bad), "reject_reason": None}


def candidate_row(*, date, symbol, entry_time, basis: dict | None, reason, params: dict, setup: str = "orb") -> dict:
    """진입하지 않은 후보 한 줄 (탈락 사유와 함께)."""
    return {"kind": "candidate", "date": date, "symbol": symbol, "setup": setup, "entry_time": entry_time,
            "entry_evidence": evidence(basis), "timemachine_odds": None, "stop_rule": params.get("stop"),
            "target_r": target_r(params.get("target")), "approved": False, "fill_price": None, "slippage": None,
            "exit_time": None, "exit_reason": None, "pnl_r": None, "mae_r": None, "mfe_r": None,
            "rule_violation": "", "reject_reason": str(reason or "")[:300]}


def append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({k: row.get(k) for k in FIELDS}, ensure_ascii=False) + "\n")


def read(path: Path) -> list[dict]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue  # 죽으면서 반쯤 쓴 줄
    return out


def public(rows: list[dict]) -> list[dict]:
    return [{k: (public_text(v) if k in ("reject_reason", "timemachine_odds") else v)
             for k, v in r.items() if k not in PRIVATE} for r in rows]


def to_csv(rows: list[dict]) -> str:
    cols = [k for k in FIELDS if k not in PRIVATE]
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
