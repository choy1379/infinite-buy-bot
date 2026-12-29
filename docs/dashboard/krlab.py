"""국장 모의 봇 4개(갭 봇, krlev, krgap1, krsurge)와 미장 모의 봇 6개(갭 봇, 모의 실험실 5개) 상태를 읽어 대시보드 '단타 실험' 탭에 올린다. 주문 기능 없음, 읽기만.

py -3 -B docs/dashboard/krlab.py     (예약 dashboard-cards: 10분마다. 등록은 cards-task.ps1, 기록은 state/cards.log)

공개분은 날짜·종목·건수·승패·%·안 산 이유·마지막 기록 시각·경고 횟수. 산 시각·체결가·평단가·판 가격·수량·손익 금액·시작 금액은 암호문(secret)에만.
미장은 종목도 암호문에만 (봇이 올리는 모의 실험실 공개분과 같은 기준).
봇의 대시보드 코드(laoer/)를 안 고치는 이유: 고치면 서버 자동 배포가 봇 전부를 재시작한다."""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path

from maxfee import KST, ROOT, publish
from monthly import BOTS, KR, NY, US, budget, logs, sold

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "btc-scalp"))
import scalp as SC      # 반대 모의도 체결 계산은 초단타 모의 봇 것 그대로

RULES = ("kr", "krlev", "krgap1", "krsurge")          # kr = 실전 봇의 모의 장부 (state/)
US_RULES = ("us", "gaporb", "gaptqqq", "lasthour", "regime", "retest")      # us = 실전 봇의 모의 장부 (state/)
SINCE = {b[0]: b[3] for b in BOTS}["kr"]            # 그 앞은 실제 돈·옛 규칙 거래가 섞여 있음
BRANCH, FILE, BLOCK = "krlab-data", "krlab.json", 16384          # BLOCK: 암호문 길이로 거래 수가 안 보이게 채우는 크기
BTC, BTC_CASH = Path(r"C:\mode\btc-scalp"), 1000.0      # 비트코인 초단타 모의 봇이 도는 폴더와 시작 금액
BTCR = Path(r"C:\mode\btc-reverse")      # 반대 모의의 계산 결과
BTCL = Path(r"C:\mode\btc-learn")        # 초단타 학습 모의가 도는 폴더(읽기만)
BTCM, BTCM_CASH = Path(r"C:\mode\btc-paper"), 1000.0    # 비트코인 1·3·6개월 모의 기록 폴더(읽기만)와 시작 금액
BTCF, BTCF_CASH = Path(r"C:\mode\btc-flow"), 1000.0      # 비트코인 수급 추세 롱·숏 모의 봇이 도는 폴더(읽기만)와 시작 금액
# 안 산 이유 중 가격·금액이 섞일 수 있는 것은 정해 둔 말로만 내보낸다
REASONS = (("늦음", "늦게 켜졌거나 시세가 없어 안 삼"), ("손절선", "살 때 이미 손절선 밖이라 안 삼"), ("손실 한도", "1회 손실 한도 때문에 안 삼"), ("현금", "현금이 모자라 안 삼"))
US_REASONS = {"late": "늦게 켜져서 안 삼", "paused": "쉬는 중이라 안 삼", "max_trades": "하루 매수 횟수를 다 써서 안 삼", "no_open": "시가를 못 받아 안 삼", "no_daily": "일봉을 못 받아 안 삼"}

BOUGHT = re.compile(r"^(\S+ \d\d:\d\d):\S+ INFO laoer\.notify: .*?\[국장·모의\] (?:갭 \S+ )?(\w{6}) ([^|]*?) ?매수 \| .*?(\d+)주 @ ([\d,]+)원", re.M)


def reason(note):
    if not note:
        return None
    if note.startswith("갭 "):        # "갭 +0.55% < ±1.5%, 안 삼" 처럼 %만 있음
        return note
    return next((text for key, text in REASONS if key in note), "안 삼 (자세한 이유는 봇 알림)")


def us_close(day):
    return dt.datetime.fromisoformat(day["close"]).astimezone(NY).time() if day.get("close") else dt.time(16)


def us_reason(name, day):
    if name == "lasthour" and us_close(day) < dt.time(16):
        return "미국 장이 일찍 닫는 날이라 안 삼"
    note = (day.get("gap") or {}).get("note")
    if not note:
        return "산 것 없이 장이 끝남" if day.get("reviewed") and not day.get("entries") else None
    return note if note.startswith(("갭 ", "장 상태 ")) else US_REASONS.get(note, "안 삼 (자세한 이유는 봇 알림)")      # 앞의 둘은 %만 있음


def trouble(text, inside):
    """로그에서 inside(시각)인 경고·오류 횟수와 마지막 시각. 글에는 가격이 섞여 있어 안 내보낸다. papertoss 줄은 같은 실패를 봇이 다시 적으므로 뺀다."""
    got = re.findall(r"^(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ (WARNING|ERROR) (?!laoer\.daytrade\.papertoss)(.*)", text, re.M)
    got = [x for x in got if inside(dt.datetime.fromisoformat(x[0]).replace(tzinfo=KST))]      # 로그는 한국 시각
    return dict(n=len(got), limit=sum("429" in x for *_, x in got), error=sum(lv == "ERROR" for _, lv, _ in got), last=got[-1][0][11:] if got else None)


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
                      warn=trouble(text, lambda t: t.date() == now.astimezone(KST).date()),
                      day=dict(date=g.get("date"), gapPct=g.get("gapPct"), reason=reason(g.get("note"))),
                      deals=[dict(date=d, symbol=sym, name=names.get(sym), open=opened, pct=None if won is None else round(won / (e * q) * 100, 2)) for d, sym, opened, e, q, won, *_ in deals[-5:][::-1]])      # 하루 최대 3번이라 오늘 것은 다 들어감
        # 모의는 한 번에 체결돼 체결가 = 평단가 (봇이 남기는 값도 하나)
        secret = dict(base=budget(root, name, KR), pnl=pnl, deals=[dict(fill=e, avg=e, qty=q, pnl=won, sell=x, at=at) for *_, e, q, won, x, at in deals[-5:][::-1]])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name=name, error="모의 봇 상태를 못 읽음"), None


def started(pid):
    """프로세스가 켜진 시각(초). 못 알아내면 0 (= 재사용으로 안 본다)."""
    if sys.platform != "win32":
        return 0
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    try:
        t = [ctypes.c_ulonglong() for _ in range(4)]      # 켜짐, 꺼짐, 커널, 사용자
        ok = k.GetProcessTimes(ctypes.c_void_p(h), *map(ctypes.byref, t))
        return t[0].value / 1e7 - 11644473600 if ok else 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def bot_alive(d):
    """미장 봇 프로세스가 켜져 있는지. 못 읽으면 None (화면은 마지막 기록 시각으로 본다).
    shortcut: 켜자마자 첫 신호 전에 굳은 봇은 모른다."""
    try:
        from laoer.__main__ import pid_alive      # 명령줄 확인까지는 안 함: 창 없는 예약에서 powershell 창이 뜬다
        f = d / "daytrade.pid"
        pid = int(f.read_text().strip())
        since = f.stat().st_mtime
        if not (pid_alive(pid) and started(pid) <= since + 5):      # 뒤에 켜진 것은 번호만 물려받은 다른 프로그램
            return False
        beat = d / "daytrade.beat"      # 봇 주 루프가 1분마다 남김. 이번에 켠 뒤 남긴 것이 20분 넘게 멈췄으면 굳은 것
        at = beat.stat().st_mtime if beat.exists() else 0
        return not (at >= since and time.time() - at > 1200)
    except FileNotFoundError:
        return False        # 봇은 끝날 때 pid 파일을 지운다
    except (OSError, ValueError, ImportError):
        return None


def us_rule(root, name, now):
    """미장 하나의 (공개, 잠금). 날짜는 산 때의 한국 날짜, day 는 뉴욕 장 날짜."""
    d = root / "state" if name == "us" else root / "state-paper" / name
    try:
        f = d / "daytrade_engine.json"
        read = lambda p: json.loads(p.read_text(encoding="utf-8"))
        eng, book = read(f)["paper"], d / "daytrade.json"
        led = (read(book).get("paper") or {}) if book.exists() else {}      # 장부 파일은 첫 거래를 팔 때 생긴다
        mine = lambda t: name != "us" or (t.get("basis") or {}).get("entryMode") == "gap"      # 갭 봇 장부 앞쪽엔 옛 규칙 거래가 섞여 있음
        opened = lambda t: dt.datetime.fromisoformat(t["opened"])
        closed, held = [t for t in led.get("trades") or [] if mine(t)], [p for p in eng.get("positions") or [] if mine(p)]
        pnl, won = sum(float(t["pnl"]) for t in closed), [float(t["pnl"]) for t in closed]
        deals = [(t, False, float(t["entry"]), int(t["qty"]), round(float(t["pnl"]), 2), float(t["exit"])) for t in closed] \
            + [(p, True, float(p["entry"]), int(p["qty"]) - int(p.get("exit_qty") or 0), None, None) for p in held]
        deals, day, today = deals[-5:][::-1], eng.get("day") or {}, now.astimezone(NY).date()
        end = us_close(day) if day.get("date") == str(today) else dt.time(16)
        in_session = lambda t: (n := t.astimezone(NY)).date() == today and dt.time(9, 30) <= n.time() <= end      # 장 밖 오류는 매매와 상관없어 안 셈
        public = dict(name=name, error=None, n=len(closed), wins=sum(x > 0 for x in won), losses=sum(x < 0 for x in won),
                      pct=round(pnl / budget(root, name, US) * 100, 2) if closed else None, hold=len(held), alive=bot_alive(d),
                      seen=dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),
                      warn=trouble(logs(d, "daytrade.log"), in_session),
                      day=dict(date=day.get("date"), reason=us_reason(name, day)),
                      deals=[dict(date=str(opened(t).astimezone(KST).date()), day=str(opened(t).astimezone(NY).date()), open=o, pct=None if w is None else round(w / (e * q) * 100, 2)) for t, o, e, q, w, _ in deals])
        secret = dict(base=budget(root, name, US), pnl=round(pnl, 2), deals=[dict(symbol=t["symbol"], fill=e, qty=q, pnl=w, sell=x, at=f"{opened(t).astimezone(KST):%Y-%m-%d %H:%M}") for t, _, e, q, w, x in deals])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(name=name, error="모의 봇 상태를 못 읽음"), None


def agg(ask):
    """바이낸스 선물 공개 체결 1000건까지. 주문·계정·키 없음."""
    with urllib.request.urlopen("https://fapi.binance.com/fapi/v1/aggTrades?symbol=BTCUSDT&limit=1000&" + ask, timeout=10) as r:
        return json.load(r)


WALKS = {}      # 아직 안 끝난 따라가기 (들어간 초, 방향). 받은 데까지 이어서 함


def walk(t, s):
    """t 초에 s(1 롱, -1 숏)로 들어가 초단타 모의의 정리 규칙(scalp.step: 익절·손절·10분)을 그대로 따라감.
    dict(s, hl=들어간 초의 [고, 저], out=[나온 초, 이유, 고, 저] 또는 아직 들고 있으면 None)."""
    job = WALKS.get((t, s))
    if not job:
        job = WALKS[t, s] = dict(st=dict(SC.fresh(), want="롱" if s > 0 else "숏"), win=deque(), bars=SC.Bars(), ask=f"startTime={t * 1000}", hl=None)
    while True:
        got = agg(job["ask"])
        if got:
            job["ask"] = f"fromId={got[-1]['a'] + 1}"
        for x in got:
            b = job["bars"].add(x["T"], float(x["p"]), float(x["q"]), x["m"])
            if not b:
                continue
            if not job["hl"]:
                if b[0] != t:
                    del WALKS[t, s]
                    raise ValueError("들어간 초의 시세가 없음")
                job["hl"] = [b[1], b[2]]
            trade, _ = SC.step(job["st"], job["win"], b)
            if trade:
                del WALKS[t, s]
                return dict(s=s, hl=job["hl"], out=[trade["close"], trade["why"], b[1], b[2]])
        if len(got) < 1000:
            if not job["hl"]:
                raise ValueError("시세가 아직 없음")
            return dict(s=s, hl=job["hl"], out=None)
        time.sleep(0.6)      # 바이낸스 요청 한도 (1분 2400, 한 번에 20)


def mirror(got, look, since):
    """초단타가 팔고 나온 순간마다 그 포지션의 반대쪽으로 들어간 (롱을 팔면 숏, 숏을 정리하면 롱) (상태, 거래, 아직 계산 못 한 수, 건너뛴 수). 가상 $1,000, 체결은 scalp.fill.
    look(초, 방향) = walk 결과. 반대쪽이 아직 들고 있거나 쉬는 1분에 온 신호는 건너뜀. since 앞에 들어간 거래는 '채움'."""
    st, out, left, skipped = SC.fresh(), [], 0, 0
    signals = [(x["close"], 1 if x["side"] == "롱" else -1) for x in got]
    for i, (t, s) in enumerate(signals):
        if st["pos"] or t < st["rest"]:
            skipped += 1
            continue
        w = look(t, -s)
        if not w:
            left = len(signals) - i
            break
        st["want"] = "롱" if s < 0 else "숏"
        SC.fill(st, t, *w["hl"])
        if st["pos"] and w["out"]:
            end, why, hi, lo = w["out"]
            st["want"] = why
            out.append(dict(SC.fill(st, end, hi, lo), filled=t < since))
    return st, out, left, skipped


def rev_memo():
    f = BTCR / "rev2.json"      # 없으면 처음. 있는데 못 읽으면 오류를 그대로 올림 (덮어쓰지 않게)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else dict(since=None, walk={})


def rev_save(memo):
    BTCR.mkdir(parents=True, exist_ok=True)
    tmp = BTCR / f"rev.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(memo, ensure_ascii=False), encoding="utf-8")
    for _ in range(20):
        try:
            return os.replace(tmp, BTCR / "rev2.json")
        except PermissionError:      # 읽는 순간과 겹침
            time.sleep(0.05)
    os.replace(tmp, BTCR / "rev2.json")


def compute(got, now):
    """아직 모르는 반대 거래를 공개 시세로 계산해 남김. btc-live 만 부름."""
    memo = rev_memo()
    if memo["since"] is None:
        memo["since"] = int(now)
        rev_save(memo)

    def look(t, s):
        w = memo["walk"].get(str(t))
        if not (w and w["s"] == s and w["out"]):
            new = walk(t, s)
            if new != w:
                memo["walk"][str(t)] = w = new
                rev_save(memo)
        return w

    return mirror(got, look, memo["since"])


def rev_read(got, now):
    """계산해 둔 것만 읽음 (네트워크 없음)."""
    memo = rev_memo()

    def look(t, s):
        w = memo["walk"].get(str(t))
        if w and w["s"] == s and (w["out"] or now - t < SC.HOLD + 60):      # 10분이 지났는데 '보유 중'이면 계산이 멈춘 것
            return w

    return mirror(got, look, memo["since"] or now)


def scalp_doc(name, got, pos, halt, now, off, seen):
    """초단타 한 벌의 (공개, 잠금). 하루는 UTC 자정(한국 09:00)부터, % 는 시작 금액 기준."""
    day = lambda t: str(dt.datetime.fromtimestamp(t, dt.timezone.utc).date())
    at = lambda t: f"{dt.datetime.fromtimestamp(t, KST):%Y-%m-%d %H:%M:%S}"
    add = lambda rows, k: round(sum(t[k] for t in rows), 2)
    share = lambda rows, k: round(sum(t[k] for t in rows) / BTC_CASH * 100, 2)
    mark = lambda t: dict(filled=True) if t.get("filled") else {}
    today = day(now.timestamp())
    mine, days = [t for t in got if day(t["close"]) == today], sorted({day(t["close"]) for t in got} - {today})[-5:][::-1]
    of = lambda d: [t for t in got if day(t["close"]) == d]
    public = dict(name=name, error=None, off=off, n=len(got), wins=sum(t["after_cost"] > 0 for t in got), pct=share(got, "after_cost"), before=share(got, "before_cost"),
                  hold=("롱" if pos["s"] > 0 else "숏") if pos else None, seen=seen,
                  today=dict(date=today, n=len(mine), pct=share(mine, "after_cost"), before=share(mine, "before_cost"), halt=halt),
                  days=[dict(date=d, n=len(of(d)), pct=share(of(d), "after_cost")) for d in days],
                  deals=[dict(date=at(t["open"])[:10], side=t["side"], pct=round(t["after_cost"] / (t["qty"] * t["entry"]) * 100, 2), **mark(t)) for t in got[-5:][::-1]])
    secret = dict(base=BTC_CASH, pnl=add(got, "after_cost"), gross=add(got, "before_cost"), today=add(mine, "after_cost"), before=add(mine, "before_cost"), cost=add(mine, "cost"),
                  deals=[dict(at=at(t["open"]), out=at(t["close"]), qty=t["qty"], fill=t["entry"], sell=t["exit"], pnl=round(t["after_cost"], 2)) for t in got[-5:][::-1]])
    return public, secret


def scalp_files():
    """초단타 모의 봇의 (상태, 거래, 상태를 쓴 시각). 읽기만."""
    f, log = BTC / "state.json", BTC / "trades.jsonl"
    st = json.loads(f.read_text(encoding="utf-8"))
    got = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []      # 첫 거래 전에는 파일이 없다
    return st, got, dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")


def btc(now):
    """비트코인 초단타 모의 봇(docs/btc-scalp/scalp.py) 의 (공개, 잠금)."""
    try:
        st, got, seen = scalp_files()
        halt = st["halt"] and st["day"] == str(now.astimezone(dt.timezone.utc).date())
        return scalp_doc("btcscalp", got, st["pos"], halt, now, (BTC / "OFF").exists(), seen)
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name="btcscalp", error="모의 봇 상태를 못 읽음"), None


def btcr(now):
    """초단타가 나올 때 반대로 들어가는 모의의 (공개, 잠금). 꺼짐·멈춤은 원본을 따름."""
    try:
        st, got, seen = scalp_files()
        rev, rows, left, skipped = rev_read(got, now.timestamp())
        public, secret = scalp_doc("btcrev", rows, rev["pos"], False, now, (BTC / "OFF").exists(), seen)
        return dict(public, waiting=left, skipped=skipped), secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name="btcrev", error="반대 모의를 계산하지 못함"), None


def btcl(now):
    """초단타 학습 모의(docs/btc-scalp/learn.py, 10분마다) 의 (공개, 잠금). 원래 규칙과 같은 거래끼리: 전체(소급 포함)와 실시간만."""
    try:
        import learn as L      # 맨 위에서 부르면 이게 깨질 때 다른 카드와 btc-live 까지 멈춤
        read = lambda f: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
        rows, picks, since = read(BTCL / "rows.jsonl"), read(BTCL / "picks.jsonl"), int((BTCL / "since.txt").read_text())
        rows = rows[:(len(picks) + 1) * L.STEP]      # 거래는 적었고 조건은 고르는 중일 때 읽었으면 그다음 20건은 아직 못 셈
        got, wait = L.mock(rows, picks)[0], read(BTC / "trades.jsonl")[len(rows):]
        old, n = sum(r["open"] < since for r in rows), len(picks) * L.STEP

        def both(first):      # first 번째 뒤의 [원래 규칙, 학습] = (건수, 비용 전, 비용 뒤)
            a, b = rows[first:], [t for i, t in got if i >= first]
            return [(len(a), sum(r["before"] for r in a), sum(r["after"] for r in a)), (len(b), sum(t["before_cost"] for t in b), sum(t["after_cost"] for t in b))]

        sets, share = dict(all=both(0), live=both(old)), lambda v: round(v / BTC_CASH * 100, 2)
        public = dict(name="btclearn", error=None, n=len(rows), old=old, first=n + 1, last=n + L.STEP, rule=L.words(picks[-1]), waiting=len(wait),
                      stuck=sum(now.timestamp() - t["open"] > 3600 for t in wait),      # 파는 기준이 가장 긴 20분 + 예약 10분을 넉넉히 넘김
                      sets={k: [dict(n=c, before=share(x), after=share(y)) for c, x, y in v] for k, v in sets.items()})
        return public, dict(sets={k: [dict(before=round(x, 2), after=round(y, 2)) for _, x, y in v] for k, v in sets.items()})
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError, AssertionError):
        return dict(name="btclearn", error="학습 모의 기록을 못 읽음"), None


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


def flow():
    """비트코인 수급 추세 롱·숏 모의 봇(docs/btc-flow/flow.py) 의 (공개, 잠금). 공개 %는 끝난 거래만 (들고 있는 것의 %를 내면 산 값을 거꾸로 셀 수 있음)."""
    try:
        f, log = BTCF / "state.json", BTCF / "trades.jsonl"
        data = json.loads(f.read_text(encoding="utf-8"))
        st, p = data["base"], data["base"]["pos"]
        got = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []      # 첫 거래 전에는 파일이 없다
        at = lambda t: f"{dt.datetime.fromtimestamp(t, KST):%Y-%m-%d %H:%M}"
        total = lambda k: sum(t[k] for t in got)
        public = dict(name="btcflow", error=None, off=(BTCF / "OFF").exists(), n=len(got), wins=sum(t["after_cost"] > 0 for t in got),
                      pct=round(total("after_cost") / BTCF_CASH * 100, 2), before=round(total("before_cost") / BTCF_CASH * 100, 2),
                      hold=("롱" if p["s"] > 0 else "숏") if p else None, halt=st["halt"],
                      seen=dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),
                      deals=[dict(date=at(t["close"])[:10], side=t["side"], pct=round(t["after_cost"] / (t["qty"] * t["entry"]) * 100, 2)) for t in got[-5:][::-1]])
        # 잠금 분은 들고 있는 것까지: 비용 뒤 = flow.py 의 mark() (수수료 0.05%) - 시작 금액, 비용 전 = 밀림 뺀 시세끼리의 차
        before, eq, pos = total("before_cost"), st["eq"], None
        if p:
            s, q, price = p["s"], p["q"], data["price"]
            out = price * (1 - s * st["slip_rate"])
            before += s * q * (price - p["px"])
            eq += s * q * (out - p["f"]) - q * out * 0.0005
            pos = dict(qty=round(q, 3), fill=p["f"], at=at(p["t"]))
        secret = dict(base=BTCF_CASH, before=round(before, 2), after=round(eq - BTCF_CASH, 2), pos=pos,
                      deals=[dict(at=at(t["open"]), out=at(t["close"]), qty=t["qty"], fill=t["entry"], sell=t["exit"], pnl=round(t["after_cost"], 2)) for t in got[-5:][::-1]])
        return public, secret
    except (OSError, ValueError, KeyError, TypeError):
        return dict(name="btcflow", error="모의 봇 상태를 못 읽음"), None


def pack(root, now, password, encrypt):
    got = [rule(root, n, now) for n in RULES]
    us = [us_rule(root, n, now) for n in US_RULES]
    secret = {p["name"]: s for p, s in got + us if s}
    doc = dict(at=now.isoformat(timespec="seconds"), rules=[p for p, _ in got], us=[p for p, _ in us])
    doc["btc"], s = btc(now)
    if s:
        secret["btcscalp"] = s
    doc["btcr"], s = btcr(now)
    if s:
        secret["btcrev"] = s
    doc["btcl"], s = btcl(now)
    if s:
        secret["btclearn"] = s
    doc["btcm"], s = btcm()
    if s:
        secret["btcm"] = s
    doc["flow"], s = flow()
    if s:
        secret["btcflow"] = s
    doc["secret"] = encrypt(password, json.dumps(secret, ensure_ascii=False).encode("utf-8").ljust(BLOCK))
    return json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")


if __name__ == "__main__":
    sys.exit(publish(BRANCH, FILE, lambda now, pw, enc: pack(ROOT, now, pw, enc), dt.datetime.now(dt.timezone.utc)))
