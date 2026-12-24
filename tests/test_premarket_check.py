import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock
from zoneinfo import ZoneInfo

from tools import premarket_check as p

KST = ZoneInfo("Asia/Seoul")


def at(y, mo, d, h, mi, tz):
    return datetime(y, mo, d, h, mi, tzinfo=ZoneInfo(tz))


def pids(tmp, alive):
    """tmp/state 에 pid 파일을 만들고, alive 에 든 이름만 살아 있는 프로세스 표를 돌려줌."""
    state = tmp / "state"
    procs = {}
    cmds = {"bot.pid": "py -m laoer run --quiet", "daytrade.pid": "py -m laoer daytrade", "krtrade.pid": "py -m laoer krtrade",
            "../state-paper/retest/daytrade.pid": r"py -m laoer -c paper-lab\retest.toml daytrade",
            "../state-paper/lasthour/daytrade.pid": r"py -m laoer -c paper-lab\lasthour.toml daytrade",
            "../state-paper/gaptqqq/daytrade.pid": r"py -m laoer -c paper-lab\gaptqqq.toml daytrade",
            "../state-paper/regime/daytrade.pid": r"py -m laoer -c paper-lab\regime.toml daytrade",
            "../state-paper/gaporb/daytrade.pid": r"py -m laoer -c paper-lab\gaporb.toml daytrade",
            "../state-paper/krlev/krtrade.pid": r"py -m laoer -c paper-lab\krlev.toml krtrade",
            "../state-paper/krgap1/krtrade.pid": r"py -m laoer -c paper-lab\krgap1.toml krtrade",
            "../state-paper/krsurge/krtrade.pid": r"py -m laoer -c paper-lab\krsurge.toml krtrade"}
    for i, (name, pidfile, _, _) in enumerate(p.BOTS, 100):
        f = state / pidfile
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(str(i))
        if name in alive:
            procs[i] = cmds[pidfile]
    return state, procs


def cfg(**over):
    us = dict(p.EXPECT["us"], budget_usd=Decimal("7200"))
    kr = dict(p.EXPECT["kr"])
    us.update(over.get("us", {}))
    kr.update(over.get("kr", {}))
    return NS(params=NS(buy=over.get("buy", False)), daytrade=NS(**us), krtrade=NS(**kr), daytrade_error=None, krtrade_error=None)


class FakeToss:
    def __init__(self, today, fail=False):
        self.today, self.fail = today, fail

    def market_calendar_us(self):
        reg = {"startTime": "2026-12-22T09:30:00-05:00", "endTime": "2026-12-22T16:00:00-05:00"}
        return {"today": {"date": self.today, "regularMarket": reg}}

    def quote(self, sym):
        if self.fail:
            raise RuntimeError("secret-body")
        return {"lastPrice": "1"}


class PremarketCheck(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp_path = Path(d.name)

    def test_due_follows_new_york_dst(self):
        assert p.due("us", at(2026, 12, 22, 23, 25, "Asia/Seoul"))        # 겨울: 뉴욕 09:25 = KST 23:25
        assert not p.due("us", at(2026, 12, 22, 22, 25, "Asia/Seoul"))
        assert p.due("us", at(2026, 7, 14, 22, 25, "Asia/Seoul"))         # 여름(서머타임): KST 22:25
        assert not p.due("us", at(2026, 7, 14, 23, 25, "Asia/Seoul"))
        assert not p.due("us", at(2026, 12, 26, 23, 25, "Asia/Seoul"))    # 토요일 (뉴욕 금요일 아님 → 뉴욕 기준 09:25 토)
        assert p.due("kr", at(2026, 12, 22, 8, 55, "Asia/Seoul")) and not p.due("kr", at(2026, 12, 22, 9, 30, "Asia/Seoul"))
        assert not p.due("kr", at(2026, 12, 26, 8, 55, "Asia/Seoul"))

    def test_procs(self):
        state, procs = pids(self.tmp_path, {n for n, *_ in p.BOTS})
        assert p.check_procs(state, procs) == []
        state, procs = pids(self.tmp_path, {"TECL 봇", "미장 단타"})
        assert [b.split(" 프")[0] for b in p.check_procs(state, procs)] == ["국장 단타", "모의 retest", "모의 lasthour", "모의 gaptqqq", "모의 regime", "모의 gaporb", "모의 krlev", "모의 krgap1", "모의 krsurge"]
        # 모의 프로세스 명령줄을 미장 단타 pid 로 착각하면 안 됨 (paper-lab 이 들어 있으면 실전 아님)
        state, procs = pids(self.tmp_path, {n for n, *_ in p.BOTS})
        procs[101] = r"py -m laoer -c paper-lab\retest.toml daytrade"
        assert p.check_procs(state, procs) == ["미장 단타 프로세스가 꺼져 있습니다"]
        assert len(p.check_procs(self.tmp_path / "x" / "none", procs)) == 11          # pid 파일 없음

    def test_config(self):
        assert p.check_config("us", cfg()) == [] and p.check_config("kr", cfg()) == []
        assert p.check_config("us", cfg(buy=True))[0].startswith("TECL 신규 매수")
        assert p.check_config("kr", cfg(kr={"live_orders": False, "gap_min_pct": 2.0})) == [
            "설정 kr.live_orders 가 False (기대 True)", "설정 kr.gap_min_pct 가 2.0 (기대 1.5)"]
        assert p.check_config("us", cfg(us={"entry_mode": "first", "watch_sec": 5, "budget_usd": Decimal("100")})) == [
            "설정 us.entry_mode 가 first (기대 none)", "설정 us.budget_usd 가 100 (기대 7200)", "설정 us.watch_sec 가 5 (기대 1)"]
        c = cfg(); c.krtrade = None; c.krtrade_error = "bad"
        assert "kr 설정을 읽지 못했습니다" in p.check_config("kr", c)[0]

    def test_logs(self):
        now = datetime(2026, 12, 22, 23, 25)
        log = self.tmp_path / "bot.log"
        old, new = now - timedelta(hours=3), now - timedelta(minutes=10)
        log.write_text(f"{old:%F %T},000 WARNING x: SSL old\n{new:%F %T},000 INFO ok\n{new:%F %T},000 ERROR boom\nTraceback (most recent call last):\n"
                       f"  File x\n{new:%F %T},000 INFO fine\n", encoding="utf-8")
        assert p.check_logs([log, self.tmp_path / "missing.log"], now) == ["최근 60분 로그에 SSL 오류·Traceback 1줄"]   # 옛 SSL 은 제외, Traceback 은 직전 줄 시각을 따름
        log.write_text(f"{old:%F %T},000 WARNING x: SSL old\n", encoding="utf-8")
        assert p.check_logs([log], now) == []
        log.write_text(f"{new:%F %T},000 INFO laoer.notify: [알림] 점검 | SSL 오류·Traceback 1줄\n{new:%F %T},000 WARNING laoer.toss: [SSL: X]\n", encoding="utf-8")
        assert p.check_logs([log], now) == ["최근 60분 로그에 SSL 오류·Traceback 1줄"]   # 알림 문구(INFO)는 세지 않고 WARNING 만

    def test_run_us(self):
        c = cfg()
        state, procs = pids(self.tmp_path, {n for n, *_ in p.BOTS})
        c.run = NS(state_dir=state)
        now = at(2026, 12, 22, 23, 25, "Asia/Seoul")
        patcher = mock.patch.object(p, "check_logs", lambda *a: [])
        patcher.start()
        self.addCleanup(patcher.stop)
        assert p.run("us", c, now=now, procs=procs, toss=FakeToss("2026-12-22")) == []          # 정상 = 빈 목록 (알림 없음)
        assert p.run("us", c, now=now, procs=procs, toss=FakeToss("2026-12-24")) is None         # 휴장 → 조용히 건너뜀
        bad = p.run("us", c, now=now, procs=procs, toss=FakeToss("2026-12-22", fail=True))
        assert bad == ["토스 시세 조회 실패: RuntimeError"]                                       # 예외 본문(secret-body)은 싣지 않음

