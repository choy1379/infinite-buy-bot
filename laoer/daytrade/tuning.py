"""단타 주간 자기조정. AI 제안을 메뉴로 검증하고, 과거 재현으로 나을 때만 적용한다.

위험 한도 키는 메뉴에 없으므로 어떤 경우에도 바뀌지 않는다.
"""
from __future__ import annotations

from typing import Callable

from laoer.daytrade.ai import Change

MENU: dict[str, tuple[str, ...]] = {
    "stop": ("or-mid", "or-low", "atr:1"),
    "target": ("1.5R", "2R", "2.5R", "3R"),
    "min_volume_x": ("0", "1.5", "2"),
}
MIN_SAMPLES = 30
MIN_GAIN = 0.02


def _norm(key: str, value) -> str | float | None:
    """메뉴 안의 값이면 정규형(min_volume_x 는 float, 나머지는 문자열), 아니면 None."""
    if key not in MENU:
        return None
    if key == "min_volume_x":
        try:
            num = float(str(value).strip())
        except ValueError:
            return None
        return num if num in (0.0, 1.5, 2.0) else None
    v = str(value).strip()
    return v if v in MENU[key] else None


def valid(change: Change) -> bool:
    return _norm(change.key, change.value) is not None


def _fmt(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def evaluate(current: dict, candidate: dict,
             replay: Callable[[dict], tuple[float, int]]) -> tuple[bool, str]:
    cur_r, _ = replay(current)
    cand_r, n = replay(candidate)
    if n < MIN_SAMPLES:
        return False, f"표본 {n} < {MIN_SAMPLES}"
    if cand_r < cur_r + MIN_GAIN - 1e-9:
        return False, f"재현 기대값 {cur_r:+.2f}R → {cand_r:+.2f}R, 개선 {MIN_GAIN}R 미만"
    return True, f"재현 {n}세션 기대값 {cur_r:+.2f}R → {cand_r:+.2f}R, 표본 {n}"


def apply_week(ledger, ai, replay, week: dict, defaults: dict, week_key: str = "") -> list[str]:
    if not ai.available:
        return ["[단타] 주간 조정 건너뜀: AI 꺼짐"]
    week_key = week_key or str(week.get("week", ""))
    try:
        changes = ai.propose(week)
    except Exception as e:
        return [f"[단타] 주간 조정 건너뜀: AI 제안 실패 ({type(e).__name__})"]
    notes: list[str] = []
    running = {**defaults, **ledger.params}
    dirty = False
    try:
        for ch in changes:
            val = _norm(ch.key, ch.value)
            if val is None:
                notes.append(f"[단타] 주간 조정 미적용: 메뉴 밖 제안 {ch.key}={ch.value}")
                continue
            old = running.get(ch.key)
            if old == val:
                continue
            head = f"[단타] 주간 조정: {ch.key} {_fmt(old)} → {_fmt(val)}"
            try:
                ok, why = evaluate(running, {**running, ch.key: val}, replay)
            except Exception as e:
                notes.append(f"[단타] 주간 조정 {ch.key}={ch.value} 미적용: 재현 실패 ({type(e).__name__})")
                continue
            if not ok:
                notes.append(f"{head} 미적용: {why}")
                continue
            if ledger.params_prev_week != week_key or ledger.params_prev is None:
                ledger.params_prev = dict(ledger.params)
                ledger.params_prev_week = week_key
            running[ch.key] = val
            ledger.params = {**ledger.params, ch.key: val}
            dirty = True
            notes.append(f"{head} ({why})")
    finally:
        if dirty:
            ledger.save()
    return notes


def revert(ledger) -> str:
    if ledger.params_prev is None:
        return "[단타] 되돌릴 주간 조정이 없습니다"
    ledger.params = dict(ledger.params_prev)
    ledger.params_prev = None
    ledger.params_prev_week = None
    ledger.save()
    return "[단타] 주간 조정을 직전 설정으로 되돌렸습니다"
