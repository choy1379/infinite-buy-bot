"""TossClient 를 로컬 가짜 서버에 붙여 요청 형식/재시도/토큰 처리를 검증한다."""

import json
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from laoer import toss
from laoer.toss import TossClient, TossError


class FakeToss:
    def __init__(self):
        self.calls = []
        self.tokens_issued = 0
        self.valid_token = None
        self.rate_limit_once = set()
        self.orders = {}
        self.order_queries = []
        self.fx_query = None


def make_handler(fake: FakeToss):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, payload, headers=None):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _handle(self, method):
            url = urllib.parse.urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            fake.calls.append((method, url.path, self.headers, raw, urllib.parse.parse_qs(url.query)))

            if url.path == "/oauth2/token":
                form = urllib.parse.parse_qs(raw.decode())
                if form.get("client_secret") != ["s"]:
                    return self._send(401, {"error": "invalid_client", "error_description": "bad"})
                fake.tokens_issued += 1
                fake.valid_token = f"tok{fake.tokens_issued}"
                return self._send(200, {"access_token": fake.valid_token, "token_type": "Bearer", "expires_in": 86400})

            if self.headers.get("Authorization") != f"Bearer {fake.valid_token}":
                return self._send(401, {"error": {"requestId": "r", "code": "unauthorized", "message": "토큰 만료"}})
            if url.path in fake.rate_limit_once:
                fake.rate_limit_once.discard(url.path)
                return self._send(429, {"error": {"requestId": "r", "code": "rate-limit-exceeded", "message": ""}}, {"Retry-After": "0"})

            if url.path == "/api/v1/accounts":
                return self._send(200, {"result": [{"accountNo": "1", "accountSeq": 7, "accountType": "BROKERAGE"}]})
            if self.headers.get("X-Tossinvest-Account") is None and url.path not in ("/api/v1/prices", "/api/v1/orderbook", "/api/v1/exchange-rate"):
                return self._send(400, {"error": {"requestId": "r", "code": "missing-account", "message": "헤더 누락"}})
            if url.path == "/api/v1/prices":
                return self._send(200, {"result": [{"symbol": "TECL", "lastPrice": "101.25", "currency": "USD"}]})
            if url.path == "/api/v1/orderbook":
                return self._send(
                    200,
                    {
                        "result": {
                            "timestamp": "2026-10-07T14:00:00Z",
                            "currency": "USD",
                            "asks": [{"price": "101.30", "volume": "120"}, {"price": "101.35", "volume": "80"}],
                            "bids": [{"price": "101.25", "volume": "50"}],
                        }
                    },
                )
            if url.path == "/api/v1/holdings":
                return self._send(
                    200,
                    {
                        "result": {
                            "items": [
                                {
                                    "symbol": "TECL",
                                    "quantity": "20",
                                    "averagePurchasePrice": "100",
                                    "lastPrice": "101.25",
                                    "marketValue": {"purchaseAmount": "2000"},
                                    "profitLoss": {"rate": "0.0125"},
                                }
                            ]
                        }
                    },
                )
            if url.path == "/api/v1/exchange-rate":
                q = urllib.parse.parse_qs(url.query)
                fake.fx_query = {k: v[0] for k, v in q.items()}
                return self._send(200, {"result": {"baseCurrency": "USD", "quoteCurrency": "KRW", "rate": "1388.50", "midRate": "1388.00"}})
            if url.path == "/api/v1/orders" and method == "GET":
                q = urllib.parse.parse_qs(url.query)
                fake.order_queries.append({k: v[0] for k, v in q.items()})
                page = 2 if q.get("cursor") == ["c1"] else 1
                if page == 1:
                    return self._send(200, {"result": {"orders": [{"orderId": "o1"}, {"orderId": "o2"}], "nextCursor": "c1", "hasNext": True}})
                return self._send(200, {"result": {"orders": [{"orderId": "o3"}], "nextCursor": None, "hasNext": False}})
            if url.path == "/api/v1/orders" and method == "POST":
                body = json.loads(raw)
                if body["quantity"] == "0":
                    return self._send(422, {"error": {"requestId": "r9", "code": "invalid-quantity", "message": "수량 오류"}})
                oid = f"oid-{body['clientOrderId']}"
                fake.orders[oid] = body
                return self._send(200, {"result": {"orderId": oid, "clientOrderId": body["clientOrderId"]}})
            return self._send(404, {"error": {"requestId": "r", "code": "not-found", "message": url.path}})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return H


class TossClientTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeToss()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.fake))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def client(self, secret="s"):
        return TossClient(
            "c", secret, base_url=self.base, token_path=Path(self.tmp.name) / "tok.json", opener=self.opener, sleep=lambda s: None
        )

    def test_token_form_and_headers(self):
        c = self.client()
        self.assertEqual(c.price("TECL"), D("101.25"))
        method, path, headers, raw, _ = self.fake.calls[0]
        self.assertEqual((method, path), ("POST", "/oauth2/token"))
        self.assertEqual(headers["Content-Type"], "application/x-www-form-urlencoded")
        self.assertEqual(urllib.parse.parse_qs(raw.decode())["grant_type"], ["client_credentials"])

        h = c.holding("TECL")
        self.assertEqual((h.qty, h.avg), (D(20), D(100)))
        hold_call = [x for x in self.fake.calls if x[1] == "/api/v1/holdings"][0]
        self.assertEqual(hold_call[2]["X-Tossinvest-Account"], "7")
        self.assertEqual(hold_call[4]["symbol"], ["TECL"])
        allh = c.holdings_all()
        self.assertEqual(allh["items"][0]["symbol"], "TECL")
        self.assertNotIn("symbol", [x for x in self.fake.calls if x[1] == "/api/v1/holdings"][-1][4])  # 전체 조회는 종목 필터 없음

    def test_closed_orders_follow_pages_and_send_filters(self):
        got = self.client().closed_orders(start="2026-10-01", end="2026-10-08")
        self.assertEqual([o["orderId"] for o in got], ["o1", "o2", "o3"])
        first, second = self.fake.order_queries
        self.assertEqual((first["status"], first["from"], first["to"], first["limit"]), ("CLOSED", "2026-10-01", "2026-10-08", "100"))
        self.assertNotIn("symbol", first)  # 종목 필터 없이 전체
        self.assertEqual(second["cursor"], "c1")

    def test_exchange_rate_at_time(self):
        rate = self.client().exchange_rate("2026-10-08T23:40:00+09:00")
        self.assertEqual(rate, D("1388.50"))
        self.assertEqual(self.fake.fx_query, {"baseCurrency": "USD", "quoteCurrency": "KRW", "dateTime": "2026-10-08T23:40:00+09:00"})

    def test_token_cached_across_clients(self):
        self.client().price("TECL")
        self.client().price("TECL")
        self.assertEqual(self.fake.tokens_issued, 1)

    def test_uses_token_written_by_kr_skill(self):
        # 국장 스킬(vendor)은 client_id 없이 저장한다: 같은 파일이면 새로 받지 않고 그걸 쓴다 (서로 밀어내지 않게)
        c = self.client()
        c.price("TECL")
        self.fake.valid_token = "from-kr-skill"
        (Path(self.tmp.name) / "tok.json").write_text(json.dumps({"access_token": "from-kr-skill", "expires_at": time.time() + 3600}))
        self.assertEqual(c.price("TECL"), D("101.25"))  # 401 → 파일의 최신 토큰으로 재시도
        self.assertEqual(self.fake.tokens_issued, 1)

    def test_reissues_token_on_401(self):
        c = self.client()
        c.price("TECL")
        self.fake.valid_token = "rotated-elsewhere"
        self.assertEqual(c.price("TECL"), D("101.25"))
        self.assertEqual(self.fake.tokens_issued, 2)

    def test_survives_token_revoked_again_right_after_reread(self):
        # 다른 봇이 연달아 두 번 새로 받은 상황: 파일에서 읽은 토큰마저 무효여도 최신 토큰까지 따라간다
        c = self.client()
        c.price("TECL")
        path = Path(self.tmp.name) / "tok.json"
        waits = []

        def sleep(sec):  # 기다리는 동안 다른 프로세스가 최신 토큰을 적는다
            waits.append(sec)
            path.write_text(json.dumps({"access_token": "latest", "expires_at": time.time() + 3600}))

        c._sleep = sleep
        path.write_text(json.dumps({"access_token": "already-revoked", "expires_at": time.time() + 3600}))
        self.fake.valid_token = "latest"
        self.assertEqual(c.price("TECL"), D("101.25"))
        self.assertEqual((waits, self.fake.tokens_issued), ([1], 1))

    def test_waits_for_token_file_deleted_by_kr_skill(self):
        c = self.client()
        c.price("TECL")
        path = Path(self.tmp.name) / "tok.json"
        path.unlink()
        c._sleep = lambda sec: path.write_text(json.dumps({"access_token": "from-kr", "expires_at": time.time() + 3600}))
        self.fake.valid_token = "from-kr"
        self.assertEqual(c.price("TECL"), D("101.25"))
        self.assertEqual(self.fake.tokens_issued, 1)

    def test_candles_follow_next_before_until_since(self):
        kst = timezone(timedelta(hours=9))

        def page(start, n, nxt):  # start 부터 거꾸로 n 분
            return {"result": {"nextBefore": nxt, "candles": [
                {"timestamp": (start - timedelta(minutes=i)).isoformat(timespec="milliseconds")} for i in range(n)]}}

        p1 = page(datetime(2026, 12, 16, 3, 0, tzinfo=kst), 200, "b1")   # 13:00 ET 부터 09:41 ET 까지
        p2 = page(datetime(2026, 12, 15, 23, 40, tzinfo=kst), 200, "b2")  # 09:40 ET 부터 (개장 포함)
        seen = []

        def fake_call(method, path, *, params=None, retry=True):
            seen.append(params.get("before"))
            return [p1, p2, page(datetime(2026, 12, 15, 20, 20, tzinfo=kst), 200, "b3")][len(seen) - 1]

        c = TossClient("i", "s")
        c._call = fake_call
        open_ = datetime(2026, 12, 15, 23, 30, tzinfo=kst)  # 09:30 ET
        rows = c.candles_1m("NVDA", since=open_)
        self.assertEqual(seen, [None, "b1"])
        self.assertEqual(len(rows), 400)
        seen.clear()
        self.assertEqual(len(c.candles_1m("NVDA")), 200)  # since 없으면 한 페이지
        self.assertEqual(seen, [None])

    def test_orderbook_request(self):
        r = self.client().orderbook("TECL")
        self.assertEqual(r["asks"][0], {"price": "101.30", "volume": "120"})
        call = [x for x in self.fake.calls if x[1] == "/api/v1/orderbook"][0]
        self.assertEqual(call[4]["symbol"], ["TECL"])
        self.assertIsNone(call[2]["X-Tossinvest-Account"])

    def test_concurrent_401_reissues_token_once(self):
        c = self.client()
        c.price("TECL")
        self.fake.valid_token = "rotated-elsewhere"
        threads = [threading.Thread(target=c.orderbook, args=("TECL",)) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.fake.tokens_issued, 2)

    def test_retries_after_429(self):
        c = self.client()
        self.fake.rate_limit_once.add("/api/v1/prices")
        self.assertEqual(c.price("TECL"), D("101.25"))

    def test_place_loc_order_body(self):
        c = self.client()
        oid = c.place_order(symbol="TECL", side="BUY", tif="CLS", qty=3, price=D("108.99"), client_order_id="lab-TECL-x-star")
        body = self.fake.orders[oid]
        self.assertEqual(
            body,
            {
                "clientOrderId": "lab-TECL-x-star",
                "symbol": "TECL",
                "side": "BUY",
                "orderType": "LIMIT",
                "timeInForce": "CLS",
                "quantity": "3",
                "price": "108.99",
            },
        )

    def test_place_order_market_body(self):
        c = self.client()
        oid = c.place_order(symbol="SOXL", side="SELL", tif="DAY", qty=5, price=None, client_order_id="dt-SOXL-x", order_type="MARKET")
        self.assertEqual(
            self.fake.orders[oid],
            {
                "clientOrderId": "dt-SOXL-x",
                "symbol": "SOXL",
                "side": "SELL",
                "orderType": "MARKET",
                "timeInForce": "DAY",
                "quantity": "5",
            },
        )

    def test_place_order_limit_requires_price(self):
        with self.assertRaises(ValueError):
            self.client().place_order(symbol="SOXL", side="BUY", tif="DAY", qty=1, price=None, client_order_id="dt-x")

    def test_order_type_constants(self):
        # 문서: orderType 은 LIMIT/MARKET 뿐 (STOP 없음). 조건주문 API 는 있으나 이 클라이언트는 쓰지 않는다.
        self.assertIs(toss.MARKET_SELL_SUPPORTED, True)
        self.assertIs(toss.STOP_ORDER_SUPPORTED, False)

    def test_api_error_is_parsed(self):
        c = self.client()
        with self.assertRaises(TossError) as cm:
            c.place_order(symbol="TECL", side="BUY", tif="CLS", qty=0, price=D(1), client_order_id="x")
        self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.request_id), (422, "invalid-quantity", "r9"))

    def test_gzip_html_error_is_readable(self):
        import gzip
        from laoer.toss import _parse
        page = b"<html><body><h1>403 Forbidden</h1><p>Your IP is not allowed</p></body></html>"
        self.assertEqual(_parse(gzip.compress(page), "gzip"), {"raw": "403 Forbidden Your IP is not allowed"})
        self.assertEqual(_parse(gzip.compress(b'{"error": {"code": "x"}}')), {"error": {"code": "x"}})

    def test_bad_credentials(self):
        with self.assertRaises(TossError) as cm:
            self.client(secret="wrong").price("TECL")
        self.assertEqual(cm.exception.code, "invalid_client")


class TokenPathTest(unittest.TestCase):
    def test_shared_with_kr_skill_only_when_same_key(self):
        from types import SimpleNamespace as NS
        from laoer.__main__ import toss_token_path
        cfg = NS(run=NS(state_dir=Path("st")), toss=NS(client_id="c"), krtrade=NS(enabled=True, toss_client_id=""))
        self.assertEqual(toss_token_path(cfg), Path("st/krtrade/home/.tossinvest/token.json"))
        cfg.krtrade.toss_client_id = "other"
        self.assertEqual(toss_token_path(cfg), Path("st/toss_token.json"))
        cfg.krtrade = None
        self.assertEqual(toss_token_path(cfg), Path("st/toss_token.json"))


if __name__ == "__main__":
    unittest.main()
