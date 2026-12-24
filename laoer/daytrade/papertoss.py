"""모의 실험실용 토스 클라이언트: 시세 조회만, 실전과 같은 토큰 파일을 읽기만 한다.

- 허용 = GET 시세 4종 (현재가·호가·분봉·장 달력). 주문·정정·취소·계좌 API 는 `_call` 에서 코드상 막힌다 (아래 QUOTE_PATHS 밖은 전부 거부).
- 토큰: 파일에서 읽기만. 만료·무효여도 스스로 새로 받지 않는다 (키당 토큰이 하나라 받으면 실전 봇 토큰이 무효가 됨). 실전 봇이 갱신하면 다시 읽는다.
- 호출 한도: 호출 사이 최소 간격(`min_gap`)을 두고, 실전이 바쁜 시각(뉴욕 09:29~09:33, 15:56~16:00)과 429 를 받은 뒤 10분은 `yield_gap` 으로 늦춘다.
  429 는 재시도하지 않고 바로 물러난다 (모의가 먼저 양보).
- 계좌 조회(보유·미체결·매수가능)는 부르지 않고 빈 값을 돌려준다: 모의는 자기 장부만 본다.
"""
from __future__ import annotations

import logging
import threading
import time
from decimal import Decimal

from laoer.toss import TossClient, TossError

log = logging.getLogger(__name__)

QUOTE_PATHS = frozenset({"/api/v1/prices", "/api/v1/orderbook", "/api/v1/candles", "/api/v1/market-calendar/US"})
YIELD_WINDOWS = ((9 * 60 + 29, 9 * 60 + 33), (15 * 60 + 56, 16 * 60))  # 뉴욕 시각 (분)
BACKOFF_SEC = 600


class PaperBlocked(TossError):
    """모의가 부를 수 없는 API."""

    def __init__(self, what: str):
        super().__init__(0, "paper-blocked", f"모의 실험실은 시세 조회만 합니다: {what}")


class QuoteOnlyToss(TossClient):
    def __init__(self, *args, min_gap: float = 3.0, yield_gap: float = 10.0, now=time.time, **kw):
        kw["max_attempts"] = 1  # 429 도 네트워크 오류도 재시도하지 않는다 (물러나기)
        super().__init__(*args, **kw)
        self.min_gap, self.yield_gap, self._now = float(min_gap), float(yield_gap), now
        self._last = 0.0
        self._backoff_until = 0.0
        self._pace_lock = threading.Lock()

    # -------------------------------------------------------------- 막는 것
    def _allowed(self, path: str) -> bool:
        return path in QUOTE_PATHS

    def _issue_token_once(self, stale=None) -> str:  # 잠금도 잡지 않는다 (실전이 받는 중이면 그걸 기다리게)
        return self._issue_token()

    def _issue_token(self) -> str:
        raise TossError(401, "paper-no-token", "모의는 토큰을 새로 받지 않습니다 (실전 봇이 갱신한 파일을 기다림)")

    def _call(self, method, path, *, params=None, json_body=None, form=None, auth=True, account=False, retry=True):
        if method != "GET" or not self._allowed(path) or account or json_body is not None or form is not None or not auth:
            raise PaperBlocked(f"{method} {path}")
        self._pace()
        try:
            return super()._call(method, path, params=params, auth=True, account=False, retry=False)
        except TossError as e:
            if e.status == 429:
                self._backoff_until = self._now() + BACKOFF_SEC
                log.warning("토스 호출 한도(429): 모의는 %d분간 호출 간격을 늦춥니다", BACKOFF_SEC // 60)
            raise

    # -------------------------------------------------------------- 속도
    def gap(self) -> float:
        from .skill import to_ny  # 지연 import: 순환 방지
        import datetime as _dt

        t = self._now()
        if t < self._backoff_until:
            return self.yield_gap
        ny = to_ny(_dt.datetime.fromtimestamp(t, _dt.timezone.utc))
        m = ny.hour * 60 + ny.minute
        return self.yield_gap if any(a <= m < b for a, b in YIELD_WINDOWS) else self.min_gap

    def _pace(self) -> None:
        with self._pace_lock:
            wait = self._last + self.gap() - self._now()
            if wait > 0:
                self._sleep(wait)
            self._last = self._now()

    # -------------------------------------------------------------- 계좌: 빈 값
    def holding(self, symbol):
        return None

    def holdings_all(self) -> dict:
        return {"items": []}

    def open_orders(self, symbol=None) -> list[dict]:
        return []

    def buying_power(self, currency: str = "USD") -> Decimal:
        return Decimal(0)
