"""집 PC(봇 PC)에서 띄우는 실시간 호가 페이지.

GitHub Pages 페이지는 봇이 몇 시간마다 올리는 파일만 볼 수 있어서 실시간 호가를 못 보여준다.
봇 PC는 토스 API를 부를 수 있으니, 같은 index.html 을 여기서 직접 띄우고
  /                -> index.html (GitHub Pages 와 같은 페이지)
  /dashboard.json  -> GitHub 의 dashboard.json 을 대신 받아 전달 (30초 캐시)
  /api/orderbook   -> 토스 GET /api/v1/orderbook (1초 캐시: 여러 기기가 봐도 토스 호출은 초당 1회)
  /api/market      -> '시장' 탭 선물 시세 + 가정 탭 종목가(네이버/야후/토스, 10초 캐시, laoer/market.py)
  /api/account     -> 계좌 전체 보유(대시보드 비밀번호로 암호화한 상태로만, 30초 캐시)
  /api/daytrade    -> 단타 탭 공개 기록(보유 근거·건너뛴 후보·복기, 금액·수량 없음, 5초 캐시)
                      + secret: 보유 현재가·진입·손절·목표 (대시보드 비밀번호로 암호화, 비밀번호 없으면 안 붙음)
를 제공한다. 페이지는 /api/orderbook 이 응답하면 '실시간 호가' 칸을 보여준다.
GitHub Pages 페이지도 이 PC의 브라우저에서는 http://localhost:8765/api/orderbook 을 부를 수 있게
/api/* 에 CORS(+ Chrome 사설망 접근 preflight) 헤더를 붙인다.
공개 시세와 이미 공개된 dashboard.json 은 그대로, 계좌 정보는 암호문으로만 내보낸다(터널 주소가 새도 비밀번호 없이는 못 읽음).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlsplit
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .market import Market

log = logging.getLogger(__name__)

PAGE = Path(__file__).resolve().parents[1] / "index.html"
LIVE_FILES = ("infra.json", "usage.json")  # /live/<이름> 으로 state/live/ 안 이 두 파일만 그대로 내줌 (GitHub 캐시 5분 없이 30~60초 갱신). 다른 이름은 404
BOOK_EXTRA = ("SOXL",)  # 대시보드 호가 카드 탭으로 같이 보는 종목 (/api/orderbook?symbol=SOXL)


class _Cache:
    """ttl 동안 마지막 결과(또는 오류)를 재사용. 동시에 들어온 요청은 한 번만 가져온다."""

    def __init__(self, fetch, ttl: float, clock=time.monotonic):
        self.fetch, self.ttl, self.clock = fetch, ttl, clock
        self.lock = threading.Lock()
        self.at: float | None = None
        self.value = None
        self.error: Exception | None = None

    def get(self):
        with self.lock:
            if self.at is None or self.clock() - self.at >= self.ttl:
                try:
                    self.value, self.error = self.fetch(), None
                except Exception as e:  # 오류도 ttl 동안 캐시해 토스 호출이 몰리지 않게
                    self.value, self.error = None, e
                self.at = self.clock()
            if self.error:
                raise self.error
            return self.value


def _str(v):
    return None if v is None else str(v)


def orderbook_payload(symbol: str, result: dict, depth: int = 10) -> dict:
    def levels(rows):
        return [{"price": _str(r.get("price")), "volume": _str(r.get("volume"))} for r in (rows or [])[:depth]]

    return {
        "symbol": symbol,
        "timestamp": result.get("timestamp"),
        "currency": result.get("currency"),
        "asks": levels(result.get("asks")),  # 낮은 가격순
        "bids": levels(result.get("bids")),  # 높은 가격순
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


class LiveServer:
    def __init__(
        self,
        toss,
        symbol: str,
        *,
        host: str = "0.0.0.0",
        port: int = 8765,
        dashboard_url: str | None = None,
        page: Path = PAGE,
        orderbook_ttl: float = 1.0,
        dashboard_ttl: float = 30.0,
        market: Market | None = None,
        market_ttl: float = 10.0,
        account=None,
        account_ttl: float = 30.0,
        daytrade=None,
        daytrade_ttl: float = 5.0,
        live_dir: Path | None = None,
        opener: urllib.request.OpenerDirector | None = None,
        clock=time.monotonic,
    ):
        self.symbol = symbol
        self.live_dir = live_dir
        self.page = page
        self.dashboard_url = dashboard_url
        self._opener = opener or urllib.request.build_opener()
        self.orderbooks = {
            s: _Cache(lambda s=s: orderbook_payload(s, toss.orderbook(s)), orderbook_ttl, clock)
            for s in dict.fromkeys((symbol.upper(), *BOOK_EXTRA))
        }
        self.orderbook = self.orderbooks[symbol.upper()]
        self.dashboard = _Cache(self._fetch_dashboard, dashboard_ttl, clock)
        self.market = _Cache((market or Market()).snapshot, market_ttl, clock)
        self.account = _Cache(account, account_ttl, clock) if account else None
        self.daytrade = _Cache(daytrade, daytrade_ttl, clock) if daytrade else None  # 공개 단타 기록 (금액 없음)
        self.httpd = ThreadingHTTPServer((host, port), self._handler())
        self.httpd.daemon_threads = True

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    def _fetch_dashboard(self) -> bytes:
        url = f"{self.dashboard_url}?t={int(time.time())}"
        with self._opener.open(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}), timeout=10) as r:
            return r.read()

    def _handler(self):
        server = self
        API = {"/api/orderbook": self.orderbook, "/api/market": self.market}
        if self.account:
            API["/api/account"] = self.account
        if self.daytrade:
            API["/api/daytrade"] = self.daytrade

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # 초당 요청이 들어오니 bot.log 에 남기지 않음
                log.debug("live %s - %s", self.address_string(), fmt % args)

            def _cors(self):
                # 공개 시세라 출처 제한 없이 허용. 사설망 접근(공개 사이트 -> localhost) preflight 도 허용
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET")
                self.send_header("Access-Control-Allow-Private-Network", "true")

            def _send(self, status: int, body: bytes, ctype: str, cors: bool = False):
                self.send_response(status)
                if cors:
                    self._cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status: int, obj, cors: bool = False):
                self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", cors)

            def do_OPTIONS(self):
                if self.path.split("?", 1)[0] not in API:
                    self._json(404, {"error": "not found"})
                    return
                self.send_response(204)
                self._cors()
                self.send_header("Access-Control-Max-Age", "600")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path in ("/", "/index.html"):
                    self._send(200, server.page.read_bytes(), "text/html; charset=utf-8")
                elif path in API:
                    cache = API[path]
                    if path == "/api/orderbook":
                        sym = (parse_qs(urlsplit(self.path).query).get("symbol") or [server.symbol])[0].upper()
                        cache = server.orderbooks.get(sym)
                        if cache is None:
                            self._json(400, {"error": f"호가를 볼 수 없는 종목: {sym}"}, cors=True)
                            return
                    try:
                        self._json(200, cache.get(), cors=True)
                    except Exception as e:
                        self._json(502, {"error": str(e)}, cors=True)
                elif path.startswith("/live/") and path[6:] in LIVE_FILES and server.live_dir:  # 이름이 목록과 정확히 같을 때만 (경로 조합 입력 없음)
                    try:
                        self._send(200, (server.live_dir / path[6:]).read_bytes(), "application/json; charset=utf-8", cors=True)
                    except OSError:
                        self._json(404, {"error": "not ready"}, cors=True)
                elif path == "/dashboard.json":
                    if not server.dashboard_url:
                        self._json(404, {"error": "config.toml 에 [dashboard] 설정이 없습니다"})
                        return
                    try:
                        self._send(200, server.dashboard.get(), "application/json; charset=utf-8")
                    except Exception as e:
                        self._json(502, {"error": str(e)})
                else:
                    self._json(404, {"error": "not found"})

        return Handler

    def start(self) -> "LiveServer":
        threading.Thread(target=self.httpd.serve_forever, name="live-server", daemon=True).start()
        return self

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
