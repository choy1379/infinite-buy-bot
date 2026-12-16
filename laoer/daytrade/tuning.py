"""단타 주간 규칙 수정안. 한 번에 변수 하나, 표본과 근거를 붙여 제안만 한다 (적용은 사용자가).

위험 한도 키는 메뉴에 없으므로 어떤 경우에도 바뀌지 않는다.
"""
from __future__ import annotations

from typing import Callable


MENU: dict[str, tuple[str, ...]] = {
    "stop": ("or-mid", "or-low", "atr:1"),
    "target": ("1.5R", "2R", "2.5R", "3R"),
    "min_volume_x": ("0", "1.5", "2"),
}
MIN_SAMPLES = 30
MIN_GAIN = 0.02
SKIP_LOOK_R = 0.2   # 이 거름 사유로 건너뛴 후보가 샀다면 평균 이만큼 이상이면 '살펴볼 만함' (제안만)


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


def valid(change) -> bool:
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


def propose_week(params: dict, replay: Callable[[dict], tuple[float, int]], rows: list[dict]) -> list[str]:
    """주 1회 규칙 수정안: 한 번에 변수 하나만 바꾼 후보들을 재현(손절·목표)과 journal(거래량 배수)로 재 보고,
    표본 MIN_SAMPLES 이상이고 MIN_GAIN R 이상 나은 것 하나만 제안한다. 적용은 하지 않는다 (사용자 승인 뒤 config 에서)."""
    from .journal import public_text, stats
    trades = [r for r in rows if r.get("kind") == "trade"]
    st = stats(trades)
    notes = [f"journal 거래 표본 {st['n']}" + (f" · 승률 {st['win'] * 100:.0f}% · 평균 {st['avg_r']:+.2f}R" if st["n"] else "")]
    tried: list[tuple[float, bool, str]] = []  # (개선 R, 표본 충분, 설명)
    try:
        cur_r, cur_n = replay(params)
    except Exception as e:  # noqa: BLE001
        cur_r, cur_n = None, 0
        notes.append(f"재현 실패 ({type(e).__name__}) — 손절·목표 후보는 건너뜀")
    for key in ("stop", "target"):
        if cur_r is None:
            break
        for val in MENU[key]:
            if val == str(params.get(key)):
                continue
            try:
                r, n = replay({**params, key: val})
            except Exception as e:  # noqa: BLE001
                notes.append(f"{key}={val} 재현 실패 ({type(e).__name__})")
                continue
            tried.append((r - cur_r, n >= MIN_SAMPLES,
                          f"{key} {params.get(key)} → {val}: 재현 기대값 {cur_r:+.2f}R → {r:+.2f}R, 표본 {n}세션"))
    # 건너뛴 후보 '샀다면' (장 마감 뒤 그날 실제 봉 재현): 거래량 배수 비교 표본에 더하고, 거름 사유별로 따로 보여 준다
    wi, first = [], set()
    for r in rows:  # 같은 날 같은 종목이 여러 봉에서 건너뛰어졌으면 첫 줄만 (거의 같은 결과가 표본을 부풀리지 않게)
        k = (r.get("date"), r.get("symbol"))
        if r.get("kind") == "whatif" and r.get("pnl_r") is not None and k not in first:
            first.add(k)
            wi.append({**r, "kind": "trade"})
    if wi:
        by: dict[str, list[dict]] = {}
        for r in wi:
            by.setdefault(public_text(r.get("reject_reason")) or "사유 없음", []).append(r)
        parts = sorted(((k, stats(v)) for k, v in by.items()), key=lambda kv: -kv[1]["n"])
        notes.append("건너뛴 후보를 샀다면 (그날 실제 5분봉 재현, 참고): " +
                     " · ".join(f"{k} {s['n']}건 평균 {s['avg_r']:+.2f}R" for k, s in parts[:4]))
        for k, s in parts:
            if s["n"] >= MIN_SAMPLES and s["avg_r"] >= SKIP_LOOK_R:
                notes.append(f"점검: '{k}' 로 건너뛴 후보가 표본 {s['n']}건에서 평균 {s['avg_r']:+.2f}R — "
                             "이 거름 조건이 좋은 거래를 막는지 살펴볼 만함 (자동으로 바꾸지 않음)")
    known = [t for t in trades + wi if (t.get("entry_evidence") or {}).get("volX") not in (None, "") and t.get("pnl_r") is not None]
    cur_x = float(params.get("min_volume_x") or 0)
    base = [t for t in known if float(t["entry_evidence"]["volX"]) >= cur_x]
    b = stats(base)
    for x in (0.0, 1.5, 2.0):
        if x == cur_x or not b["n"]:
            continue
        sub = stats([t for t in known if float(t["entry_evidence"]["volX"]) >= x])
        if not sub["n"]:
            continue
        tried.append((sub["avg_r"] - b["avg_r"], sub["n"] >= MIN_SAMPLES,
                      f"min_volume_x {cur_x:g} → {x:g}: journal{'(거래+샀다면)' if wi else ''} 평균 {b['avg_r']:+.2f}R (표본 {b['n']}) → "
                      f"{sub['avg_r']:+.2f}R (표본 {sub['n']}), 승률 {sub['win'] * 100:.0f}%"))
    ok = [t for t in tried if t[1] and t[0] >= MIN_GAIN - 1e-9]
    if ok:
        best = max(ok, key=lambda t: t[0])
        notes.append(f"제안: {best[2]}")
    else:
        notes.append(f"제안 없음 (표본 {MIN_SAMPLES} 이상이면서 {MIN_GAIN}R 이상 나은 후보 없음)")
    for t in sorted(tried, key=lambda t: -t[0])[:4]:
        if not ok or t is not max(ok, key=lambda t: t[0]):
            notes.append(f"참고 {t[2]}" + ("" if t[1] else " — 표본 부족"))
    notes.append("승인 전에는 바꾸지 않습니다. 적용하려면 config.toml [daytrade] 값을 직접 바꾸세요")
    return notes


def revert(ledger) -> str:
    if ledger.params_prev is None:
        return "[단타] 되돌릴 주간 조정이 없습니다"
    ledger.params = dict(ledger.params_prev)
    ledger.params_prev = None
    ledger.params_prev_week = None
    ledger.save()
    return "[단타] 주간 조정을 직전 설정으로 되돌렸습니다"
