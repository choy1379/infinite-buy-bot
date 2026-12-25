"""비트코인 1·3·6개월 모멘텀 모의 기록 (현물 롱만). 공개 시세만 읽고 주문·계정·API 키가 없으며 실전 봇과 무관.
매일 한국 09:00 가격이 30·90·180일 전 09:00 보다 올랐는지 따로 보고, 오른 개수÷3 만큼 그 09:00 가격에 산 걸로 적는다.
  py -3 paper.py                          오늘 판단·가상 체결을 ledger.jsonl 에 하루 한 줄 (예약 작업 btc-paper 가 매일 09:01 에 실행)
  py -3 paper.py 2026-12-01 2026-12-24    그날 $1,000 로 시작했다면 (기록에는 안 남김)
  py -3 paper.py test                     자체 점검
재부팅 뒤: 윈도우에 로그인하면 예약 작업이 알아서 돌고, 꺼져 있던 날은 다음 실행 때 late 로 채워진다."""
import datetime as dt, json, math, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
START, CASH = "2026-12-25", 1000.0
FEE, SLIP, BAD_SLIP = 0.0005, 0.0002, 0.0005
BAND, STEP, MIN = 0.10, 1e-5, 5.0      # 앞선 백테스트(daily-bt.py)와 같음: 비중이 10%p 이상 벌어질 때만 주문
DAY, UTC = 86400, dt.timezone.utc      # UTC 00:00 = 한국 09:00
sec = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp())
day = lambda t: dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d")


def bars(start):
    """비트스탬프 BTC/USD 일봉 (시각, 시가, 종가), start 181일 전부터 오늘(아직 안 끝난 봉)까지."""
    s = sec(start) - 181 * DAY         # shortcut: 한 번에 1000일까지라 시작 뒤 818일이 지나면 날짜 검사에서 멈춤, 그때 나눠 받기
    url = f"https://www.bitstamp.net/api/v2/ohlc/btcusd/?step={DAY}&limit=1000&start={s}"
    for i in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            rows = json.loads(urllib.request.urlopen(req, timeout=30).read())["data"]["ohlc"]
            b = sorted((int(r["timestamp"]), float(r["open"]), float(r["close"])) for r in rows)
            if [x[0] for x in b] != list(range(s, int(time.time()) + 1, DAY)):
                raise ValueError("시세에 빠진 날이 있거나 오늘 것이 아직 없음")
            return b
        except (OSError, ValueError, KeyError):
            if i == 4:
                raise
            time.sleep(60)


def sim(b, start, slip, fee=FEE):
    """하루 한 줄: 09:00 에 막 끝난 하루의 종가로 판단하고 새 하루의 시가에 체결."""
    cash, btc, out = CASH, 0.0, []
    for i, (t, o, _) in enumerate(b):
        if day(t) < start:
            continue
        last, ago = b[i - 1][2], [b[i - 1 - d][2] for d in (30, 90, 180)]
        up = [last > a for a in ago]
        want, eq = sum(up) / 3, cash + btc * o
        dq = px = paid = 0.0
        if (want > 0) != (btc > 0) or abs(want - btc * o / eq) >= BAND:
            new = math.floor(want * eq / (o * (1 + slip) * (1 + fee)) / STEP + 1e-9) * STEP
            if not new or abs(new - btc) * o >= MIN:
                dq, btc = new - btc, new
                px = o * (1 + slip if dq > 0 else 1 - slip)
                paid = abs(dq) * px * fee
                cash -= dq * px + paid
        out.append(dict(day=day(t), price=o, last=last, ago=ago, up=up, target=round(want, 4), trade_btc=round(dq, 5), fill=round(px, 2),
                        fee=round(paid, 4), btc=round(btc, 5), cash=round(cash, 4), equity=round(cash + btc * o, 4)))
    return out


def order(r):
    return f"{'매수' if r['trade_btc'] > 0 else '매도'} {abs(r['trade_btc']):.5f} BTC @ ${r['fill']:,.2f}, 수수료 ${r['fee']:.2f}" if r["trade_btc"] else "거래 없음"


def what_if(start, end):
    b = [x for x in bars(start) if day(x[0]) <= end]
    print(f"{start} 09:00 에 ${CASH:,.0f} 로 시작 → {end} 하루가 끝난 때(한국 다음 날 09:00)까지")
    for name, slip in (("기본", SLIP), ("불리", BAD_SLIP)):
        rows = sim(b, start, slip)
        e = rows[-1]["cash"] + rows[-1]["btc"] * b[-1][2]
        print(f"[{name}] 평가액 ${e:,.2f} ({e / CASH - 1:+.2%}), 거래 {sum(bool(r['trade_btc']) for r in rows)}번")
        for r in rows:
            print(f"  {r['day']} 09:00 ${r['price']:,.0f} 오른 것 {sum(r['up'])}/3 {order(r)} → ${r['equity']:,.2f}")
    print(f"비트코인을 그냥 들고 있었다면 {b[-1][2] / rows[0]['price'] - 1:+.2%}")


def record():
    if sys.stdout is None:             # 예약 작업(pyw)은 창이 없으니 파일에 남김
        sys.stdout = sys.stderr = open(HERE / "paper.log", "a", encoding="utf-8", buffering=1)
        print(f"--- {dt.datetime.now():%Y-%m-%d %H:%M}")
    b, f = bars(START), HERE / "ledger.jsonl"
    seen = {json.loads(l)["day"] for l in f.read_text(encoding="utf-8").splitlines()} if f.exists() else set()
    now = time.time()
    for r, bad in zip(sim(b, START, SLIP), sim(b, START, BAD_SLIP)):
        if r["day"] not in seen:
            r = dict(written=dt.datetime.now().isoformat(timespec="seconds"), late=now - sec(r["day"]) > 600, **r, equity_bad=bad["equity"])
            with f.open("a", encoding="utf-8") as h:
                h.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{r['day']} 09:00 ${r['price']:,.0f}, 오른 것 {sum(r['up'])}/3 (30·90·180일 전 {', '.join(f'${a:,.0f}' for a in r['ago'])}), "
          f"{order(r)}, 모의 평가액 ${r['equity']:,.2f} (불리 ${bad['equity']:,.2f})")


def test():
    c = [100.0] * 184 + [999.0]        # 마지막 봉의 종가는 아직 모르는 값이라 결과에 끼면 안 됨
    c[:10], c[85:96], c[181:184] = [130.0] * 10, [120.0] * 11, [110.0, 140.0, 90.0]
    b = [(sec("2026-01-01") + i * DAY, c[i - 1], c[i]) for i in range(len(c))]
    r = sim(b, day(b[181][0]), SLIP)
    assert [sum(x["up"]) for x in r] == [0, 1, 3, 0]
    q1 = math.floor(1000 / 3 / (110 * 1.0002 * 1.0005) * 1e5) / 1e5
    k1 = 1000 - q1 * 110 * 1.0002 * 1.0005
    q2 = math.floor((k1 + q1 * 140) / (140 * 1.0002 * 1.0005) * 1e5) / 1e5
    k2 = k1 - (q2 - q1) * 140 * 1.0002 * 1.0005
    assert [x["btc"] for x in r] == [0, round(q1, 5), round(q2, 5), 0] and k2 >= 0
    assert abs(r[-1]["equity"] - (k2 + q2 * 90 * 0.9998 * 0.9995)) < 1e-3
    assert sim(b, day(b[181][0]), BAD_SLIP)[-1]["equity"] < r[-1]["equity"]
    print("자체 점검 통과")


if __name__ == "__main__":
    a = sys.argv[1:]
    test() if a == ["test"] else what_if(*a) if len(a) == 2 else record()
