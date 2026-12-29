"""모의 실험실: 시세 전용 토스 클라이언트(주문 불가·토큰 안 받음·양보), 토큰 잠금, 설정 겹쳐 쓰기, 호가 기준 가상 체결, 하루 요약."""
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from laoer.config import ConfigError, load_config
from laoer.daytrade.broker import PaperBroker, Position, walk_book
from laoer.daytrade.papertoss import PaperBlocked, QuoteOnlyToss
from laoer.notify import Message, PaperNotifier
from laoer.toss import TossClient, TossError


class Resp:
    def __init__(self, status, payload, headers=None):
        self.status, self.headers, self._b = status, headers or {}, json.dumps(payload).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    """토스 흉내: 요청을 기록하고 길에 따라 답한다. 토큰 발급(POST /oauth2/token)은 따로 센다."""

    def __init__(self):
        self.reqs, self.status = [], 200
        self.issued = 0

    def open(self, req, timeout=None):
        path = req.full_url.split("openapi.test")[1].split("?")[0]
        self.reqs.append((req.get_method(), path))
        if path == "/oauth2/token":
            self.issued += 1
            time.sleep(0.05)
            return Resp(200, {"access_token": f"new{self.issued}", "expires_in": 86400})
        if self.status != 200:
            raise urllib.error.HTTPError(req.full_url, self.status, "x", {"Retry-After": "0"}, io.BytesIO(b"{}"))
        if path == "/api/v1/orderbook":
            return Resp(200, {"result": {"asks": [], "bids": []}})
        return Resp(200, {"result": [{"symbol": "SOXL", "lastPrice": "10"}]})


def token_file(dir_: Path, token="live-tok", ttl=3600):
    p = dir_ / "toss_token.json"
    p.write_text(json.dumps({"client_id": "id", "access_token": token, "expires_at": time.time() + ttl}), encoding="utf-8")
    return p


class QuoteOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.op = Opener()
        self.sleeps, self.t = [], [1_000_000.0]
        self.c = QuoteOnlyToss("id", "sec", base_url="https://openapi.test", token_path=token_file(self.tmp), opener=self.op,
                               sleep=lambda s: (self.sleeps.append(s), self.t.__setitem__(0, self.t[0] + s)),
                               now=lambda: self.t[0], min_gap=3, yield_gap=10)

    def test_orders_and_account_calls_are_impossible(self):
        for fn in (lambda: self.c.place_order(symbol="SOXL", side="BUY", tif="DAY", qty=1, price=D("1"), client_order_id="x"),
                   lambda: self.c.cancel_order("o"), lambda: self.c.get_order("o"), lambda: self.c.accounts(),
                   lambda: self.c.place_oco(symbol="SOXL", qty=1, target=D(2), stop=D(1), stop_limit=D(1), expire="2026-12-21", client_order_id="x"),
                   lambda: self.c.cancel_conditional("c"), lambda: self.c.exchange_rate(),
                   lambda: self.c._call("POST", "/api/v1/prices"), lambda: self.c._call("GET", "/api/v1/orders", account=True)):
            with self.assertRaises(PaperBlocked):
                fn()
        self.assertEqual(self.op.reqs, [])  # 막힌 호출은 네트워크로 나가지도 않는다

    def test_account_reads_are_empty_not_calls(self):
        self.assertEqual((self.c.holding("X"), self.c.holdings_all(), self.c.open_orders("X"), self.c.buying_power()), (None, {"items": []}, [], D(0)))
        self.assertEqual(self.op.reqs, [])

    def test_reads_quotes_with_live_token_and_never_issues_one(self):
        self.assertEqual(self.c.price("SOXL"), D("10"))
        # 토큰 파일이 만료되면 새로 받지 않고 오류 (실전이 갱신하길 기다림)
        token_file(self.tmp, ttl=-10)
        self.c._access_token = None
        with self.assertRaises(TossError):
            self.c.price("SOXL")
        self.assertEqual(self.op.issued, 0)
        self.assertNotIn(("POST", "/oauth2/token"), self.op.reqs)

    def test_pacing_and_429_backoff(self):
        self.c.price("SOXL")
        self.c.price("SOXL")
        self.assertEqual(self.sleeps, [3])  # 두 번째 호출은 최소 간격 3초를 기다린다
        self.op.status = 429
        with self.assertRaises(TossError) as e:
            self.c.price("SOXL")
        self.assertEqual(e.exception.status, 429)
        self.assertEqual(sum(1 for r in self.op.reqs if r[1] == "/api/v1/prices"), 3)  # 429 는 재시도 없이 물러남
        self.assertEqual(self.c.gap(), 10)  # 이후 10분은 느리게
        self.t[0] += 601
        self.assertEqual(self.c.gap(), 3)

    def test_yields_during_live_busy_minutes(self):
        ny_open = datetime(2026, 12, 21, 14, 31, tzinfo=timezone.utc)  # 뉴욕 09:31 (겨울 UTC-5)
        self.t[0] = ny_open.timestamp()
        self.assertEqual(self.c.gap(), 10)
        self.t[0] = (ny_open + timedelta(minutes=10)).timestamp()
        self.assertEqual(self.c.gap(), 3)
        self.t[0] = datetime(2026, 12, 21, 20, 57, tzinfo=timezone.utc).timestamp()  # 15:57
        self.assertEqual(self.c.gap(), 10)


class TokenLockTests(unittest.TestCase):
    def test_only_one_process_issues_a_new_token(self):
        tmp = Path(tempfile.mkdtemp())
        path = tmp / "toss_token.json"  # 파일 없음 = 둘 다 새로 받으려 함
        op = Opener()
        out = []

        def go():
            c = TossClient("id", "sec", base_url="https://openapi.test", token_path=path, opener=op)
            out.append(c.price("SOXL"))

        ts = [threading.Thread(target=go) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(op.issued, 1)
        self.assertEqual(len(out), 4)
        self.assertFalse((tmp / "toss_token.json.lock").exists())

    def test_lock_access_denied_waits_instead_of_issuing(self):
        tmp = Path(tempfile.mkdtemp())
        path, op, real, denied, clock = tmp / "toss_token.json", Opener(), os.open, [], [0.0]
        fake = SimpleNamespace(time=time.time, sleep=lambda s: clock.__setitem__(0, clock[0] + s), monotonic=lambda: clock[0])

        def deny_once(p, *a, **k):
            if str(p).endswith(".lock") and not denied:
                denied.append(p)
                token_file(tmp, "other-tok")  # 그 사이 다른 프로세스가 받아 둠
                raise PermissionError(13, "denied")
            return real(p, *a, **k)

        def deny_always(p, *a, **k):
            if str(p).endswith(".lock"):
                raise PermissionError(13, "denied")
            return real(p, *a, **k)

        with mock.patch("laoer.toss.time", fake):
            with mock.patch("os.open", deny_once):
                TossClient("id", "sec", base_url="https://openapi.test", token_path=path, opener=op).price("SOXL")
            self.assertEqual(op.issued, 0)
            path.unlink()
            clock[0] = 0.0
            with mock.patch("os.open", deny_always):  # 계속 거부돼도 20초 뒤에는 그냥 받는다
                TossClient("id", "sec", base_url="https://openapi.test", token_path=path, opener=op).price("SOXL")
            self.assertEqual(op.issued, 1)
            self.assertTrue(20 < clock[0] < 22, clock[0])


BASE = """
[toss]
client_id = "id"
client_secret = "sec"
[strategy]
capital_usd = 1000
[run]
state_dir = "state"
dry_run = false
[notify.discord]
webhook_url = "https://example.invalid/hook"
username = "무매봇"
[notify.kakao]
rest_api_key = "kk"
[dashboard]
github_token = "gh"
password = "12345678"
[daytrade]
enabled = true
dry_run = false
budget_usd = 7200
max_loss_per_trade = 50
max_daily_loss = 150
max_trades_per_day = 3
max_order_usd = 4000
max_position_pct = 100
cash_buffer_pct = 0
stop = "or-mid"
target = "1.5R"
min_volume_x = 1.5
stop_equity_pct = 50
pause_days = 3
gap_follow = true
entry_mode = "none"
[daytrade.ai]
enabled = false
model = "x"
api_key = ""
"""

PAPER = """
[base]
path = "../config.toml"
[paper]
name = "retest"
[run]
state_dir = "retest"
[daytrade]
dry_run = true
gap_follow = false
entry_mode = "retest"
"""


class ConfigOverlayTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "config.toml").write_text(BASE, encoding="utf-8")
        self.dir = self.root / "state-paper"
        self.dir.mkdir()

    def paper(self, text=PAPER):
        f = self.dir / "retest.toml"
        f.write_text(text, encoding="utf-8")
        return load_config(f)

    def test_overlay_isolates_everything_but_the_token_file(self):
        cfg = self.paper()
        self.assertEqual(cfg.paper.name, "retest")
        self.assertEqual(cfg.paper.live_state_dir, (self.root / "state").resolve())
        self.assertEqual(cfg.run.state_dir, (self.dir / "retest").resolve())
        self.assertTrue(cfg.run.dry_run and cfg.daytrade.dry_run)
        self.assertFalse(cfg.daytrade.gap_follow)
        self.assertEqual(cfg.daytrade.entry_mode, "retest")
        self.assertIsNone(cfg.kakao)
        self.assertIsNone(cfg.dashboard)
        self.assertEqual(cfg.discord.username, "[모의] retest")
        self.assertEqual(cfg.toss.client_id, "id")  # 비밀 값은 실전 설정에서 읽음
        from laoer.__main__ import toss_token_path
        self.assertEqual(toss_token_path(cfg), (self.root / "state").resolve() / "toss_token.json")

    def test_plain_live_config_is_unchanged(self):
        cfg = load_config(self.root / "config.toml")
        self.assertIsNone(cfg.paper)
        self.assertEqual(cfg.run.state_dir, (self.root / "state").resolve() if cfg.run.state_dir.is_absolute() else cfg.run.state_dir)
        self.assertFalse(cfg.daytrade.dry_run)
        self.assertTrue(cfg.daytrade.gap_follow)
        self.assertIsNotNone(cfg.kakao)

    def test_gaptqqq_lab_file_loads_as_paper_gap_plus_tqqq(self):
        text = (Path(__file__).resolve().parents[1] / "paper-lab" / "gaptqqq.toml").read_text(encoding="utf-8")
        cfg = self.paper(text.replace('"../state-paper/gaptqqq"', '"gaptqqq"'))
        d = cfg.daytrade
        self.assertEqual((cfg.paper.name, d.dry_run, d.gap_follow, d.gap_tqqq, d.entry_mode, d.gap_risk_limits, d.stop_equity_pct, d.budget_usd),
                         ("gaptqqq", True, True, True, "none", False, 0, 7200))
        self.assertFalse(d.ai.enabled)

    def test_krlev_and_regime_lab_files_are_paper_only(self):
        lab = Path(__file__).resolve().parents[1] / "paper-lab"
        base = self.root / "config.toml"
        base.write_text(BASE + '\n[krtrade]\nenabled = true\nlive_orders = true\nlive_budget_krw = 1000000\nbudget_krw = 5000000\n', encoding="utf-8")
        cfg = self.paper((lab / "krlev.toml").read_text(encoding="utf-8").replace('"../state-paper/krlev"', '"krlev"'))
        k = cfg.krtrade
        self.assertIsNone(cfg.krtrade_error)
        self.assertEqual((k.live_orders, k.budget_krw, k.gap_long_only, k.gap_stop_back, k.gap_min_pct, k.gap_fade), (False, 1000000, True, 1.0, 1.5, False))
        live = load_config(base).krtrade
        self.assertEqual((live.live_orders, live.gap_long_only, live.gap_stop_back), (True, False, 0.5))  # 실전은 그대로
        d = self.paper((lab / "regime.toml").read_text(encoding="utf-8").replace('"../state-paper/regime"', '"regime"')).daytrade
        self.assertEqual((d.dry_run, d.gap_regime, d.gap_tqqq, d.budget_usd, d.entry_mode), (True, True, False, 7200, "none"))

    def test_gaporb_lab_file_loads_as_paper_gap_plus_orb(self):
        text = (Path(__file__).resolve().parents[1] / "paper-lab" / "gaporb.toml").read_text(encoding="utf-8")
        cfg = self.paper(text.replace('"../state-paper/gaporb"', '"gaporb"'))
        d = cfg.daytrade
        self.assertEqual((cfg.paper.name, d.dry_run, d.gap_follow, d.gap_orb, d.entry_mode, d.gap_risk_limits, d.budget_usd, d.max_trades_per_day),
                         ("gaporb", True, True, True, "none", False, 7200, 1))
        self.assertFalse(d.ai.enabled)

    def test_krgap1_lab_file_is_paper_only_one_percent(self):
        base = self.root / "config.toml"
        base.write_text(BASE + '\n[krtrade]\nenabled = true\nlive_orders = true\nlive_budget_krw = 1000000\nbudget_krw = 5000000\n', encoding="utf-8")
        text = (Path(__file__).resolve().parents[1] / "paper-lab" / "krgap1.toml").read_text(encoding="utf-8")
        k = self.paper(text.replace('"../state-paper/krgap1"', '"krgap1"')).krtrade
        self.assertEqual((k.live_orders, k.budget_krw, k.gap_min_pct, k.gap_long_only, k.gap_stop_back, k.gap_fade, k.entry_mode),
                         (False, 1000000, 1.0, False, 1.0, False, "none"))
        live = load_config(base).krtrade
        self.assertEqual((live.live_orders, live.gap_min_pct, live.gap_stop_back), (True, 1.5, 0.5))

    def test_krsurge_lab_file_is_paper_only(self):
        base = self.root / "config.toml"
        kr = '\n[krtrade]\nenabled = true\nlive_orders = true\nlive_budget_krw = 1000000\nbudget_krw = 5000000\n[krtrade.skill]\nmax_loss_per_trade_krw = 50000\n'
        base.write_text(BASE + kr, encoding="utf-8")
        text = (Path(__file__).resolve().parents[1] / "paper-lab" / "krsurge.toml").read_text(encoding="utf-8")
        k = self.paper(text.replace('"../state-paper/krsurge"', '"krsurge"')).krtrade
        self.assertEqual((k.live_orders, k.budget_krw, k.gap_follow, k.entry_mode, k.skill),
                         (False, 5000000, False, "surge", {"max_loss_per_trade_krw": 50000, "flat_by": "15:18"}))
        self.assertEqual((k.surge_from, k.surge_until, k.surge_stop_pct, k.surge_target_pct), ("09:35", "10:00", 7, 10))
        # 실전 설정에 적으면 국장 봇이 안 켜진다 (모의 실험실 전용), 갭 규칙과 같이 쓰는 것도 거부
        base.write_text(BASE + kr.replace("live_orders = true", 'gap_follow = false\nentry_mode = "surge"'), encoding="utf-8")
        cfg = load_config(base)
        self.assertIsNone(cfg.krtrade)
        self.assertIn("모의 실험실", cfg.krtrade_error)
        base.write_text(BASE + kr, encoding="utf-8")
        both = self.paper(text.replace('"../state-paper/krsurge"', '"krsurge"').replace("gap_follow = false\n\n[krtrade.skill]", "gap_follow = true\n\n[krtrade.skill]"))
        self.assertIn("gap_follow = false", both.krtrade_error)

    def test_unsafe_overlays_refuse_to_start(self):
        for text, why in (
            (PAPER.replace('state_dir = "retest"', 'state_dir = "../state"'), "state-paper"),
            (PAPER.replace('state_dir = "retest"', 'state_dir = "."'), "state-paper"),
            (PAPER.replace("dry_run = true", "dry_run = false"), "dry_run"),
            (PAPER.replace("gap_follow = false", "gap_follow = true"), "gap_follow"),
            (PAPER.replace('name = "retest"', 'name = "A B"'), "name"),
            (PAPER.replace('[run]\nstate_dir = "retest"\n', ""), "state_dir"),
            (PAPER.replace('path = "../config.toml"', 'path = "../none.toml"'), "실전 설정이 없"),
        ):
            with self.subTest(why=why), self.assertRaises(ConfigError) as e:
                self.paper(text)
            self.assertIn(why, str(e.exception))


def book(asks=(), bids=()):
    return {"asks": [{"price": str(p), "volume": str(v)} for p, v in asks], "bids": [{"price": str(p), "volume": str(v)} for p, v in bids]}


class BookToss:
    def __init__(self):
        self.books, self.last = [book()], D("100")
        self.calls = []

    def orderbook(self, sym):
        self.calls.append("orderbook")
        return self.books.pop(0) if len(self.books) > 1 else self.books[0]

    def price(self, sym):
        self.calls.append("price")
        return self.last


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)


def pos(**kw):
    base = dict(symbol="SOXL", qty=10, entry=D("100"), stop=D("98"), target=D("104"), target_order_id=None,
                opened="2026-12-21T15:00:00+00:00", entry_order_id=None)
    return Position(**{**base, **kw})


FAR = datetime(2026, 12, 22, tzinfo=timezone.utc)


class RealisticBrokerTests(unittest.TestCase):
    def setUp(self):
        self.toss, self.clock = BookToss(), Clock()
        self.b = PaperBroker(self.toss, self.clock, self.clock.sleep, realistic=True)

    def test_walk_book(self):
        self.assertEqual(walk_book(book(asks=[(100, 3), (101, 5), (103, 9)])["asks"], 10, D("102"), buy=True), (8, D("100") * 3 + D("101") * 5))
        self.assertEqual(walk_book(book(bids=[(99, 4), (98, 4)])["bids"], 10, buy=False), (8, D("99") * 4 + D("98") * 4))

    def test_entry_eats_asks_up_to_limit_and_is_partial_if_thin(self):
        self.toss.books = [book(asks=[(100, 4), (100.1, 3), (100.5, 99)])]
        p = self.b.enter("SOXL", 10, D("100.2"), 120, "2026-12-21", 1)
        self.assertEqual(p.qty, 7)  # 한도(100.2) 안의 잔량만 (100.5 는 안 먹음), 120초 동안 기다려도 그대로
        self.assertEqual(p.entry, ((D("100") * 4 + D("100.1") * 3) / 7).quantize(D("0.0001")))
        self.assertGreaterEqual((self.clock() - datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)).total_seconds(), 120)
        self.assertEqual(self.b.last_entry_info["filledQty"], 7)

    def test_entry_unfilled_after_timeout_is_none(self):
        self.toss.books = [book(asks=[(101, 50)])]  # 한도(100.2) 위
        self.assertIsNone(self.b.enter("SOXL", 10, D("100.2"), 120, "2026-12-21", 1))

    def test_entry_fills_later_within_timeout(self):
        self.toss.books = [book(asks=[(101, 50)]), book(asks=[(100.1, 50)])]
        p = self.b.enter("SOXL", 10, D("100.2"), 120, "2026-12-21", 1)
        self.assertEqual((p.qty, p.entry), (10, D("100.1000")))
        self.assertLess(self.b.last_entry_info["waitSec"], 120)

    def test_stop_sells_at_bid_average_not_last(self):
        self.toss.last = D("97.9")
        self.toss.books = [book(bids=[(97.5, 4), (97, 20)])]
        reason, px = self.b.check(pos(), datetime(2026, 12, 21, 21, tzinfo=timezone.utc))
        self.assertEqual(reason, "stop")
        self.assertEqual(px, (D("97.5") * 4 + D("97") * 6) / 10)
        self.assertEqual(self.b.last_theory_exit, D("97.9"))

    def test_target_needs_price_above_or_bid_at_target(self):
        later = datetime(2026, 12, 21, 21, tzinfo=timezone.utc)
        self.toss.last = D("104")  # 같은 가격 + 매수 호가가 목표 미만 → 안 쳤다
        self.toss.books = [book(bids=[(103.9, 50)])]
        self.assertIsNone(self.b.check(pos(), later))
        self.toss.books = [book(bids=[(104, 50)])]
        self.assertEqual(self.b.check(pos(), later), ("target", D("104")))
        self.toss.last = D("104.5")  # 넘으면 호가 안 봐도 목표가에
        self.assertEqual(self.b.check(pos(), later), ("target", D("104")))

    def test_flatten_uses_bids_and_old_mode_is_unchanged(self):
        self.toss.books = [book(bids=[(99, 3), (98, 100)])]
        self.assertEqual(self.b.flatten(pos(), "flat"), (D("99") * 3 + D("98") * 7) / 10)
        old = PaperBroker(self.toss, self.clock, self.clock.sleep)
        self.assertEqual(old.flatten(pos(), "flat"), D("100"))
        self.assertEqual(old.enter("SOXL", 10, D("100.2"), 120, "d", 1).entry, D("100.2"))


class PaperNotifierTests(unittest.TestCase):
    def test_one_summary_per_finished_day(self):
        sent = []
        ch = type("Ch", (), {"send": lambda self, m: sent.append(m)})()
        now = [datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)]  # 한국 12-22 00:00 → 거래일 12-21
        n = PaperNotifier([ch], "retest", Path(tempfile.mkdtemp()) / "outbox.jsonl", now=lambda: now[0])
        n.send(Message("[단타] 진입 SOXL", [], "info"))
        n.send(Message("[단타] 오류", ["x"], "error"))
        n.send(Message("[단타] 오류", ["x"], "error"))
        self.assertEqual((sent, n.flush_summaries()), ([], 0))  # 아직 그날 안: 건별로는 안 보냄
        now[0] = datetime(2026, 12, 21, 22, 30, tzinfo=timezone.utc)  # 한국 12-22 07:30
        self.assertEqual(n.flush_summaries(), 1)
        self.assertEqual(len(sent), 1)
        self.assertIn("3건", sent[0].lines[0])
        self.assertIn("[단타] 오류 ×2", sent[0].lines)
        self.assertEqual(n.flush_summaries(), 0)


if __name__ == "__main__":
    unittest.main()
