"""월말 결산 (보기 전용): 지난달과 누적 모의 성적을 장부에서 읽어 대시보드 '모의 리그' 탭 카드로 올린다. 주문 기능 없음, 장부는 읽기만.

py -3 -B docs/dashboard/monthly.py          지난달까지 아직 안 한 달을 결산 (예약 month-report: 매달 1일 08:20, PC 가 꺼져 있었으면 켜진 뒤 한 번)
py -3 -B docs/dashboard/monthly.py trial    어제까지로 [시험] 결산 (따로 저장, 디스코드 안 보냄, 첫 정식 결산이 나오면 화면에서 빠짐)
예약 등록: docs/dashboard/monthly-task.ps1 · 기록: state/monthly.json(정식), state/monthly-trial.json(시험), state/monthly.log

공개분은 모의의 %와 건수만. 모의 금액과 실제 반반 비교는 암호문(secret)에만 들어간다.
tools/ 가 아니라 여기 두는 이유: docs/ 밖이 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import contextlib
import datetime as dt
import json
import re
import sqlite3
import sys
import time
import tomllib
import traceback
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True          # 남의 폴더(paper-league)에도 아무것도 안 쓴다
from laoer.fsutil import replace_file  # noqa: E402

LEAGUE = Path(r"C:\mode\paper-league")
BRANCH, FILE, BLOCK = "month-data", "month.json", 16384
D, KST, NY = dt.date, dt.timezone(dt.timedelta(hours=9)), ZoneInfo("America/New_York")
FIRST = "2026-12"                       # 첫 결산 달
US, KR, LG = "미장", "국장", "모의 리그"
BOTS = [                                # (번호, 시장, 화면 이름, 모의로 세는 첫 장, 마지막 장). 봇을 더하거나 없애면 이 표만 고친다
    ("us", US, "갭 따라가기", D(2026, 12, 23), None),                                  # 12-23 00:00 부터 모의
    ("gaptqqq", US, "갭 + 나스닥 3배 반등", D(2026, 12, 22), None),
    ("gaporb", US, "갭 + 첫 60분 돌파", D(2026, 12, 22), None),
    ("retest", US, "되돌림", D(2026, 12, 21), None),
    ("lasthour", US, "마지막 1시간", D(2026, 12, 21), None),
    ("regime", US, "장 상태 따라", D(2026, 12, 22), None),
    ("kr-before", KR, "갭 따라가기 (12/22 16:32 전)", D(2026, 12, 21), D(2026, 12, 22)),   # 손실 한도가 바뀐 때. 갭은 09:01 에만 사서 날짜로 나눠도 같다
    ("kr", KR, "갭 따라가기 (12/22 16:32부터)", D(2026, 12, 23), None),
    ("krlev", KR, "갭 따라가기, 오르는 날만", D(2026, 12, 22), None),
    ("krgap1", KR, "갭 따라가기, 갭 1%부터", D(2026, 12, 23), None),                       # 12-22 는 장이 열린 뒤에 처음 켬
    ("krsurge", KR, "급등주 돌파 (거래대금 상위)", D(2026, 12, 24), None),                  # 첫날은 13:05 부터
]
MAIN = ("us", "kr", "kr-before")        # 실전 봇의 모의 장부 (나머지는 모의 실험실)
PLAYERS = {"player1_trend_vol": "추세·변동성", "player2_macro_uup": "자산배분", "player2_macro_nouup": "자산배분 (달러 없이)",
           "combo_50_50_qtr": "추세·자산배분 반반 (모의)", "bm1_soxx50": "비교용: 반도체 절반 + 국채 절반", "bm2_qqq": "비교용: 나스닥100 전부"}
RULE = ("판정은 누적 기준이에요. 거래 30번 미만은 무조건 계속 보기, 30번부터는 비용을 빼고 손해면 끌 것, 번 돈이 최대 하락보다 크면 실전 후보, 나머지는 계속 보기. "
        "제안일 뿐이고 봇을 켜거나 끄지 않아요.")


class NotReady(Exception):
    """모의 리그가 그 달 마지막 장을 아직 안 적었음 (PC 를 막 켰을 때)."""


def verdict(x):
    if x["n"] < 30:
        return "계속 보기"
    return "끌 것" if x["pnl"] <= 0 else "실전 후보" if x["pct"] > x["mdd"] else "계속 보기"


def stats(trades, base, before=0.0, miss=0, n=None):
    """trades = [(날짜, 손익, 비용)] 시간 순서, before = 이 기간 전까지 번 돈. %는 모두 시작 금액(base) 기준."""
    eq = peak = base + before
    mdd = 0.0
    for _, pnl, _ in trades:
        eq += pnl
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    pnl, fee = sum(t[1] for t in trades), sum(t[2] for t in trades)
    some = lambda v: round(v, 6) if trades else None
    return dict(n=len(trades) if n is None else n, miss=miss, pct=some(pnl / base), mdd=some(mdd), cost=some(fee / base), pnl=round(pnl, 2), fee=round(fee, 2))


# ---------- 장부 읽기 ----------
read = lambda p: json.loads(p.read_text(encoding="utf-8"))
logs = lambda d, name: "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(d.glob(name + "*")))      # 날짜별 로그는 90일 남는다
SOLD = re.compile(r"^(\S+) \S+ INFO laoer\.krtrade\.engine: (\w+) 청산 기록: 사유 \w+, ([\d,]+) → ([\d,]+) × (\d+)주, 손익 ([+-]\d+)원 \(수수료·세금 (\d+)원, 모의\)", re.M)


def sold(text):
    """국장 로그의 모의 매도 전부 (실전 줄은 끝이 '실전'이라 빠짐). 장부 engine.json 은 최근 30건만 남기고 모의·실전 표시도 없다."""
    got = [dict(date=D.fromisoformat(d), symbol=s, entry=int(e.replace(",", "")), exit=int(x.replace(",", "")), qty=int(q), pnl=int(p), cost=int(c)) for d, s, e, x, q, p, c in SOLD.findall(text)]
    return sorted(got, key=lambda t: t["date"])       # logs() 는 오늘 파일이 맨 앞에 온다


def us_book(d, bot, days):
    """(판 거래들, 기록 없는 날들, 안 판 것 수). 날짜는 산 날(date)이 아니라 판 날: 며칠 들고 가는 봇은 달을 넘겨 판다."""
    if not (d / "daytrade.json").exists():
        return [], days, 0
    trades = [(dt.datetime.fromisoformat(t["closed"]).astimezone(NY).date(), float(t["pnl"]), float(t["fees"])) for t in read(d / "daytrade.json")["paper"]["trades"]
              if bot not in MAIN or (t.get("basis") or {}).get("entryMode") == "gap"]
    text = logs(d, "daytrade.log")
    done = {(int(m), int(x)) for m, x in re.findall(r"\[단타\] 오늘 결과 (\d+)/(\d+) .*모의 실행", text)}
    late = {(dt.datetime.fromisoformat(t) - dt.timedelta(hours=14)).date() for t in re.findall(r"^(\S+ [\d:]+),\d+ .*갭 따라가기: \d+초 늦게 깨어", text, re.M)}    # 한국 시각 -> 뉴욕 날짜
    return trades, [x for x in days if (x.month, x.day) not in done or x in late], len(read(d / "daytrade_engine.json")["paper"].get("positions") or [])


def kr_book(d, bot, days):
    """금액이 있는 trades 에는 모의·실전 표시가 없어서 journal 의 paper 로 가른다 (12-21 거래는 실제 돈이라 빠져야 함)."""
    k = d / "krtrade"
    if not (k / "engine.json").exists():
        return [], days, 0
    eng, trades, ok = read(k / "engine.json"), [], set()
    if bot == "krsurge":                        # 갭 메모가 없고 하루 여러 번 사서 30건이 금방 넘친다: 로그로 센다
        text = logs(d, "krtrade.log")
        ok = {D.fromisoformat(x) for x in re.findall(r"\[국장·모의\] (\d{4}-\d\d-\d\d) 장 마감 요약", text)}
        return [(t["date"], float(t["pnl"]), float(t["cost"])) for t in sold(text)], [x for x in days if x not in ok], len(eng.get("positions") or [])
    left, book = list(eng.get("trades") or []), k / "journal.jsonl"
    for line in book.read_text(encoding="utf-8").splitlines() if book.exists() else []:
        r = json.loads(line) if line.strip() else {}
        if (r.get("kind"), r.get("paper"), r.get("setup")) != ("trade", True, "gap"):
            continue
        t = next((t for t in left if (t["symbol"], str(t["entry"])) == (r["symbol"], r["fill_price"]) and 0 <= (D.fromisoformat(t["date"]) - D.fromisoformat(r["date"])).days <= 14), None)      # 판 날이 늦을 수는 있어도 먼 뒷날 것은 다른 (실전일 수도 있는) 거래
        if t:                                     # 봇은 금액을 최근 30건만 남긴다: 밀려난 거래는 지어내지 않고 그날을 기록 없음으로 센다
            left.remove(t)
            trades.append((D.fromisoformat(t["date"]), float(t["pnl"]), float((t["exit"] - t["entry"]) * t["qty"] - t["pnl"])))
            ok.add(D.fromisoformat(r["date"]))
    # 실전 봇의 "갭 메모" 줄에는 모의·실전 표시가 없어 알림 줄로만 센다 (12-22 09:01 메모는 실전 모드 때 것)
    mark = r"\[국장·모의\] 오늘 갭 매매 안 함 \| " if bot in MAIN else "갭 메모: "
    ok |= {D.fromisoformat(x) for x in re.findall(rf"^(\d{{4}}-\d\d-\d\d) .*{mark}(?!.*(?:늦음|실패))", logs(d, "krtrade.log"), re.M)}
    return trades, [x for x in days if x not in ok], sum(not p.get("live") for p in eng.get("positions") or [])


def budget(bot_dir, bot, market):
    part, key = ("krtrade", "budget_krw") if market == KR else ("daytrade", "budget_usd")
    for p in (bot_dir / "paper-lab" / f"{bot}.toml", bot_dir / "config.toml"):      # 모의 설정에 예산이 없으면 (krsurge) 실전 설정의 모의 예산
        if p.exists() and key in (c := tomllib.loads(p.read_text(encoding="utf-8")).get(part, {})):
            return float(c[key])
    raise KeyError(key)


def ro(path):
    db = sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True, timeout=20)
    db.row_factory = sqlite3.Row
    return contextlib.closing(db)


def league_rows(db, first, end, days, strict):
    meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
    start, base = D.fromisoformat(meta["start_day"]), float(meta["start_cash"])
    if strict and any(x <= end for x in days) and meta["last_day"] < max(x for x in days if x <= end).isoformat():
        raise NotReady(f"모의 리그 장부가 {meta['last_day']} 까지만 있음")
    out = []
    for player, name in PLAYERS.items():
        eq = [(D.fromisoformat(a), b) for a, b in db.execute("SELECT date, equity FROM equity WHERE player=? AND date<=? ORDER BY date", (player, end.isoformat()))]
        deals = {D.fromisoformat(a): (n, fee) for a, n, fee in db.execute(
            "SELECT fill_date, SUM(side='sell' AND symbol<>'SGOV'), SUM(fee+withheld) FROM orders WHERE player=? AND filled_qty>0 GROUP BY fill_date", (player,))}
        moves = [(b[0], b[1] - a[1], deals.get(b[0], (0, 0.0))[1]) for a, b in zip(eq, eq[1:])]
        part = lambda lo: stats([x for x in moves if x[0] >= lo], base, sum(x[1] for x in moves if x[0] < lo), len([x for x in days if max(lo, start) <= x <= end and x not in dict(eq)]),
                                sum(deals[x[0]][0] for x in moves if x[0] >= lo and x[0] in deals))
        month, total = part(first), part(start)
        out.append(dict(id=player, group=LG, name=name, hold=0, month=month, total=total, verdict=verdict(total), t=[]))
    return out


def combo_gap(lg, first, end):
    """실제 반반과 모의 반반의 같은 기간 수익률 차이 (잠금을 풀었을 때만 보임). 실제 체결이 없으면 None.
    실전 장부를 메모리에 복사하고 end 뒤의 사건을 지운 다음 combo_live 의 계산을 그대로 쓴다."""
    live = lg / "combo_live" / "live.db"
    if not live.exists():
        return None
    if str(lg) not in sys.path:
        sys.path.append(str(lg))        # 맨 뒤: laoer 는 이 저장소 것
    from combo_live import book
    from paper_league import core
    with contextlib.closing(sqlite3.connect(":memory:")) as mem, ro(lg / "paper_league" / "paper_league.db") as paper:
        mem.row_factory = sqlite3.Row
        with ro(live) as src:
            src.backup(mem)
        start = (mem.execute("SELECT value FROM meta WHERE key='start_day'").fetchone() or [None])[0]
        last_px = lambda day: mem.execute("SELECT MAX(date) FROM px WHERE date<=?", (day,)).fetchone()[0]

        def at(day):                    # (평가액, 넣은 돈, 모의 평가액). 뒤 날짜부터 불러야 한다
            mem.execute("DELETE FROM events WHERE date>?", (day,))
            px, ev = book.closes(mem, day), book.events(mem)
            put = sum(e["amount"] for e in ev if e["kind"] == "cash" and e["memo"].startswith(("입금", "출금")))
            return sum(core.value(s, px) for s in book.state(mem)[0].values()), put, paper.execute("SELECT equity FROM equity WHERE player='combo_50_50_qtr' AND date=?", (day,)).fetchone()[0]
        mem.execute("DELETE FROM events WHERE date>?", (end.isoformat(),))
        if not start or not any(e["kind"] == "fill" for e in book.events(mem)):
            return None
        b = last_px(end.isoformat())
        a = max(start, last_px((first - dt.timedelta(1)).isoformat()) or start)
        B, A, S = at(b), at(a), at(start)
        out = {}
        for k, day, X in (("month", a, A), ("total", start, S)):
            real, mock = (B[0] - B[1] + X[1]) / X[0] - 1, B[2] / X[2] - 1
            out[k] = dict(start=day, end=b, real=real, mock=mock, usd=round((real - mock) * X[0], 2))
        return out


def settle(bot_dir, lg, month, end, days, old, now, strict=False):
    """month(YYYY-MM) 의 end 까지 결산 한 건. days = {시장: 장이 열린 날들}, old = 앞선 정식 결산들 (누적용)."""
    first, rows = D.fromisoformat(month + "-01"), []
    with ro(lg / "paper_league" / "paper_league.db") as db:
        tail = league_rows(db, first, end, days[US], strict)      # 준비가 안 됐으면 여기서 바로 멈춤
    for bot, market, name, lo, hi in BOTS:
        since, until = max(lo, first), min(hi or end, end)
        d = bot_dir / "state" if bot in MAIN else bot_dir / "state-paper" / bot
        trades, miss, hold = (kr_book if market == KR else us_book)(d, bot, [x for x in days[market] if since <= x <= until])
        now_t = sorted((x for x in trades if since <= x[0] <= until), key=lambda x: x[0])
        past = [r for o in old for r in o["rows"] if r["id"] == bot]
        past_t, base = [x for r in past for x in r["t"]], budget(bot_dir, bot, market)
        total = stats(past_t + now_t, base, 0.0, len(miss) + sum(r["month"]["miss"] for r in past if r["month"]))
        rows.append(dict(id=bot, group=market, name=name, hold=0 if hi else hold, total=total, verdict=verdict(total), t=[(x[0].isoformat(), *x[1:]) for x in now_t],
                         month=None if hi and hi < first else stats(now_t, base, sum(x[1] for x in past_t), len(miss))))
    try:
        combo = combo_gap(lg, first, end)
    except Exception as e:  # noqa: BLE001 — 반반 비교가 안 돼도 모의 결산은 나가야 한다
        print(f"반반 비교 실패: {type(e).__name__}: {e}")
        combo = dict(error=True)
    return dict(month=month, end=end.isoformat(), at=now.isoformat(timespec="seconds"), rows=rows + tail, combo=combo)


# ---------- 올리기 ----------
def public(rec):
    """누구나 보는 것: 모의의 이름·건수·%·판정만 하나씩 고른다. 금액, 거래 목록, 실제 반반은 없다."""
    part = lambda x: x and {k: x[k] for k in ("n", "miss", "pct", "mdd", "cost")}
    return {k: rec[k] for k in ("month", "end", "at")} | dict(rows=[{k: r[k] for k in ("id", "group", "name", "hold", "verdict")} | dict(month=part(r["month"]), total=part(r["total"])) for r in rec["rows"]])


def pack(store, trial, fail, now, password, encrypt):
    recs = [store["months"][m] for m in sorted(store["months"])]
    trial = None if recs else trial       # 시험은 정식 결산이 하나라도 있으면 안 내보낸다
    doc = lambda f: dict(at=now.isoformat(timespec="seconds"), rule=RULE, fail=fail, months=[f(r) for r in recs], trial=trial and f(trial))
    full = json.dumps(doc(lambda r: r | dict(rows=[{k: v for k, v in x.items() if k != "t"} for x in r["rows"]])), ensure_ascii=False, allow_nan=False).encode("utf-8")
    full = full.ljust(-(-len(full) // BLOCK) * BLOCK)        # 길이로 실제 반반 기록이 있는지 드러나지 않게
    return json.dumps(doc(public) | dict(secret=encrypt(password, full)), ensure_ascii=False, allow_nan=False).encode("utf-8")


def publish(bot_dir, store, trial, fail, now):
    from laoer.config import load_config
    from laoer.dashboard import GitHubPublisher, encrypt
    c = load_config(bot_dir / "config.toml", require_toss=False).dashboard
    if not c or not c.password:
        raise RuntimeError("봇 설정에 대시보드 비밀번호가 없음: 올리지 않음")
    GitHubPublisher(c.github_token, c.repo, BRANCH, FILE).put(pack(store, trial, fail, now, c.password, encrypt), "month")


def tell(bot_dir, text):
    from laoer.__main__ import build_notifier
    from laoer.config import load_config
    from laoer.notify import Message
    next(c for c in build_notifier(load_config(bot_dir / "config.toml", require_toss=False), username="월말 결산").channels if c.name == "discord").send(Message(text))


def sessions():
    """장이 실제로 열린 날들 (야후 일봉). 휴장일 표를 따로 두지 않으려고."""
    out = {}
    for market, symbol, tz in ((US, "QQQ", NY), (KR, "229200.KS", KST)):
        req = urllib.request.Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            x = json.load(r)["chart"]["result"][0]
        t = [a for a, c in zip(x["timestamp"], x["indicators"]["quote"][0]["close"]) if c is not None] + [x["meta"]["regularMarketTime"]]      # 마지막 날 일봉은 늦게 채워질 때가 있음
        out[market] = sorted({dt.datetime.fromtimestamp(a, tz).date() for a in t})
    return out


# ---------- 실행 ----------
def load(path, empty):
    return read(path) if path.exists() else empty        # 깨진 파일이면 실패한다 (빈 것으로 덮어쓰지 않게)


def save(path, x):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(x, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    replace_file(tmp, path)


def run(bot_dir, lg, now, strict, sessions=sessions, publish=publish, tell=tell):
    """안 한 달을 차례로 결산해 쌓고, 올리고, 새 결산이 있으면 한 번만 알린다. 이미 쌓은 달은 다시 계산하지 않는다."""
    path, today, days = bot_dir / "state" / "monthly.json", now.astimezone(KST).date(), None
    store, first = load(path, dict(months={}, told="")), D.fromisoformat(FIRST + "-01")
    while (after := (first + dt.timedelta(31)).replace(day=1)) <= today:
        month = first.isoformat()[:7]
        if month not in store["months"]:
            days = days or sessions()
            old = [store["months"][m] for m in sorted(store["months"]) if m < month]
            store["months"][month] = settle(bot_dir, lg, month, after - dt.timedelta(1), days, old, now, strict)
            save(path, store)
        first = after
    if not store["months"]:
        return print("아직 결산할 달이 없음")
    publish(bot_dir, store, None, None, now)
    last = max(store["months"])
    if store["told"] != last:
        save(path, store | dict(told=last))       # 먼저 적는다: 두 번 보내느니 한 번 못 보내는 쪽
        try:
            tell(bot_dir, f"{int(last[:4])}년 {int(last[5:])}월 결산 나왔어요")
        except Exception as e:  # noqa: BLE001 — 알림이 안 가도 결산은 끝난 것
            print(f"디스코드 알림 실패: {type(e).__name__}")
    print(f"{now:%Y-%m-%d %H:%M} 결산 {last} 올림")


def trial(bot_dir, lg, now, sessions=sessions, publish=publish):
    end = now.astimezone(KST).date() - dt.timedelta(1)
    rec = settle(bot_dir, lg, end.isoformat()[:7], end, sessions(), [], now)
    save(bot_dir / "state" / "monthly-trial.json", rec)
    publish(bot_dir, load(bot_dir / "state" / "monthly.json", dict(months={})), rec, None, now)
    return rec


def main(argv, bot_dir=ROOT, lg=LEAGUE):
    if sys.stdout is None:              # 예약은 창 없는 pyw 로 돈다
        sys.stdout = sys.stderr = open(bot_dir / "state" / "monthly.log", "a", encoding="utf-8", buffering=1)
    utc = lambda: dt.datetime.now(dt.timezone.utc)
    if argv == ["trial"]:
        print(json.dumps(trial(bot_dir, lg, utc()), ensure_ascii=False))
        return 0
    began = time.time()
    while True:                         # 켜진 직후엔 네트워크·모의 리그 장부가 아직일 수 있어 5분마다 최대 2시간. 리그는 1시간만 기다리고 빠진 날로 표시
        try:
            run(bot_dir, lg, utc(), strict=time.time() - began < 3600)
            return 0
        except Exception as e:  # noqa: BLE001
            print(f"{utc():%Y-%m-%d %H:%M} 실패: {type(e).__name__}: {e}")
            if time.time() - began > 7200:
                traceback.print_exc()
                break
            time.sleep(300)
    now = utc()
    failed = (now.astimezone(KST).date().replace(day=1) - dt.timedelta(1)).isoformat()[:7]
    publish(bot_dir, load(bot_dir / "state" / "monthly.json", dict(months={})), None, dict(month=failed, at=now.isoformat(timespec="seconds")), now)      # 이것도 안 되면 화면이 날짜를 보고 알아챈다
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
