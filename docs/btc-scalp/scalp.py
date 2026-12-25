"""비트코인 초단타 모의봇 (가상 $1,000, 1배, 롱·숏). 바이낸스 선물 BTCUSDT 공개 체결만 읽고 주문·계정·API 키가 없으며 실전 봇과 무관.
60초에 0.20% 이상 움직이고 최근 10초 시장가 거래가 같은 쪽으로 쏠리면 따라 들어가 +0.40% / -0.20% / 10분에 정리. 하루 3% 잃으면 다음 날(한국 09:00)까지 쉼.
  py -3 scalp.py status    오늘 거래 수·비용 전후 손익, 지난 하루 요약
  py -3 scalp.py stop      끄기 (모의 포지션을 정리하고 멈춤. 재부팅해도 안 켜짐)
  py -3 scalp.py start     다시 켜기
  py -3 scalp.py test      자체 점검
재부팅 뒤: 윈도우에 로그인하면 예약 작업 btc-scalp 이 알아서 켜고, 죽어 있으면 5분 안에 다시 켠다.
기록: trades.jsonl 거래마다 한 줄, daily.jsonl 하루 한 줄, state.json 지금 상태, scalp.log"""
import base64, collections, datetime as dt, json, math, msvcrt, os, socket, ssl, struct, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFF, STATE = HERE / "OFF", HERE / "state.json"
HOST, PATH = "fstream.binance.com", "/market/ws/btcusdt@aggTrade"
CASH, FEE, SLIP, LOT = 1000.0, 0.0005, 0.0002, 0.001
MOVE, FLOW, TAKE, STOP = 0.0020, 0.5, 0.0040, 0.0020        # 결과 보기 전에 정한 한 벌 (results-2026-12-25.txt), 조정하지 않음
HOLD, REST, GAP, LIMIT = 600, 60, 10, 0.03
DAY, UTC = 86400, dt.timezone.utc                            # UTC 00:00 = 한국 09:00
day = lambda t: dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d")
kst = lambda t: dt.datetime.fromtimestamp(t + 9 * 3600, UTC).strftime("%m-%d %H:%M:%S")


class Bars:
    """체결을 1초 묶음 [초, 고가, 저가, 종가, 산 양, 판 양] 으로. 다음 초의 체결이 오면 앞 묶음을 돌려줌."""
    b = None

    def add(self, ms, p, q, sold):                           # sold: 바이낸스 m(산 쪽이 지정가) = 시장가로 판 거래
        s, b, done = ms // 1000, self.b, None
        if b is None or s > b[0]:
            done, b = b, [s, p, p, p, 0.0, 0.0]
            self.b = b
        b[1], b[2], b[3] = max(b[1], p), min(b[2], p), p
        b[5 if sold else 4] += q
        return done


def fresh(eq=CASH):
    return dict(eq=eq, pos=None, want=None, t=0, rest=0, day=None, day_eq=eq, halt=False, secs=0, n=0, wins=0, gross=0.0, fee=0.0, slip=0.0)


def summary(st):
    net = st["gross"] - st["fee"] - st["slip"]
    return dict(day=st["day"], trades=st["n"], wins=st["wins"], before_cost=round(st["gross"], 4), fee=round(st["fee"], 4), slip=round(st["slip"], 4),
                after_cost=round(net, 4), equity=round(st["eq"], 4), halted=st["halt"], watched_h=round(st["secs"] / 3600, 2))


def fill(st, t, hi, lo):
    """기다리던 주문을 이 1초의 가장 불리한 값 + 밀림에 체결. 정리면 거래 한 줄을 돌려줌."""
    p, why, st["want"] = st["pos"], st["want"], None
    if p is None:
        s = 1 if why == "롱" else -1
        px = hi if s > 0 else lo
        f = px * (1 + s * SLIP)
        q = math.floor(st["eq"] / (f * (1 + FEE)) / LOT + 1e-9) * LOT
        if q > 0:
            st["eq"] -= q * f * FEE
            st["pos"] = dict(s=s, q=q, px=px, f=f, t=t)
        return None
    s, q = p["s"], p["q"]
    px = lo if s > 0 else hi
    f = px * (1 - s * SLIP)
    gross, fee, slip = s * q * (px - p["px"]), q * (p["f"] + f) * FEE, q * (p["px"] + px) * SLIP
    st["eq"] += s * q * (f - p["f"]) - q * f * FEE
    st["pos"], st["rest"] = None, t + REST
    net = gross - fee - slip
    for k, v in (("n", 1), ("wins", net > 0), ("gross", gross), ("fee", fee), ("slip", slip)):
        st[k] += v
    return dict(side="롱" if s > 0 else "숏", open=p["t"], close=t, kst=kst(p["t"]), secs=t - p["t"], qty=round(q, 3), entry=round(p["f"], 2), exit=round(f, 2), why=why,
                before_cost=round(gross, 4), cost=round(fee + slip, 4), after_cost=round(net, 4), equity=round(st["eq"], 4))


def step(st, win, b):
    """끝난 1초 묶음 하나로 판단. 과거 확인과 실시간이 같이 씀. (끝난 거래, 끝난 날들의 요약) 을 돌려줌."""
    t, hi, lo, c, buy, sell = b
    trade, days = None, []
    if st["t"] and t - st["t"] > GAP:                        # 끊겼던 동안의 가격은 모름: 신호를 비우고 들고 있던 건 첫 가격에 정리
        win.clear()
        st["want"] = "끊김" if st["pos"] else None
    st["t"] = t
    if st["want"]:
        trade = fill(st, t, hi, lo)
    today = day(t)
    if st["day"] is None:
        st["day"] = today
    while st["day"] < today:
        days.append(summary(st))
        nxt = day(dt.datetime.fromisoformat(st["day"]).replace(tzinfo=UTC).timestamp() + DAY)
        st.update({k: st[k] for k in ("eq", "pos", "t", "rest")} | dict(day=nxt, day_eq=st["eq"], halt=False, secs=0, n=0, wins=0, gross=0.0, fee=0.0, slip=0.0))
    st["secs"] += 1
    win.append((t, c, buy, sell))
    while t - win[0][0] > 60:
        win.popleft()
    p = st["pos"]
    mark = st["eq"] + (p["s"] * p["q"] * (c - p["f"]) - p["q"] * c * (FEE + SLIP) if p else 0)
    if mark <= st["day_eq"] * (1 - LIMIT):
        st["halt"] = True
    if p:
        s, f = p["s"], p["f"]
        st["want"] = ("하루 한도" if st["halt"] else "손절" if s * ((lo if s > 0 else hi) / f - 1) <= -STOP else "익절" if s * (c / f - 1) >= TAKE
                      else "시간" if t - p["t"] >= HOLD else None)
    elif not st["halt"] and t >= st["rest"] and t - win[0][0] >= 55 and t % 28800 < 28800 - HOLD - 60:   # 펀딩 시각을 걸치지 않게
        mv = c / win[0][1] - 1
        if abs(mv) >= MOVE:
            near = [w for w in win if t - w[0] < 10]
            up, dn = sum(w[2] for w in near), sum(w[3] for w in near)
            if (up - dn) / (up + dn) * (1 if mv > 0 else -1) >= FLOW:
                st["want"] = "롱" if mv > 0 else "숏"
    return trade, days


def frame(read):
    """웹소켓 조각 하나: (마지막 조각인지, 종류, 내용)"""
    def need(n):
        d = read(n)
        if len(d) < n:
            raise ConnectionError("연결이 끊김")
        return d
    a, n = need(2)
    n &= 127
    if n > 125:
        n = int.from_bytes(need(2 if n == 126 else 8), "big")
    return a >> 7, a & 15, need(n)


def pong(data):
    k = os.urandom(4)
    return struct.pack("!BB", 0x8A, 0x80 | len(data)) + k + bytes(x ^ k[i % 4] for i, x in enumerate(data))


def stream():
    """공개 체결을 하나씩. 끊기거나 20초 조용하면 OSError."""
    with ssl.create_default_context().wrap_socket(socket.create_connection((HOST, 443), 10), server_hostname=HOST) as s:
        s.settimeout(20)
        s.sendall(f"GET {PATH} HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                  f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n\r\n".encode())
        f, buf = s.makefile("rb"), b""
        if b" 101 " not in f.readline():
            raise ConnectionError("접속을 거절당함")
        while f.readline().strip():
            pass
        while True:
            fin, op, data = frame(f.read)
            if op == 9:
                s.sendall(pong(data))
            elif op == 8:
                raise ConnectionError("서버가 연결을 닫음")
            elif op < 2:
                buf += data
                if fin:
                    yield json.loads(buf)
                    buf = b""


def append(name, row):
    with open(HERE / name, "a", encoding="utf-8") as h:
        h.write(json.dumps(row, ensure_ascii=False) + "\n")


def save(st):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    for i in range(20):
        try:
            return os.replace(tmp, STATE)
        except PermissionError:                              # 대시보드 카드가 읽는 순간과 겹침: 연결 오류로 오해하지 않게 잠깐 기다림
            time.sleep(0.05)
    os.replace(tmp, STATE)


def live():
    if sys.stdout is None:                                   # 예약 작업(pyw)은 창이 없으니 파일에 남김
        sys.stdout = sys.stderr = open(HERE / "scalp.log", "a", encoding="utf-8", buffering=1)
    if OFF.exists():
        return
    lock = open(HERE / "lock", "a")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return                                               # 이미 돌고 있음
    say = lambda *a: print(f"{dt.datetime.now():%m-%d %H:%M:%S}", *a, flush=True)
    st, win, saved, wait = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else fresh(), collections.deque(), 0, 5
    say(f"시작, 모의 자본 ${st['eq']:,.2f}")
    while not OFF.exists():
        win.clear()
        bars, st["want"] = Bars(), "끊김" if st["pos"] else None
        try:
            for m in stream():
                b = bars.add(m["T"], float(m["p"]), float(m["q"]), m["m"])
                if not b:
                    continue
                off, had, wait = OFF.exists(), st["pos"], 5
                if off:
                    st["want"] = "끄기" if had else None
                trade, days = step(st, win, b)
                if trade:
                    append("trades.jsonl", trade)
                    say(f"{trade['side']} 정리({trade['why']}) 비용 전 ${trade['before_cost']:+.2f}, 비용 뒤 ${trade['after_cost']:+.2f}, 자본 ${trade['equity']:,.2f}")
                elif st["pos"] and not had:
                    say(f"{'롱' if st['pos']['s'] > 0 else '숏'} 진입 {st['pos']['q']:.3f} BTC @ ${st['pos']['f']:,.2f}")
                for d in days:
                    append("daily.jsonl", d)
                    say(f"하루 요약 {d['day']}: 거래 {d['trades']}번, 비용 전 ${d['before_cost']:+.2f}, 비용 뒤 ${d['after_cost']:+.2f}, 자본 ${d['equity']:,.2f}")
                if trade or days or st["pos"] is not had or off or b[0] - saved >= 60:
                    save(st)
                    saved = b[0]
                if off:
                    break
        except (OSError, ValueError, KeyError) as e:
            say(f"{type(e).__name__}: {e} → {wait}초 뒤 다시 접속")
            time.sleep(wait)
            wait = min(wait * 2, 60)
    say("꺼짐 (OFF 파일)")


def status():
    if not STATE.exists():
        return print("아직 기록이 없어요")
    st = json.loads(STATE.read_text(encoding="utf-8"))
    r, p = summary(st), st["pos"]
    print(f"{'꺼 둠' if OFF.exists() else '켜 둠'}, 마지막 시세 한국 {kst(st['t'])} ({time.time() - st['t']:.0f}초 전)" + (", 오늘은 하루 한도로 쉼" if st["halt"] else ""))
    print(f"오늘({r['day']} 09:00~) 거래 {r['trades']}번(이긴 것 {r['wins']}), 비용 전 ${r['before_cost']:+.2f}, 비용 뒤 ${r['after_cost']:+.2f}, 자본 ${r['equity']:,.2f}"
          + (f", 보유 {'롱' if p['s'] > 0 else '숏'} {p['q']:.3f} BTC @ ${p['f']:,.2f}" if p else ""))
    f = HERE / "daily.jsonl"
    for l in f.read_text(encoding="utf-8").splitlines()[-7:] if f.exists() else []:
        d = json.loads(l)
        print(f"  {d['day']}: 거래 {d['trades']}번, 비용 전 ${d['before_cost']:+.2f}, 비용 뒤 ${d['after_cost']:+.2f}, 자본 ${d['equity']:,.2f}{', 하루 한도' if d['halted'] else ''}, 본 시간 {d['watched_h']}h")


def test():
    t0 = 1_798_160_400 // DAY * DAY + 3600
    def go(rows, st=None):
        st, win, out, days = st or fresh(), collections.deque(), [], []
        for r in rows:
            tr, d = step(st, win, r)
            out += [tr] if tr else []
            days += d
        return st, out, days
    flat = [[t0 + i, 100.0, 100.0, 100.0, 1.0, 1.0] for i in range(60)]
    up = [t0 + 60, 100.3, 100.0, 100.3, 50.0, 1.0]
    st, _, _ = go(flat + [up])
    assert st["want"] == "롱" and st["pos"] is None                                   # 결정만, 같은 초에는 체결 없음
    a, z = [t0 + 61, 100.5, 100.4, 100.4, 1.0, 1.0], [t0 + 62, 101.2, 100.9, 101.1, 1.0, 1.0]
    st, tr, _ = go(flat + [up, a, z, [t0 + 63, 101.3, 100.8, 101.0, 1.0, 1.0]])
    f, g = 100.5 * 1.0002, 100.8 * 0.9998                                             # 살 땐 다음 초 최고가, 팔 땐 다음 초 최저가
    q = math.floor(1000 / (f * 1.0005) * 1000) / 1000
    want = 1000 - q * f * 0.0005 + q * (g - f) - q * g * 0.0005
    assert len(tr) == 1 and tr[0]["why"] == "익절" and abs(st["eq"] - want) < 1e-9, (tr, want)
    assert abs(tr[0]["before_cost"] - tr[0]["cost"] - (want - 1000)) < 2e-4
    dn = [t0 + 60, 100.0, 99.7, 99.7, 1.0, 50.0]                                      # 거꾸로도 (숏, 손절)
    st, tr, _ = go(flat + [dn, [t0 + 61, 99.8, 99.6, 99.7, 1, 1], [t0 + 62, 99.9, 99.7, 99.7, 1, 1], [t0 + 63, 99.9, 99.7, 99.8, 1, 1]])
    assert tr[0]["side"] == "숏" and tr[0]["why"] == "손절" and tr[0]["entry"] == round(99.6 * 0.9998, 2) and tr[0]["exit"] == round(99.9 * 1.0002, 2)
    st, tr, _ = go(flat + [up, a, [t0 + 200, 95.0, 94.0, 94.5, 1, 1]])                  # 끊긴 뒤 첫 가격에 정리, 하루 한도
    assert tr[0]["why"] == "끊김" and tr[0]["exit"] == round(94 * 0.9998, 2) and st["halt"] and not st["pos"]
    saved = json.loads(json.dumps(st))
    st2, tr, _ = go([[r[0] + 300, *r[1:]] for r in flat + [up, a]], saved)
    assert not tr and not st2["pos"] and st2["halt"]                                  # 다시 켜도 그날은 쉼
    st3, _, days = go([[t0 + 3 * DAY, 100, 100, 100, 1, 1]], st2)
    assert [d["trades"] for d in days] == [1, 0, 0] and not st3["halt"] and st3["day_eq"] == st3["eq"]
    late = t0 // 28800 * 28800 + 28800 - 660 - 60
    assert go([[late + i, *flat[0][1:]] for i in range(60)] + [[late + 60, *up[1:]]])[0]["want"] is None     # 펀딩 11분 전부터 진입 없음
    x = Bars()
    assert x.add(5000, 10.0, 1.0, True) is None and x.add(5900, 12.0, 2.0, False) is None and x.add(7100, 11.0, 1.0, True) == [5, 12.0, 10.0, 12.0, 2.0, 1.0]
    import io
    assert frame(io.BytesIO(b"\x81\x7e\x01\x00" + b"a" * 256).read) == (1, 1, b"a" * 256) and frame(io.BytesIO(b"\x89\x02hi").read) == (1, 9, b"hi")
    r = pong(b"hi")
    assert r[:2] == b"\x8a\x82" and bytes(v ^ r[2 + i % 4] for i, v in enumerate(r[6:])) == b"hi"
    print("자체 점검 통과")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["stop"]:
        OFF.touch()
        print("끄는 중이에요. 보통 몇 초 안에 모의 포지션을 정리하고 멈춰요. 다시 켜기: py -3 scalp.py start")
    elif a == ["start"]:
        OFF.unlink(missing_ok=True)
        subprocess.run(["schtasks", "/run", "/tn", "btc-scalp"], check=True)
    else:
        {"test": test, "status": status}.get(a[0] if a else "", live)()
