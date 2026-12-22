"""단타 알림 문구. 제목은 모두 `[단타]` 로 시작한다 (spec "알림 문구" 예시 형식).

AI 가 쓴 글(진입 이유·복기)은 모델 출력이라 길이를 자르고 디스코드 멘션(@everyone, @here, <@id>)을
무력화한 뒤에만 넣는다.
"""
from __future__ import annotations

import re
from decimal import Decimal

from laoer.notify import Message

REASON_MAX = 200
REVIEW_MAX = 1500
NOTE_MAX = 300
EXIT_LABELS = {"target": "목표 도달", "stop": "손절", "flat": "장 마감 전 청산", "manual": "전량 매도 명령",
               "open": "다음 거래일 시가 매도", "gapday": "갭 날이라 먼저 매도",
               "regime": "오르는 장이 끝나 매도"}


def usd(v) -> str:
    v = Decimal(str(v))
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


def signed(v) -> str:
    v = Decimal(str(v))
    return f"-${-v:,.2f}" if v < 0 else f"+${v:,.2f}"


def clean(text: str, limit: int) -> str:
    """모델 출력 → 알림에 넣을 수 있는 글: 멘션 무력화(@ 뒤에 폭 없는 공백) + 길이 제한."""
    t = re.sub(r"@", "@​", str(text or "").strip())
    if len(t) > limit:
        t = t[: limit - 1].rstrip() + "…"
    return t


def _mmdd(date: str) -> str:
    return f"{date[5:7]}/{date[8:10]}" if len(date) >= 10 else date


STOP_WORDS = {"or-mid": "개장 15분 범위 중간", "or-low": "개장 15분 범위 아래", "atr:1": "평균 변동폭 1배 아래",
              "day-low": "그날 저점 (15:55 까지만 감시)"}
NEXT_OPEN = "next-open"  # 마지막 1시간 진입: 목표 없이 다음 거래일 시가에 판다


def _r(rule) -> float | None:
    try:
        return float(str(rule).strip().upper().rstrip("R"))
    except ValueError:
        return None


def rule_words(stop, target, max_loss=None, min_volume_x=None) -> str:
    """규칙을 쉬운 말·달러로. 예: 손절 개장 15분 범위 중간 · 익절은 손절까지 거리의 0.5배 (지면 최대 약 -$50, 이기면 약 +$25)"""
    r = _r(target)
    t = f"익절은 손절까지 거리의 {r:g}배" if r is not None else \
        "15:00 매수 → 다음 거래일 시가 매도 (목표가 없음)" if target == NEXT_OPEN else f"익절 {target}"
    if r is not None and max_loss:
        t += f" (지면 최대 약 -{usd(max_loss)}, 이기면 약 +{usd(Decimal(str(max_loss)) * Decimal(str(r)))})"
    out = f"손절 {STOP_WORDS.get(str(stop), stop)} · {t}"
    if min_volume_x is not None:
        out += f" · 거래량 {float(min_volume_x):g}배 이상" if float(min_volume_x) else " · 거래량 조건 없음"
    return out


def _safe_rules(params: dict, max_loss=None) -> str:
    try:
        return rule_words(params.get("stop"), params.get("target"), max_loss, params.get("min_volume_x"))
    except Exception:  # noqa: BLE001 — 문구 하나 때문에 상태·시작 알림이 안 나가지 않게
        return f"stop={params.get('stop')} target={params.get('target')} min_volume_x={params.get('min_volume_x')}"


def basis_line(b: dict | None) -> str:
    """진입 근거 한 줄. 예: 근거 10:05 봉 종가 $183.20 > 레인지 고가 $182.10 (+0.60%) · 토스 $183.18 > $182.05 · ..."""
    if not b:
        return ""
    if b.get("entryMode") == "gap":
        up = int(b.get("refSide") or 0) > 0
        return (f"근거 SOXX 09:30 시가 갭 {float(b.get('movePct') or 0):+.2f}% (전날 종가 {usd(b.get('prevClose'))}) · "
                f"전날 MACD {'위' if int(b.get('macd') or 0) > 0 else '아래'} · 손절 SOXX {usd(b.get('refStop'))} "
                f"{'이하' if up else '이상'} (갭 절반 되돌림) · 15:58 정리 · "
                f"{'스킬 위험 한도' if b.get('riskLimits') else '장부 현금 전부'}")
    if b.get("entryMode") == "orb":
        up = int(b.get("refSide") or 0) > 0
        return (f"근거 갭 신호 없는 날 · SOXX {b.get('bar', '')} 봉 종가 {usd(b.get('close'))} 가 첫 60분 {'고가 ' + usd(b.get('orHigh')) if up else '저가 ' + usd(b.get('orLow'))} "
                f"{'위' if up else '아래'} 돌파 · 전날 MACD {'위' if up else '아래'} · 15:58 정리")
    if b.get("entryMode") == "tqqq":
        return f"근거 QQQ 전날 {float(b.get('movePct') or 0):+.2f}% (-2% 이하) · 200일 평균 {usd(b.get('sma200'))} 위 · 갭 신호 없는 날"
    if b.get("entryMode") == "regime":
        return (f"근거 QQQ 전날 종가 {usd(b.get('close'))} · 200일 평균 {usd(b.get('sma200'))} +3% 위 · "
                f"50일 평균 {usd(b.get('sma50'))} > 200일 (오르는 장)")
    if b.get("entryMode") == "lasthour":
        return " · ".join([f"근거 {b.get('bar', '')} 봉 종가 {usd(b.get('close'))} · 시가 대비 +{b.get('movePct')}% · "
                           f"그날 고가 {usd(b.get('orHigh'))} 대비 {b.get('pctOver')}% · 저가 {usd(b.get('orLow'))}",
                           rule_words(b.get("stopRule"), b.get("target"))])
    parts = [f"근거 {b.get('bar', '')} 봉 종가 {usd(b.get('close'))} > 레인지 고가 {usd(b.get('orHigh'))} (+{b.get('pctOver')}%)"]
    if b.get("tossClose"):
        parts.append(f"토스 {usd(b['tossClose'])} > {usd(b.get('tossOrHigh'))}")
    min_x = float(b.get("minVolX") or 0)
    parts.append(f"거래량 {float(b['volX']):.1f}배 (기준 {min_x:g}배)" if b.get("volX") else "거래량 조건 없음")
    parts.append(rule_words(b.get("stopRule"), b.get("target")))
    return " · ".join(parts)


def entry_msg(symbol: str, qty: int, price, stop, target, risk, ai_reason: str | None, paper: bool,
              basis: dict | None = None) -> Message:
    if Decimal(str(target)) > 0:
        title = (f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 {usd(stop)} · 목표 {usd(target)} "
                 f"(지면 -{usd(risk)} · 이기면 +{usd((Decimal(str(target)) - Decimal(str(price))) * qty)})")
    elif (basis or {}).get("entryMode") == "tqqq":  # 모의 gap_tqqq: 손절·목표 없음
        title = f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 없음 · 5거래일째 15:58 정리 (갭 날이면 먼저 팜)"
    elif (basis or {}).get("entryMode") == "regime":  # 모의 gap_regime: 손절·목표 없음
        title = f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 없음 · 오르는 장이 끝나는 날 매도"
    elif (basis or {}).get("entryMode") == "orb":  # 모의 gap_orb: 손절·익절 SOXX 기준, 15:58 정리
        title = (f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 SOXX {usd(basis.get('refStop'))} · "
                 f"익절 SOXX {usd(basis.get('refTarget'))} (환산 손절 {usd(stop)}) · 15:58 정리")
    elif (basis or {}).get("entryMode") == "gap":  # 갭 따라가기: 손절은 SOXX 기준, 목표 없음, 15:58 정리
        title = (f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 SOXX {usd(basis.get('refStop'))} "
                 f"(환산 {usd(stop)}, 지면 약 -{usd(risk)}) · 15:58 정리")
    else:  # 마지막 1시간 진입: 목표 없음, 손절은 15:55 까지만
        title = (f"[단타] 진입 {symbol} {qty}주 @ {usd(price)} · 손절 {usd(stop)} (15:55 까지, 지면 -{usd(risk)}) "
                 "· 다음 거래일 시가에 매도")
    try:
        lines = [basis_line(basis)] if basis else []
    except Exception:  # noqa: BLE001 — 알림 한 줄 때문에 진입 처리가 멈추지 않게
        lines = []
    lines.append(f"AI: {clean(ai_reason, REASON_MAX)}" if ai_reason is not None else "AI 꺼짐 — 스킬 규칙만으로 진입")
    if paper:
        lines.append("모의 실행 (주문 없음)")
    return Message(title, lines, "info")


def skip_msg(symbol: str, reason: str) -> Message:
    return Message(f"[단타] AI 거름 {symbol} · {clean(reason, REASON_MAX)}", [], "info")


def exit_msg(symbol: str, reason: str, pnl, equity, qty: int, price, paper: bool, fees=None) -> Message:
    """pnl 은 수수료를 뺀 순손익."""
    label = EXIT_LABELS.get(reason, reason)
    lines = [f"{qty}주 @ {usd(price)}"]
    if fees is not None:
        lines.append(f"수수료·세금 {usd(fees)} 뺀 순손익" + (" (모의 추정)" if paper else ""))
    if paper:
        lines.append("모의 실행 (주문 없음)")
    level = "success" if Decimal(str(pnl)) >= 0 else "warn"
    return Message(f"[단타] 청산 {symbol} {label} {signed(pnl)} · 장부 {usd(equity)}", lines, level)


def day_msg(date: str, trades: list[dict], equity, review: str, ai_cost, *, ai_on: bool, mode: str = "active",
            paper: bool = False, full_cash: bool = False) -> Message:
    pnl = sum((Decimal(str(t.get("pnl", "0"))) for t in trades), Decimal(0))
    title = f"[단타] 오늘 결과 {_mmdd(date)} · {len(trades)}건 · {signed(pnl)} · 장부 {usd(equity)}"
    lines = [f"{t.get('symbol')} {EXIT_LABELS.get(t.get('reason'), t.get('reason'))} {signed(t.get('pnl', '0'))}"
             for t in trades]
    if mode == "paused":
        lines.append("정지 중 (자동 재개 대기)")
    elif mode == "half":
        lines.append("재개 상태 (갭 거래는 장부 현금 전부)" if full_cash else "재개 후 1회 손실 한도 절반")
    if review:
        lines.append("복기: " + clean(review, REVIEW_MAX))
    elif not ai_on:
        lines.append("복기 없음 (AI 꺼짐)")
    lines.append(f"AI 비용 오늘 {usd(Decimal(str(ai_cost)).quantize(Decimal('0.01')))}")
    if paper:
        lines.append("모의 실행")
    return Message(title, lines, "info")


def week_msg(notes: list[str]) -> Message:
    # 노트에는 AI 가 낸 값(메뉴 밖 제안 등)이 그대로 섞일 수 있다
    lines = [clean(n.removeprefix("[단타] "), NOTE_MAX) for n in notes] or ["바꿀 설정 없음"]
    return Message("[단타] 주간 규칙 제안", lines, "info")


def state_msg(*, paper: bool, equity, mode: str, params: dict, positions: list[dict], ai_on: bool,
              ai_reason: str = "", entries_today: int = 0, max_trades: int = 0,
              entry_blocked: bool = False, max_loss=None, full_cash: bool = False) -> Message:
    mode_label = {"active": "정상", "paused": "정지", "half": "재개(장부 현금 전부)" if full_cash else "재개(한도 절반)"}.get(mode, mode)
    lines = [
        f"{'모의' if paper else '실거래'} · 장부 {usd(equity)} · 상태 {mode_label}",
        "설정 " + _safe_rules(params, max_loss),
        f"오늘 진입 {entries_today}/{max_trades}" + (" · 진입 중단 (매수 주문 확인 불가, 토스 앱 확인)" if entry_blocked else ""),
        ("AI 켜짐" if ai_on else f"AI 꺼짐 ({ai_reason or '이유 모름'})"),
    ]
    for position in positions:
        lines.append(f"보유 {position['symbol']} {position['qty']}주 @ {usd(position['entry'])} · "
                     f"손절 {usd(position['stop'])} · 목표 {usd(position['target'])}")
    if not positions:
        lines.append("보유 없음")
    return Message("[단타] 상태", lines, "info")
