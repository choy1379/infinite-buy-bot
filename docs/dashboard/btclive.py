"""비트코인 모의 세 봇의 거래와 국장 급등주 실전봇의 감시 종목(/watch)을 암호문으로만 내주는 작은 서버. 주문 기능 없음. 봇 기록은 읽기만 하고,
반대 모의는 바이낸스 공개 체결로 계산해 C:\\mode\\btc-reverse\\rev2.json 에 남긴다.

py -3 -B docs\\dashboard\\btclive.py     (예약 btc-live: btclive-task.ps1, 기록은 state/btclive.log)

127.0.0.1:8766 에서만 듣고 바깥에는 Tailscale Funnel 의 /btc 경로로 나간다.
8765(실거래 봇 화면 서버)와 따로라 봇을 고치거나 다시 켤 일이 없다. 끄기: 예약 btc-live 를 끄고 `tailscale funnel --https=443 --set-path /btc off`."""
import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.request
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from krlab import BTC, BTC_CASH, BTCF, BTCF_CASH, BTCM, BTCM_CASH, compute, rev_read
import krlab
from maxfee import ROOT       # ROOT 를 sys.path 에 넣어 laoer 를 읽을 수 있게 됨
from laoer.config import load_config
from laoer.dashboard import encrypt

PORT, PAD = 8766, 65536       # PAD: 암호문 길이로 거래 수가 안 보이게 채우는 크기
SURGE, WATCH_PAD = Path(r"C:\mode\krsurge-live\krtrade\engine.json"), 16384      # 국장 급등주 실전봇 장부 (읽기만)


def scalp_read(folder):
    st = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    log = folder / "trades.jsonl"
    return st, [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def scalp_view(folder, eq, seen, day, got, pos):
    total = lambda rows, k: round(sum(t[k] for t in rows), 2)
    mine = [t for t in got if str(dt.datetime.fromtimestamp(t["close"], dt.timezone.utc).date()) == day]
    return dict(base=BTC_CASH, eq=eq, seen=seen, off=(folder / "OFF").exists(), before=total(got, "before_cost"),
                today=dict(day=day, n=len(mine), before=total(mine, "before_cost"), after=total(mine, "after_cost")),
                pos=dict(side="롱" if pos["s"] > 0 else "숏", t=pos["t"], price=pos["f"], raw=pos["px"], qty=pos["q"]) if pos else None,
                trades=[dict(o=t["open"], c=t["close"], side=t["side"], buy=t["entry"], sell=t["exit"], qty=t["qty"], pnl=round(t["after_cost"], 2),
                             **(dict(filled=True) if t.get("filled") else {})) for t in got[-200:]])


def scalp(folder):
    st, got = scalp_read(folder)
    out = scalp_view(folder, st["eq"], st["t"], st["day"], got, st["pos"])
    out["today"] = dict(day=st["day"], n=st["n"], before=round(st["gross"], 2), after=round(st["gross"] - st["fee"] - st["slip"], 2))
    return out


def rev(folder):
    """초단타가 나올 때 반대로 들어가는 모의. 꺼짐·마지막 시각은 원본 것."""
    st, got = scalp_read(folder)
    mine, rows, left, skipped = rev_read(got, time.time())
    return dict(scalp_view(folder, mine["eq"], st["t"], st["day"], rows, mine["pos"]), waiting=left, skipped=skipped)


def daily(folder):
    rows = [json.loads(x) for x in (folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    r = rows[-1]
    return dict(base=BTCM_CASH, day=r["day"], cash=r["cash"], btc=r["btc"],
                fills=[dict(day=x["day"], side="매수" if x["trade_btc"] > 0 else "매도", price=x["fill"], qty=abs(x["trade_btc"])) for x in rows if x["trade_btc"]])


def flow(folder):
    data = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    st, p = data["base"], data["base"]["pos"]
    log = folder / "trades.jsonl"
    got = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return dict(base=BTCF_CASH, eq=st["eq"], seen=data["seen"], off=(folder / "OFF").exists(), before=round(sum(t["before_cost"] for t in got), 2),
                pos=dict(side="롱" if p["s"] > 0 else "숏", t=p["t"], price=p["f"], raw=p["px"], qty=p["q"]) if p else None,
                trades=[dict(o=t["open"], c=t["close"], side=t["side"], buy=t["entry"], sell=t["exit"], qty=t["qty"], pnl=round(t["after_cost"], 2)) for t in got[-40:]])      # PAD 안에 들게


class Feed:
    """파일이 바뀔 때만 다시 암호화한다 (열쇠 만들기가 느림)."""

    def __init__(self, password, short=BTC, long=BTCM, trend=BTCF):
        self.password, self.short, self.long, self.trend = password, short, long, trend
        self.files = (short / "state.json", short / "trades.jsonl", short / "OFF", long / "ledger.jsonl", trend / "state.json", trend / "trades.jsonl", trend / "OFF", krlab.BTCR / "rev2.json")
        self.salt, self.lock, self.key, self.body = os.urandom(16), threading.Lock(), None, None      # 솔트를 고정해야 브라우저가 열쇠를 다시 씀

    def get(self):
        with self.lock:
            key = tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in self.files)
            if key != self.key:
                out = {}
                for name, read, folder in (("scalp", scalp, self.short), ("rev", rev, self.short), ("daily", daily, self.long), ("flow", flow, self.trend)):
                    try:
                        out[name] = read(folder)
                    except (OSError, ValueError, KeyError, TypeError, IndexError):
                        out[name] = None      # 쓰는 중에 읽었어도 초단타가 1분 안에 다시 저장해 고쳐짐
                box = encrypt(self.password, json.dumps(out, ensure_ascii=False).encode("utf-8").ljust(PAD), salt=self.salt)
                self.body, self.key = json.dumps({"secret": box}).encode("utf-8"), key
            return self.body


def naver(codes):
    """지금 가격 {종목: 원}. 종목 번호만 보낸다. 토스는 안 부름: 실전봇이 호출 한도를 같이 쓴다. 못 받으면 {}."""
    try:
        url = "https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:" + ",".join(codes)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=5) as r:
            areas = json.loads(r.read().decode("euc-kr", "replace"))["result"]["areas"]
        return {x["cd"]: x["nv"] for a in areas for x in a["datas"]}
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return {}


HIGH = {}       # {파일: (바뀐 시각, 고가)}. 실전봇이 저장하는 파일이라 (열려 있으면 봇 저장이 실패) 확정값을 얻으면 다시 안 연다


def range_high(folder, symbol, day):
    """시가 범위(09:00~09:15) 고가: 실전봇이 받아 둔 1분봉에서 (첫 값은 봉이 끝난 시각). 09:15 까지 안 받았으면 None."""
    try:
        start = dt.datetime.fromisoformat(f"{day}T09:00:00+09:00").timestamp()
        if time.time() < start + 960:
            return None
        f = folder / "1m" / f"{symbol}.json"
        key, mtime = (str(f), day), f.stat().st_mtime
        old = HIGH.get(key)
        if old and (old[1] is not None or old[0] == mtime):
            return old[1]
        d = json.loads(f.read_bytes())
        high = max((b[2] for b in d["bars"] if start < b[0] <= start + 900), default=None) if d["to"] >= start + 900 or any(b[0] >= start + 900 for b in d["bars"]) else None
        HIGH[key] = mtime, high
        return high
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def rejects(path, day):
    """오늘 종목별 마지막 '안 산 이유' {종목: [시각, 코드]}."""
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            x = json.loads(line)
            if x.get("date") == day and x.get("reject_reason"):
                code = x["reject_reason"].split(":")[0]
                if code not in ("API_429", "QUOTE_FAIL") or out.get(x["symbol"], [0, code])[1] in ("API_429", "QUOTE_FAIL"):      # 조회 실패가 돌파 뒤 사유를 안 덮게
                    out[x["symbol"]] = [x.get("entry_time"), code]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return out


def watch_list(path, quote=naver):
    """감시 종목 이름·지금 가격·돌파 기준과 장부를 마지막으로 저장한 시각만. 보유·현금·주문 같은 다른 값은 안 나간다."""
    d = json.loads(path.read_bytes())["surge"]
    on = d["watch"].get("on", {})
    price, why = quote(list(on)) if on else {}, rejects(path.parent / "journal.jsonl", d["date"])
    rows = [dict(name=d["seen"].get(s, s), price=price.get(s), high=range_high(path.parent, s, d["date"]), why=why.get(s), ordered=s in d.get("tried", [])) for s in on]
    return dict(day=d["date"], at=int(path.stat().st_mtime), on=[r["name"] for r in rows], off=[n for s, n in d["seen"].items() if s not in on], rows=rows)


class Watch:
    """30초에 한 번만 장부를 잠깐 연다: 실전봇이 바꿔치기하는 파일이다 (열려 있으면 봇이 5초까지 다시 시도)."""

    def __init__(self, password, salt, path=SURGE, every=30, quote=naver):
        self.password, self.salt, self.path, self.every, self.quote = password, salt, path, every, quote
        self.lock, self.at, self.body = threading.Lock(), 0.0, None

    def get(self):
        with self.lock:
            if time.monotonic() - self.at >= self.every or self.body is None:
                try:
                    out = watch_list(self.path, self.quote)
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    out = None
                box = encrypt(self.password, json.dumps(out, ensure_ascii=False).encode("utf-8").ljust(WATCH_PAD), salt=self.salt)
                self.body, self.at = json.dumps({"secret": box}).encode("utf-8"), time.monotonic()
            return self.body


def live(root=ROOT):
    """국장 모의 봇이 마지막으로 저장한 지 몇 초인가. 봇은 몇 초마다 저장한다. 10분마다 올리는 krlab.json 의 seen 과 같은 공개 정보."""
    age = {}
    for name in krlab.RULES:
        try:
            f = root / ("state" if name == "kr" else f"state-paper/{name}") / "krtrade" / "engine.json"
            age[name] = max(0, int(time.time() - f.stat().st_mtime))
        except OSError:
            pass
    return json.dumps({"age": age}).encode("utf-8")


class Server(ThreadingHTTPServer):
    allow_reuse_address = False      # Windows 에서 켜 두면 같은 포트에 두 개가 뜬다
    daemon_threads = True


def serve(feed, port=PORT, root=ROOT, watch=None):
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *a):      # pyw 는 stderr 가 없어 기본 기록이 오류를 낸다
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/watch", "/btc/watch") and watch:
                body = watch.get()
            elif path in ("/", "/btc", "/live", "/btc/live"):      # Funnel 이 /btc 를 떼고 넘긴다
                body = live(root) if path.endswith("/live") else feed.get()
            else:
                return self.send_error(404)
            self.send_response(200)
            for k, v in (("Content-Type", "application/json"), ("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*"), ("Content-Length", str(len(body)))):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

    return Server(("127.0.0.1", port), Handler)


def follow(folder=BTC):
    """반대 모의를 뒤에서 계속 계산. 시세·파일 오류가 나도 서버는 계속."""
    while True:
        wait = 5
        try:
            st, got = scalp_read(folder)
            compute(got, time.time())
        except Exception as e:
            print(f"{dt.datetime.now():%m-%d %H:%M} 반대 모의 계산 실패: {type(e).__name__}: {e}", flush=True)
            wait = 60
        time.sleep(wait)


def main():
    if sys.stdout is None:
        (ROOT / "state").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(ROOT / "state" / "btclive.log", "a", encoding="utf-8", buffering=1)
    c = load_config(ROOT / "config.toml", require_toss=False).dashboard
    if not c or not c.password:
        print("봇 설정에 대시보드 비밀번호가 없어 켜지 않음")
        return 1
    try:
        feed = Feed(c.password)
        httpd = serve(feed, watch=Watch(c.password, feed.salt))      # 같은 솔트: 브라우저가 열쇠를 한 번만 만든다
    except OSError:
        return 0      # 이미 돌고 있음 (예약이 5분마다 부름)
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M} 127.0.0.1:{PORT} 에서 시작")
    threading.Thread(target=follow, daemon=True).start()
    httpd.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
