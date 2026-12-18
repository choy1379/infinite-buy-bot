"""1주 실주문 시험 무인 실행 + 모두 정상이면 미장 단타만 실전 전환. 사용자가 schedule-live-test.cmd 로 1회 예약한다.

`pyw -3 -m laoer.daytrade.livetest_auto 2026-12-17` — 인자는 돌아도 되는 미국 거래일. 저장소 폴더에서 실행.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from laoer.bot import parse_sessions
from laoer.notify import Message

from .broker import DtBroker, Position, _fees, _fill, _legs, _tick_down
from .livetest import SYMBOL
from .skill import to_ny
from laoer.fsutil import replace_file

log = logging.getLogger("laoer.livetest")
TASK = "tecl-live-test"
KST = timezone(timedelta(hours=9))


class Stop(Exception):
    """이 사유로 멈춘다 (실전 전환 안 함)."""


def _until(fn, sleep, tries=6, wait=3):
    for i in range(tries):
        if fn():
            return True
        if i + 1 < tries:
            sleep(wait)
    return False


def _market_buy(b: DtBroker, symbol: str, cid: str) -> Position:
    toss = b.toss
    oid = toss.place_order(symbol=symbol, side="BUY", tif="DAY", qty=1, price=None, client_order_id=cid, order_type="MARKET")
    log.info("매수 접수 %s", oid)
    od = {}

    def done():
        nonlocal od
        od = toss.get_order(oid)
        return _fill(od)[0] >= 1

    if not _until(done, b.sleep, tries=10):
        od = b._cancel_and_settle(oid)
    filled, amount = _fill(od)
    if filled != 1:
        raise Stop(f"매수가 체결되지 않음 (상태 {od.get('status')})")
    log.info("1) 매수 체결 $%s", amount)
    return Position(symbol, 1, amount, Decimal(0), Decimal(0), None, b.clock().isoformat(), oid, fees=_fees(od))


def trade(toss, clock, sleep, symbol: str, budget: Decimal) -> None:
    """1주 시험 한 번. 전부 정상이면 그냥 돌아오고, 아니면 Stop. 산 1주는 어느 경우든 판다."""
    bp = toss.buying_power("USD")
    if bp < budget:
        raise Stop(f"잔고 부족 (달러 ${bp} < 예산 ${budget})")
    if toss.holding(symbol) or toss.open_orders(symbol) or toss.open_conditionals(symbol):
        raise Stop(f"계좌에 {symbol} 보유·미체결·조건주문이 이미 있음 (주문 안 함)")

    b = DtBroker(toss, clock, sleep)
    now = to_ny(clock())
    b_date, n = str(now.date()), int(f"9{now:%H%M%S}")
    pos = None
    problems: list[str] = []
    try:
        pos = _market_buy(b, symbol, f"dt-test-{now:%Y%m%d-%H%M%S}-buy")
        pos.date, pos.n = b_date, n
        pos.stop, pos.target = _tick_down(pos.entry * Decimal("0.95")), _tick_down(pos.entry * Decimal("1.05"))
        pos.flat_by = now.replace(hour=15, minute=55, second=0, microsecond=0).isoformat()
        try:
            pos = b.arm_target(pos)
        except Exception as err:
            pos.oco_id = b.find_oco(pos)
            raise Stop(f"조건주문 접수 오류: {err}") from err
        if not pos.oco_id:
            raise Stop("토스가 조건주문(OCO)을 거절함")

        def armed():
            for d in toss.open_conditionals(symbol):
                if str(d.get("conditionalOrderId")) == pos.oco_id:
                    legs = [leg.get("status") for leg in _legs(d)]
                    log.info("2) 조건주문 %s 조회됨: 상태 %s, 다리 %s, 만료 %s", pos.oco_id, d.get("status"), legs, d.get("expireDate"))
                    return legs == ["WATCHING", "WATCHING"]
            return False

        if not _until(armed, sleep):
            raise Stop("조건주문이 조회에서 감시 중(WATCHING)으로 확인되지 않음")
    except Stop as err:
        problems.append(str(err))
    except Exception as err:  # 토큰·네트워크 등
        problems.append(f"{type(err).__name__}: {err}")

    if pos is None:  # 매수 응답을 잃었을 수 있다: 시작 전 보유 0 을 확인했으므로 있으면 이 시험이 산 것
        for attempt in range(8):
            try:
                for o in toss.open_orders(symbol):
                    if str(o.get("side") or "").upper() == "BUY":
                        b._cancel_and_settle(str(o["orderId"]))
                h = toss.holding(symbol)
            except Exception as err:
                log.warning("매수 뒤 계좌 확인 %s번째 실패: %s", attempt + 1, err)
                sleep(15)
                continue
            if h and int(h.qty) == 1:
                pos = Position(symbol, 1, Decimal(0), Decimal(0), Decimal(0), None, clock().isoformat(), None, n, date=b_date)
            break
        else:
            problems.append(f"매수 뒤 계좌를 확인하지 못함 — 토스 앱에서 {symbol} 1주가 있으면 파세요")

    if pos is not None:
        sell_err = None
        for attempt in range(4):  # 조건주문 취소 직후엔 매도가능 수량이 늦게 풀릴 수 있다
            try:
                if not pos.oco_id:  # 응답을 잃은 조건주문: 시작 전 0건을 확인했으므로 이 종목 것은 이 시험 것
                    for d in toss.open_conditionals(symbol):
                        toss.cancel_conditional(str(d["conditionalOrderId"]))
                out = b.flatten(pos, "test")
                log.info("3) 조건주문 취소 + 시장가 매도 체결 $%s (수수료 $%s)", out, pos.fees)
                sell_err = None
                break
            except Exception as err:
                sell_err = err
                log.warning("취소·매도 %s번째 실패: %s", attempt + 1, err)
                sleep(8)
        if sell_err is not None:
            problems.append(f"취소 또는 매도 실패: {sell_err}")

    def clean(what, fn):
        try:
            if not _until(lambda: not fn(), sleep):
                problems.append(f"{symbol} {what} 남아 있음 — 토스 앱에서 확인하세요")
        except Exception as err:
            problems.append(f"{symbol} {what} 확인 실패: {err}")

    clean("조건주문", lambda: toss.open_conditionals(symbol))
    clean("미체결 주문", lambda: toss.open_orders(symbol))
    clean("보유", lambda: toss.holding(symbol))
    if problems:
        raise Stop(" / ".join(problems))
    log.info("4) 조건주문 없음, 미체결 없음, 보유 없음 확인")


def set_dry_run(path: Path, value: bool) -> None:
    """[daytrade] 섹션의 dry_run 한 줄만 바꾼다. 결과를 파싱해 확인한 뒤에 쓴다."""
    s = path.read_bytes().decode("utf-8")
    m = re.search(r"(?ms)^\[daytrade\][^\n]*\n.*?(?=^\[|\Z)", s)
    if not m:
        raise Stop("config.toml 에 [daytrade] 가 없음")
    word = "true" if value else "false"
    sec, n = re.subn(r"(?m)^(\s*dry_run\s*=\s*)(?:true|false)\b", rf"\g<1>{word}", m[0])
    new = s[:m.start()] + sec + s[m.end():]
    before, after = tomllib.loads(s), tomllib.loads(new)
    before["daytrade"]["dry_run"] = value
    if n != 1 or before != after:
        raise Stop("config.toml 의 dry_run 을 안전하게 바꾸지 못함")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(new.encode("utf-8"))
    replace_file(tmp, path)


def state_problem(state_dir: Path) -> str | None:
    p = state_dir / "daytrade_engine.json"
    if not p.exists():
        return None
    for key, st in json.loads(p.read_text(encoding="utf-8")).items():
        if any(st.get(k) for k in ("positions", "position", "entry_watch", "pending_entry", "orphans")):
            return f"단타 {key} 상태에 포지션이나 확인 중인 주문이 있음"
    return None


def restart_daytrade(root: Path) -> None:
    for name in ("stop-daytrade.cmd", "start-daytrade.cmd"):
        subprocess.run(["cmd", "/c", str(root / name)], cwd=root, timeout=120, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def switch_live(config: Path, state_dir: Path, restart, sleep) -> None:
    """dry_run 을 끄고 재시작, 실거래 시작 줄을 확인. 확인 못 하면 모의로 되돌린다."""
    problem = state_problem(state_dir)
    if problem:
        raise Stop(problem)
    shutil.copy2(config, state_dir / "config.toml.bak-livetest")
    logfile = state_dir / "daytrade.log"
    offset = logfile.stat().st_size if logfile.exists() else 0
    set_dry_run(config, False)

    def started():
        if not logfile.exists():
            return False
        data = logfile.read_bytes()
        return "시작 · 실거래".encode() in (data[offset:] if len(data) >= offset else data)

    try:
        restart()
        if not _until(started, sleep, tries=20):
            raise Stop("재시작 후 '시작 · 실거래' 가 확인되지 않음")
    except Exception as err:
        set_dry_run(config, True)
        try:
            restart()
        except Exception as again:
            raise Stop(f"{err} / 모의로 되돌렸지만 봇 재시작 실패({again}) — start-daytrade.cmd 를 눌러 주세요") from err
        raise Stop(f"{err} — 모의로 되돌림") from err


def auto(cfg, toss, notifier, root: Path, day: str, clock, sleep, restart) -> bool:
    state_dir = Path(cfg.run.state_dir)
    switched = False
    try:
        if cfg.daytrade is None or not cfg.daytrade.enabled or not cfg.daytrade.dry_run:
            raise Stop("미장 단타가 모의 상태가 아님 (주문 안 함)")
        if SYMBOL.upper() == cfg.symbol.upper():
            raise Stop("시험 종목이 TECL 봇 종목과 같음 (주문 안 함)")
        now = clock()
        s = next((s for s in parse_sessions(toss.market_calendar_us()) if s.date == day), None)
        if s is None or not s.start <= now < s.start + timedelta(minutes=13) or str(to_ny(now).date()) != day:
            raise Stop(f"{day} 정규장 시작 직후가 아님 (휴장이거나 예약 시각을 놓침, 주문 안 함)")
        problem = state_problem(state_dir)
        if problem:
            raise Stop(f"{problem} (주문 안 함)")
        trade(toss, clock, sleep, SYMBOL, cfg.daytrade.budget_usd)
        switch_live(root / "config.toml", state_dir, restart, sleep)
        switched = True
        text = "1주 시험 정상 (매수·손절목표 조건주문·취소·매도) → 미장 단타 실전 전환 완료"
    except Exception as err:  # noqa: BLE001
        log.exception("1주 시험 중단")
        text = f"1주 시험 중단, 실전 전환 안 함: {err}"
    when = clock().astimezone(KST)
    text = f"{when:%m/%d %H:%M} {text}"
    log.info(text)
    try:
        out = state_dir / "daytrade" / "livetest.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"at": when.isoformat(timespec="seconds"), "switched": switched, "text": text},
                                  ensure_ascii=False), encoding="utf-8")
    except OSError:
        log.exception("결과 파일 저장 실패")
    try:
        notifier.send(Message(f"[단타] {text}", [], "success" if switched else "error"))
    except Exception:  # noqa: BLE001
        log.exception("알림 실패")
    return switched


def main(argv: list[str]) -> int:
    # 먼저 예약을 지운다: 뒤에서 무엇이 실패해도 두 번 돌지 않게 (돌고 있는 실행은 끊기지 않는다)
    subprocess.run(["schtasks", "/delete", "/tn", TASK, "/f"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    from laoer.__main__ import build_notifier, toss_token_path
    from laoer.config import load_config
    from laoer.toss import TossClient

    root = Path(__file__).resolve().parents[2]
    os.chdir(root)
    cfg = load_config(root / "config.toml")
    handler = logging.FileHandler(Path(cfg.run.state_dir) / "livetest.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    toss = TossClient(cfg.toss.client_id, cfg.toss.client_secret, base_url=cfg.toss.base_url,
                      token_path=toss_token_path(cfg), account_seq=cfg.toss.account_seq)
    ok = auto(cfg, toss, build_notifier(cfg), root, argv[0], lambda: datetime.now(timezone.utc), time.sleep,
              lambda: restart_daytrade(root))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
