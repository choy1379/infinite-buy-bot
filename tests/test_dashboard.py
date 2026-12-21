import json
import re
import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from dataclasses import replace
from types import SimpleNamespace

from laoer.dashboard import Dashboard, GitHubPublisher, build_payload, daytrade_view, decrypt, encrypt, live_daytrade_fetcher
from tests import test_bot as tb

PAGE = Path(__file__).resolve().parents[1] / "index.html"


class CryptoTest(unittest.TestCase):
    def test_roundtrip_and_wrong_password(self):
        box = encrypt("correct horse", "평단 $101.23 · 보유 37주".encode(), iterations=1000)
        self.assertEqual(decrypt("correct horse", box).decode(), "평단 $101.23 · 보유 37주")
        with self.assertRaises(ValueError):
            decrypt("wrong", box)

    @unittest.skipUnless(shutil.which("node") and PAGE.exists(), "node 또는 index.html 없음")
    def test_page_javascript_decrypts_python_output(self):
        secret = {"holding": {"qty": "37", "avg": "101.2345"}, "note": "한글 " * 40}
        box = encrypt("pw-12345678", json.dumps(secret, ensure_ascii=False).encode(), iterations=2000)
        html = PAGE.read_text(encoding="utf-8")
        src = re.search(r"(const b64 = .*?\n  async function decrypt.*?\n  }\n)", html, re.S).group(1)
        script = src + f"""
console.log(JSON.stringify(await decrypt({json.dumps('pw-12345678')}, {json.dumps(box)})));
await decrypt('nope', {json.dumps(box)}).then(() => console.log('BAD'), e => console.log('REJECTED ' + e.message));
"""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.mjs"
            f.write_text(script, encoding="utf-8")
            run = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = run.stdout.splitlines()
        self.assertEqual(json.loads(out[0]), secret)
        self.assertEqual(out[1], "REJECTED bad-password")


class PayloadTest(unittest.TestCase):
    DATES = tb.BotFlowTest.DATES
    setUp = tb.BotFlowTest.setUp
    tearDown = tb.BotFlowTest.tearDown
    make_bot = tb.BotFlowTest.make_bot
    at = tb.BotFlowTest.at

    def test_public_part_has_no_amounts(self):
        self.broker.qty, self.broker.avg = D(37), D("101.2345")
        self.broker.cash = D("6250.11")
        bot = self.make_bot()
        self.at(2026, 10, 6, 22, 45)
        bot.tick()
        h = self.broker.holding("TECL")
        payload = build_payload(bot, holding=h, price=D("98.40"), cash=self.broker.cash, session=bot.next_session(), password="pw-12345678")
        public = json.dumps({k: v for k, v in payload.items() if k != "secret"})
        for leak in ("101.2345", "6250.11", "98.4", "3745", "10000"):
            self.assertNotIn(leak, public)
        self.assertEqual(payload["position"]["t"], "7.50")
        self.assertEqual([o["leg"] for o in payload["days"][0]["orders"]], ["avg", "star", "quarter", "target"])
        secret = json.loads(decrypt("pw-12345678", payload["secret"]))
        self.assertEqual(secret["holding"]["avg"], "101.2345")
        self.assertEqual(secret["cash"], "6250.11")
        self.assertEqual(secret["days"][0]["orders"][0]["price"], "101.23")

    def test_next_plan_prices_only_in_secret(self):
        self.broker.qty, self.broker.avg = D(37), D("101.2345")
        bot = self.make_bot()
        s = bot.next_session()
        plan, _, _ = bot.make_plan(s.date, mutate=False)
        payload = build_payload(bot, holding=self.broker.holding("TECL"), session=s, plan=plan, password="pw-12345678")
        nxt = payload["nextPlan"]
        self.assertEqual((nxt["date"], nxt["phase"]), ("2026-10-06", "first_half"))
        self.assertEqual([o["leg"] for o in nxt["orders"]], ["avg", "star", "quarter", "target"])
        self.assertNotIn("101.23", json.dumps(nxt))
        sec = json.loads(decrypt("pw-12345678", payload["secret"]))["nextPlan"]
        self.assertEqual(sec["orders"][0], {"leg": "avg", "price": "101.23", "qty": plan.orders[0].qty})
        self.assertEqual(bot.state.days, {})  # 미리 계산만, 상태는 그대로

    def test_close_context_only_in_secret(self):
        bot = self.make_bot()
        bot.state.days["2026-10-06"] = {"date": "2026-10-06", "status": "placed", "orders": [], "close": "251.50",
                                        "prev_close": "248.26", "fx": "1383.20", "pnl": "2.27", "daily_pct": "0.45"}
        payload = build_payload(bot, password="pw-12345678")
        self.assertNotIn("248.26", json.dumps({k: v for k, v in payload.items() if k != "secret"}))
        day = json.loads(decrypt("pw-12345678", payload["secret"]))["days"][0]
        self.assertEqual((day["prevClose"], day["fx"]), ("248.26", "1383.20"))

    def test_tunnel_url_only_in_secret(self):
        bot = self.make_bot()
        bot.live_url = "https://brave-otter.trycloudflare.com"
        payload = build_payload(bot, password="pw-12345678")
        self.assertNotIn("trycloudflare", json.dumps({k: v for k, v in payload.items() if k != "secret"}))
        self.assertEqual(json.loads(decrypt("pw-12345678", payload["secret"]))["liveUrl"], bot.live_url)

    def test_account_holdings_only_in_secret(self):
        bot = self.make_bot()
        raw = {"items": [{"symbol": "KO", "name": "코카콜라", "marketCountry": "US", "currency": "USD", "quantity": "120",
                          "averagePurchasePrice": "72.40", "lastPrice": "66.85",
                          "marketValue": {"purchaseAmount": "8688.00", "amount": "8022.00"},
                          "profitLoss": {"amount": "-666.00", "rate": "-0.0767"}}]}
        payload = build_payload(bot, password="pw-12345678", account=raw)
        self.assertNotIn("8022", json.dumps({k: v for k, v in payload.items() if k != "secret"}))
        acct = json.loads(decrypt("pw-12345678", payload["secret"]))["account"]
        self.assertEqual(acct[0]["symbol"], "KO")
        self.assertEqual((acct[0]["value"], acct[0]["plRate"], acct[0]["dayRate"]), ("8022.00", "-0.0767", None))
        self.assertIsNone(json.loads(decrypt("pw-12345678", build_payload(bot, password="pw-12345678")["secret"]))["account"])

    def test_realized_losses_only_in_secret(self):
        bot = self.make_bot()
        realized = {"items": [{"symbol": "KO", "plUsd": "-90.68", "plKrw": "-125908"}], "totalUsd": "-90.68", "totalKrw": "-125908"}
        payload = build_payload(bot, password="pw-12345678", realized=realized)
        self.assertNotIn("125890", json.dumps({k: v for k, v in payload.items() if k != "secret"}))
        self.assertEqual(json.loads(decrypt("pw-12345678", payload["secret"]))["realized"]["totalKrw"], "-125908")
        self.assertIsNone(json.loads(decrypt("pw-12345678", build_payload(bot, password="pw-12345678")["secret"]))["realized"])

    def test_no_password_means_no_secret(self):
        bot = self.make_bot()
        self.assertIsNone(build_payload(bot)["secret"])


class FakeGitHub:
    def __init__(self):
        self.calls = []
        self.branch_exists = False

    def open(self, req, timeout=None):
        body = json.loads(req.data) if req.data else None
        url = req.full_url.replace("https://api.github.com/repos/o/r", "")
        self.calls.append((req.get_method(), url, body))
        m = req.get_method()
        if m == "GET" and url == "/git/ref/heads/tecl-data":
            return self._resp(200, {"object": {"sha": "head1"}}) if self.branch_exists else self._resp(404, {"message": "Not Found"})
        if m == "GET" and url == "/git/commits/head1":
            return self._resp(200, {"tree": {"sha": "basetree"}})
        if m == "POST" and url == "/git/trees":
            return self._resp(201, {"sha": "tree1"})
        if m == "POST" and url == "/git/commits":
            return self._resp(201, {"sha": f"commit{len(self.calls)}"})
        if m == "PATCH" and url == "/git/refs/heads/tecl-data":
            return self._resp(200, {}) if self.branch_exists else self._resp(422, {"message": "Reference does not exist"})
        if m == "POST" and url == "/git/refs":
            self.branch_exists = True
            return self._resp(201, {})
        return self._resp(500, {"message": "unexpected"})

    @staticmethod
    def _resp(status, payload):
        import io
        import urllib.error

        raw = json.dumps(payload).encode()
        if status >= 400:
            raise urllib.error.HTTPError("u", status, "x", {}, io.BytesIO(raw))

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        r = R(raw)
        r.status = status
        return r


class PublisherTest(unittest.TestCase):
    def test_creates_branch_then_replaces_with_parentless_commit(self):
        gh = FakeGitHub()
        pub = GitHubPublisher("tok", "o/r", "tecl-data", opener=gh)
        pub.put('{"a":"한글"}'.encode(), "first")
        tree = [c for c in gh.calls if c[1] == "/git/trees"][0][2]["tree"][0]
        self.assertEqual((tree["path"], tree["content"]), ("dashboard.json", '{"a":"한글"}'))
        commit = [c for c in gh.calls if c[1] == "/git/commits"][0][2]
        self.assertEqual((commit["tree"], commit["parents"]), ("tree1", []))
        self.assertIn(("POST", "/git/refs", {"ref": "refs/heads/tecl-data", "sha": "commit2"}), gh.calls)
        gh.calls.clear()
        pub.put(b'{"a":2}', "second")
        self.assertEqual([c[0] for c in gh.calls], ["POST", "POST", "PATCH"])
        self.assertTrue(gh.calls[-1][2]["force"])

    def test_put_can_carry_extra_files(self):
        gh = FakeGitHub()
        pub = GitHubPublisher("tok", "o/r", "tecl-data", opener=gh)
        pub.put(b"{}", "m", {"alive.json": b'{"x":1}'})
        tree = [c for c in gh.calls if c[1] == "/git/trees"][0][2]["tree"]
        self.assertEqual([t["path"] for t in tree], ["dashboard.json", "alive.json"])

    def test_touch_changes_one_file_on_top_of_existing_tree(self):
        gh = FakeGitHub()
        pub = GitHubPublisher("tok", "o/r", "tecl-data", opener=gh)
        with self.assertRaises(RuntimeError):  # 브랜치가 없으면 대시보드가 먼저
            pub.touch("alive.json", b"{}", "alive")
        gh.branch_exists = True
        gh.calls.clear()
        pub.touch("alive.json", b'{"a":1}', "alive")
        body = [c for c in gh.calls if c[1] == "/git/trees"][0][2]
        self.assertEqual(body["base_tree"], "basetree")
        self.assertEqual([t["path"] for t in body["tree"]], ["alive.json"])
        self.assertEqual([c for c in gh.calls if c[1] == "/git/commits"][0][2]["parents"], [])
        self.assertTrue(gh.calls[-1][2]["force"])


class FakePublisher:
    def __init__(self):
        self.puts = []
        self.touches = []
        self.extras = []

    def put(self, content, message, extra=None):
        self.puts.append(message)
        self.extras.append(extra)

    def touch(self, path, content, message):
        self.touches.append((path, json.loads(content)))


class AccountRefreshTest(unittest.TestCase):
    DATES = tb.BotFlowTest.DATES
    setUp = tb.BotFlowTest.setUp
    tearDown = tb.BotFlowTest.tearDown
    make_bot = tb.BotFlowTest.make_bot
    at = tb.BotFlowTest.at

    def test_publishes_only_when_account_changes(self):
        bot = self.make_bot()
        pub = FakePublisher()
        dash = bot.dashboard = Dashboard(pub, "pw-12345678", heartbeat_minutes=180, account_minutes=5)
        items = [{"symbol": "TECL", "quantity": "10", "lastPrice": "100", "marketValue": {"amount": "1000"}}]
        self.broker.holdings_all = lambda: {"items": [dict(i) for i in items]}
        self.at(2026, 10, 7, 10, 0)
        self.assertTrue(dash.account_due(bot.clock()))
        dash.publish(bot, "start")
        self.assertFalse(dash.account_due(bot.clock()))
        self.at(2026, 10, 7, 10, 5)
        self.assertTrue(dash.account_due(bot.clock()))
        dash.refresh_account(bot)  # 그대로면 안 올림
        self.assertEqual(pub.puts, ["dashboard: start"])
        self.assertFalse(dash.account_due(bot.clock()))
        items[0]["lastPrice"], items[0]["marketValue"] = "101", {"amount": "1010"}
        self.at(2026, 10, 7, 10, 10)
        dash.refresh_account(bot)
        self.assertEqual(pub.puts, ["dashboard: start", "dashboard: account"])

    def test_publishes_again_when_tax_refresh_finishes(self):
        bot = self.make_bot()
        pub = FakePublisher()
        dash = bot.dashboard = Dashboard(pub, "pw-12345678", account_minutes=5)
        self.broker.holdings_all = lambda: {"items": []}
        self.at(2026, 10, 7, 10, 0)
        dash.publish(bot, "start")
        # 뒤에서 돌던 양도세·체결 목록 계산이 끝나 tax.json 이 새로 저장됨
        bot.cfg.run.state_dir.mkdir(parents=True, exist_ok=True)
        (bot.cfg.run.state_dir / "tax.json").write_text(json.dumps({"fx": {}, "result": {"fills": []}, "at": "2026-10-07T10:01:00+09:00"}), encoding="utf-8")
        self.at(2026, 10, 7, 10, 5)
        dash.refresh_account(bot)
        self.assertEqual(pub.puts, ["dashboard: start", "dashboard: account"])

    def test_alive_beat_every_five_minutes_and_rides_along_with_publish(self):
        bot = self.make_bot()
        bot.live_url = "https://abc.trycloudflare.com"
        pub = FakePublisher()
        dash = Dashboard(pub, "pw-12345678", alive_minutes=5)
        self.at(2026, 10, 7, 10, 0)
        self.assertTrue(dash.alive_due(bot.clock()))
        dash.publish(bot, "start")  # 본문을 올릴 때 살아있음 파일도 같이
        alive = json.loads(pub.extras[-1]["alive.json"])
        self.assertEqual(alive["symbol"], bot.symbol)
        self.assertEqual(decrypt("pw-12345678", alive["tunnel"]).decode(), "https://abc.trycloudflare.com")
        self.assertFalse(dash.alive_due(bot.clock()))
        self.at(2026, 10, 7, 10, 3)
        self.assertFalse(dash.alive_due(bot.clock()))
        self.at(2026, 10, 7, 10, 4)  # 5분 대기가 모자라게 끝나도 거르지 않는다 (1분 여유)
        self.assertTrue(dash.alive_due(bot.clock()))
        self.at(2026, 10, 7, 10, 5)
        dash.beat(bot)
        self.assertEqual([t[0] for t in pub.touches], ["alive.json"])
        self.assertTrue(pub.touches[0][1]["aliveAt"].startswith("2026-10-07T10:05"))
        self.assertFalse(dash.alive_due(bot.clock()))

    def test_alive_reports_daytrade_process_only_when_enabled(self):
        bot = self.make_bot()
        dash = Dashboard(FakePublisher(), "pw-12345678", alive_minutes=5)
        self.assertNotIn("daytrade", json.loads(dash.alive_bytes(bot)))  # 단타 설정 없음
        bot.cfg = replace(bot.cfg, daytrade=DT)
        sd = bot.cfg.run.state_dir
        sd.mkdir(parents=True, exist_ok=True)
        self.assertIs(json.loads(dash.alive_bytes(bot))["daytrade"], False)  # pid 파일 없음
        (sd / "daytrade.pid").write_text("999999999")
        self.assertIs(json.loads(dash.alive_bytes(bot))["daytrade"], False)  # 죽은 pid
        from unittest import mock
        (sd / "daytrade.pid").write_text("4242")
        with mock.patch("laoer.__main__.pid_cmdline", return_value="python -m laoer daytrade"), \
                mock.patch("laoer.__main__.pid_alive", return_value=True):
            self.assertIs(json.loads(dash.alive_bytes(bot))["daytrade"], True)
            self.assertNotIn("krtrade", json.loads(dash.alive_bytes(bot)))  # 국장 설정 없음
            from laoer.config import KrtradeConfig
            bot.cfg = replace(bot.cfg, krtrade=KrtradeConfig(enabled=True, budget_krw=1, skill={}))
            (sd / "krtrade.pid").write_text("4242")  # 같은 pid 라도 명령줄이 미장 단타면 국장은 꺼진 것
            doc = json.loads(dash.alive_bytes(bot))
            self.assertEqual((doc["daytrade"], doc["krtrade"]), (True, False))

    def test_alive_off_when_zero_and_failure_waits_for_next_interval(self):
        bot = self.make_bot()
        pub = FakePublisher()
        dash = Dashboard(pub, "pw-12345678", alive_minutes=0)
        self.assertFalse(dash.alive_due(bot.clock()))
        dash.beat(bot)
        dash.publish(bot, "x")
        self.assertEqual((pub.touches, pub.extras[-1]), ([], None))
        dash = Dashboard(pub, "pw-12345678", alive_minutes=5)
        pub.touch = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
        self.at(2026, 10, 7, 10, 0)
        with self.assertRaises(RuntimeError):
            dash.beat(bot)
        self.assertFalse(dash.alive_due(bot.clock()))

    def test_zero_turns_it_off(self):
        dash = Dashboard(FakePublisher(), "pw-12345678", account_minutes=0)
        self.assertFalse(dash.account_due(tb.datetime(2026, 10, 7, tzinfo=tb.KST)))


if __name__ == "__main__":
    unittest.main()


DT = SimpleNamespace(enabled=True, dry_run=True, budget_usd=D("4440"), max_trades_per_day=3, max_daily_loss=D("150"),
                     min_volume_x=1.5)


def write_daytrade(state_dir, *, trades=(), position=None, entries=1, live_realized="999"):
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    realized = str(sum((D(t["pnl"]) for t in trades), D(0)))
    (state_dir / "daytrade.json").write_text(json.dumps({
        "paper": {"realized": realized, "trades": list(trades), "mode": "active", "paused_until": None},
        "live": {"realized": live_realized, "trades": [], "mode": "paused"}}), encoding="utf-8")
    (state_dir / "daytrade_engine.json").write_text(json.dumps({"paper": {
        "position": position, "day": {"date": "2026-12-16", "entries": [{}] * entries, "skipped": [{}, {}]}}}), encoding="utf-8")


class DaytradeViewTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_reads_current_mode_only(self):
        write_daytrade(self.dir, trades=[
            {"date": "2026-12-15", "symbol": "AMD", "qty": 10, "entry": "150.00", "exit": "149.19", "pnl": "-8.10", "reason": "flat"},
            {"date": "2026-12-16", "symbol": "NVDA", "qty": 12, "entry": "181.20", "exit": "183.80", "pnl": "12.30", "reason": "target",
             "basis": {"bar": "10:05", "close": "181.00", "orHigh": "180.10"}}],
            position={"symbol": "TSLA", "qty": 5, "entry": "400.10", "stop": "398.00", "target": "404.30", "opened": "x", "target_order_id": "t"})
        v = daytrade_view(self.dir, DT)
        self.assertEqual((v["equity"], v["realized"], v["todayPnl"]), ("4444.20", "4.20", "12.30"))
        self.assertEqual((v["entries"], v["skipped"], v["maxTrades"], v["status"], v["paper"]), (1, 2, 3, "active", True))
        self.assertEqual([t["symbol"] for t in v["trades"]], ["NVDA", "AMD"])  # 최근 것 먼저
        self.assertEqual(v["trades"][0]["basis"]["orHigh"], "180.10")
        self.assertIsNone(v["trades"][1]["basis"])  # 근거를 남기기 전 거래
        self.assertEqual([(p["symbol"], p["qty"]) for p in v["positions"]], [("TSLA", 5)])  # 예전 상태 파일(position 하나)도 읽음
        self.assertNotIn("target_order_id", v["positions"][0])

    def test_no_files_and_disabled(self):
        v = daytrade_view(self.dir, DT)
        self.assertEqual((v["equity"], v["entries"], v["trades"], v["positions"]), ("4440", 0, [], []))
        self.assertIsNone(daytrade_view(self.dir, None))
        self.assertIsNone(daytrade_view(self.dir, SimpleNamespace(**{**vars(DT), "enabled": False})))


class DaytradePayloadTest(unittest.TestCase):
    DATES = tb.BotFlowTest.DATES
    setUp = tb.BotFlowTest.setUp
    tearDown = tb.BotFlowTest.tearDown
    make_bot = tb.BotFlowTest.make_bot
    at = tb.BotFlowTest.at

    def test_amounts_only_in_secret_and_refresh_on_change(self):
        bot = self.make_bot()
        bot.cfg = replace(bot.cfg, daytrade=DT)
        write_daytrade(bot.cfg.run.state_dir, trades=[{"date": "2026-12-16", "symbol": "NVDA", "pnl": "12.34"}])
        payload = build_payload(bot, password="pw-12345678")
        self.assertTrue(payload["daytrade"])
        self.assertNotIn("4452.34", json.dumps({k: v for k, v in payload.items() if k != "secret"}))
        self.assertEqual(json.loads(decrypt("pw-12345678", payload["secret"]))["daytrade"]["equity"], "4452.34")

    def test_public_log_has_no_amounts(self):
        bot = self.make_bot()
        bot.cfg = replace(bot.cfg, daytrade=DT)
        sd = bot.cfg.run.state_dir
        write_daytrade(sd, trades=[{"date": "2026-12-16", "symbol": "NVDA", "qty": 17, "entry": "181.20", "exit": "184.60",
                                    "stop": "179.50", "pnl": "57.12", "reason": "target",
                                    "opened": "2026-12-16T15:05:10+00:00", "closed": "2026-12-16T16:40:00+00:00",
                                    "basis": {"bar": "10:05", "close": "181.02", "orHigh": "180.10", "pctOver": "0.51",
                                              "tossClose": "181.00", "tossOrHigh": "180.00", "stopRule": "or-mid",
                                              "target": "2R", "minVolX": "0", "volX": None}}])
        eng = json.loads((sd / "daytrade_engine.json").read_text(encoding="utf-8"))
        eng["paper"]["day"]["watch"] = {"at": "2026-12-16T15:35:10.123+00:00", "bar": "10:30", "note": "secret note",
                                        "until": "2026-12-16T20:30:00+00:00", "scanSec": float("nan"), "items": [
            {"symbol": "AMD", "pctOver": "-0.42", "volX": "1.10", "needVolX": "1.5", "breakout": False, "volumeOk": False,
             "close": "163.20", "spent": True, "bars": ["-1.5", "0.3", "NaN"], "news": "Nvidia earnings tonight"},
            {"symbol": "META", "pctOver": "-1.00", "volX": None, "needVolX": None, "breakout": False, "volumeOk": True,
             "news": "earnings", "bars": ["-9"] * 6 + ["-0.5"] * 24}]}
        eng["paper"]["day"]["skipped"] = [{"symbol": "AMD", "at": "2026-12-16T15:10:00+00:00",
                                           "reason": "risk BLOCK: loss: 12 shares x $5.27 risk a share = $63.20 at the stop, over your $50.00 max loss"}]
        (sd / "daytrade_engine.json").write_text(json.dumps(eng), encoding="utf-8")
        log = build_payload(bot, password="pw-12345678")["daytradeLog"]
        t = log["trades"][0]
        self.assertEqual((t["symbol"], t["opened"], t["closed"], t["reason"], t["r"]), ("NVDA", "10:05", "11:40", "target", "2.00"))
        self.assertEqual((t["basis"]["pctOver"], t["basis"]["tossPctOver"]), ("0.51", "0.56"))
        self.assertEqual(log["skipped"], [{"symbol": "AMD", "at": "10:10", "reason": "risk BLOCK", "risk": ["loss"]}])  # 분류 단어만, 금액 없음
        self.assertEqual(log["recaps"], [])  # journal 이 아직 없으면 빈 복기
        v = log["volume"]  # 거래량 기준: R·표본만 (금액·수량 키 없음)
        self.assertEqual((v["minVolX"], [c["verdict"] for c in v["thresholds"]]), (1.5, ["데이터 부족"] * 3 + ["현재", "데이터 부족"]))
        self.assertEqual(set(v["buckets"][0]), {"label", "n", "win", "avgR", "totalR"})
        w = log["watch"]
        self.assertEqual((w["at"], w["bar"], w["note"], w["atIso"], w["until"], w["scanSec"]),  # 모르는 note·NaN 은 뺌
                         ("10:35", "10:30", None, "2026-12-16T15:35:10+00:00", "2026-12-16T20:30:00+00:00", None))
        self.assertEqual(w["items"][0], {"symbol": "AMD", "pctOver": "-0.42", "volX": "1.10", "needVolX": "1.5", "breakout": False,
                                         "volumeOk": False, "error": None, "news": None, "spent": True, "bars": []})  # news 는 꼬리표 코드만  # 가격 빼고, 숫자 아닌 % 는 통째로 버림
        self.assertEqual(w["items"][1]["bars"], ["-0.50"] * 24)  # 최근 24개만
        self.assertEqual(w["items"][1]["news"], "earnings")
        json.dumps(log, allow_nan=False)
        self.assertEqual(log["positions"], [])
        led = sd / "daytrade.json"  # 장부는 첫 청산 전엔 없다: 그래도 감시 현황은 보여야 함
        saved = led.read_bytes()
        led.unlink()
        self.assertEqual(build_payload(bot, password="pw-12345678")["daytradeLog"]["watch"]["bar"], "10:30")
        led.write_bytes(saved)
        eng = json.loads((sd / "daytrade_engine.json").read_text(encoding="utf-8"))
        eng["paper"]["position"] = {"symbol": "TSLA", "qty": 5, "entry": "400.10", "stop": "398.00", "target": "404.30",
                                    "opened": "2026-12-16T15:40:00+00:00",
                                    "basis": {"bar": "10:35", "close": "400.05", "orHigh": "399.17", "pctOver": "0.22",
                                              "tossClose": "400.00", "tossOrHigh": "399.00", "stopRule": "or-mid", "target": "2R"}}
        eng["paper"]["positions"] = [eng["paper"].pop("position"),
                                     {"symbol": "SHOP", "qty": 17, "exit_qty": 0, "entry": "171.13", "stop": "168.24", "target": "175.89",
                                      "opened": "2026-12-16T16:05:00+00:00", "last": "172.40"}]
        (sd / "daytrade_engine.json").write_text(json.dumps(eng), encoding="utf-8")
        log = build_payload(bot, password="pw-12345678")["daytradeLog"]
        p = log["positions"][0]
        self.assertEqual((p["symbol"], p["opened"], p["basis"]["pctOver"], p["basis"]["tossPctOver"]), ("TSLA", "10:40", "0.22", "0.25"))
        self.assertEqual([(q["symbol"], q["opened"], q["basis"]) for q in log["positions"][1:]], [("SHOP", "11:05", None)])
        for secret in ("400.1", "398", "404.3", "400.05", "399.17", "171.13", "168.24", "175.89", "172.4", "17"):
            self.assertNotIn(secret, json.dumps(log["positions"]))
        # 실시간 경로(/api/daytrade): 같은 공개 기록 + 보유 상세는 비밀번호 암호문으로만
        live = live_daytrade_fetcher(sd, DT, "pw-12345678")()
        box = live.pop("secret")
        self.assertEqual(live["positions"], log["positions"])
        for secret in ("171.13", "168.24", "175.89", "172.4"):
            self.assertNotIn(secret, json.dumps(live))
        got = json.loads(decrypt("pw-12345678", box))["daytrade"]["positions"]
        self.assertEqual([(q["symbol"], q["qty"], q["last"]) for q in got], [("TSLA", 5, None), ("SHOP", 17, "172.40")])
        self.assertNotIn("secret", live_daytrade_fetcher(sd, DT, "")())  # 비밀번호 없으면 안 붙임
        eng["paper"]["positions"] = []
        (sd / "daytrade_engine.json").write_text(json.dumps(eng), encoding="utf-8")
        (sd / "daytrade").mkdir(exist_ok=True)
        (sd / "daytrade" / "journal.jsonl").write_text(json.dumps({"kind": "trade", "paper": True, "date": "2026-12-16", "symbol": "NVDA",
            "entry_time": "10:05", "exit_reason": "target", "pnl_r": "2.00", "fill_price": "181.20"}) + "\n", encoding="utf-8")
        log = build_payload(bot, password="pw-12345678")["daytradeLog"]
        self.assertEqual((log["recaps"][0]["date"], log["recaps"][0]["totalR"]), ("2026-12-16", "2.00"))
        (sd / "daytrade" / "journal.jsonl").unlink()  # 아래 journal 공개본 검사는 빈 journal 에서 시작
        text = json.dumps(log)
        for secret in ("181.2", "184.6", "179.5", "57.12", "17", "4497", "63.2", "180.1", "163.2"):
            self.assertNotIn(secret, text)

        pub = FakePublisher()
        dash = bot.dashboard = Dashboard(pub, "pw-12345678", account_minutes=5)
        self.broker.holdings_all = lambda: {"items": []}
        self.at(2026, 10, 7, 10, 0)
        dash.publish(bot, "start")
        self.at(2026, 10, 7, 10, 5)
        dash.refresh_account(bot)  # 그대로면 안 올림
        self.assertEqual(pub.puts, ["dashboard: start"])
        write_daytrade(bot.cfg.run.state_dir, trades=[{"date": "2026-12-16", "symbol": "NVDA", "pnl": "12.34"}], entries=2)
        self.at(2026, 10, 7, 10, 10)
        dash.refresh_account(bot)  # 계좌는 그대로지만 단타가 바뀜
        self.assertEqual(pub.puts, ["dashboard: start", "dashboard: account"])
        eng = json.loads((sd / "daytrade_engine.json").read_text(encoding="utf-8"))
        eng["paper"]["day"]["watch"] = {"at": "2026-12-16T15:40:20+00:00", "bar": "10:35", "note": None, "items": []}
        (sd / "daytrade_engine.json").write_text(json.dumps(eng), encoding="utf-8")
        self.at(2026, 10, 7, 10, 15)
        dash.refresh_account(bot)  # 장부는 그대로지만 감시 현황(공개)이 바뀜 → 비밀번호 없는 화면에도 5분 안에
        self.assertEqual(pub.puts, ["dashboard: start", "dashboard: account", "dashboard: account"])
        self.assertIn("daytrade-journal.json", pub.extras[-1])  # 공개 journal 도 같이 올라감
        from laoer.dashboard import JOURNAL_CSV, JOURNAL_JSON, journal_files
        from laoer.daytrade import journal as J
        J.append(bot.cfg.run.state_dir / "daytrade" / "journal.jsonl", J.candidate_row(
            date="2026-12-16", symbol="AMD", entry_time="10:10", basis=None, reason="AI: 12주 사면 $63 손실", params={}))
        files = journal_files(bot.cfg.run.state_dir, DT)
        doc = json.loads(files[JOURNAL_JSON])
        self.assertEqual(doc["rows"][0]["reject_reason"], "AI")
        self.assertNotIn("fill_price", doc["fields"])
        self.assertTrue(files[JOURNAL_CSV].decode("utf-8-sig").startswith("kind,paper,date,symbol"))


class KrWatchPublicTest(unittest.TestCase):
    def test_only_percent_fields_go_out(self):
        from laoer.dashboard import _krtrade_watch
        w = {"at": "2026-12-17T09:50:00", "until": "2026-12-17T14:50:00", "scanSec": 95, "cash": 999, "items": [
            {"symbol": "294570", "pctOver": "0.42", "volX": "2.10", "hitAt": "09:45", "age": 5, "bars": ["-1.2", "NaN", "0.42"],
             "or_high": 34700, "price": 35050, "qty": 3},
            {"symbol": "<script>", "pctOver": "1"}]}
        out = _krtrade_watch(w, "2026-12-17")
        self.assertEqual(out, {"atIso": "2026-12-17T09:50:00+09:00", "until": "2026-12-17T14:50:00+09:00", "scanSec": 95, "items": [
            {"symbol": "294570", "pctOver": "0.42", "volX": "2.10", "hitAt": "09:45", "age": 5, "bars": ["-1.20", "0.42"]}]})
        self.assertIsNone(_krtrade_watch(w, "2026-12-18"))  # 지난 거래일 것은 안 올림


class PaperLabsPublicTest(unittest.TestCase):
    def test_public_has_no_symbols_or_dollars_and_gap_only_is_one_trade(self):
        from laoer.dashboard import _gap_flags, paper_labs
        with tempfile.TemporaryDirectory() as t:
            lab = Path(t) / "state-paper" / "retest"
            lab.mkdir(parents=True)
            (lab / "daytrade.json").write_text(json.dumps({"paper": {"trades": [{"pnl": "72", "date": "2026-12-21"}], "params": {"entry_mode": "retest"}}}), encoding="utf-8")
            (lab / "daytrade_engine.json").write_text(json.dumps({"paper": {"day": {"date": "2026-12-21", "entries": [1], "retest_pend": {"AXON": []},
                "skipped": [{"symbol": "AXON", "reason": "되돌림 기다림", "at": "2026-12-21T14:50:16+00:00"}]},
                "positions": [{"symbol": "AXON", "entry": "440.1", "stop": "436", "last": "441", "qty": 3, "opened": "2026-12-21T14:55:00+00:00"}]}}), encoding="utf-8")
            dt = SimpleNamespace(budget_usd=D(7200), max_trades_per_day=3)
            pub, sec = paper_labs(Path(t) / "state", dt)[0], paper_labs(Path(t) / "state", dt, secret=True)[0]
            self.assertEqual((pub["pct"], pub["todayPct"], pub["entries"], pub["pend"]), ("1.00", "1.00", 1, 1))
            self.assertNotIn("AXON", json.dumps(pub))
            self.assertNotIn("440", json.dumps(pub))
            self.assertEqual((sec["positions"][0]["symbol"], sec["equity"]), ("AXON", "7272"))
        f = _gap_flags(SimpleNamespace(entry_mode="none", gap_follow=True, gap_risk_limits=False, max_trades_per_day=3))
        self.assertEqual((f["gapOnly"], f["maxTrades"]), (True, 1))
