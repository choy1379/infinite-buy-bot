"""비트코인 거래량·수급 추세 롱·숏 모의봇 (가상 $1,000, 1배). 바이낸스 선물 공개 시세만 읽고 주문·계정·API 키가 없으며 실전 봇과 무관.
규칙은 plan.txt. 예약 작업 btc-flow 가 로그인 때와 1분마다 한 번씩 돌린다(돌고 끝남).
  py -3 flow.py status     지금 포지션·손익, 지난 하루 요약
  py -3 flow.py stop       끄기 (모의 포지션을 정리. 재부팅해도 안 켜짐)
  py -3 flow.py start      다시 켜기
  py -3 flow.py backtest   2020-01-01 ~ 2026-12-24 과거 확인 (결과는 화면에만)
  py -3 flow.py test       자체 점검
기록: trades.jsonl 거래마다 한 줄, daily.jsonl 하루 한 줄, state.json 지금 상태, flow.log"""
import datetime as dt, gzip, json, math, msvcrt, os, statistics, subprocess, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFF, STATE = HERE / "OFF", HERE / "state.json"
API = "https://fapi.binance.com/fapi/v1/"
CASH, FEE, SLIP, BAD_SLIP, LOT = 1000.0, 0.0005, 0.0002, 0.0005, 0.001
Z, BLOCKS, LIMIT = 1.0, 30, 0.05                 # 결과 보기 전에 정한 값 (plan.txt), 조정하지 않음
H, DAY, UTC = 3600, 86400, dt.timezone.utc       # UTC 00:00 = 한국 09:00
NEED = 24 * (BLOCKS + 1) + 1
day = lambda t: dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d")
kst = lambda t: dt.datetime.fromtimestamp(t + 9 * H, UTC).strftime("%m-%d %H:%M")
sec = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp())
NAME = {1: "롱", -1: "숏"}
SUMS = ("n", "wins", "gross", "fee", "slip", "funding")


def signal(b):
    """끝난 1시간봉 [시각, 시, 고, 저, 종, 거래량, 시장가매수량] 목록의 끝에서 판단: +1 롱, -1 숏, 0 그대로. (신호, 수급 점수, 거래량 배수)"""
    if len(b) < NEED:
        return 0, 0.0, 0.0
    vol, flow = [], []
    for k in range(BLOCKS + 1):
        w = b[len(b) - 24 * (k + 1):len(b) - 24 * k]
        v, buy = sum(x[5] for x in w), sum(x[6] for x in w)
        vol.append(v)
        flow.append((2 * buy - v) / v if v else 0.0)
    sd, avg = statistics.pstdev(flow[1:]), sum(vol[1:]) / BLOCKS
    if not sd or not avg:
        return 0, 0.0, 0.0
    z, x, move = (flow[0] - statistics.fmean(flow[1:])) / sd, vol[0] / avg, b[-1][4] / b[-25][4] - 1
    s = 1 if z >= Z and move > 0 else -1 if z <= -Z and move < 0 else 0
    return (s if x >= 1 else 0), z, x


def fresh(slip=SLIP):
    return dict(slip_rate=slip, eq=CASH, pos=None, halt=False, day=None, day_eq=CASH) | {k: 0 for k in SUMS}


def mark(st, price):
    """지금 다 정리했을 때의 자본."""
    p = st["pos"]
    if not p:
        return st["eq"]
    out = price * (1 - p["s"] * st["slip_rate"])
    return st["eq"] + p["s"] * p["q"] * (out - p["f"]) - p["q"] * out * FEE


def close(st, t, price, why):
    p, st["pos"] = st["pos"], None
    s, q = p["s"], p["q"]
    out = price * (1 - s * st["slip_rate"])
    st["eq"] += s * q * (out - p["f"]) - q * out * FEE
    gross, fee, slip = s * q * (price - p["px"]), q * (p["f"] + out) * FEE, q * (p["px"] + price) * st["slip_rate"]
    net = gross - fee - slip - p["funding"]
    for k, v in zip(SUMS, (1, net > 0, gross, fee, slip, p["funding"])):
        st[k] += v
    return dict(side=NAME[s], open=p["t"], close=t, kst=kst(p["t"]), kst_close=kst(t), hours=round((t - p["t"]) / H, 1), qty=round(q, 3),
                entry=round(p["f"], 2), exit=round(out, 2), why=why, before_cost=round(gross, 4), fee=round(fee, 4), slip=round(slip, 4),
                funding=round(p["funding"], 4), after_cost=round(net, 4), ret=net / p["base"], equity=round(st["eq"], 4))


def enter(st, t, s, price):
    f = price * (1 + s * st["slip_rate"])
    q = math.floor(st["eq"] / (f * (1 + FEE)) / LOT + 1e-9) * LOT
    if q > 0:
        base = st["eq"]
        st["eq"] -= q * f * FEE
        st["pos"] = dict(s=s, q=q, px=price, f=f, t=t, funding=0.0, base=base)


def fund(st, t, rate, price):
    """펀딩비: 진입한 뒤의 것만. 비율이 양수면 롱이 내고 숏이 받음."""
    p = st["pos"]
    if p and t > p["t"]:
        cost = p["s"] * p["q"] * price * rate
        st["eq"] -= cost
        p["funding"] += cost


def roll(st, today, price):
    """날이 바뀌면 끝난 날의 요약을 돌려주고 한도를 새로 잡음."""
    out = None
    if st["day"] != today:
        eq = mark(st, price)
        if st["day"]:
            out = dict(day=st["day"], trades=st["n"], wins=st["wins"], before_cost=round(st["gross"], 4), fee=round(st["fee"], 4), slip=round(st["slip"], 4),
                       funding=round(st["funding"], 4), closed_after_cost=round(st["gross"] - st["fee"] - st["slip"] - st["funding"], 4),
                       day_pnl=round(eq - st["day_eq"], 4), equity=round(eq, 4), halted=st["halt"],
                       position=NAME[st["pos"]["s"]] if st["pos"] else "없음")
        st.update({k: 0 for k in SUMS} | dict(day=today, day_eq=eq, halt=False))
    return out


def act(st, t, s, price):
    """신호대로: 반대면 뒤집고, 없으면 진입. 정리한 거래를 돌려줌."""
    if not s or st["halt"] or (st["pos"] and st["pos"]["s"] == s):
        return None
    row = close(st, t, price, "반대 신호") if st["pos"] else None
    enter(st, t, s, price)
    return row


def guard(st, t, o, hi, lo):
    """하루 한도. 봉의 나쁜 쪽 끝이 한도 가격에 닿으면 그 가격(시가가 이미 넘었으면 시가)에 정리."""
    floor, p = st["day_eq"] * (1 - LIMIT), st["pos"]
    if st["halt"]:
        return None
    if not p:
        st["halt"] = st["eq"] <= floor
        return None
    s, q = p["s"], p["q"]
    level = (floor - st["eq"] + s * q * p["f"]) / (q * (1 - s * st["slip_rate"]) * (s - FEE))
    if ((lo if s > 0 else hi) - level) * s > 0:
        return None
    st["halt"] = True
    return close(st, t, o if (o - level) * s <= 0 else level, "하루 한도")


# ---------- 시세 (공개, 키 없음) ----------
def get(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except (OSError, ValueError):
            if i == 2:
                raise
            time.sleep(3)


def klines(start=None, limit=1500):
    q = f"klines?symbol=BTCUSDT&interval=1h&limit={limit}" + (f"&startTime={start * 1000}" if start else "")
    return [[r[0] // 1000, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[9])] for r in get(API + q)]


def rates(start):
    """(시각, 비율, 그때 가격 또는 0) start 뒤의 것부터, 최대 1000개."""
    rows = get(API + f"fundingRate?symbol=BTCUSDT&limit=1000&startTime={int(start) * 1000 + 60000}")
    return [((r["fundingTime"] + 60000) // 3600000 * H, float(r["fundingRate"]), float(r.get("markPrice") or 0)) for r in rows]


def history(fn, start, end):
    out = []
    while start < end:
        rows = fn(start)
        if not rows:
            break
        out += rows
        start = rows[-1][0] + 1
        time.sleep(0.3)
    return [r for r in out if r[0] < end]


# ---------- 모의 실행 ----------
def append_once(name, row, keys):
    """저장 전에 죽었다가 다시 돌아도 같은 줄을 두 번 안 씀."""
    f = HERE / name
    for l in f.read_text(encoding="utf-8").splitlines()[-20:] if f.exists() else []:
        if all(json.loads(l).get(k) == row[k] for k in keys):
            return
    with open(f, "a", encoding="utf-8") as h:
        h.write(json.dumps(row, ensure_ascii=False) + "\n")


def save(data):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for i in range(20):
        try:
            return os.replace(tmp, STATE)
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, STATE)


def load():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None


def tick(data, bars, funding, now):
    """한 번 돌기 (시세는 받아서 넘겨줌). (새 상태, 기본 거래 줄들, 하루 줄, 말할 것) 을 돌려줌."""
    cur = bars[-1]
    hour, price = cur[0], cur[4]
    if now - hour >= H + 120:
        raise ValueError("시세가 지금 것이 아님")
    today_open = next((b[1] for b in bars if day(b[0]) == day(hour)), price)
    if data is None:                                  # 설치: 빈손, 이번 시간은 건너뜀
        data = dict(base=fresh(), bad=fresh(BAD_SLIP), done=hour, fcur=int(now), seen=int(now), late=0)
        for st in (data["base"], data["bad"]):
            roll(st, day(hour), price)
        return data, [], None, ["설치, 모의 자본 $1,000 빈손. 다음 정각부터 판단"]
    say, trades, daily, t = [], [], None, int(now)
    if now - data["seen"] > 600:
        say.append(f"{(now - data['seen']) / 60:.0f}분 만에 다시 돎")
    for ft, rate, mp in funding:
        if data["fcur"] < ft <= now:
            for st in (data["base"], data["bad"]):
                fund(st, ft, rate, mp or price)
            data["fcur"] = ft
    waiting = hour % (8 * H) == 0 and data["fcur"] < hour and now - hour < 600      # 펀딩 기록이 뜨기 전에는 바꾸지 않음
    for name in ("base", "bad"):
        st, rows = data[name], []
        if not waiting:
            d = roll(st, day(hour), today_open)
            if d and name == "base":
                daily = d | dict(equity_bad=round(mark(data["bad"], today_open), 4))
        rows.append(guard(st, t, price, price, price))
        if not waiting and data["done"] < hour:
            s, z, x = signal(bars[:-1])
            if name == "base":
                data["late"] = int(now - hour > 300)
                data["last"] = dict(z=round(z, 2), vol=round(x, 2), signal=s)
            had = st["pos"]
            rows.append(act(st, t, s, price))
            if name == "base" and st["pos"] and st["pos"] is not had:
                say.append(f"{NAME[st['pos']['s']]} 진입 {st['pos']['q']:.3f} BTC @ ${st['pos']['f']:,.2f} (수급 점수 {z:+.2f}, 거래량 {x:.2f}배)")
            rows.append(guard(st, t, price, price, price))
        if name == "base":
            trades = [r for r in rows if r]
    if not waiting and data["done"] < hour:
        data["done"] = hour
    for r in trades:
        r.pop("ret")
        r.update(late=bool(now - data["seen"] > 600), equity_bad=round(data["bad"]["eq"], 4))
        say.append(f"{r['side']} 정리({r['why']}) 비용 전 ${r['before_cost']:+.2f}, 비용 뒤 ${r['after_cost']:+.2f}, 자본 ${r['equity']:,.2f}")
    data["seen"] = t
    data["price"] = price
    return data, trades, daily, say


def locked():
    lock = open(HERE / "lock", "a")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return None
    return lock


def say(*a):
    print(f"{dt.datetime.now():%m-%d %H:%M:%S}", *a, flush=True)


def run():
    if sys.stdout is None:                            # 예약 작업(pyw)은 창이 없으니 파일에 남김
        sys.stdout = sys.stderr = open(HERE / "flow.log", "a", encoding="utf-8", buffering=1)
    lock = locked()
    if not lock or OFF.exists():
        return
    try:
        data = load()
        bars = klines(limit=1000)
        funding = rates(data["fcur"]) if data else []
        data, trades, daily, lines = tick(data, bars, funding, time.time())
    except (OSError, ValueError, KeyError, IndexError) as e:
        return say(f"{type(e).__name__}: {e} → 다음 차례에 다시")
    for r in trades:
        append_once("trades.jsonl", r, ("open",))
    if daily:
        append_once("daily.jsonl", daily, ("day",))
        say(f"하루 요약 {daily['day']}: 하루 손익 ${daily['day_pnl']:+.2f}, 자본 ${daily['equity']:,.2f}, 거래 {daily['trades']}번")
    save(data)
    for l in lines:
        say(l)


def stop():
    OFF.touch()
    for _ in range(60):
        lock = locked()
        if lock:
            break
        time.sleep(1)
    else:
        return print("껐어요. 돌던 작업이 안 끝나 포지션은 못 정리했어요. 잠시 뒤 다시 stop 해 주세요")
    data = load()
    if data and data["base"]["pos"]:
        t, price = int(time.time()), klines(limit=1)[-1][4]
        for ft, rate, mp in rates(data["fcur"]):
            if ft <= t:
                for st in (data["base"], data["bad"]):
                    fund(st, ft, rate, mp or price)
                data["fcur"] = ft
        r = close(data["base"], t, price, "끄기")
        if data["bad"]["pos"]:
            close(data["bad"], t, price, "끄기")
        r.pop("ret")
        append_once("trades.jsonl", r | dict(late=False, equity_bad=round(data["bad"]["eq"], 4)), ("open",))
        save(data)
        print(f"모의 {r['side']} 정리, 비용 뒤 ${r['after_cost']:+.2f}")
    elif data and data["bad"]["pos"]:
        close(data["bad"], int(time.time()), klines(limit=1)[-1][4], "끄기")
        save(data)
    print("껐어요 (재부팅해도 안 켜짐). 다시 켜기: py -3 flow.py start")


def status():
    data = load()
    if not data:
        return print("아직 기록이 없어요")
    st, price = data["base"], data.get("price")
    p = st["pos"]
    eq = mark(st, price) if p else st["eq"]
    print(f"{'꺼 둠' if OFF.exists() else '켜 둠'}, 마지막 확인 한국 {kst(data['seen'])} ({time.time() - data['seen']:.0f}초 전)" + (", 오늘은 하루 한도로 쉼" if st["halt"] else ""))
    print(f"모의 자본 ${eq:,.2f} (시작부터 ${eq - CASH:+,.2f}), 불리 ${mark(data['bad'], price) if data['bad']['pos'] else data['bad']['eq']:,.2f}, "
          + (f"보유 {NAME[p['s']]} {p['q']:.3f} BTC @ ${p['f']:,.2f} (펀딩 ${p['funding']:+.2f})" if p else "보유 없음"))
    if "last" in data:
        l = data["last"]
        print(f"마지막 판단: 수급 점수 {l['z']:+.2f} (±1 넘어야), 거래량 {l['vol']:.2f}배 (1 이상이어야), 신호 {NAME.get(l['signal'], '없음')}")
    f = HERE / "daily.jsonl"
    for l in f.read_text(encoding="utf-8").splitlines()[-7:] if f.exists() else []:
        d = json.loads(l)
        print(f"  {d['day']}: 하루 ${d['day_pnl']:+.2f}, 자본 ${d['equity']:,.2f}, 거래 {d['trades']}번{', 하루 한도' if d['halted'] else ''}")


# ---------- 과거 확인 ----------
def simulate(bars, funding, start, end, slip):
    """모의와 같은 roll·act·guard·fund. (하루 끝 자본 [(날, 자본)], 거래 목록, 상태 합계)"""
    st, fr, curve, trades, total, halts = fresh(slip), {f[0]: f for f in funding}, [], [], dict.fromkeys(SUMS, 0), 0

    def day_end(price):
        nonlocal halts
        curve.append((st["day"], mark(st, price)))
        halts += st["halt"]
        for k in SUMS:
            total[k] += st[k]

    for i, (t, o, hi, lo, c, *_) in enumerate(bars):
        if not start <= t < end:
            continue
        if t in fr:
            fund(st, t, fr[t][1], fr[t][2] or o)
        if st["day"] and st["day"] != day(t):
            day_end(o)
        roll(st, day(t), o)
        s = signal(bars[max(0, i - NEED):i])[0]
        for r in (act(st, t, s, o), guard(st, t, o, hi, lo)):
            if r:
                trades.append(r)
        last = t, c
    if st["pos"]:
        trades.append(close(st, last[0] + H, last[1], "기간 끝"))
    day_end(last[1])
    return curve, trades, total | dict(halts=halts)


def stats(curve, trades=None):
    """(손익$, CAGR, MDD, CAGR÷MDD, 상위 3번 뺀 손익$)"""
    peak, mdd = CASH, 0.0
    for _, e in curve:
        peak = max(peak, e)
        mdd = max(mdd, 1 - e / peak)
    days = (sec(curve[-1][0]) - sec(curve[0][0])) / DAY + 1
    end = curve[-1][1]
    cagr = (end / CASH) ** (365.25 / days) - 1
    less = None
    if trades:
        less = CASH * math.prod(1 + r["ret"] for r in sorted(trades, key=lambda r: r["ret"])[:-3]) - CASH
    return end - CASH, cagr, mdd, cagr / mdd if mdd else 0.0, less


def spy():
    f = HERE / "cache" / "spy.json.gz"
    if not f.exists():
        raw = get("https://query1.finance.yahoo.com/v8/finance/chart/SPY?period1=1575158400&period2=1798243200&interval=1d")
        f.write_bytes(gzip.compress(json.dumps(raw).encode()))
    r = json.loads(gzip.decompress(f.read_bytes()))["chart"]["result"][0]
    return {day(t): a for t, a in zip(r["timestamp"], r["indicators"]["adjclose"][0]["adjclose"]) if a}


def data_cached():
    d = HERE / "cache"
    d.mkdir(exist_ok=True)
    f, start, end = d / "btc-1h.json.gz", sec("2019-11-01"), sec("2026-12-25")
    if not f.exists():
        f.write_bytes(gzip.compress(json.dumps([history(klines, start, end), history(rates, start, end)]).encode()))
    return json.loads(gzip.decompress(f.read_bytes()))


def backtest():
    bars, funding = data_cached()
    times = [b[0] for b in bars]
    print(f"자료: 1시간봉 {len(bars)}개 {day(times[0])}~{day(times[-1])}, 빠진 시간 {sum((b - a) // H - 1 for a, b in zip(times, times[1:]))}개, 펀딩 {len(funding)}번")
    price = spy()
    periods = [("전체", "2020-01-01", "2026-12-25"), ("2020~2022", "2020-01-01", "2023-01-01"), ("2023~2026", "2023-01-01", "2026-12-25")]
    periods += [(str(y), f"{y}-01-01", f"{y + 1}-01-01" if y < 2026 else "2026-12-25") for y in range(2020, 2027)]
    for name, a, z in periods:
        s0, s1 = sec(a), sec(z)
        base, bad = simulate(bars, funding, s0, s1, SLIP), simulate(bars, funding, s0, s1, BAD_SLIP)
        # 보유: 시작 가격에 $1,000 어치, 하루 끝 평가
        first = next(b for b in bars if b[0] >= s0)[1]
        ends = {day(b[0]): b[4] for b in bars if s0 <= b[0] < s1}
        hold = [(d, CASH * p / first) for d, p in ends.items()]
        d0 = price[max(d for d in price if d < a)]
        last, sp = d0, []
        for d in ends:
            last = price.get(d, last)
            sp.append((d, CASH * last / d0))
        cols = [stats(base[0], base[1]), stats(bad[0], bad[1]), stats(sp), stats(hold)]
        print(f"\n[{name}] {a} ~ {day(s1 - 1)}")
        print("항목 | 기본 | 불리 | SPY | 비트코인 보유")
        for label, k, fmt in (("손익$", 0, "{:+,.0f}"), ("CAGR", 1, "{:+.1%}"), ("MDD", 2, "{:.1%}"), ("CAGR÷MDD", 3, "{:.2f}"), ("상위3번 뺀 손익$", 4, "{:+,.0f}")):
            print(" | ".join([label] + ["-" if c[k] is None else fmt.format(c[k]) for c in cols]))
        for label, fn in (("거래", lambda r: f"{len(r[1])}"), ("승률", lambda r: f"{r[2]['wins'] / max(1, len(r[1])):.1%}"),
                          ("롱/숏", lambda r: f"{sum(x['side'] == '롱' for x in r[1])}/{sum(x['side'] == '숏' for x in r[1])}"),
                          ("비용 전 손익$", lambda r: f"{r[2]['gross']:+,.0f}"), ("수수료$", lambda r: f"{r[2]['fee']:,.0f}"),
                          ("밀림$", lambda r: f"{r[2]['slip']:,.0f}"), ("펀딩비$(+는 냄)", lambda r: f"{r[2]['funding']:+,.0f}"),
                          ("하루 한도 걸린 날", lambda r: f"{r[2]['halts']}")):
            print(f"{label} | {fn(base)} | {fn(bad)} | - | -")
        print("롱 손익$ / 숏 손익$ (기본, 비용 뒤):", " / ".join(f"{sum(x['after_cost'] for x in base[1] if x['side'] == n):+,.0f}" for n in ("롱", "숏")))


def test():
    t0 = sec("2026-01-01")
    # 신호: 30일 평평(쏠림만 ±0.01 오르내림) + 마지막 24시간 매수 쏠림·거래량 2배·상승
    def series(n, buy_last, close_last, vol_last=2.0):
        b = [[t0 + i * H, 100.0, 100.0, 100.0, 100.0, 10.0, 5.0 + (0.05 if (i // 24) % 2 else -0.05)] for i in range(n - 24)]
        return b + [[t0 + i * H, 100.0, 101.0, 99.0, close_last, 10 * vol_last, 10 * vol_last * buy_last] for i in range(n - 24, n)]
    n = NEED - 1
    assert signal(series(n + 1, 0.55, 101.0))[0] == 1 and signal(series(n + 1, 0.45, 99.0))[0] == -1
    assert signal(series(n + 1, 0.55, 99.0))[0] == 0 and signal(series(n + 1, 0.55, 101.0, 0.5))[0] == 0      # 방향 다름, 거래량 적음
    assert signal(series(NEED - 2, 0.55, 101.0))[0] == 0
    # 손익·비용·뒤집기
    st = fresh()
    roll(st, "d1", 100)
    act(st, t0, 1, 100.0)
    f = 100 * 1.0002
    q = math.floor(1000 / (f * 1.0005) * 1000 + 1e-9) / 1000
    fund(st, t0, 0.01, 100.0)                                                   # 진입한 그 시각 펀딩은 안 냄
    fund(st, t0 + H, 0.001, 100.0)
    r = act(st, t0 + 2 * H, -1, 102.0)
    out = 102 * 0.9998
    want = 1000 - q * f * 0.0005 - q * 100 * 0.001 + q * (out - f) - q * out * 0.0005
    assert r["side"] == "롱" and abs(r["equity"] - want) < 1e-3 and abs(r["before_cost"] - r["fee"] - r["slip"] - r["funding"] - (want - 1000)) < 1e-3
    assert st["pos"]["s"] == -1 and st["pos"]["base"] == st["eq"] + st["pos"]["q"] * st["pos"]["f"] * FEE
    before = st["eq"]
    fund(st, t0 + 3 * H, 0.001, 100.0)
    assert st["eq"] > before                                                    # 양수 펀딩이면 숏은 받음
    assert act(st, t0 + 3 * H, -1, 100) is None and act(st, t0 + 3 * H, 0, 100) is None
    # 하루 한도: 봉 안에서 닿으면 한도 가격, 쉬고, 다음 날 풀림
    for side, bar in ((1, (100.0, 101.0, 90.0)), (-1, (100.0, 110.0, 99.0))):
        st = fresh()
        roll(st, "d1", 100)
        act(st, t0, side, 100.0)
        r = guard(st, t0, *bar)
        assert r["why"] == "하루 한도" and abs(st["eq"] - 950) < 1e-6 and st["halt"] and act(st, t0, -side, 100) is None
    assert roll(st, "d2", 100)["halted"] and not st["halt"]
    st = fresh()
    roll(st, "d1", 100)
    act(st, t0, 1, 100.0)
    assert guard(st, t0, 90.0, 90.0, 90.0)["exit"] == round(90 * 0.9998, 2)     # 이미 넘었으면 그 가격
    # 모의 한 번 돌기: 설치는 빈손, 안 끝난 봉은 판단에 안 씀, 같은 시간에 두 번 안 함, 펀딩 기록 기다림
    bars = series(NEED, 0.55, 101.0)
    hour = bars[-1][0] + H
    live = [101.0, 101.0, 101.0, 101.0, 0.0, 0.0]
    d, tr, _, _ = tick(None, bars + [[hour, *live[:4], 9e9, 0.0]], [], hour + 30)
    assert not d["base"]["pos"] and d["done"] == hour
    d["done"], d["fcur"] = hour - H, hour
    d, _, _, _ = tick(d, bars + [[hour, *live[:4], 9e9, 0.0]], [], hour + 40)
    assert d["base"]["pos"]["s"] == 1 and d["bad"]["pos"]["f"] > d["base"]["pos"]["f"] and d["done"] == hour
    again = json.loads(json.dumps(d))
    d2, tr, _, _ = tick(again, bars + [[hour, *live[:4], 1.0, 0.0]], [], hour + 100)
    assert not tr and d2["base"] == d["base"]
    h8 = (hour // (8 * H) + 1) * 8 * H
    wait = json.loads(json.dumps(d))
    wait["done"] = h8 - H
    assert tick(wait, [[h8, 101, 101, 101, 101, 1, 1]], [], h8 + 30)[0]["done"] == h8 - H
    paid = tick(wait, [[h8, 101, 101, 101, 101, 1, 1]], [(h8, 0.001, 101.0)], h8 + 90)[0]
    assert paid["done"] == h8 and paid["base"]["pos"]["funding"] > 0
    try:
        tick(d, bars, [], hour + 3 * H)
        raise AssertionError("낡은 시세를 받아들임")
    except ValueError:
        pass
    # 과거 확인 엔진
    bt = series(NEED + 30, 0.55, 101.0)
    curve, tr, total = simulate(bt, [], bt[NEED - 1][0], bt[-1][0] + H, SLIP)
    assert tr and abs(curve[-1][1] - CASH - sum(x["after_cost"] for x in tr)) < 1e-2
    assert abs(stats([("2026-01-01", 1100.0), ("2026-01-02", 990.0)])[2] - 0.1) < 1e-9
    print("자체 점검 통과")


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "start":
        OFF.unlink(missing_ok=True)
        subprocess.run(["schtasks", "/run", "/tn", "btc-flow"], check=True)
    else:
        {"test": test, "status": status, "stop": stop, "backtest": backtest}.get(a, run)()
