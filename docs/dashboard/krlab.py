"""국장 모의 실험실(krlev·krgap1) 상태를 읽어 대시보드 '단타 실험' 탭에 올린다. 주문 기능 없음, 읽기만.

py -3 -B docs/dashboard/krlab.py     (예약 dashboard-cards: 10분마다. 등록은 cards-task.ps1, 기록은 state/cards.log)

공개분은 날짜·종목·건수·승패·%·안 산 이유. 체결가·평단가·수량·손익 원은 암호문(secret)에만.
봇의 대시보드 코드(laoer/)를 안 고치는 이유: 고치면 서버 자동 배포가 봇 전부를 재시작한다."""
import datetime as dt
import json
import sys
import tomllib
from pathlib import Path

from maxfee import ROOT, publish

RULES = ("krlev", "krgap1")
BRANCH, FILE = "krlab-data", "krlab.json"
# 안 산 이유 중 가격·금액이 섞일 수 있는 것은 정해 둔 말로만 내보낸다
REASONS = (("늦음", "늦게 켜졌거나 시세가 없어 안 삼"), ("손절선", "살 때 이미 손절선 밖이라 안 삼"), ("손실 한도", "1회 손실 한도 때문에 안 삼"), ("현금", "현금이 모자라 안 삼"))


def reason(note):
    if not note:
        return None
    if note.startswith("갭 "):        # "갭 +0.55% < ±1.5%, 안 삼" 처럼 %만 있음
        return note
    return next((text for key, text in REASONS if key in note), "안 삼 (자세한 이유는 봇 알림)")


def rule(root, name):
    """(공개, 잠금). 못 읽으면 error 만 (0 으로 꾸미지 않는다)."""
    try:
        s = json.loads((root / "state-paper" / name / "krtrade" / "engine.json").read_text(encoding="utf-8"))
        budget = float(tomllib.loads((root / "paper-lab" / f"{name}.toml").read_text(encoding="utf-8"))["krtrade"]["budget_krw"])
        # shortcut: 봇이 닫은 거래를 최근 30건만 남긴다. 30건 판정 뒤에도 세야 하면 journal 도 읽어야 함
        closed = s.get("trades") or []
        deals = [(t["date"], t["symbol"], False, t["entry"], t["qty"], t["pnl"]) for t in closed] \
            + [(p["date"], p["symbol"], True, p["entry"], p["qty"], None) for p in s.get("positions") or []]
        g = s.get("gap") or {}
        public = dict(name=name, error=None, n=len(closed), wins=sum(t["pnl"] > 0 for t in closed), losses=sum(t["pnl"] < 0 for t in closed),
                      pct=round(sum(t["pnl"] for t in closed) / budget * 100, 2) if closed else None,
                      day=dict(date=g.get("date"), gapPct=g.get("gapPct"), reason=reason(g.get("note"))),
                      deals=[dict(date=d, symbol=sym, open=opened) for d, sym, opened, *_ in deals[-5:][::-1]])
        # 모의는 한 번에 체결돼 체결가 = 평단가 (봇이 남기는 값도 하나)
        secret = dict(pnl=sum(t["pnl"] for t in closed), deals=[dict(fill=e, avg=e, qty=q) for *_, e, q, _ in deals[-5:][::-1]])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name=name, error="모의 봇 상태를 못 읽음"), None


def pack(root, now, password, encrypt):
    got = [rule(root, n) for n in RULES]
    secret = {p["name"]: s for p, s in got if s}
    doc = dict(at=now.isoformat(timespec="seconds"), rules=[p for p, _ in got])
    doc["secret"] = encrypt(password, json.dumps(secret, ensure_ascii=False).encode("utf-8").ljust(4096))
    return json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")


if __name__ == "__main__":
    sys.exit(publish(BRANCH, FILE, lambda now, pw, enc: pack(ROOT, now, pw, enc), dt.datetime.now(dt.timezone.utc)))
