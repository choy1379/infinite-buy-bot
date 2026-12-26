"""비트코인 초단타 '학습 모의' (가상 $1,000). 초단타 모의봇의 거래 기록을 읽기만 하고, 그 봇·주문·계정과 무관.
20건이 쌓일 때마다 1번부터 그때까지의 거래로 비용 뺀 손익이 가장 나은 조건(들어갈 조건 최대 2개 + 파는 기준)을 골라 다음 20건에 적용.
1~20 은 조건 없음(원래 규칙) → 1~20 으로 고른 것을 21~40 에 → 1~40 으로 고른 것을 41~60 에 ...
원래 봇이 들어간 자리 중에서만 고름 (봇이 안 들어간 자리는 기록이 없음).
  py -3 learn.py           한 번 돌고 끝 (예약 btc-learn 이 10분마다. 등록은 learn-task.ps1)
  py -3 learn.py status    지금 성적과 고른 조건
  py -3 learn.py test      자체 점검
기록: rows.jsonl 거래마다 한 줄(파는 기준별 결과), picks.jsonl 20건마다 고른 조건(한 번 고르면 안 바뀜), learn.log"""
import datetime as dt, itertools, json, msvcrt, statistics, sys, time, tomllib, urllib.request
from pathlib import Path

HERE, SCALP, BOT = Path(__file__).resolve().parent, Path(r"C:\mode\btc-scalp"), Path(r"C:\mode\infinite-buy-bot")
sys.path.insert(0, str(SCALP))
import scalp as SC      # 체결·수수료·밀림은 초단타 모의봇 것 그대로

STEP, LONGEST = 20, 1200
EXITS = list(itertools.product((.004, .002, .003, .006, .008, None), (.002, .001, .003, .004, None), (600, 300, 900, LONGEST)))      # (익절, 손절, 최대 보유 초). 첫 줄 = 원래 규칙. 바꾸면 rows.jsonl 을 지우고 다시 계산
assert EXITS[0] == (SC.TAKE, SC.STOP, SC.HOLD)
hours = [(h, f"{h:02d}~{h + 4:02d}시") for h in range(0, 24, 4)]
CONDS = [("방향", "롱만", lambda r: r["s"] > 0), ("방향", "숏만", lambda r: r["s"] < 0),
         *[("시간", f"{n}만", lambda r, h=h: r["hour"] // 4 * 4 == h) for h, n in hours], *[("시간", f"{n} 빼고", lambda r, h=h: r["hour"] // 4 * 4 != h) for h, n in hours],
         *[("금액", f"거래금액 평소 {v}배 {w}", lambda r, v=v, w=w: (r["usd"] < v) == (w == "미만")) for v in (3, 5) for w in ("미만", "이상")],
         *[("폭", f"1분 움직임 {v}% {w}", lambda r, v=v, w=w: (r["move"] < v) == (w == "미만")) for v, w in ((.22, "미만"), (.25, "미만"), (.35, "미만"), (.25, "이상"))],
         *[("비율", f"내 방향 거래 {v}% {w}", lambda r, v=v, w=w: (r["buy"] < v / 100) == (w == "미만")) for v, w in ((70, "이상"), (80, "이상"), (80, "미만"))],
         *[("5분", f"5분 흐름 0.3% {w}", lambda r, w=w: (r["m5"] < .3) == (w == "미만")) for w in ("미만", "이상")],
         *[("1시간", f"1시간 흐름 {v}% {w}", lambda r, v=v, w=w: (r["h1"] < v) == (w == "미만")) for v in (0, .8) for w in ("미만", "이상")]]
RULE = {c[1]: c[2] for c in CONDS}
FILTERS = [()] + [(c[1],) for c in CONDS] + [(a[1], b[1]) for a, b in itertools.combinations(CONDS, 2) if a[0] != b[0]]
fits = lambda names, r: all(RULE[n](r) for n in names)


def get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)


def path(a, b):
    """a~b 초의 {초: (고, 저, 종)}. 선물 1분봉의 고가·저가에 현물 1초봉의 순서를 맞춘 값 (선물 1초봉은 없고 체결을 다 받으면 요청 한도에 걸림).
    2026-12-26 에 봇 기록 49건과 대조: 끝난 방식 47건 같음, 합계도 거의 같음."""
    a, b = a // 60 * 60, b // 60 * 60 + 60
    wide = {k[0] // 1000: (float(k[2]), float(k[3])) for k in get(f"https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=200&startTime={a * 1000}&endTime={b * 1000 - 1}")}
    out = {}
    for x in range(a, b, 960):
        rows = get(f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1s&limit=1000&startTime={x * 1000}&endTime={min(x + 960, b) * 1000 - 1}")
        for m, g in itertools.groupby(rows, lambda k: k[0] // 60000 * 60):
            g = [(k[0] // 1000, float(k[2]), float(k[3]), float(k[4])) for k in g]
            hi, lo, (top, low) = max(k[1] for k in g), min(k[2] for k in g), wide[m]
            fit = lambda p: low + (p - lo) * (top - low) / (hi - lo) if hi > lo else (top + low) / 2
            out.update({t: (fit(h), fit(l), fit(c)) for t, h, l, c in g})
    if len(out) < (b - a) * .99:
        raise ValueError("시세가 덜 옴")
    return out


def leave(s, f, t0, bars, take, stop, hold):
    """scalp.step 과 같은 순서로 정리: 1초마다 판단하고 다음 초의 가장 불리한 값에 나옴. [나온 초, 원가격, 이유]"""
    want = None
    for t in range(t0, t0 + hold + 60):
        if t not in bars:
            continue
        hi, lo, c = bars[t]
        if want:
            return [t, round(lo if s > 0 else hi, 2), want]
        want = ("손절" if stop and s * ((lo if s > 0 else hi) / f - 1) <= -stop else "익절" if take and s * (c / f - 1) >= take else "시간" if t - t0 >= hold else None)
    raise ValueError("나온 시각을 못 찾음")


def fill_ctx(t):
    """봇 기록에 없는 진입 때 상황을 공개 시세로 채움 (scalp.snapshot 과 같은 정의). t = 신호가 난 초."""
    old, a, z = [], t - 59, t
    got = get(f"https://fapi.binance.com/fapi/v1/aggTrades?symbol=BTCUSDT&limit=1000&startTime={a * 1000}&endTime={z * 1000 + 999}")
    while got:
        old += [x for x in got if x["T"] // 1000 <= z]
        if len(got) < 1000 or got[-1]["T"] // 1000 > z:
            break
        time.sleep(1.2)      # 바이낸스 요청 한도 (1분 2400, 한 번에 20) 를 대시보드와 같이 씀
        got = get(f"https://fapi.binance.com/fapi/v1/aggTrades?symbol=BTCUSDT&limit=1000&fromId={got[-1]['a'] + 1}")
    qty, usd = sum(float(x["q"]) for x in old), sum(float(x["q"]) * float(x["p"]) for x in old)
    m = a // 60 * 60
    hour = get(f"https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=60&startTime={(m - 3600) * 1000}&endTime={m * 1000 - 1}")
    bars = path(t - 3600, t)
    move = lambda sec: (bars[t][2] / bars[t - sec][2] - 1) * 100
    return dict(usd60_x=usd / statistics.mean(float(k[7]) for k in hour), buy60=sum(float(x["q"]) for x in old if not x["m"]) / qty, move60=move(60), move5m=move(300), move1h=move(3600))


def learn_row(t):
    """초단타 거래 한 건 → 조건 값과 파는 기준별 결과."""
    s, t0 = 1 if t["side"] == "롱" else -1, t["open"]
    c = {k: v for k, v in (t.get("ctx") or {}).items() if v is not None}
    lost = [k for k in ("usd60_x", "buy60", "move60", "move5m", "move1h") if k not in c]
    if lost:
        c = fill_ctx(t0 - 1) | c
    bars = path(t0, t0 + LONGEST + 60)
    outs = [leave(s, t["entry"], t0, bars, *e) for e in EXITS]
    if t["why"] in ("익절", "손절", "시간"):      # 원래 규칙의 결과는 계산 말고 봇의 실제 기록
        outs[0] = [t["close"], round(t["exit"] / (1 - s * SC.SLIP), 2), t["why"]]
    return dict(open=t0, close=t["close"], s=s, px=round(t["entry"] / (1 + s * SC.SLIP), 2), hour=dt.datetime.fromtimestamp(t0 + 9 * 3600, SC.UTC).hour, usd=round(c["usd60_x"], 2), buy=round(c["buy60"] if s > 0 else 1 - c["buy60"], 3),
                move=round(abs(c["move60"]), 3), m5=round(s * c["move5m"], 3), h1=round(s * c["move1h"], 3), filled=lost, before=t["before_cost"], after=t["after_cost"], outs=outs)


def net(r, e):
    """$1,000 어치를 샀을 때 비용 뺀 손익 (고를 때 쓰는 점수)"""
    s, f, g = r["s"], r["px"] * (1 + r["s"] * SC.SLIP), r["outs"][e][1] * (1 - r["s"] * SC.SLIP)
    return SC.CASH * (s * (g / f - 1) - SC.FEE * (1 + g / f))


def pick(rows):
    """rows 로 가장 나은 (조건, 파는 기준). 마지막 거래가 끝난 순간까지 결과가 나온 것만 봄. 조건에 맞는 거래가 1/4(최소 5건) 이상이어야 후보."""
    cut, least, best, base, seen = rows[-1]["close"], max(5, len(rows) / 4), None, None, set()
    score = [[net(r, e) for e in range(len(EXITS))] for r in rows]
    for names in FILTERS:
        idx = tuple(i for i, r in enumerate(rows) if fits(names, r))
        if len(idx) < least or idx in seen:
            continue
        seen.add(idx)      # 같은 거래를 고르는 조건은 단순한 쪽(앞) 하나만
        for e in range(len(EXITS)):
            total = free = 0
            for i in idx:
                r = rows[i]
                end = r["outs"][e][0]
                if r["open"] >= free:
                    free = end + SC.REST
                    if end <= cut:
                        total += score[i][e]
            if best is None:
                base = total      # 첫 후보 = 조건 없음 + 원래 파는 기준
            if best is None or total > best[0] + 1e-9:
                best = (total, names, e, len(idx))
    return dict(upto=len(rows), names=best[1], exit=EXITS[best[2]], fit=best[3], score=round(best[0], 2), base=round(base, 2))


def mock(rows, picks):
    """가상 $1,000 로 순서대로. [(거래 번호, 거래)], 잔고. 아직 들고 있거나 쉬는 1분이면 건너뜀."""
    st, out = SC.fresh(), []
    for i, r in enumerate(rows):
        p = picks[i // STEP - 1] if i >= STEP else dict(names=(), exit=EXITS[0])
        if not fits(p["names"], r) or r["open"] < st["rest"]:
            continue
        end, px, why = r["outs"][EXITS.index(tuple(p["exit"]))]
        st["want"] = "롱" if r["s"] > 0 else "숏"
        SC.fill(st, r["open"], r["px"], r["px"])
        if st["pos"]:
            st["want"] = why
            out.append((i, SC.fill(st, end, px, px)))
    return out, st["eq"]


def words(p):
    take, stop, hold = p["exit"]
    return f"{' + '.join(p['names']) or '모든 자리'} / 익절 {f'{take * 100:.1f}%' if take else '없음'} · 손절 {f'{stop * 100:.1f}%' if stop else '없음'} · 최대 {hold // 60}분"


def report(rows, picks, since):
    got, eq = mock(rows, picks)
    usd = lambda v: f"{'-' if v < -.004 else '+'}${abs(v):,.2f}"
    def pair(ok):
        a, b = [r for i, r in enumerate(rows) if ok(i)], [t for i, t in got if ok(i)]
        x, y = sum(r["after"] for r in a), sum(t["after_cost"] for t in b)
        each = lambda v, n: f", 1번당 평균 {usd(v / n)}" if n else ""      # 덜 거래해서 덜 잃은 것인지 보이게
        return (f"원래 {len(a)}번: 실제 손익 {usd(x)}{each(x, len(a))} (수수료 빼기 전 {usd(sum(r['before'] for r in a))})",
                f"학습 {len(b)}번: 실제 손익 {usd(y)}{each(y, len(b))} (수수료 빼기 전 {usd(sum(t['before_cost'] for t in b))})", y - x)
    out, live = [f"누적 {len(rows)}건, 학습 모의 잔고 ${eq:,.2f} (시작 $1,000, 가상)"], lambda i: rows[i]["open"] >= since
    def part(head, ok):
        a, b, d = pair(ok)
        out.extend([f"**{head}**", a, b, f"→ 학습 쪽이 {usd(abs(d))[1:]} {'나음' if d > 0 else '못함'}" if abs(d) >= .01 else "→ 나아진 것 없음"])
    part("전체 (소급 포함)", lambda i: True)
    if any(map(live, range(len(rows)))):
        part("실시간만 (학습 모의를 켠 뒤)", live)
    if picks:
        n, p = len(picks) * STEP, picks[-1]
        if n > STEP:
            part(f"직전 {STEP}건 ({n - STEP + 1}~{n}번{', 소급' if not live(n - STEP) else ''})", lambda i: n - STEP <= i < n)
        out += [f"**{n + 1}~{n + STEP}번에 쓸 조건** ({'그대로' if len(picks) > 1 and words(picks[-2]) == words(p) else '바뀜'})", words(p),
                f"학습 {n}건 중 {p['fit']}건 해당. 고르는 데 쓴 그 {n}건의 점수(거래마다 $1,000 기준, 실제 손익): 원래 {usd(p['base'])} → 고른 조건 {usd(p['score'])}" + (" (가장 나은 조건도 아직 손해)" if p["score"] <= 0 else "")]
    return out


def tell(title, lines):
    sys.path.insert(0, str(BOT))
    from laoer.notify import DiscordNotifier, Message   # soxl-dip-paper 와 같은 방식 (주문 코드는 안 불러옴)
    hook = tomllib.loads((BOT / "config.toml").read_text(encoding="utf-8-sig"))["notify"]["discord"]["webhook_url"]
    DiscordNotifier(hook, username="초단타 학습 모의").send(Message(title, lines))


def read(name):
    f = HERE / name
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def append(name, row):
    with open(HERE / name, "a", encoding="utf-8") as h:
        h.write(json.dumps(row, ensure_ascii=False) + "\n")


def run():
    lock = open(HERE / "lock", "a")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return                                               # 이미 돌고 있음
    since = HERE / "since.txt"
    if not since.exists():
        since.write_text(str(int(time.time())))
    rows, picks = read("rows.jsonl"), read("picks.jsonl")
    trades = [json.loads(x) for x in (SCALP / "trades.jsonl").read_text(encoding="utf-8").splitlines()]
    if [r["open"] for r in rows] != [t["open"] for t in trades[:len(rows)]]:
        raise ValueError("초단타 거래 기록의 순서가 바뀜")
    for t in trades[len(rows):]:
        if time.time() < t["open"] + LONGEST + 180:          # 가장 긴 파는 기준까지 시세가 나온 뒤에
            break
        rows.append(json.loads(json.dumps(learn_row(t))))
        append("rows.jsonl", rows[-1])
    while len(rows) >= (len(picks) + 1) * STEP:
        picks.append(json.loads(json.dumps(pick(rows[:(len(picks) + 1) * STEP]))))
        append("picks.jsonl", picks[-1])
    told = HERE / "told.txt"                                 # 알린 횟수. 디스코드가 실패하면 다음 번에 다시
    if len(picks) > int(told.read_text() if told.exists() else 0):
        n = len(picks) * STEP
        tell(f"초단타 학습 모의: {n}건 쌓임, 조건 다시 고름", report(rows, picks, int(since.read_text())))
        told.write_text(str(len(picks)))
        print(f"{dt.datetime.now():%m-%d %H:%M:%S} {n}건, 알림 보냄: {words(picks[-1])}")


def test():
    def row(i, s, gain, late=0):      # 원래 규칙이면 gain, 다른 파는 기준도 같은 값. late: 끝나는 초를 늦춤
        t = 1_798_160_400 + i * 2000
        return dict(open=t, close=t + 600, s=s, px=100.0, hour=i % 24, usd=2.0, buy=.75, move=.21, m5=.1, h1=.1, before=0, after=0, outs=[[t + 600 + late, 100 * (1 + s * gain), "시간"] for _ in EXITS])
    rows = [row(i, 1 if i % 2 else -1, -.01 if i % 2 else .01) for i in range(20)]
    p = pick(rows)
    assert p["names"] == ("숏만",) and p["fit"] == 10 and p["exit"] == EXITS[0] and p["score"] > 0 > p["base"]
    more = rows + [row(20 + i, 1, .01) for i in range(20)]      # 21번부터는 롱이 벌어도 이미 고른 조건(숏만)이라 안 들어감
    got, eq = mock(more, [p])
    assert [i for i, _ in got] == list(range(20)) and abs(eq - 1000 - sum(t["after_cost"] for _, t in got)) < .01
    assert pick(rows[:19] + [row(19, 1, 5, late=1)])["score"] == p["score"]      # 20건째가 끝난 순간에 안 나온 결과는 점수에 안 넣음
    narrow = [row(i, 1, -.01) for i in range(16)] + [row(i, -1, .05) for i in range(16, 20)]
    assert pick(narrow)["fit"] >= 5                             # 4건짜리 조건은 후보가 아님
    bars = {i: (100.0, 100.0, 100.0) for i in range(700)} | {5: (100.0, 99.7, 99.9), 6: (99.9, 99.5, 99.6)}
    assert leave(1, 100.0, 0, bars, .004, .002, 600) == [6, 99.5, "손절"] and leave(1, 100.0, 0, bars, None, None, 600) == [601, 100.0, "시간"]
    assert words(p) == "숏만 / 익절 0.4% · 손절 0.2% · 최대 10분" and len(FILTERS) == len(set(FILTERS))
    print("자체 점검 통과, 조건", len(FILTERS), "× 파는 기준", len(EXITS))


if __name__ == "__main__":
    if sys.stdout is None:                                   # 예약 작업(pyw)은 창이 없으니 파일에 남김
        sys.stdout = sys.stderr = open(HERE / "learn.log", "a", encoding="utf-8", buffering=1)
    a = sys.argv[1:]
    if a == ["test"]:
        test()
    elif a == ["status"]:
        rows, picks = read("rows.jsonl"), read("picks.jsonl")
        print("\n".join(report(rows, picks, int((HERE / "since.txt").read_text()))) if rows else "아직 기록이 없어요")
    else:
        try:
            run()
        except (OSError, ValueError, KeyError) as e:         # 시세·알림 오류: 다음 10분에 이어서
            print(f"{dt.datetime.now():%m-%d %H:%M:%S} {type(e).__name__}: {e}")
            sys.exit(1)
