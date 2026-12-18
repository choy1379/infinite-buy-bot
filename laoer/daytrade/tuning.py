"""단타 주간 규칙 수정안. 한 번에 변수 하나, 표본과 근거를 붙여 제안만 한다 (적용은 사용자가).

위험 한도 키는 메뉴에 없으므로 어떤 경우에도 바뀌지 않는다.
"""
from __future__ import annotations

import math
from typing import Callable


MENU: dict[str, tuple[str, ...]] = {
    "stop": ("or-mid", "or-low", "atr:1"),
    "target": ("1.5R", "2R", "2.5R", "3R"),
    "min_volume_x": ("0", "1", "1.5", "2"),
}
MIN_SAMPLES = 30
MIN_GAIN = 0.02
INF = float("inf")
# 표에 보이는 구간 / 0·1.5·2 판단(30건)에 쓰는 구간. 판단 구간은 잘게 나누지 않는다 (나누면 30건 규칙이 더 빡빡해짐)
SHOW_SPANS = (("<0.5배", -INF, 0.5), ("0.5–1배", 0.5, 1.0), ("1–1.5배", 1.0, 1.5), ("1.5–2배", 1.5, 2.0), ("≥2배", 2.0, INF))
JUDGE_SPANS = (("<1.5배", -INF, 1.5),) + SHOW_SPANS[3:]
# 1.0 이 현재값이거나 후보일 때만 1배에서 한 번 더 나눔 (그 외엔 위 구간 그대로)
JUDGE_1 = (("<1배", -INF, 1.0), ("1–1.5배", 1.0, 1.5)) + SHOW_SPANS[3:]
SKIP_LOOK_R = 0.2   # 이 거름 사유로 건너뛴 후보가 샀다면 평균 이만큼 이상이면 완화 제안 (제안만)
# 샀다면 성적으로 완화를 제안해도 되는 거름 사유 (시장별 허용 목록). 여기 없는 것(손실 한도·손익비·수량·현금·하루 한도·
# 시간·공시·뉴스·AI 보류 등 스킬 위험 규칙)은 데이터가 좋아도 제안하지 않는다. 미장은 거래량 배수(MENU)만 푼다.
LOOSENABLE = {"us": (), "kr": ("타임머신 손절 쪽", "늦은 신호")}


def first_whatifs(rows: list[dict]) -> list[dict]:
    """'샀다면' 줄, 같은 날 같은 종목은 첫 줄만 (거의 같은 결과가 표본을 부풀리지 않게). kind 는 trade 로."""
    out, first = [], set()
    for r in rows:
        k = (r.get("date"), r.get("symbol"))
        if r.get("kind") == "whatif" and r.get("pnl_r") is not None and k not in first:
            first.add(k)
            out.append({**r, "kind": "trade"})
    return out


def by_reason(rows: list[dict]) -> list[tuple[str, dict]]:
    """건너뛴 사유별 (사유, 표본·승률·평균 R), 표본 많은 순."""
    from .journal import HELD, public_text, stats
    by: dict[str, list[dict]] = {}
    for r in first_whatifs([r for r in rows if not str(r.get("reject_reason") or "").startswith(HELD)]):  # 보유 종목은 공개 문구에 안 나가게
        by.setdefault(public_text(r.get("reject_reason")) or "사유 없음", []).append(r)
    return sorted(((k, stats(v)) for k, v in by.items()), key=lambda kv: -kv[1]["n"])


def skip_proposals(rows: list[dict], market: str) -> list[str]:
    return [f"제안: '{k}' 조건을 풀면 이 후보들은 평균 {s['avg_r']:+.2f}R (표본 {s['n']}건, 승률 {s['win'] * 100:.0f}%, 그날 5분봉 재현) — 승인 전에는 바꾸지 않음"
            for k, s in by_reason(rows)
            if k in LOOSENABLE[market] and s["n"] >= MIN_SAMPLES and s["avg_r"] >= SKIP_LOOK_R]


def _norm(key: str, value) -> str | float | None:
    """메뉴 안의 값이면 정규형(min_volume_x 는 float, 나머지는 문자열), 아니면 None."""
    if key not in MENU:
        return None
    if key == "min_volume_x":
        try:
            num = float(str(value).strip())
        except ValueError:
            return None
        return num if num in (0.0, 1.0, 1.5, 2.0) else None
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
    from .journal import stats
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
    wi = first_whatifs(rows)
    if wi:
        parts = by_reason(rows)
        notes.append("건너뛴 후보를 샀다면 (그날 실제 5분봉 재현, 참고): " +
                     " · ".join(f"{k} {s['n']}건 평균 {s['avg_r']:+.2f}R" for k, s in parts[:4]))
        notes += skip_proposals(rows, "us")
    vt = volume_table(rows, params.get("min_volume_x"))
    notes.append("거래량 배수 구간 (journal" + ("+샀다면" if wi else "") + "): " + (" · ".join(
        f"{b['label']} {b['n']}건 승률 {b['win'] * 100:.0f}% 평균 {b['avgR']:+.2f}R 합계 {b['totalR']:+.2f}R"
        for b in vt["buckets"] if b["n"]) or "거래량 배수가 남은 표본 없음"))
    cur = next(c for c in vt["thresholds"] if c["verdict"] == "현재")
    menu_x = {float(v) for v in MENU["min_volume_x"]}  # 0.5 는 표시만, 제안하지 않음
    thin = {lab for c in vt["thresholds"] if c["x"] in menu_x for lab in c.get("thin") or []}  # 실제 비교에 걸린 모자란 구간만
    if thin:
        notes.append(f"거래량 구간 표본 {MIN_SAMPLES}건 미만: " +
                     ", ".join(f"{b['label']} {b['n']}건" for b in _buckets(volume_rows(rows), JUDGE_SPANS) if b["label"] in thin) +
                     " — 이 구간이 걸린 기준 비교는 데이터 부족, 바꾸지 않음")
    for c in vt["thresholds"]:
        if c["verdict"] == "현재" or c["x"] not in menu_x or not c["n"] or not cur["n"]:
            continue
        tried.append((c["avgR"] - cur["avgR"], c["verdict"] != "데이터 부족",
                      f"min_volume_x {cur['x']:g} → {c['x']:g}: journal{'(거래+샀다면)' if wi else ''} 평균 {cur['avgR']:+.2f}R (표본 {cur['n']}) → "
                      f"{c['avgR']:+.2f}R (표본 {c['n']}), 승률 {c['win'] * 100:.0f}%"))
    ok = [t for t in tried if t[1] and t[0] >= MIN_GAIN - 1e-9]
    if ok:
        best = max(ok, key=lambda t: t[0])
        notes.append(f"제안: {best[2]}")
    else:
        notes.append(f"제안 없음 (표본 {MIN_SAMPLES} 이상이면서 {MIN_GAIN}R 이상 나은 후보 없음)")
    for t in sorted(tried, key=lambda t: -t[0])[:4]:
        if not ok or t is not max(ok, key=lambda t: t[0]):
            notes.append(f"참고 {t[2]}" + ("" if t[1] else f" — 표본 부족: 데이터 부족 ({MIN_SAMPLES}건 미만), 바꾸지 않음"))
    notes.append("승인 전에는 바꾸지 않습니다. 적용하려면 config.toml [daytrade] 값을 직접 바꾸세요")
    return notes


def volume_rows(rows: list[dict]) -> list[dict]:
    """거래 + 건너뛴 후보 '샀다면'(같은 날 같은 종목은 첫 줄만) 중 거래량 배수와 R 이 있는 줄 (kind 는 trade 로)."""
    out, first = [], set()
    for r in rows:
        if r.get("kind") == "whatif":
            k = (r.get("date"), r.get("symbol"))
            if r.get("pnl_r") is None or k in first:
                continue
            first.add(k)
        elif r.get("kind") != "trade":
            continue
        try:  # 숫자가 아닌 volX·R 한 줄이 공개 대시보드 생성을 멈추지 않게 거른다
            if not (math.isfinite(float((r.get("entry_evidence") or {}).get("volX"))) and math.isfinite(float(r.get("pnl_r")))):
                continue
        except (TypeError, ValueError):
            continue
        out.append({**r, "kind": "trade"})
    return out


def _vstats(rs: list[dict]) -> dict:
    from .journal import stats
    s = stats(rs)
    return {"n": s["n"], "win": s["win"] or 0.0, "avgR": s["avg_r"] or 0.0, "totalR": (s["avg_r"] or 0.0) * s["n"]}


def _buckets(known: list[dict], spans) -> list[dict]:
    return [{"label": lab, **_vstats([t for t in known if lo <= float(t["entry_evidence"]["volX"]) < hi])}
            for lab, lo, hi in spans]


def volume_table(rows: list[dict], min_volume_x) -> dict:
    """거래량 배수 구간별 성과와 min_volume_x 후보(0·0.5·1·1.5·2) 비교. R 만 (금액·수량 없음). 판단만 하고 적용은 안 함.
    0.5 후보는 표시만 (MENU 밖): 주간 제안 대상이 아니고, 나아도 '참고'."""
    known = volume_rows(rows)
    cur_x = float(min_volume_x or 0)
    at = lambda x: _vstats([t for t in known if float(t["entry_evidence"]["volX"]) >= x])
    buckets, judged, judged1 = _buckets(known, SHOW_SPANS), _buckets(known, JUDGE_SPANS), _buckets(known, JUDGE_1)
    th = [{"x": x, **at(x)} for x in (0.0, 0.5, 1.0, 1.5, 2.0)]
    cur = next((c for c in th if c["x"] == cur_x), None) or {"x": cur_x, **at(cur_x)}
    for c in th:
        menu = _norm("min_volume_x", c["x"]) is not None
        spans, bs = (JUDGE_1, judged1) if menu and 1.0 in (c["x"], cur_x) else (JUDGE_SPANS, judged) if menu else (SHOW_SPANS, buckets)
        # 비교에 걸린 구간(두 기준 중 낮은 쪽 이상) 하나라도 표본이 모자라면 데이터 부족 (전체 합이 아니라 구간별)
        thin = [b["label"] for b, (_, _, hi) in zip(bs, spans) if hi > min(c["x"], cur_x) and b["n"] < MIN_SAMPLES]
        if c["x"] == cur_x:
            c["verdict"] = "현재"
        elif thin:
            c["verdict"] = "데이터 부족"
            c["thin"] = thin
        elif c["avgR"] >= cur["avgR"] + MIN_GAIN - 1e-9:
            c["verdict"] = "제안 후보" if menu else "참고"
        else:
            c["verdict"] = "개선 부족"
    if cur not in th:
        th.append({**cur, "verdict": "현재"})
    return {"minVolX": cur_x, "minSamples": MIN_SAMPLES, "minGain": MIN_GAIN, "buckets": buckets, "thresholds": th}


def _s(key: str, v) -> str:
    """비교용: min_volume_x 는 0 과 0.0 을 같게."""
    try:
        return f"{float(v):g}" if key == "min_volume_x" and v is not None else str(v)
    except (TypeError, ValueError):
        return str(v)


def record_change(ledger, current: dict, date: str) -> str | None:
    """config.toml 규칙이 지난 실행과 다르면 직전 값을 장부에 남긴다 (되돌리기용). 바뀐 내용 문구 또는 None."""
    old = ledger.params or {}
    same = lambda k: _s(k, old.get(k)) == _s(k, current.get(k))
    if set(old) == set(current) and all(same(k) for k in current):
        return None
    ledger.params = dict(current)
    if not old:  # 첫 실행: 비교할 직전 값이 없다
        ledger.save()
        return None
    ledger.params_prev, ledger.params_prev_week = dict(old), date
    ledger.save()
    return ", ".join(f"{k} {_s(k, old.get(k))} → {_s(k, v)}" for k, v in current.items() if not same(k))


def revert(ledger) -> str:
    """직전 규칙 값을 알려 준다. config.toml 이 규칙의 원본이라 파일은 고치지 않는다 (사용자가 직접 되돌림)."""
    if not ledger.params_prev:
        return "[단타] 기록된 직전 설정이 없습니다"
    now = ledger.params or {}
    diff = [f"{k} = {_s(k, v) if k == 'min_volume_x' else repr(v)}" for k, v in ledger.params_prev.items() if _s(k, v) != _s(k, now.get(k))]
    return (f"[단타] {ledger.params_prev_week} 에 바뀌기 전 설정: " + (", ".join(diff) or "지금과 같음") +
            " — 되돌리려면 config.toml [daytrade] 에 이 값을 넣고 단타를 다시 시작하세요")
