"""1주 실주문 시험. 사용자가 직접 test-live-order.cmd 로 돌린다.

1주 매수 → 봇과 같은 OCO(목표 +5%·손절 -5%) → 사용자가 토스 앱에서 볼 때까지 대기 → 조건주문 취소 → 시장가 매도.
봇 장부·엔진 상태 파일은 읽지도 쓰지도 않는다.
"""
from __future__ import annotations

import signal
import sys
import time
from datetime import datetime, time as dtime, timezone
from decimal import Decimal
from pathlib import Path

from .broker import DtBroker, _tick_down
from .skill import to_ny

SYMBOL = "F"  # 포드: 1주 약 $12, 거래 많음


def run(toss, symbol: str, tecl: str, clock, sleep=time.sleep, ask=input, say=print) -> int:
    """0 = 전부 정상, 1 = 시작 안 함(주문 없음), 2 = 문제 있음."""
    now = to_ny(clock())
    if symbol.upper() == tecl.upper():
        say(f"{tecl} 로는 시험하지 않습니다.")
        return 1
    if now.weekday() >= 5 or not dtime(9, 31) <= now.time() < dtime(15, 45):
        say(f"정규장(한국 23:31~05:45)에만 돌립니다. 지금 뉴욕 {now:%H:%M}. 주문 없음.")
        return 1
    if toss.holding(symbol) or toss.open_orders(symbol) or toss.open_conditionals(symbol):
        say(f"계좌에 {symbol} 보유·미체결·조건주문이 이미 있어 시작하지 않습니다. 주문 없음.")
        return 1
    price = toss.price(symbol)
    limit = _tick_down(price * Decimal("1.01"))
    if ask(f"실제 돈입니다. {symbol} 1주를 최대 ${limit} 에 삽니다. 시작하려면 y: ").strip().lower() != "y":
        say("취소했습니다. 주문 없음.")
        return 1

    b = DtBroker(toss, clock, sleep)
    n = int(f"9{now:%H%M%S}")  # 봇의 주문 ID(n=1..3)와 겹치지 않게
    try:
        pos = b.enter(symbol, 1, limit, 30, str(now.date()), n)
    except Exception as err:
        say(f"[!] 매수 결과를 확인하지 못했습니다: {err}\n    토스 앱에서 {symbol} 주문·보유를 확인하세요.")
        return 2
    if pos is None:
        say("30초 안에 안 사져서 취소했습니다. 다시 돌려 보세요.")
        return 1
    say(f"1) 매수 체결: ${pos.entry}  주문번호 {pos.entry_order_id}")
    pos.stop, pos.target = _tick_down(pos.entry * Decimal("0.95")), _tick_down(pos.entry * Decimal("1.05"))
    pos.flat_by = now.replace(hour=15, minute=55, second=0, microsecond=0).isoformat()

    ok = False
    try:
        try:
            pos = b.arm_target(pos)
        except Exception as err:
            say(f"[!] 조건주문 접수 응답 오류: {err}")
            pos.oco_id = b.find_oco(pos)
        if not pos.oco_id:
            say("[!] 손절·목표 조건주문이 걸리지 않았습니다. 바로 팝니다.")
        else:
            d = toss.get_conditional(pos.oco_id)
            say(f"2) 조건주문 접수: {pos.oco_id}  상태 {d.get('status')}  만료일 {d.get('expireDate')}")
            say(f"   손절 ${pos.stop} / 목표 ${pos.target}  · 지금 매도가능 {toss.sellable_quantity(symbol)}주")
            ok = ask("\n3) 토스 앱 > 조건주문에 보이는지 확인하세요. 이 창은 닫지 마세요.\n"
                     "   보이면 y, 안 보이면 n 을 치고 Enter (어느 쪽이든 취소하고 팝니다): ").strip().lower() == "y"
    except BaseException as err:  # Ctrl+C 포함: 산 1주는 팔고 끝낸다
        say(f"[!] 중단: {type(err).__name__} {err}")
        ok = False
    finally:
        try:
            out = b.flatten(pos, "test")
            say(f"4) 조건주문 취소 + 시장가 매도 완료: ${out}  (손익 ${out - pos.entry:+.2f}, 수수료 ${pos.fees})")
        except Exception as err:
            ok = False
            say(f"[!!] 취소 또는 매도 실패: {err}\n     토스 앱에서 {symbol} 조건주문을 취소하고 1주를 직접 파세요.")

    try:
        left = [name for name, v in (("보유", toss.holding(symbol)), ("미체결 주문", toss.open_orders(symbol)),
                                     ("조건주문", toss.open_conditionals(symbol))) if v]
    except Exception as err:
        left = [f"확인 실패 ({err})"]
    if left:
        say(f"[!!] 계좌에 {symbol} 가 남아 있습니다: {', '.join(left)}. 토스 앱에서 확인하세요.")
    if ok and not left:
        say("\n결과: 정상. 실전 전환은 아직 하지 않았습니다.")
        return 0
    say("\n결과: 문제 있음. 실전으로 바꾸지 마세요.")
    return 2


def main() -> int:
    from laoer.__main__ import toss_token_path
    from laoer.config import load_config
    from laoer.toss import TossClient

    signal.signal(signal.SIGINT, signal.SIG_IGN)  # 매수·매도 도중 Ctrl+C 로 끊기면 주문이 주인 없이 남는다
    cfg = load_config(Path("config.toml"))
    toss = TossClient(cfg.toss.client_id, cfg.toss.client_secret, base_url=cfg.toss.base_url,
                      token_path=toss_token_path(cfg), account_seq=cfg.toss.account_seq)
    return run(toss, SYMBOL, cfg.symbol, lambda: datetime.now(timezone.utc))


if __name__ == "__main__":
    sys.exit(main())
