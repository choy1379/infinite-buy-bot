"""올해 해외주식 양도소득세 대략치.

토스 Open API 에는 양도세 조회가 없어서, 올해 1월부터의 종료 주문(체결)으로 직접 근사한다.
  원화 손익 = (매도가 × 매도일 환율) - (산 가격 × 산 날 환율)   (수수료·세금은 필요경비로 뺌)
  양도세   = (올해 합계 - 기본공제 250만원) × 22%   (지방소득세 포함)
취득가는 선입선출(먼저 산 것부터 판 것으로 봄)로 계산한다. 올해 이전에 산 물량을 판 건 평단을 몰라서 빼고, 몇 건인지 따로 알려준다.
신고용이 아니라 감을 잡는 용도다 (정확한 값은 증권사 앱의 양도세 조회로 확인).
아직 안 판 물량의 원화 취득가(매수일 환율)도 남겨서, 대시보드가 지금 환율로 보유 종목의 원화 실손익(환차손 포함)을 보여준다.
  python -m laoer tax   -> 지금 다시 계산해서 보여줌
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .realized import KST, _kst_date, _normalize_fill
from laoer.fsutil import replace_file

log = logging.getLogger(__name__)

DEDUCTION = Decimal(2_500_000)
RATE = Decimal("0.22")
WON = Decimal("1")
STEP_DAYS = 15  # 한 번에 조회하는 구간 (길게 받으면 서버가 앞부분만 준다)
MAX_AGE = timedelta(hours=6)
ORDER_GAP = 0.5  # 구간 사이 쉼(초): 주문 조회 한도(초당 5회)는 매매 봇의 체결 확인과 같이 쓴다


class TaxLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data: dict = {"fx": {}, "result": None, "at": None}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_file(tmp, self.path)

    @property
    def fx(self) -> dict:
        return self.data.setdefault("fx", {})

    def stale(self, now: datetime) -> bool:
        at = self.data.get("at")
        if not at or not self.data.get("result") or self.data["result"].get("sellsBasis") != "avg":  # 예전 형식이면 바로 다시 계산
            return True
        return now - datetime.fromisoformat(at) >= MAX_AGE


def year_orders(toss, now: datetime) -> list[dict]:
    """올해 1월 1일부터 지금까지의 종료 주문을 구간별로 모은다 (주문번호로 중복 제거)."""
    today = now.astimezone(KST).date()
    floor = date(today.year, 1, 1)
    seen: dict[str, dict] = {}
    end = today
    while end >= floor:
        begin = max(end - timedelta(days=STEP_DAYS - 1), floor)
        for o in toss.closed_orders(start=begin.isoformat(), end=end.isoformat()):
            seen[str(o.get("orderId"))] = o
        end = begin - timedelta(days=1)
        if end >= floor:
            time.sleep(ORDER_GAP)
    return list(seen.values())


def compute(orders: list[dict], fx_of) -> dict:
    """체결 주문 → 올해 원화 손익과 예상 양도세. fx_of(filledAt) 는 그 시각의 원/달러 환율."""
    fills, listed = [], []
    for o in orders:
        for side in ("BUY", "SELL"):
            f = _normalize_fill(o, side)
            if f:  # 대시보드 '날짜별 주문'에서 종목별로 보여 줄 체결 목록 (원화 종목 포함)
                listed.append({"symbol": f["symbol"], "side": side, "qty": str(f["qty"]), "price": str(f["price"]), "currency": f["currency"], "at": f["filledAt"]})
            if f and f["currency"] != "KRW":
                f["side"] = side
                fills.append(f)
    fills.sort(key=lambda f: f["filledAt"] or "")
    lots: dict[str, deque] = {}  # 종목 -> 산 순서대로 [남은 수량, 주당 원화 취득가] (선입선출)
    avg: dict[str, list] = {}  # 종목 -> [보유 수량, 달러 원가 합, 원화 원가 합] (토스 앱 실현손익과 같은 평균단가 방식)
    by_symbol: dict[str, Decimal] = {}
    sells = []  # 대시보드 '실현 손익' 월별·종목별 보기용 매도 1건씩 (평균단가, 양도세 합계는 선입선출)
    unknown: dict[str, int] = {}
    total = Decimal(0)
    for f in fills:
        fx = fx_of(f["filledAt"])
        q = lots.setdefault(f["symbol"], deque())
        if f["side"] == "BUY":
            usd = f["qty"] * f["price"] + f["commission"]
            q.append([f["qty"], usd * fx / f["qty"], usd / f["qty"]])
            a = avg.setdefault(f["symbol"], [Decimal(0)] * 3)
            a[0], a[1], a[2] = a[0] + f["qty"], a[1] + usd, a[2] + usd * fx
            continue
        if sum((lot[0] for lot in q), Decimal(0)) < f["qty"]:  # 올해 이전에 산 물량이 섞여 있어 취득가를 알 수 없다
            unknown[f["symbol"]] = unknown.get(f["symbol"], 0) + 1
            q.clear()
            avg.pop(f["symbol"], None)
            continue
        cost, need = Decimal(0), f["qty"]
        while need > 0:
            lot = q[0]
            take = min(lot[0], need)
            cost += take * lot[1]
            lot[0] -= take
            need -= take
            if lot[0] == 0:
                q.popleft()
        gain = (f["qty"] * f["price"] - f["commission"] - f["tax"]) * fx - cost
        by_symbol[f["symbol"]] = by_symbol.get(f["symbol"], Decimal(0)) + gain
        a = avg[f["symbol"]]
        share = f["qty"] / a[0]
        avg_usd, avg_krw = a[1] * share, a[2] * share
        a[0], a[1], a[2] = a[0] - f["qty"], a[1] - avg_usd, a[2] - avg_krw
        net = f["qty"] * f["price"] - f["commission"] - f["tax"]
        sells.append({"symbol": f["symbol"], "date": _kst_date(f["filledAt"]), "plUsd": str((net - avg_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                      "costUsd": str(avg_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)), "plKrw": str((net * fx - avg_krw).quantize(WON, rounding=ROUND_HALF_UP)),
                      "costKrw": str(avg_krw.quantize(WON, rounding=ROUND_HALF_UP))})
        total += gain
    taxable = max(Decimal(0), total - DEDUCTION)
    open_ = {}  # 아직 안 판 물량의 원화·달러 취득가 (보유 종목 원화 실손익 계산용)
    for sym, q in sorted(lots.items()):
        n = sum((lot[0] for lot in q), Decimal(0))
        if n > 0:
            open_[sym] = {
                "qty": str(n),
                "costKrw": str(sum((lot[0] * lot[1] for lot in q), Decimal(0)).quantize(WON, rounding=ROUND_HALF_UP)),
                "costUsd": str(sum((lot[0] * lot[2] for lot in q), Decimal(0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            }
    return {
        "year": datetime.now(KST).year,
        "gainKrw": str(total.quantize(WON, rounding=ROUND_HALF_UP)),
        "deductionKrw": str(DEDUCTION),
        "taxableKrw": str(taxable.quantize(WON, rounding=ROUND_HALF_UP)),
        "taxKrw": str((taxable * RATE).quantize(WON, rounding=ROUND_HALF_UP)),
        "bySymbol": {s: str(v.quantize(WON, rounding=ROUND_HALF_UP)) for s, v in sorted(by_symbol.items())},
        "unknown": unknown,
        "open": open_,
        "sells": sells,
        "sellsBasis": "avg",
        "fills": sorted(listed, key=lambda f: f["at"] or ""),
    }


def refresh(toss, tlog: TaxLog, now: datetime | None = None) -> dict:
    """주문을 다시 받아 계산하고 저장한다. 환율은 날짜별로 한 번만 조회해 파일에 남긴다."""
    now = now or datetime.now(KST)

    def fx_of(iso: str) -> Decimal:
        day = _kst_date(iso)
        if day not in tlog.fx:
            tlog.fx[day] = str(toss.exchange_rate(iso))
        return Decimal(tlog.fx[day])

    result = compute(year_orders(toss, now), fx_of)
    result["year"] = now.astimezone(KST).year
    tlog.data["result"] = result
    tlog.data["at"] = now.astimezone(KST).isoformat()
    tlog.save()
    return result


_lock = threading.Lock()


def sync_view(bot) -> dict | None:
    """대시보드 갱신 때 호출: 저장된 계산을 돌려주고, 오래됐으면 뒤에서 다시 계산한다 (환율 조회가 많아 대시보드를 붙잡지 않으려고)."""
    try:
        tlog = TaxLog(bot.cfg.run.state_dir / "tax.json")
    except Exception as e:
        log.warning("양도세 기록 파일을 못 읽었습니다: %s", e)
        return None
    now = datetime.now(KST)
    if tlog.stale(now) and _lock.acquire(blocking=False):

        def work():
            try:
                refresh(bot.toss, tlog, now)
            except Exception as e:
                log.warning("양도세 계산 실패: %s", e)
            finally:
                _lock.release()

        threading.Thread(target=work, daemon=True, name="tax-refresh").start()
    result = tlog.data.get("result")
    return {**result, "at": tlog.data.get("at")} if result else None
