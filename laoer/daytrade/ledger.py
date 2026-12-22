"""단타 장부 — 실현 손익·거래 기록·자동 정지/재개. `live` 와 `paper` 두 장부가 한 파일을 나눠 쓴다."""

from __future__ import annotations

import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Callable
from laoer.fsutil import replace_file


def _usd(x: Decimal) -> str:
    return f"${x:,.2f}"


def available_cash(equity: Decimal, buying_power: Decimal, tecl_budget_left: Decimal,
                   tecl_open_buy_amount: Decimal, paper: bool) -> Decimal:
    """진입에 쓸 현금. 모의는 장부 equity, 실거래는 토스 매수가능에서 TECL 예비분(걸린 주문 제외)을 뺀다."""
    if paper:
        return max(Decimal(0), equity)
    reserve = max(Decimal(0), tecl_budget_left - tecl_open_buy_amount)
    return max(Decimal(0), min(equity, buying_power - reserve))


class Ledger:
    def __init__(self, path: Path, budget: Decimal, paper: bool, *,
                 stop_equity_pct: int = 80, pause_days: int = 5, full_cash: bool = False):
        self.path = Path(path)
        self.budget = Decimal(budget)
        self.key = "paper" if paper else "live"
        self.stop_equity_pct = stop_equity_pct
        self.pause_days = pause_days
        self.full_cash = full_cash  # 갭 규칙만 + 위험 한도 끔: 절반 한도가 적용 안 됨 (알림 문구용)
        self.realized = Decimal(0)
        self.trades: list[dict] = []
        self.mode = "active"
        self.paused_until: str | None = None
        self.params: dict = {}
        self.params_prev: dict | None = None
        self.params_prev_week: str | None = None
        self.half_start_equity: Decimal | None = None
        self._load()

    @property
    def stop_line(self) -> Decimal:
        return self.budget * self.stop_equity_pct / 100

    def _read_all(self) -> dict:
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {}

    def _load(self) -> None:
        d = self._read_all().get(self.key)
        if not d:
            return
        self.realized = Decimal(d.get("realized", "0"))
        self.trades = d.get("trades", [])
        self.mode = d.get("mode", "active")
        self.paused_until = d.get("paused_until")
        self.params = d.get("params", {})
        self.params_prev = d.get("params_prev")
        self.params_prev_week = d.get("params_prev_week")
        h = d.get("half_start_equity")
        self.half_start_equity = Decimal(h) if h is not None else None

    def save(self) -> None:
        data = self._read_all()  # 다른 장부 키를 보존
        data[self.key] = {
            "realized": str(self.realized),
            "trades": self.trades,
            "mode": self.mode,
            "paused_until": self.paused_until,
            "params": self.params,
            "params_prev": self.params_prev,
            "params_prev_week": self.params_prev_week,
            "half_start_equity": None if self.half_start_equity is None else str(self.half_start_equity),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_file(tmp, self.path)

    def equity(self) -> Decimal:
        return self.budget + self.realized

    def record_exit(self, trade: dict, pnl: Decimal) -> list[str]:
        self.realized += Decimal(pnl)
        self.trades.append({**trade, "pnl": str(pnl)})
        notes: list[str] = []
        eq, line = self.equity(), self.stop_line
        if self.mode == "active" and eq < line:
            self.mode = "paused"
            self.paused_until = trade.get("date") or date.today().isoformat()  # 이 날짜부터 거래일을 센다
            notes.append(f"[단타] 장부 {_usd(eq)} — 정지선 {_usd(line)} 아래라 {self.pause_days}거래일 쉽니다")
        elif self.mode == "half" and eq >= line:
            self.mode = "active"
            self.half_start_equity = None
            notes.append(f"[단타] 장부 회복 {_usd(eq)} — {'정상 상태' if self.full_cash else '원래 한도'}로 복귀")
        elif self.mode == "half" and self.half_start_equity is not None \
                and eq < self.half_start_equity - self.budget * 5 / 100:
            floor = self.half_start_equity - self.budget * 5 / 100
            self.mode = "paused"
            self.paused_until = trade.get("date") or date.today().isoformat()
            self.half_start_equity = None
            notes.append(f"[단타] 재개 뒤 장부 {_usd(eq)} — 재개 시점보다 5% 넘게 빠져({_usd(floor)} 아래) "
                         f"{self.pause_days}거래일 다시 쉽니다")
        self.save()
        return notes

    def on_new_session(self, date: str, trading_days_since: Callable[[str], int]) -> list[str]:
        if self.mode != "paused":
            return []
        if trading_days_since(self.paused_until or date) < self.pause_days:
            return []
        self.mode = "half"
        self.paused_until = None
        self.half_start_equity = self.equity()
        self.save()
        how = "재개, 갭 거래는 장부 현금 전부로 삽니다" if self.full_cash else "1회 손실 한도 절반($25)으로 재개"
        return [f"[단타] 쉬는 기간 끝 — {how} "
                f"(장부 {_usd(self.equity())}, 정지선 {_usd(self.stop_line)})"]

    def loss_limit(self, base: Decimal) -> Decimal:
        return base / 2 if self.mode == "half" else base

    def can_enter(self) -> bool:
        return self.mode != "paused"
