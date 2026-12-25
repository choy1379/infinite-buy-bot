"""국장 모의 봇 4개(갭 봇, krlev, krgap1, krsurge) 상태를 읽어 대시보드 '단타 실험' 탭에 올린다. 주문 기능 없음, 읽기만.

py -3 -B docs/dashboard/krlab.py     (예약 dashboard-cards: 10분마다. 등록은 cards-task.ps1, 기록은 state/cards.log)

공개분은 날짜·종목·건수·승패·%·안 산 이유·마지막 기록 시각·경고 횟수. 산 시각·체결가·평단가·판 가격·수량·손익 원은 암호문(secret)에만.
봇의 대시보드 코드(laoer/)를 안 고치는 이유: 고치면 서버 자동 배포가 봇 전부를 재시작한다."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

from maxfee import KST, ROOT, publish
from monthly import BOTS, KR, budget, logs, sold

RULES = ("kr", "krlev", "krgap1", "krsurge")          # kr = 실전 봇의 모의 장부 (state/)
SINCE = {b[0]: b[3] for b in BOTS}["kr"]            # 그 앞은 실제 돈·옛 규칙 거래가 섞여 있음
BRANCH, FILE = "krlab-data", "krlab.json"
BTC, BTC_CASH = Path(r"C:\mode\btc-scalp"), 1000.0      # 비트코인 초단타 모의 봇이 도는 폴더와 시작 금액
BTCM, BTCM_CASH = Path(r"C:\mode\btc-paper"), 1000.0    # 비트코인 1·3·6개월 모의 기록 폴더(읽기만)와 시작 금액
# 안 산 이유 중 가격·금액이 섞일 수 있는 것은 정해 둔 말로만 내보낸다
REASONS = (("늦음", "늦게 켜졌거나 시세가 없어 안 삼"), ("손절선", "살 때 이미 손절선 밖이라 안 삼"), ("손실 한도", "1회 손실 한도 때문에 안 삼"), ("현금", "현금이 모자라 안 삼"))

BOUGHT = re.compile(r"^(\S+ \d\d:\d\d):\S+ INFO laoer\.notify: .*?\[국장·모의\] (?:갭 \S+ )?(\w{6}) ([^|]*?) ?매수 \| .*?(\d+)주 @ ([\d,]+)원", re.M)


def reason(note):
    if not note:
        return None
    if note.startswith("갭 "):        # "갭 +0.55% < ±1.5%, 안 삼" 처럼 %만 있음
        return note
    return next((text for key, text in REASONS if key in note), "안 삼 (자세한 이유는 봇 알림)")


def trouble(text, today):
    """오늘 로그의 경고·오류 횟수와 마지막 시각. 글에는 가격이 섞여 있어 안 내보낸다. papertoss 줄은 같은 실패를 봇이 다시 적으므로 뺀다."""
    got = re.findall(rf"^{today} (\d\d:\d\d):\S+ (WARNING|ERROR) (?!laoer\.daytrade\.papertoss)(.*)", text, re.M)
    return dict(n=len(got), limit=sum("429" in x for *_, x in got), error=sum(lv == "ERROR" for _, lv, _ in got), last=got[-1][0] if got else None)


def rule(root, name, now):
    """(공개, 잠금). 못 읽으면 error 만 (0 으로 꾸미지 않는다)."""
    d = root / "state" if name == "kr" else root / "state-paper" / name
    try:
        f = d / "krtrade" / "engine.json"
        s = json.loads(f.read_text(encoding="utf-8"))
        if s.get("mode") == "live":
            return dict(name=name, error="지금은 실전 모드라 모의 기록이 아님"), None
        if not (d / "krtrade.log").exists():
            raise FileNotFoundError
        text = logs(d, "krtrade.log")
        # shortcut: 장부는 최근 30건, 로그는 90일만 남는다. kr(실전이 섞임)·krsurge(30건이 금방 넘침)만 로그로 센다. 더 길게 세려면 월말 결산 기록을 더해야 함
        closed = [t for t in sold(text) if name != "kr" or t["date"] >= SINCE] if name in ("kr", "krsurge") else s.get("trades") or []
        # 산 시각과 종목명은 판 기록에 없어서 매수 알림 줄에서 찾는다. 같은 종목은 팔기 전에 또 안 사므로 판 날 이전의 마지막 매수가 짝
        bought = sorted(BOUGHT.findall(text))
        when = lambda t: next((at for at, sym, _, q, e in reversed(bought) if (sym, int(q), int(e.replace(",", ""))) == (t["symbol"], t["qty"], t["entry"]) and at[:10] <= str(t["date"])), None)
        names = {**{sym: name for _, sym, name, *_ in bought if name}, **(s.get("names") or {}), **((s.get("surge") or {}).get("seen") or {})}
        deals = [(str(t["date"]), t["symbol"], False, t["entry"], t["qty"], t["pnl"], t["exit"], when(t)) for t in closed] \
            + [(p["date"], p["symbol"], True, p["entry"], p["qty"], None, None, f"{p['date']} {p['entry_time']}" if p.get("entry_time") else None) for p in s.get("positions") or []]
        g, pnl = s.get("gap") or {}, sum(t["pnl"] for t in closed)
        public = dict(name=name, error=None, n=len(closed), wins=sum(t["pnl"] > 0 for t in closed), losses=sum(t["pnl"] < 0 for t in closed),
                      pct=round(pnl / budget(root, name, KR) * 100, 2) if closed else None, hold=len(s.get("positions") or []),
                      seen=dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),      # 봇이 몇 초마다 저장한다
                      warn=trouble(text, now.astimezone(KST).date()),
                      day=dict(date=g.get("date"), gapPct=g.get("gapPct"), reason=reason(g.get("note"))),
                      deals=[dict(date=d, symbol=sym, name=names.get(sym), open=opened, pct=None if won is None else round(won / (e * q) * 100, 2)) for d, sym, opened, e, q, won, *_ in deals[-5:][::-1]])      # 하루 최대 3번이라 오늘 것은 다 들어감
        # 모의는 한 번에 체결돼 체결가 = 평단가 (봇이 남기는 값도 하나)
        secret = dict(pnl=pnl, deals=[dict(fill=e, avg=e, qty=q, pnl=won, sell=x, at=at) for *_, e, q, won, x, at in deals[-5:][::-1]])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name=name, error="모의 봇 상태를 못 읽음"), None


def btc(now):
    """비트코인 초단타 모의 봇(docs/btc-scalp/scalp.py) 의 (공개, 잠금). 하루는 UTC 자정(한국 09:00)부터, % 는 시작 금액 기준."""
    try:
        f, log = BTC / "state.json", BTC / "trades.jsonl"
        st = json.loads(f.read_text(encoding="utf-8"))
        got = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []      # 첫 거래 전에는 파일이 없다
        day = lambda t: str(dt.datetime.fromtimestamp(t, dt.timezone.utc).date())
        at = lambda t: f"{dt.datetime.fromtimestamp(t, KST):%Y-%m-%d %H:%M:%S}"
        add = lambda rows, k: round(sum(t[k] for t in rows), 2)
        share = lambda rows, k: round(sum(t[k] for t in rows) / BTC_CASH * 100, 2)
        today, p = day(now.timestamp()), st["pos"]
        mine, days = [t for t in got if day(t["close"]) == today], sorted({day(t["close"]) for t in got} - {today})[-5:][::-1]
        of = lambda d: [t for t in got if day(t["close"]) == d]
        public = dict(name="btcscalp", error=None, off=(BTC / "OFF").exists(), n=len(got), wins=sum(t["after_cost"] > 0 for t in got), pct=share(got, "after_cost"),
                      hold=("롱" if p["s"] > 0 else "숏") if p else None, seen=dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),
                      today=dict(date=today, n=len(mine), pct=share(mine, "after_cost"), before=share(mine, "before_cost"), halt=st["halt"] and st["day"] == today),
                      days=[dict(date=d, n=len(of(d)), pct=share(of(d), "after_cost")) for d in days],
                      deals=[dict(date=at(t["open"])[:10], side=t["side"], pct=round(t["after_cost"] / (t["qty"] * t["entry"]) * 100, 2)) for t in got[-5:][::-1]])
        secret = dict(base=BTC_CASH, pnl=add(got, "after_cost"), today=add(mine, "after_cost"), before=add(mine, "before_cost"), cost=add(mine, "cost"),
                      deals=[dict(at=at(t["open"]), qty=t["qty"], fill=t["entry"], sell=t["exit"], pnl=round(t["after_cost"], 2)) for t in got[-5:][::-1]])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name="btcscalp", error="모의 봇 상태를 못 읽음"), None


def btcm():
    """비트코인 1·3·6개월 모의 기록(btc_paper/paper.py 의 ledger.jsonl, 하루 한 줄) 의 (공개, 잠금)."""
    try:
        rows = sorted((json.loads(x) for x in (BTCM / "ledger.jsonl").read_text(encoding="utf-8").splitlines()), key=lambda r: r["day"])
        r, deals = rows[-1], [x for x in rows if x["trade_btc"]][-5:][::-1]
        pct = lambda v: round((v / BTCM_CASH - 1) * 100, 2)
        public = dict(name="btcm", error=None, day=r["day"], n=sum(x["day"] >= "2026-12-26" for x in rows), up=sum(map(bool, r["up"])), target=round(r["target"] * 100), pct=pct(r["equity"]), bad=pct(r["equity_bad"]),
                      seen=dt.datetime.fromisoformat(r["written"]).replace(tzinfo=KST).isoformat(),
                      deals=[dict(date=x["day"], side="매수" if x["trade_btc"] > 0 else "매도", target=round(x["target"] * 100)) for x in deals])
        secret = dict(base=BTCM_CASH, equity=r["equity"], bad=r["equity_bad"], cash=r["cash"], btc=r["btc"], price=r["price"],
                      deals=[dict(qty=abs(x["trade_btc"]), fill=x["fill"], fee=x["fee"]) for x in deals])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return dict(name="btcm", error="모의 기록을 못 읽음"), None


def pack(root, now, password, encrypt):
    got = [rule(root, n, now) for n in RULES]
    secret = {p["name"]: s for p, s in got if s}
    doc = dict(at=now.isoformat(timespec="seconds"), rules=[p for p, _ in got])
    doc["btc"], s = btc(now)
    if s:
        secret["btcscalp"] = s
    doc["btcm"], s = btcm()
    if s:
        secret["btcm"] = s
    doc["secret"] = encrypt(password, json.dumps(secret, ensure_ascii=False).encode("utf-8").ljust(4096))
    return json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")


if __name__ == "__main__":
    sys.exit(publish(BRANCH, FILE, lambda now, pw, enc: pack(ROOT, now, pw, enc), dt.datetime.now(dt.timezone.utc)))
