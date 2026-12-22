"""단타 주문·감시. 실거래(`DtBroker`)와 모의(`PaperBroker`)가 같은 인터페이스를 쓴다.

- 진입: 지정가 매수 DAY, `timeout_sec` 안에 다 안 차면 취소하고 체결분만 Position 으로.
- 목표·손절: 토스 OCO 조건주문 하나, 그 세션까지만 (`arm_target`). 세션 중에 봇·PC 가 꺼져도 손절된다. 토스가 거절하면 목표 지정가 매도 DAY 만.
- 감시: `check` 한 번 = 한 번 조회. 청산 시각/목표 체결/손절가 이하를 본다.
- 청산: OCO·목표 주문을 취소(그 사이 체결분은 반영)하고 남은 수량을 시장가 매도.

Position 은 청산 중 체결분(`exit_qty`, `exit_amount`)을 제자리에서 쌓는다. 그래서 청산이
중간에 실패해 예외가 나도 같은 Position 으로 `flatten` 을 다시 부르면 남은 수량만 판다.
반환 가격은 늘 Position 전체 수량의 수량가중 평균 청산가다 (수수료 제외).
수수료+세금(토스 주문 execution 의 commission·tax, realized.py 와 같은 필드)은 `Position.fees` 에 쌓는다.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Callable

from laoer.toss import MARKET_SELL_SUPPORTED, OPEN_STATUSES, TossError

log = logging.getLogger(__name__)

# 시장가 매도가 안 되면 호가 기반 지정가 재주문 경로가 필요하다. 지금 토스는 된다.
if not MARKET_SELL_SUPPORTED:
    raise ImportError("단타 청산은 시장가 매도가 필요하다 (toss.MARKET_SELL_SUPPORTED=False)")

STALE_SEC = 60
ENTRY_POLL_SEC = 2
SELL_POLL_SEC = 1
SELL_WAIT_SEC = 30
CANCEL_WAIT_SEC = 10
ZERO = Decimal(0)
# shortcut: 조건주문 OCO 는 지정가만 돼서 손절 지정가를 감시가보다 2% 낮게 둔다. 그보다 큰 갭 하락은 안 팔리고 봇 감시가 판다.
STOP_LIMIT_SLIP = Decimal("0.02")
KST = timezone(timedelta(hours=9))
LEG_LIVE = {"WATCHING", "PAUSED", "ORDERING", "ORDERED", "HOLDING"}


def _tick_down(p: Decimal) -> Decimal:
    return p.quantize(Decimal("0.01") if p >= 1 else Decimal("0.0001"), rounding=ROUND_DOWN)


def _legs(d: dict) -> list[dict]:
    return [d[k] for k in ("first", "second") if d.get(k)]


def triggered_orders(d: dict) -> list[str]:
    """조건주문 조회 결과 → 발동해서 생긴 주문 ID 들."""
    return [str(leg["triggeredOrderId"]) for leg in _legs(d) if leg.get("triggeredOrderId")]


class BrokerError(Exception):
    """주문 상태를 확정하지 못함. flatten 이면 같은 Position 으로 다시 부르면 남은 수량만 판다.
    enter 면 `order_id` 의 매수 주문을 호출자가 직접 확인해야 한다 (체결분이 있을 수 있다)."""

    def __init__(self, message: str, order_id: str | None = None):
        super().__init__(message)
        self.order_id = order_id


@dataclass
class Position:
    symbol: str
    qty: int
    entry: Decimal
    stop: Decimal
    target: Decimal
    target_order_id: str | None
    opened: str
    entry_order_id: str | None
    n: int = 1                    # 그날 몇 번째 거래인지 (주문 ID 에 씀)
    exit_qty: int = 0             # 지금까지 팔린 수량 (목표 일부 체결 + 청산 매도)
    exit_amount: Decimal = ZERO   # 그 체결 금액 합
    date: str = ""                # 거래일 YYYY-MM-DD (주문 ID 에 씀)
    exit_order_id: str | None = None  # 아직 정리 안 된 청산 매도 주문
    exit_attempt: int = 0         # 낸 청산 매도 주문 수 (주문 ID x1, x2, ...)
    fees: Decimal = ZERO          # 지금까지 체결된 매수·매도의 수수료+세금 (실거래)
    lo: str | None = None         # 보유 중 본 가장 낮은·높은 가격 (journal 의 MAE·MFE)
    hi: str | None = None
    last: str | None = None       # 마지막으로 받은 가격·그 시각 (대시보드 보유 카드용, 매매엔 안 씀)
    last_at: str | None = None
    basis: dict | None = None     # 진입 근거 (판단에 쓴 값, 거래 기록·알림·대시보드용). 재시작으로 이어받은 건 없음
    flat_by: str | None = None    # 이 포지션을 다 팔 시각 (ISO). 여러 종목을 같이 들어서 포지션마다
    oco_id: str | None = None     # 토스에 걸린 목표·손절 조건주문 (실거래)
    stop_until: str | None = None  # 손절 감시를 그만둘 시각 (그날 15:55). flat_by 가 이보다 늦으면 그 사이는 밤샘 보유: 아무것도 안 함
    # 갭 따라가기: 손절을 든 종목 대신 ref_symbol(SOXX) 가격으로 본다. ref_side=+1 이면 ref ≤ ref_stop, -1 이면 ref ≥ ref_stop 에서 판다.
    # 이게 있으면 stop(3배 환산값, 크기·기록용)으로는 팔지 않는다. 엔진 _watch_pos 가 본다.
    ref_symbol: str | None = None
    ref_stop: str | None = None
    ref_side: int = 0


def client_id(date: str, symbol: str, n: int, leg: str) -> str:
    """`dt-20261215-NVDA-1-buy`. 36자 이하, [A-Za-z0-9_-] 만. 길면 종목명을 자른다."""
    clean = lambda s: re.sub(r"[^A-Za-z0-9_-]", "_", str(s))
    head = f"dt-{clean(date.replace('-', ''))}-"
    tail = f"-{clean(n)}-{clean(leg)}"
    return head + clean(symbol)[: max(1, 36 - len(head) - len(tail))] + tail


def _same_limit(r: dict, qtys, price) -> bool:
    """미체결 목록 행이 이 수량(들) 중 하나·이 가격의 지정가 주문인지."""
    if str(r.get("orderType") or "LIMIT").upper() != "LIMIT":
        return False
    try:
        return Decimal(str(r.get("quantity"))) in {Decimal(q) for q in qtys} and Decimal(str(r.get("price"))) == Decimal(price)
    except ArithmeticError:
        return False


def _date(pos: Position) -> str:
    return pos.date or pos.opened[:10]


def _d(v) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else ZERO


def _fill(od: dict) -> tuple[int, Decimal]:
    """주문 조회 결과 → (체결 수량, 체결 금액)."""
    ex = od.get("execution") or {}
    q = _d(ex.get("filledQuantity"))
    amount = _d(ex.get("filledAmount")) or q * _d(ex.get("averageFilledPrice"))
    return int(q), amount


def _fees(od: dict) -> Decimal:
    """주문 조회 결과 → 수수료+세금 (realized.py `_normalize_fill` 과 같은 execution 필드)."""
    ex = od.get("execution") or {}
    return _d(ex.get("commission")) + _d(ex.get("tax"))


def tp_prefix(date: str, symbol: str, n: int) -> str:
    """이 포지션의 주문 ID 머리 `dt-20261215-NVDA-1-` (목표 tp 기준 — 긴 종목명도 같은 길이로 잘림)."""
    return client_id(date, symbol, n, "tp")[:-2]


class _Base:
    def __init__(self, toss, clock: Callable[[], datetime], sleep: Callable[[float], None]):
        self.toss = toss
        self.clock = clock
        self.sleep = sleep
        self.stale = False          # 방금 조회한 종목의 가격 조회 실패가 STALE_SEC 이상 이어짐
        self._fail_since: dict[str, datetime] = {}  # 종목별 (여러 종목을 같이 감시)
        self.last_price: Decimal | None = None  # 마지막으로 받은 가격 (엔진이 MAE·MFE 에 씀)

    last_price: Decimal | None = None

    def _read_price(self, symbol: str) -> Decimal | None:
        try:
            p = self.toss.price(symbol)
        except Exception as err:  # 네트워크·API 오류 모두: 감시는 계속
            now = self.clock()
            since = self._fail_since.setdefault(symbol, now)
            self.stale = (now - since).total_seconds() >= STALE_SEC
            log.warning("%s 가격 조회 실패: %s", symbol, err)
            return None
        self._fail_since.pop(symbol, None)
        self.stale = False
        self.last_price, self.last_at = p, self.clock().isoformat()
        return p

    @staticmethod
    def _exit_price(pos: Position) -> Decimal:
        return pos.exit_amount / pos.exit_qty

    def _record_exit(self, pos: Position, qty: int, amount: Decimal, fees: Decimal = ZERO) -> None:
        pos.exit_qty += qty
        pos.exit_amount += amount
        pos.fees += fees

    def _record_od(self, pos: Position, od: dict) -> None:
        self._record_exit(pos, *_fill(od), _fees(od))


class DtBroker(_Base):
    """실거래. place_order/cancel_order 를 실제로 부른다."""
    sell_wait_sec = SELL_WAIT_SEC  # 시장가 매도 한 번을 기다리는 시간 (국장 엔진은 15:20 동시호가 앞뒤로 바꿔 쓴다)
    lack = 0                       # 장부엔 있는데 계좌엔 없는 봇 몫 (직접 판 것 등, 국장 엔진이 채움): 그만큼은 안 판다 (사용자 주식을 대신 팔지 않게)
    on_sell = None                 # 청산 매도 접수 직후 부르는 함수(Position): 체결을 기다리다 꺼져도 주문 번호가 남게

    def enter(self, symbol: str, qty: int, limit: Decimal, timeout_sec: int, date: str, n: int) -> Position | None:
        """지정가 매수. 다 안 차면 취소 후 체결분으로 Position (0주면 None). stop/target 은 0 — 호출자가 채운다.
        주문 거절(TossError)은 그대로 올라간다. 접수 뒤 상태를 확정 못 하면 BrokerError(order_id=...)."""
        oid = self.toss.place_order(symbol=symbol, side="BUY", tif="DAY", qty=qty, price=limit,
                                    client_order_id=client_id(date, symbol, n, "buy"))
        log.info("%s 진입 주문 접수: 지정가 %s × %s주, 주문 %s, 제한 %s초", symbol, limit, qty, oid, timeout_sec)
        start = self.clock()
        od = None
        while True:  # 조회 오류는 넘기고 시간 초과까지 계속 본다
            try:
                od = self.toss.get_order(oid)
            except Exception as err:
                log.warning("진입 주문 %s 조회 실패: %s", oid, err)
            else:
                if _fill(od)[0] >= qty or od.get("status") not in OPEN_STATUSES:
                    break
            if (self.clock() - start).total_seconds() >= timeout_sec:
                break
            self.sleep(ENTRY_POLL_SEC)
        if od is None or od.get("status") in OPEN_STATUSES:
            try:
                od = self._cancel_and_settle(oid)
            except Exception as err:
                raise BrokerError(f"진입 주문 {oid} 상태 확인 실패: {err}", order_id=oid) from err
            if od.get("status") in OPEN_STATUSES:
                raise BrokerError(f"진입 주문 {oid} 취소 미확인 ({od.get('status')})", order_id=oid)
        filled, amount = _fill(od)
        log.info("%s 진입 주문 %s 결과: 상태 %s, 체결 %s/%s주, 평균 %s, 대기 %.0f초", symbol, oid, od.get("status"), filled, qty,
                 (amount / filled).quantize(Decimal("0.0001")) if filled else "-", (self.clock() - start).total_seconds())
        if filled <= 0:
            return None
        return Position(symbol, filled, amount / filled, ZERO, ZERO, None, self.clock().isoformat(), oid, n, date=date,
                        fees=_fees(od))

    def find_entry(self, symbol: str, qty: int, limit: Decimal, date: str, n: int) -> str | None:
        """응답을 못 받은 매수의 주문 ID 를 그날 주문 목록(미체결 → 종료)에서 찾는다. 없으면 None, 조회 실패는 예외 그대로."""
        cid = client_id(date, symbol, n, "buy")
        # 미체결을 먼저 읽는다: 그 사이 닫힌 주문도 종료 목록에 잡힌다
        for r in self.toss.open_orders(symbol) + self.toss.closed_orders(symbol=symbol, start=date, end=date):
            got = r.get("clientOrderId")
            if str(r.get("side") or "").upper() == "BUY" and (got == cid if got is not None else _same_limit(r, (qty,), limit)):
                return str(r["orderId"])
        return None

    def settle_entry(self, symbol: str, order_id: str, date: str, n: int) -> Position | None:
        """결과를 모르는 매수 주문을 닫고(살아 있으면 취소) 최종 체결분으로 Position (0주면 None). 못 닫으면 BrokerError."""
        od = self._cancel_and_settle(order_id)
        if od.get("status") in OPEN_STATUSES:
            raise BrokerError(f"진입 주문 {order_id} 취소 미확인 ({od.get('status')})", order_id=order_id)
        filled, amount = _fill(od)
        log.info("%s 진입 주문 %s 확정: 상태 %s, 체결 %s주", symbol, order_id, od.get("status"), filled)
        if filled <= 0:
            return None
        return Position(symbol, filled, amount / filled, ZERO, ZERO, None, self.clock().isoformat(), order_id, n, date=date,
                        fees=_fees(od))

    def arm_target(self, pos: Position) -> Position:
        if hasattr(self.toss, "place_oco"):
            stop = _tick_down(pos.stop)
            # 스킬: 손절·목표는 day 주문으로 종가에 끝난다. 토스는 세션을 못 고르고 만료도 날짜 단위라
            # 청산 시각의 KST 날짜까지만 둔다 (평소엔 flatten 이 청산 시각에 먼저 취소)
            expire = self.clock().astimezone(KST).date()
            if pos.flat_by:
                expire = max(expire, datetime.fromisoformat(pos.flat_by).astimezone(KST).date())
            try:
                oco = self.toss.place_oco(
                    symbol=pos.symbol, qty=pos.qty - pos.exit_qty, target=_tick_down(pos.target), stop=stop,
                    stop_limit=_tick_down(stop * (1 - STOP_LIMIT_SLIP)),
                    expire=str(expire),
                    client_order_id=client_id(_date(pos), pos.symbol, pos.n, "oco"))
            except TossError as err:
                if not 400 <= err.status < 500 or err.status in (408, 409, 429):  # 접수됐을 수 있음: 같은 ID 로 재시도
                    raise
                log.warning("%s 조건주문(손절) 거절, 목표 주문만 건다: %s", pos.symbol, err)
            else:
                return replace(pos, oco_id=oco)
        oid = self.toss.place_order(symbol=pos.symbol, side="SELL", tif="DAY", qty=pos.qty - pos.exit_qty,
                                    price=pos.target, client_order_id=client_id(_date(pos), pos.symbol, pos.n, "tp"))
        return replace(pos, target_order_id=oid)

    def find_oco(self, pos: Position) -> str | None:
        """등록 응답을 못 받은 조건주문 찾기 (응답에 clientOrderId 가 없다). 목록엔 앱에서 건 것도 오므로
        종목·수량·두 감시가가 모두 같은 OCO 만 이 포지션 것으로 본다."""
        if not hasattr(self.toss, "open_conditionals"):
            return None
        want = (Decimal(pos.qty - pos.exit_qty), _tick_down(pos.target), _tick_down(pos.stop))
        try:
            for d in self.toss.open_conditionals(pos.symbol):
                got = (_d(d.get("quantity")), _d((d.get("first") or {}).get("triggerPrice")),
                       _d((d.get("second") or {}).get("triggerPrice")))
                if d.get("type") == "OCO" and str(d.get("symbol") or "").upper() == pos.symbol.upper() and got == want:
                    return str(d["conditionalOrderId"])
        except Exception as err:  # noqa: BLE001
            log.warning("%s 조건주문 목록 조회 실패: %s", pos.symbol, err)
        return None

    def check(self, pos: Position, flat_by: datetime) -> tuple[str, Decimal] | None:
        """한 번 조회. 청산했으면 (사유, 전체 수량 평균 청산가). 조회 실패는 None (stale 플래그 갱신)."""
        if self.clock() >= flat_by:
            return "flat", self.flatten(pos, "flat")
        if pos.oco_id:
            res = self._check_oco(pos)
            if res:
                return res
        if pos.target_order_id:
            try:
                od = self.toss.get_order(pos.target_order_id)
            except Exception as err:
                log.warning("목표 주문 %s 조회 실패: %s", pos.target_order_id, err)
            else:
                filled, amount = _fill(od)
                if filled >= pos.qty - pos.exit_qty:
                    self._record_exit(pos, filled, amount, _fees(od))
                    pos.target_order_id = None
                    return "target", self._exit_price(pos)
                if od.get("status") not in OPEN_STATUSES:  # 밖에서 취소·만료됨: 체결분만 반영, 손절 감시는 계속
                    log.warning("목표 주문 %s 가 %s 로 닫힘 (체결 %s주)", pos.target_order_id, od.get("status"), filled)
                    self._record_exit(pos, filled, amount, _fees(od))
                    pos.target_order_id = None
        p = self._read_price(pos.symbol)
        if p is None:
            return None
        if not pos.ref_symbol and p <= pos.stop:
            return "stop", self.flatten(pos, "stop")
        if not pos.target_order_id and not pos.oco_id and pos.target > 0 and p >= pos.target:
            return "target", self.flatten(pos, "target")
        return None

    def _get_oco(self, oid: str) -> dict | None:
        try:
            return self.toss.get_conditional(oid)
        except TossError as err:
            if err.status == 404:
                return None
            raise

    def _check_oco(self, pos: Position) -> tuple[str, Decimal] | None:
        """토스에서 발동·체결됐는지 한 번 본다. 조회 실패는 None (손절 가격 감시는 이어간다)."""
        try:
            d = self._get_oco(pos.oco_id)
            if d is None:
                log.warning("%s 조건주문 %s 가 없음 (밖에서 취소됨), 봇 감시만", pos.symbol, pos.oco_id)
                pos.oco_id = None
                return None
            for key, reason in (("first", "target"), ("second", "stop")):
                oid = (d.get(key) or {}).get("triggeredOrderId")
                if not oid:
                    continue
                od = self.toss.get_order(oid)
                done = _fill(od)[0] >= pos.qty - pos.exit_qty
                if done or od.get("status") not in OPEN_STATUSES:  # 열린 일부 체결은 flatten 이 정산한다
                    self._record_od(pos, od)
                    pos.oco_id = None
                return (reason, self._exit_price(pos)) if done else None
            if d.get("status") in ("COMPLETED", "EXPIRED"):
                pos.oco_id = None
        except Exception as err:  # noqa: BLE001
            log.warning("%s 조건주문 %s 조회 실패: %s", pos.symbol, pos.oco_id, err)
        return None

    def _close_oco(self, pos: Position, reason: str) -> None:
        """조건주문을 취소하고, 이미 발동해 생긴 주문은 닫아 체결분을 반영한다. 확인 못 하면 BrokerError (매도 보류)."""
        oid = pos.oco_id
        d = self._get_oco(oid)
        if d is not None and not triggered_orders(d):
            deleted = False
            try:
                self.toss.cancel_conditional(oid)
                deleted = True
            except TossError as err:
                if err.status not in (400, 404, 409):
                    raise
                log.warning("조건주문 %s 취소 실패: %s", oid, err)
            start = self.clock()
            while True:  # 취소와 발동이 겹쳤는지 다시 읽는다
                d = self._get_oco(oid)
                if d is None or triggered_orders(d):
                    break
                live = {leg.get("status") for leg in _legs(d)} & LEG_LIVE
                if not live or (deleted and not live & {"ORDERING", "ORDERED"}):
                    break
                if (self.clock() - start).total_seconds() >= CANCEL_WAIT_SEC:
                    raise BrokerError(f"조건주문(손절) {oid} 취소 미확인 — 매도 보류 ({reason})", order_id=oid)
                self.sleep(SELL_POLL_SEC)
        for t in triggered_orders(d) if d else []:
            od = self._cancel_and_settle(t)
            if od.get("status") in OPEN_STATUSES:
                raise BrokerError(f"조건주문이 낸 매도 {t} 취소 미확인 — 매도 보류 ({reason})", order_id=t)
            self._record_od(pos, od)
        pos.oco_id = None

    def flatten(self, pos: Position, reason: str) -> Decimal:
        """목표 주문 취소(체결분 반영) → 남은 수량 시장가 매도 → 전체 평균 청산가. 실패 시 BrokerError/TossError.
        청산 매도 주문 ID 는 접수 즉시 pos 에 적으므로, 어디서 실패하든 다시 부르면 그 주문부터 정리한다."""
        if pos.exit_order_id:
            self._settle_exit(pos, reason)
        if pos.oco_id:  # 먼저 걷는다: 조건주문과 시장가 매도가 둘 다 나가지 않게
            self._close_oco(pos, reason)
        if pos.target_order_id:
            od = self._cancel_and_settle(pos.target_order_id)
            if od.get("status") in OPEN_STATUSES:
                raise BrokerError(f"목표 주문 {pos.target_order_id} 취소 미확인 — 매도 보류 ({reason})",
                                  order_id=pos.target_order_id)
            self._record_od(pos, od)
            pos.target_order_id = None
        remaining = pos.qty - pos.exit_qty - self.lack
        if self.lack and remaining <= 0:
            raise BrokerError(f"{pos.symbol} 남은 {pos.qty - pos.exit_qty}주는 계좌에 없음", order_id="lack")
        if remaining > 0:
            # 응답 없이 실패한 이전 매도가 실제로 체결됐을 수 있다 → 계좌 매도가능 수량을 넘겨 팔지 않는다
            sellable = int(self.toss.sellable_quantity(pos.symbol))
            if sellable < remaining and self._cancel_strays(pos, reason):
                # ID 를 잃은 이 포지션의 매도 주문(목표 등)이 수량을 묶고 있었다 → 취소·체결 반영 뒤 다시 잰다
                remaining = pos.qty - pos.exit_qty - self.lack
                if remaining <= 0:
                    return self.flatten(pos, reason)  # 더 팔 것 없음: 위에서 마무리
                sellable = int(self.toss.sellable_quantity(pos.symbol))
            if sellable <= 0:
                raise BrokerError(f"청산 수량 불일치: 남은 {remaining}주인데 매도가능 0주 — 이미 팔렸을 수 있음, 토스 앱 확인")
            if sellable < remaining:
                log.warning("%s 청산: 남은 %s주인데 매도가능 %s주 — %s주만 판다", pos.symbol, remaining, sellable, sellable)
                remaining = sellable
            # 번호는 접수가 확인된 뒤에만 올린다: place_order 가 응답 없이 실패해도 재시도는 같은 ID(멱등)
            cid = client_id(_date(pos), pos.symbol, pos.n, f"x{pos.exit_attempt + 1}")
            try:
                oid = self.toss.place_order(symbol=pos.symbol, side="SELL", tif="DAY", qty=remaining, price=None,
                                            client_order_id=cid, order_type="MARKET")
            except TossError as err:
                if 400 <= err.status < 500 and err.status not in (408, 409, 429):  # 확정 거절: 다음엔 새 ID
                    pos.exit_attempt += 1
                raise
            pos.exit_attempt += 1
            pos.exit_order_id = oid
            if self.on_sell:
                self.on_sell(pos)
            log.info("%s 청산(%s) 시장가 매도 %s주 → %s", pos.symbol, reason, remaining, oid)
            start = self.clock()
            od = self.toss.get_order(oid)
            while od.get("status") in OPEN_STATUSES and (self.clock() - start).total_seconds() < self.sell_wait_sec:
                self.sleep(SELL_POLL_SEC)
                od = self.toss.get_order(oid)
            self._settle_exit(pos, reason)
            if pos.exit_qty < pos.qty:
                raise BrokerError(f"{pos.symbol} 청산 미완료: {pos.qty}주 중 {pos.exit_qty}주만 팔림 (매도 {oid})", order_id=oid)
        if pos.exit_qty:
            log.info("%s 청산(%s) 체결: %s/%s주, 평균 %s", pos.symbol, reason, pos.exit_qty, pos.qty,
                     self._exit_price(pos).quantize(Decimal("0.0001")))
        return self._exit_price(pos)

    def _settle_exit(self, pos: Position, reason: str) -> None:
        """걸려 있는 청산 매도 주문을 닫고(열려 있으면 취소) 체결분을 반영한다. 못 닫으면 BrokerError (매도 보류)."""
        oid = pos.exit_order_id
        od = self._cancel_and_settle(oid)
        if od.get("status") in OPEN_STATUSES:
            raise BrokerError(f"청산 매도 {oid} 취소 미확인 — 추가 매도 보류 ({reason})", order_id=oid)
        self._record_od(pos, od)
        pos.exit_order_id = None

    def _cancel_strays(self, pos: Position, reason: str) -> bool:
        """토스에 남은 이 포지션의 매도 주문(ID 를 잃은 목표 주문 등)을 찾아 취소·정산. 하나라도 정리했으면 True.
        clientOrderId 가 `dt-{날짜}-{종목}-{n}-` 로 시작하는 SELL, 목록에 clientOrderId 가 없으면 같은 수량·목표가의
        지정가 SELL. 미체결 조회가 실패하면 False (있는 매도가능 수량만큼은 판다). 못 닫으면 BrokerError."""
        try:
            rows = self.toss.open_orders(pos.symbol)
        except Exception as err:  # noqa: BLE001
            log.warning("%s 미체결 조회 실패 (남은 매도 주문 확인 못 함): %s", pos.symbol, err)
            return False
        prefix = tp_prefix(_date(pos), pos.symbol, pos.n)
        found = []
        for r in rows:
            oid = r.get("orderId")
            if not oid or str(r.get("side") or "").upper() != "SELL":
                continue
            cid = r.get("clientOrderId")
            if cid is not None:
                if str(cid).startswith(prefix):
                    found.append(str(oid))
            elif _same_limit(r, (pos.qty, pos.qty - pos.exit_qty), pos.target):
                found.append(str(oid))
        for oid in found:
            log.warning("%s 청산(%s): 남아 있던 매도 주문 %s 를 먼저 취소", pos.symbol, reason, oid)
            od = self._cancel_and_settle(oid)
            if od.get("status") in OPEN_STATUSES:
                raise BrokerError(f"남은 매도 주문 {oid} 취소 미확인 — 매도 보류 ({reason})", order_id=oid)
            self._record_od(pos, od)
        return bool(found)

    def _cancel_and_settle(self, oid: str) -> dict:
        """열린 주문이면 취소하고 닫힐 때까지 (최대 CANCEL_WAIT_SEC) 다시 읽는다. 마지막 조회 결과."""
        od = self.toss.get_order(oid)
        if od.get("status") not in OPEN_STATUSES:
            return od
        try:
            self.toss.cancel_order(oid)
        except TossError as err:  # 이미 체결·취소된 경우 등: 다시 읽어 판단
            log.warning("주문 %s 취소 실패: %s", oid, err)
        start = self.clock()
        od = self.toss.get_order(oid)
        while od.get("status") in OPEN_STATUSES and (self.clock() - start).total_seconds() < CANCEL_WAIT_SEC:
            self.sleep(SELL_POLL_SEC)
            od = self.toss.get_order(oid)
        return od


def walk_book(levels: list[dict], qty: int, limit: Decimal | None = None, *, buy: bool, used: dict | None = None) -> tuple[int, Decimal]:
    """호가를 위(살 때는 낮은 매도호가부터, 팔 때는 높은 매수호가부터)에서 수량만큼 먹은 (체결 수량, 체결 금액).
    limit 이 있으면 그 가격까지만 (살 때 ≤ limit, 팔 때 ≥ limit). 수량 > 호가 잔량이면 있는 만큼만 돌려준다.
    used 를 주면 (가격 → 이미 먹은 수량) 같은 잔량을 다시 먹지 않는다 (같은 주문을 여러 번 호가창에 비춰 볼 때, 보수적으로)."""
    got, amount = 0, ZERO
    for lv in levels:
        px, vol = _d(lv.get("price")), int(_d(lv.get("volume")))
        vol -= used.get(px, 0) if used is not None else 0
        if px <= 0 or vol <= 0 or (limit is not None and (px > limit if buy else px < limit)):
            continue
        take = min(vol, qty - got)
        if used is not None:
            used[px] = used.get(px, 0) + take
        got, amount = got + take, amount + px * take
        if got >= qty:
            break
    return got, amount


class PaperBroker(_Base):
    """모의. 주문을 내지 않는다. realistic=False(옛 방식): 진입은 지정가에 즉시 체결, 청산은 토스 현재가로.
    realistic=True(모의 실험실): 토스 호가창으로 가상 체결 — 진입은 매도 호가를 위에서부터 먹고 timeout 안에 못 채우면 미체결,
    익절은 현재가가 목표를 넘어야(같으면 호가 확인) 목표가에, 손절·정리는 매수 호가를 아래로 먹은 평균가에."""

    def __init__(self, toss, clock, sleep, realistic: bool = False):
        super().__init__(toss, clock, sleep)
        self.realistic = realistic
        self.last_entry_info: dict | None = None   # 마지막 진입의 체결 정보 (엔진이 거래 기록 basis 에 붙임)
        self.last_theory_exit: Decimal | None = None  # 마지막 청산을 일으킨 가격 (손절선 닿은 현재가·목표가·정리 때 현재가)

    def enter(self, symbol: str, qty: int, limit: Decimal, timeout_sec: int, date: str, n: int) -> Position | None:
        if not self.realistic:
            return Position(symbol, qty, Decimal(limit), ZERO, ZERO, None, self.clock().isoformat(), None, n, date=date)
        start = self.clock()
        got, amount, first_ask, used = 0, ZERO, None, {}
        while True:
            try:
                asks = self.toss.orderbook(symbol).get("asks") or []
                if first_ask is None and asks:
                    first_ask = _d(asks[0].get("price"))
                q, a = walk_book(asks, qty - got, Decimal(limit), buy=True, used=used)
                got, amount = got + q, amount + a
            except Exception as err:  # noqa: BLE001 — 호가를 못 읽어도 timeout 까지 다시 본다
                log.warning("%s 모의 진입 호가 조회 실패: %s", symbol, err)
            waited = (self.clock() - start).total_seconds()
            if got >= qty or waited >= timeout_sec:
                break
            self.sleep(ENTRY_POLL_SEC)
        self.last_entry_info = {"waitSec": int(waited), "ask0": None if first_ask is None else str(first_ask),
                                "filledQty": got, "wantQty": int(qty)}
        if got <= 0:
            return None
        avg = (amount / got).quantize(Decimal("0.0001"))
        return Position(symbol, got, avg, ZERO, ZERO, None, self.clock().isoformat(), None, n, date=date)

    def arm_target(self, pos: Position) -> Position:
        return pos

    def _bid_fill(self, symbol: str, qty: int, fallback: Decimal) -> Decimal:
        """매수 호가를 아래로 먹은 평균가. 잔량이 모자라면 남은 수량은 가장 낮은 매수 호가로, 호가를 못 읽으면 fallback."""
        try:
            bids = self.toss.orderbook(symbol).get("bids") or []
        except Exception as err:  # noqa: BLE001
            log.warning("%s 모의 청산 호가 조회 실패 — 현재가로: %s", symbol, err)
            return fallback
        got, amount = walk_book(bids, qty, buy=False)
        if got <= 0:
            return fallback
        if got < qty:
            amount += _d(bids[-1].get("price")) * (qty - got)
        return amount / qty

    def check(self, pos: Position, flat_by: datetime) -> tuple[str, Decimal] | None:
        flat = self.clock() >= flat_by
        p = self._read_price(pos.symbol)
        if p is None:
            return None
        rem = pos.qty - pos.exit_qty
        if flat:
            self.last_theory_exit = p
            return "flat", self._bid_fill(pos.symbol, rem, p) if self.realistic else p
        if pos.stop > 0 and not pos.ref_symbol and p <= pos.stop:
            self.last_theory_exit = p
            return "stop", self._bid_fill(pos.symbol, rem, p) if self.realistic else p
        if pos.target > 0 and p >= pos.target:
            if self.realistic and p == pos.target:  # 같은 가격은 줄 서기 뒤라 안 친 것으로: 매수 호가가 목표 이상일 때만
                try:
                    bids = self.toss.orderbook(pos.symbol).get("bids") or []
                except Exception:  # noqa: BLE001
                    return None
                if not bids or _d(bids[0].get("price")) < pos.target:
                    return None
            self.last_theory_exit = pos.target
            return "target", pos.target
        return None

    def flatten(self, pos: Position, reason: str) -> Decimal:
        p = self.toss.price(pos.symbol)
        self.last_theory_exit = p
        return self._bid_fill(pos.symbol, pos.qty - pos.exit_qty, p) if self.realistic else p
