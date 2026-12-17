"""매매 흐름: 미국 장 일정 확인 → 정규장 중 주문 → 마감 후 체결 확인 → 알림."""

from __future__ import annotations

import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal

from .config import Config
from .attrib import Attrib, message as attrib_message, record as attrib_record, save as attrib_save
from .notify import Message, Notifier
from .state import State
from .strategy import LEG_LABELS, PHASE_LABELS, Plan, build_plan, t_value
from .toss import OPEN_STATUSES, TossError

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9), "KST")
ZERO = Decimal(0)
CENT = Decimal("0.01")


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _d(v) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else ZERO


def usd(v) -> str:
    v = _d(v)
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


def pct(fraction) -> str:
    return f"{_d(fraction) * 100:+.2f}%"


def qty_str(v) -> str:
    return format(_d(v).normalize(), "f")


def kst(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%m/%d %H:%M")


def keep_awake(on: bool) -> None:
    """Windows: 주문/리포트 중에는 PC가 절전으로 돌아가지 않게 붙잡는다 (사용자가 누른 절전은 못 막음)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception:
        pass


def leg_label(leg: str) -> str:
    return "추가LOC" if leg.startswith("extra") else LEG_LABELS.get(leg, leg)


def side_label(side: str) -> str:
    return "매수" if side == "BUY" else "매도"


@dataclass(frozen=True)
class Session:
    date: str  # 미국 현지 영업일 YYYY-MM-DD
    start: datetime
    end: datetime


def parse_sessions(calendar: dict) -> list[Session]:
    found: dict[str, Session] = {}
    for key in ("previousBusinessDay", "today", "nextBusinessDay"):
        day = calendar.get(key) or {}
        reg = day.get("regularMarket")
        if day.get("date") and reg:
            found[day["date"]] = Session(day["date"], _dt(reg["startTime"]), _dt(reg["endTime"]))
    return sorted(found.values(), key=lambda s: s.start)


class Bot:
    def __init__(self, cfg: Config, toss, notifier: Notifier, state: State, *, clock=None, sleep=time.sleep):
        self.cfg = cfg
        self.toss = toss
        self.notifier = notifier
        self.state = state
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sleep = sleep
        self._cal: list[Session] = []
        self._cal_fetched: datetime | None = None
        self._error_sent: dict[str, datetime] = {}
        self.dashboard = None  # laoer.dashboard.Dashboard (선택)
        self.live_url = None  # 외부 접속 주소 (Cloudflare 터널). 비밀번호 칸으로만 공개
        self.fx_rate = None  # () -> 원/달러 (선택). 일간 손익을 원화로도 보여주는 용도, 못 받아도 무방
        self.last_error: str | None = None
        self.attrib: Attrib | None = Attrib()  # 테스트는 None (네트워크 안 씀)
        self.last_error_at: str | None = None

    @property
    def symbol(self) -> str:
        return self.cfg.symbol

    # --------------------------------------------------------------- calendar
    def sessions(self, *, refresh: bool = False) -> list[Session]:
        now = self.clock()
        if refresh or self._cal_fetched is None or now - self._cal_fetched > timedelta(minutes=20):
            self._cal = parse_sessions(self.toss.market_calendar_us())
            self._cal_fetched = now
        return self._cal

    def next_session(self) -> Session | None:
        """아직 끝나지 않은 가장 가까운 정규장."""
        now = self.clock()
        for refresh in (False, True):
            for s in self.sessions(refresh=refresh):
                if s.end > now:
                    return s
        return None

    def order_time(self, s: Session) -> datetime:
        return s.start + timedelta(minutes=self.cfg.run.order_offset_minutes)

    def cutoff_time(self, s: Session) -> datetime:
        return s.end - timedelta(minutes=self.cfg.run.order_cutoff_minutes)

    def report_due(self, end: datetime) -> datetime:
        due = end + timedelta(minutes=self.cfg.run.report_offset_minutes)
        not_before = self.cfg.run.report_not_before_kst
        if not_before:
            gate = end.astimezone(KST).replace(hour=not_before[0], minute=not_before[1], second=0, microsecond=0)
            due = max(due, gate)
        return due

    # ------------------------------------------------------------------ cycle
    def _new_cycle(self, date: str, *, qty=ZERO, avg=ZERO, mutate: bool = True) -> dict:
        seed = self.cfg.capital_usd
        last = self.state.history[-1] if self.state.history else None
        # 봇 밖에서 끝난 사이클(수동 매도)·알림 전용 사이클은 매도 금액을 몰라 손익이 틀리므로 복리에 쓰지 않는다
        if self.cfg.compound and last and not last.get("closed_outside") and not last.get("alert"):
            seed = _d(last["seed"]) + _d(last["profit"])
            if seed <= 0:
                seed = self.cfg.capital_usd
        unit = (seed / self.cfg.params.splits).quantize(CENT, rounding=ROUND_FLOOR)
        cost = (qty * avg).quantize(CENT)
        cycle = {
            "id": self.state.next_cycle_id(),
            "started": date,
            "seed": str(seed),
            "unit": str(unit),
            "bought": str(cost),
            "sold": "0",
            "fees": "0",
            "adopted": bool(cost > 0),
            "trading_days": 0,
        }
        if mutate:
            self.state.cycle = cycle
        return cycle

    def _finish_cycle(self, cycle: dict, date: str, *, outside: bool = False) -> dict:
        profit = _d(cycle["sold"]) - _d(cycle["bought"]) - _d(cycle["fees"])
        done = {**cycle, "ended": date, "profit": str(profit), "closed_outside": outside, "alert": self.cfg.run.alert_only}
        self.state.history.append(done)
        self.state.cycle = None
        return done

    def _cycle_for(self, qty: Decimal, avg: Decimal, date: str, *, mutate: bool) -> tuple[dict, list[str]]:
        notes: list[str] = []
        cycle = self.state.cycle
        if int(qty) < 1:
            if cycle and _d(cycle.get("bought")) > 0:
                # 체결 리포트 없이 전량 매도된 경우(봇 중단 등) 여기서 사이클을 마감한다.
                if mutate:
                    self.notifier.send(self._cycle_message(self._finish_cycle(cycle, date, outside=True)))
                cycle = None
            if cycle is None:
                cycle = self._new_cycle(date, mutate=mutate)
        elif cycle is None:
            cycle = self._new_cycle(date, qty=qty, avg=avg, mutate=mutate)
            notes.append(f"기존 보유 {qty_str(qty)}주(평단 {usd(avg)})를 이어받아 사이클을 시작합니다.")
        return cycle, notes

    # ------------------------------------------------------------------- plan
    def make_plan(self, date: str, *, mutate: bool) -> tuple[Plan, dict, Decimal]:
        price = self.toss.price(self.symbol)
        h = self.toss.holding(self.symbol)
        qty = h.qty if h else ZERO
        avg = h.avg if h else ZERO
        cycle, notes = self._cycle_for(qty, avg, date, mutate=mutate)
        unit, seed = _d(cycle["unit"]), _d(cycle["seed"])
        cash = self.toss.buying_power("USD")
        sellable = self.toss.sellable_quantity(self.symbol) if int(qty) >= 1 else None
        plan = build_plan(
            qty=qty,
            avg=avg,
            last_price=price,
            unit=unit,
            params=self.cfg.params,
            sellable=sellable,
            cash=cash,
            budget_left=max(ZERO, seed - qty * avg),
        )
        if not self.cfg.params.buy:  # 모든 주문 경로(place·preview·대시보드)가 여기를 지난다
            plan.orders = plan.sells
            notes.append("매수 중지 중 (config.toml [strategy] buy = false): 매수 주문을 내지 않습니다.")
        plan.notes[:0] = notes
        return plan, cycle, cash

    def preview(self) -> Message:
        s = self.next_session()
        date = s.date if s else self.clock().astimezone(KST).date().isoformat()
        plan, cycle, cash = self.make_plan(date, mutate=False)
        rec = {
            "status": "preview",
            "cash": str(cash),
            "orders": [{"leg": o.leg, "side": o.side, "price": str(o.price), "qty": o.qty} for o in plan.orders],
        }
        msg = self._placed_message(date, plan, rec, cycle)
        if s:
            msg.lines.append(f"주문 예정 {kst(self.order_time(s))} KST · 정규장 {kst(s.start)}~{kst(s.end)}")
        return msg

    # ------------------------------------------------------------------ place
    def _client_order_id(self, date: str, leg: str, attempt: int) -> str:
        cid = f"lab-{self.symbol}-{date.replace('-', '')}-{leg}"
        if attempt > 1:
            cid += f"-r{attempt}"
        return re.sub(r"[^A-Za-z0-9_-]", "_", cid)[:36]

    def _cancel_open(self, day: dict) -> None:
        for e in day.get("orders", []):
            if not e.get("order_id") or e.get("canceled"):
                continue
            try:
                if self.toss.get_order(e["order_id"]).get("status") in OPEN_STATUSES:
                    self.toss.cancel_order(e["order_id"])
                    e["canceled"] = True
            except TossError as err:
                log.warning("기존 주문 %s 취소 실패: %s", e["order_id"], err)

    def place(self, session: Session, *, force: bool = False) -> dict:
        date = session.date
        mmdd = date[5:].replace("-", "/")
        prev = self.state.days.get(date)
        if prev and not force:
            log.info("%s 은 이미 처리됨 (%s)", date, prev.get("status"))
            return prev
        attempt = prev.get("attempt", 1) + 1 if prev else 1
        kept: list[dict] = []
        if prev:
            self._cancel_open(prev)
            kept = [dict(e, replaced=True) for e in prev.get("orders", []) if e.get("order_id")]

        if self.cfg.run.skip_if_open_orders and not force and not self.cfg.run.alert_only:
            opens = self.toss.open_orders(self.symbol)
            if opens:
                rec = {"status": "blocked", "attempt": attempt, "session_end": session.end.isoformat(), "open_orders": len(opens)}
                self.state.days[date] = rec
                self.state.save()
                self.notifier.send(
                    Message(
                        f"⚠️ {self.symbol} 오늘 주문 건너뜀 · {mmdd}",
                        [
                            f"이미 미체결 {self.symbol} 주문이 {len(opens)}건 있어 봇 주문을 내지 않았습니다.",
                            "수동 주문을 정리한 뒤 `python -m laoer order --force` 로 낼 수 있습니다.",
                        ],
                        "warn",
                    )
                )
                return rec

        plan, cycle, cash = self.make_plan(date, mutate=True)
        alert = self.cfg.run.alert_only
        dry = alert or self.cfg.run.dry_run
        rec = {
            "status": "alert" if alert else "dry_run" if dry else "placing",
            "attempt": attempt,
            "session_start": session.start.isoformat(),
            "session_end": session.end.isoformat(),
            "placed_at": self.clock().isoformat(),
            "cycle_id": cycle["id"],
            "phase": plan.phase,
            "t": str(plan.t),
            "star_pct": None if plan.star_pct is None else str(plan.star_pct),
            "star_price": None if plan.star_price is None else str(plan.star_price),
            "unit": str(plan.unit),
            "qty_before": str(plan.qty),
            "avg_before": str(plan.avg),
            "price": str(plan.last_price),
            "cash": str(cash),
            "notes": plan.notes,
            "orders": kept,
            "reported": False,
            "report_attempts": 0,
        }
        if not prev:
            cycle["trading_days"] = cycle.get("trading_days", 0) + 1
        self.state.days[date] = rec
        self.state.save()  # 주문 도중 죽어도 흔적이 남도록 먼저 저장

        failures = 0
        for o in plan.orders:
            e = {"leg": o.leg, "side": o.side, "tif": o.tif, "price": str(o.price), "qty": o.qty}
            if not dry:
                e["client_order_id"] = self._client_order_id(date, o.leg, attempt)
                try:
                    e["order_id"] = self.toss.place_order(
                        symbol=self.symbol, side=o.side, tif=o.tif, qty=o.qty, price=o.price, client_order_id=e["client_order_id"]
                    )
                    log.info("주문 접수 %s %s %s주 @ %s → %s", o.side, o.leg, o.qty, o.price, e["order_id"])
                except TossError as err:
                    e["error"] = str(err)
                    failures += 1
                    log.error("주문 실패 %s %s: %s", o.side, o.leg, err)
            rec["orders"].append(e)
            self.state.save()

        if not dry:
            rec["status"] = "failed" if plan.orders and failures == len(plan.orders) else "placed"
        self.state.save()
        self.notifier.send(self._placed_message(date, plan, rec, cycle))
        self._publish("order")
        return rec

    # ----------------------------------------------------------------- report
    def report(self, date: str, *, final: bool = False) -> str:
        day = self.state.days[date]
        pending = False
        lookup_failed = []
        for e in day.get("orders", []):
            if not e.get("order_id") or e.get("final"):
                continue
            try:
                od = self.toss.get_order(e["order_id"])
            except TossError as err:
                log.warning("주문 %s 조회 실패: %s", e["order_id"], err)
                pending = True
                lookup_failed.append(e)
                continue
            ex = od.get("execution") or {}
            e["status"] = od.get("status")
            e["filled_qty"] = str(_d(ex.get("filledQuantity")))
            e["filled_avg"] = ex.get("averageFilledPrice")
            e["filled_amount"] = str(_d(ex.get("filledAmount")))
            e["fees"] = str(_d(ex.get("commission")) + _d(ex.get("tax")))
            if e["status"] in OPEN_STATUSES:
                pending = True
            else:
                e["final"] = True
        day["report_attempts"] = day.get("report_attempts", 0) + 1
        if pending and not final and day["report_attempts"] < 6:
            self.state.save()
            return "pending"

        cycle = self.state.cycle
        if day.get("status") == "alert":
            return self._report_alert(date, day, cycle)
        # 주문마다 확정된 것만 사이클에 더한다: 조회 실패로 남은 주문은 나중에 `report --date`로 다시 더해진다
        unconfirmed = [e for e in day.get("orders", []) if e.get("order_id") and not e.get("final")]
        if cycle and cycle.get("id") == day.get("cycle_id") and not day.get("applied"):  # applied: 예전 날짜별 표시
            for e in day.get("orders", []):
                if e.get("applied") or e in unconfirmed:
                    continue
                key = "bought" if e["side"] == "BUY" else "sold"
                cycle[key] = str(_d(cycle[key]) + _d(e.get("filled_amount")))
                cycle["fees"] = str(_d(cycle["fees"]) + _d(e.get("fees")))
                e["applied"] = True

        h = self.toss.holding(self.symbol)
        qty = h.qty if h else ZERO
        day.update(reported=True, qty_after=str(qty), avg_after=str(h.avg if h else ZERO))
        flows = {"BUY": ZERO, "SELL": ZERO}
        for e in day.get("orders", []):
            flows[e["side"]] += _d(e.get("filled_amount"))
        fees = sum((_d(e.get("fees")) for e in day.get("orders", [])), ZERO)
        self._record_daily(date, day, h, qty, flows["BUY"], flows["SELL"], fees)
        sold_qty = sum((_d(e.get("filled_qty")) for e in day.get("orders", []) if e["side"] == "SELL"), ZERO)
        completed = None
        if cycle and int(qty) < 1 and _d(cycle["bought"]) > 0 and sold_qty > 0:
            completed = self._finish_cycle(cycle, date)
        self.state.save()
        self.notifier.send(self._report_message(date, day, h, cycle))
        # 애프터마켓까지 살아 있는 지정가(목표 매도)는 조회 실패가 아니니 경고하지 않는다
        if lookup_failed:
            self.notifier.send(
                Message(
                    f"⚠️ {self.symbol} 체결 확인 못 한 주문 {len(lookup_failed)}건 · {date[5:].replace('-', '/')}",
                    ["토스 조회가 계속 실패해 이 주문은 사이클 매수·매도금에 아직 안 들어갔습니다.",
                     f"토스가 정상이 되면 `python -m laoer report --date {date}` 로 다시 반영하세요."],
                    "warn",
                )
            )
        if completed:
            self.notifier.send(self._cycle_message(completed))
        self._publish("report")
        return "done"

    def _close_price(self, h) -> Decimal | None:
        if h:
            return h.last_price
        try:  # 다 팔아서 보유가 없으면 현재가(장 마감 후라 종가)를 따로 조회
            return self.toss.price(self.symbol)
        except TossError as e:
            log.warning("종가 조회 실패: %s", e)
            return None

    def _record_daily(self, date, day, h, qty, bought, sold, fees, *, close=None) -> None:
        """일간 손익 = 마감 평가금 - (전일 종가 기준 평가금) - 매수금 + 매도금 - 수수료
        일간 수익률 = 일간 손익 / (전일 종가 기준 평가금 + 매수금).  전일 종가가 없으면 주문 시점 가격으로."""
        close = self._close_price(h) if close is None else close
        if close is None:
            return
        prev = next((self.state.days[d].get("close") for d in sorted(self.state.days, reverse=True)
                     if d < date and self.state.days[d].get("close")), None)
        base_price = _d(prev) if prev else _d(day.get("price"))
        v0 = _d(day.get("qty_before")) * base_price
        pnl = qty * close - v0 - bought + sold - fees
        base = v0 + bought
        day["close"] = str(close)
        day["prev_close"] = str(base_price)
        fx = self._fx()
        if fx is not None:
            day["fx"] = str(fx)
        day["pnl"] = str(pnl.quantize(CENT))
        day["daily_pct"] = str((pnl / base * 100).quantize(CENT)) if base > 0 else None

    def _fx(self) -> Decimal | None:
        if not self.fx_rate:
            return None
        try:
            rate = self.fx_rate()
            return Decimal(str(rate)).quantize(CENT) if rate else None
        except Exception as e:  # 환율은 참고용이라 실패해도 기록은 계속
            log.warning("환율 조회 실패: %s", e)
            return None

    def _report_alert(self, date: str, day: dict, cycle: dict | None) -> str:
        """알림 전용: 직접 넣은 주문의 체결 내역은 모르므로 장 시작 전/후 잔고를 비교한다."""
        h = self.toss.holding(self.symbol)
        qty, avg = (h.qty, h.avg) if h else (ZERO, ZERO)
        qty0, avg0 = _d(day.get("qty_before")), _d(day.get("avg_before"))
        if cycle and cycle.get("id") == day.get("cycle_id") and not day.get("applied"):
            added = qty * avg - qty0 * avg0
            if qty > qty0 and added > 0:
                cycle["bought"] = str((_d(cycle["bought"]) + added).quantize(CENT))
            day["applied"] = True
        day.update(reported=True, qty_after=str(qty), avg_after=str(avg))
        # 직접 넣은 주문은 체결 금액을 모르므로 잔고 변화로 어림: 늘면 매입원가 증가분, 줄면 종가에 판 것으로
        close = self._close_price(h)
        bought = max(qty * avg - qty0 * avg0, ZERO) if qty > qty0 else ZERO
        sold = (qty0 - qty) * close if qty < qty0 and close is not None else ZERO
        self._record_daily(date, day, h, qty, bought, sold, ZERO, close=close)
        completed = None
        if cycle and int(qty0) >= 1 and int(qty) < 1:
            completed = self._finish_cycle(cycle, date)
        self.state.save()

        mmdd = date[5:].replace("-", "/")
        diff = qty - qty0
        lines = []
        if diff:
            lines.append(f"보유 {qty_str(qty0)} → {qty_str(qty)}주 ({'+' if diff > 0 else ''}{qty_str(diff)}주)")
        else:
            lines.append(f"보유 변화 없음 ({qty_str(qty)}주) — 체결이 없었거나 주문을 안 넣었어요")
        if int(qty) >= 1:
            if avg != avg0:
                lines.append(f"평단 {usd(avg0)} → {usd(avg)}")
            unit = _d(day.get("unit"))
            t_text = f" · T {t_value(qty, avg, unit)}/{self.cfg.params.splits}" if unit > 0 else ""
            lines.append(f"현재가 {usd(h.last_price)} · 평가손익 {pct(h.pl_rate)}{t_text}")
        if cycle:
            lines.append(f"사이클 #{cycle['id']} · {cycle.get('trading_days', 0)}거래일째")
        self.notifier.send(Message(f"📊 {self.symbol} 장 마감 결과 · {mmdd}", lines, "success" if diff else "info"))
        if completed:
            self.notifier.send(self._cycle_message(completed))
        self._publish("report")
        return "done"

    # --------------------------------------------------------------- messages
    def _placed_message(self, date: str, plan: Plan, rec: dict, cycle: dict) -> Message:
        status = rec["status"]
        head = {"dry_run": "🧪 [모의] ", "preview": "🔎 [미리보기] ", "alert": "🔔 "}.get(status, "📝 ")
        phase = PHASE_LABELS.get(plan.phase, plan.phase)
        title = f"{head}{self.symbol} {'오늘 넣을 주문' if status == 'alert' else '주문'} · {date[5:].replace('-', '/')} · {phase}"
        if plan.phase != "first":
            title += f" T{plan.t}"
        lines = []
        if plan.phase == "first":
            lines.append(f"사이클 #{cycle['id']} 시작 · 원금 {usd(cycle['seed'])} · 1회 {usd(plan.unit)}")
            lines.append(f"현재가 {usd(plan.last_price)}")
        else:
            pl = plan.last_price / plan.avg - 1 if plan.avg else ZERO
            lines.append(f"보유 {qty_str(plan.qty)}주 · 평단 {usd(plan.avg)} · 현재가 {usd(plan.last_price)} ({pct(pl)})")
            lines.append(
                f"T {plan.t}/{self.cfg.params.splits} · 별% {plan.star_pct:+.2f}% · 별지점 {usd(plan.star_price)} · 1회 {usd(plan.unit)}"
            )
        new_orders = [e for e in rec["orders"] if not e.get("replaced")]
        live = status in ("placed", "failed", "placing")
        for e in new_orders:
            mark = (" ✅" if e.get("order_id") else f" ❌ {e.get('error', '')}") if live else ""
            lines.append(f"{side_label(e['side'])} {leg_label(e['leg'])} {e['qty']}주 @ {usd(e['price'])}{mark}")
        if not new_orders:
            lines.append("낼 주문이 없습니다.")
        lines += [f"※ {n}" for n in plan.notes]
        lines.append(f"매수가능 {usd(rec['cash'])}")
        if status == "dry_run":
            lines.append("모의 실행이라 실제 주문은 넣지 않았습니다. (run.dry_run = false 로 실거래)")
        if status == "alert" and new_orders:
            lines.append("토스증권 앱에서 위 주문을 직접 넣으세요. LOC = 장마감 지정가, 지정가 = 당일 지정가")
        errors = sum(1 for e in new_orders if e.get("error"))
        level = "error" if errors and errors == len(new_orders) else "warn" if errors or plan.notes else "info"
        return Message(title, lines, level)

    def _report_message(self, date: str, day: dict, h, cycle: dict | None) -> Message:
        dry = day.get("status") == "dry_run"
        title = f"📊 {self.symbol} 체결 결과 · {date[5:].replace('-', '/')}" + (" (모의)" if dry else "")
        lines = ["모의 실행이라 체결 내역은 없습니다."] if dry else []
        filled_any = False
        for e in day.get("orders", []):
            if not e.get("order_id"):
                continue
            fq = _d(e.get("filled_qty"))
            label = f"{side_label(e['side'])} {leg_label(e['leg'])}"
            if fq > 0:
                filled_any = True
                lines.append(f"✅ {label} {qty_str(fq)}/{e['qty']}주 @ {usd(e.get('filled_avg'))}")
            elif not e.get("replaced"):
                lines.append(f"▫️ {label} 미체결")
        if h and int(h.qty) >= 1:
            unit = _d(day.get("unit"))
            t_text = f" · T {t_value(h.qty, h.avg, unit)}/{self.cfg.params.splits}" if unit > 0 else ""
            lines.append(f"보유 {qty_str(h.qty)}주 · 평단 {usd(h.avg)} · 현재가 {usd(h.last_price)}")
            lines.append(f"평가손익 {pct(h.pl_rate)}{t_text}")
        else:
            lines.append("보유 0주")
        if cycle:
            lines.append(f"사이클 #{cycle['id']} · {cycle.get('trading_days', 0)}거래일째")
        return Message(title, lines, "success" if filled_any else "info")

    def _cycle_message(self, done: dict) -> Message:
        if done.get("alert"):
            return Message(
                f"🎉 {self.symbol} 사이클 #{done['id']} 완료",
                [
                    "보유가 0주가 되어 사이클이 끝난 것으로 봅니다.",
                    f"이번 사이클 매수 원가(추정) {usd(done['bought'])} · {done.get('trading_days', 0)}거래일",
                    "실현손익은 토스증권 앱 거래내역에서 확인하세요.",
                    "다음 정규장부터 새 사이클 첫 매수를 안내합니다." if self.cfg.params.buy else "매수 중지 중이라 새 사이클을 사지 않습니다.",
                ],
                "success",
            )
        profit, seed = _d(done["profit"]), _d(done["seed"])
        lines = [
            f"매수 {usd(done['bought'])} · 매도 {usd(done['sold'])} · 비용 {usd(done['fees'])}",
            f"실현손익 {usd(profit)} (원금 대비 {pct(profit / seed if seed else 0)})",
            f"기간 {done['started']} ~ {done['ended']} · {done.get('trading_days', 0)}거래일",
            "다음 정규장부터 새 사이클을 시작합니다.",
        ]
        if done.get("adopted"):
            lines.insert(0, "※ 기존 보유분을 이어받은 사이클이라 이어받을 때의 평단 기준 손익입니다.")
        if done.get("closed_outside"):
            lines.insert(0, "※ 봇이 확인하지 못한 체결(수동 매도 등)로 끝나서 손익이 정확하지 않을 수 있습니다.")
        return Message(f"🎉 {self.symbol} 사이클 #{done['id']} 완료", lines, "success")

    def status(self) -> Message:
        h = self.toss.holding(self.symbol)
        price = self.toss.price(self.symbol)
        cash = self.toss.buying_power("USD")
        cycle = self.state.cycle
        lines = [f"계좌 {self.toss.account_seq} · {self.mode_label()}"]
        unit = _d(cycle["unit"]) if cycle else (self.cfg.capital_usd / self.cfg.params.splits).quantize(CENT, ROUND_FLOOR)
        if h and int(h.qty) >= 1:
            lines.append(f"보유 {qty_str(h.qty)}주 · 평단 {usd(h.avg)} · 평가손익 {pct(h.pl_rate)}")
            lines.append(f"T {t_value(h.qty, h.avg, unit)}/{self.cfg.params.splits} · 1회 매수금 {usd(unit)}")
        else:
            lines.append("보유 0주 — " + ("다음 정규장에 새 사이클 첫 매수" if self.cfg.params.buy else "매수 중지 중"))
        if not self.cfg.params.buy:
            lines.append("⏸ 매수 중지 (config.toml [strategy] buy = false)")
        lines.append(f"현재가 {usd(price)} · 매수가능 {usd(cash)}")
        if cycle:
            lines.append(
                f"사이클 #{cycle['id']} · 시작 {cycle['started']} · 원금 {usd(cycle['seed'])} · {cycle.get('trading_days', 0)}거래일째"
            )
        s = self.next_session()
        if s:
            lines.append(f"다음 정규장 {s.date}: {kst(s.start)}~{kst(s.end)} KST · 주문 {kst(self.order_time(s))}")
            day = self.state.days.get(s.date)
            if day:
                lines.append(f"해당일 상태: {day.get('status')}")
        if self.state.history:
            total = sum((_d(c["profit"]) for c in self.state.history), ZERO)
            lines.append(f"완료 사이클 {len(self.state.history)}개 · 누적 실현손익 {usd(total)}")
        return Message(f"ℹ️ {self.symbol} 무매봇 상태", lines)

    def mode_label(self) -> str:
        if self.cfg.run.alert_only:
            return "알림 전용(주문 안 함)"
        return "모의(DRY-RUN)" if self.cfg.run.dry_run else "실거래(LIVE)"

    def send_attrib(self) -> None:
        """마감 리포트 뒤 SOXL vs TECL 차이 원인(상위 10종목 기여도)을 알림."""
        if not self.attrib:
            return
        try:
            day, a, moves, source = self.attrib.fetch()
            attrib_save(self.cfg.run.state_dir / "attrib.json", attrib_record(day, a, moves, source))
            self.notifier.send(attrib_message(day, a, moves, source))
            self._publish("attrib")
        except Exception as e:  # 부가 알림이라 실패해도 봇은 계속
            log.warning("SOXL/TECL 차이 알림 실패: %s", e)

    # -------------------------------------------------------------- scheduler
    def tick(self) -> float:
        """할 일을 하고, 다음에 깨어날 때까지의 초를 돌려준다."""
        now = self.clock()
        run = self.cfg.run
        if self.state.reload_if_changed():
            log.info("다른 명령이 상태 파일을 바꿔서 다시 읽었습니다")
        for date in sorted(self.state.days):
            day = self.state.days[date]
            if day.get("status") == "placing":
                day["status"] = "placed"
                self.state.save()
                self.notifier.send(
                    Message(
                        f"⚠️ {self.symbol} 주문 도중 중단된 기록 · {date[5:].replace('-', '/')}",
                        ["이전 실행이 주문을 내던 중 멈췄습니다.", "토스증권 앱에서 주문이 중복/누락되지 않았는지 확인하세요."],
                        "warn",
                    )
                )
            if day.get("status") in ("placed", "dry_run", "alert") and not day.get("reported") and day.get("session_end"):
                if now >= self.report_due(_dt(day["session_end"])):
                    if self.report(date) == "pending":
                        return 300
                    self.send_attrib()

        s = self.next_session()
        if s is None:
            return 3600
        order_at, cutoff = self.order_time(s), self.cutoff_time(s)
        day = self.state.days.get(s.date)
        if day is None:
            if now < order_at:
                return (order_at - now).total_seconds()
            if now < cutoff:
                rec = self.place(s)
                if rec.get("status") == "failed":
                    return 600
                return max(60.0, (self.report_due(s.end) - now).total_seconds())
            self.state.days[s.date] = {"status": "missed", "session_end": s.end.isoformat()}
            self.state.save()
            self.notifier.send(
                Message(
                    f"⚠️ {self.symbol} 오늘 주문 시간을 놓쳤습니다 · {s.date[5:].replace('-', '/')}",
                    [f"정규장 마감 {run.order_cutoff_minutes}분 전 이후에 봇이 실행돼 주문을 내지 않았습니다."],
                    "warn",
                )
            )
            return max(60.0, (s.end - now).total_seconds() + 60)
        if day.get("status") == "failed" and day.get("attempt", 1) < 3 and now < cutoff:
            self.place(s, force=True)
            return 600
        if day.get("status") in ("placed", "dry_run", "alert") and not day.get("reported"):
            return max(30.0, (self.report_due(s.end) - now).total_seconds())
        return max(60.0, (s.end - now).total_seconds() + 60)

    def _publish(self, reason: str) -> None:
        if not self.dashboard:
            return
        try:
            self.dashboard.publish(self, reason)
        except Exception as e:  # 대시보드 실패가 매매를 멈추면 안 된다
            log.warning("대시보드 갱신 실패: %s", e)

    def _refresh_account(self) -> None:
        try:
            self.dashboard.refresh_account(self)
        except Exception as e:  # 대시보드 실패가 매매를 멈추면 안 된다
            log.warning("계좌 전체 갱신 실패: %s", e)

    def _beat(self) -> None:
        try:
            self.dashboard.beat(self)
        except Exception as e:  # 살아있음 표시 실패가 매매를 멈추면 안 된다
            log.warning("살아있음 갱신 실패: %s", e)

    def _notify_error(self, err: Exception) -> None:
        key = re.sub(r" \(requestId=[^)]*\)", "", str(err))[:200]  # 같은 장애는 requestId만 달라도 한 번만 알림
        now = self.clock()
        self.last_error, self.last_error_at = key, now.isoformat()
        last = self._error_sent.get(key)
        if last and now - last < timedelta(hours=1):
            return
        self._error_sent[key] = now
        self.notifier.send(Message(f"🚨 {self.symbol} 무매봇 오류", [key, "5분 뒤 다시 시도합니다."], "error"))
        self._publish("error")

    def run_forever(self, *, quiet: bool = False) -> None:
        p = self.cfg.params
        mode = self.mode_label()
        msg = Message(
            f"🤖 {self.symbol} 무매봇 시작 · {mode}",
            [f"원금 {usd(self.cfg.capital_usd)} · {p.splits}분할 · 목표 {p.target_pct}% · 별% {p.base}-{p.slope:.3g}T"],
        )
        if quiet:
            log.info(msg.title)
        else:
            self.notifier.send(msg)
        self._publish("start")
        try:
            while True:
                keep_awake(True)
                try:
                    wait = self.tick()
                    self.last_error = self.last_error_at = None
                    if self.dashboard and self.dashboard.due(self.clock()):
                        self._publish("heartbeat")
                    elif self.dashboard and self.dashboard.account_due(self.clock()):
                        self._refresh_account()
                except Exception as e:  # 네트워크/API 오류로 봇이 죽지 않게
                    log.exception("tick 실패")
                    self._notify_error(e)
                    wait = 300
                finally:
                    keep_awake(False)
                if self.dashboard and self.dashboard.alive_due(self.clock()):  # 틱이 실패했어도 프로세스는 살아있다
                    self._beat()
                if self.dashboard and self.dashboard.account_minutes > 0:  # 계좌 전체 확인 간격보다 오래 자지 않음
                    wait = min(wait, self.dashboard.account_minutes * 60)
                if self.dashboard and self.dashboard.alive_minutes > 0:
                    wait = min(wait, self.dashboard.alive_minutes * 60)
                wait = min(max(wait, 30.0), 1800.0)
                log.info("다음 확인까지 %.0f초 대기", wait)
                self.sleep(wait)
        except KeyboardInterrupt:
            log.info("사용자 중지")
            self.notifier.send(Message(f"🛑 {self.symbol} 무매봇 종료", ["사용자가 봇을 멈췄습니다."], "warn"))
