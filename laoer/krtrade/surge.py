"""국장 '거래대금 상위 돌파' 모의 봇 (모의 실험실 krsurge 전용, [krtrade] entry_mode = "surge"). 주문 기능 없음.

친구의 가상매매 규칙을 국장 스킬과 사용자 한도에 맞춘 것 (2026-12-24 사용자 요청). 비교: market-data scripts/analysis-kr-surge-2026-12-24.py
- 감시: 2분마다 거래대금 순위(보통주만)에서 20위 안 편입, 30위 밖 2번 연속이면 제외, 10분 뒤 재편입, 최대 40종목 (친구)
- 신호: 15분 시가 범위 고가 위에서 끝난 첫 5분봉 + 거래량 배수, 09:15~14:50 (국장 스킬 entry.evaluate 그대로)
- 매수: 신호 15분 안, 범위 고가 +2% 안, 새 호가의 매도1호가. 손절 5%·목표 6% (친구), 매도는 매수1호가
- 2026-12-30 부터 모의는 설정(paper-lab/krsurge.toml)으로 돌파 09:35~10:00 만, 손절 7%·목표 10% (사용자 결정). 코드 기본값(위)은 12-29 까지의 규칙.
  과거 63일 672조합 중 고른 것이라 근거 약함 (+78,846원, 36건, 판단 불가). C:\\mode\\krsurge-five-2026-12-29
- 수량·한도: 국장 스킬 size_trade + 설정 [krtrade.skill], 동시 보유 최대 3종목·15:18 정리 (사용자)

위쪽 함수들은 비교 스크립트도 그대로 불러 쓴다 (모의와 비교가 같은 규칙이 되게).
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal

from . import skill as sk  # 먼저: vendor 경로를 끼운다

from krcommon import bars as kbars, krx, liquidity  # noqa: E402

from ..daytrade import journal
from ..daytrade.papertoss import QuoteOnlyToss, TossError  # 조회 전용. 주문 클라이언트 모듈은 여기서 안 부른다 (tests/test_kr_engine 이 검사)
from ..notify import Message
from .engine import KrTrader, _review

log = logging.getLogger(__name__)

TOP_IN, TOP_OUT, MISSES, REJOIN_MIN, WATCH_MAX = 20, 30, 2, 10, 40
STOP_PCT, TARGET_PCT, CHASE_PCT, MAX_POS = 5, 6, 2, 3
FRESH_MIN = 15  # 국장 스킬 today.py STALE_MINUTES
RANK_SEC, BOOK_SEC = 120, 10  # 순위 조회 간격(친구), 이보다 오래된 호가로는 안 삼 (Claude 가 정함)
BUSY_SEC = 10  # 매분 이 초까지는 보유 종목 시세를 안 묻는다: 429 가 여기 몰리고(12-28~29 에 203번 중 154번), 걸리면 10분간 7초에 1건으로 느려진다


class Hold(Exception):
    """매수 보류: 사유 코드 + 설명."""

    def __init__(self, code: str, text: str = ""):
        super().__init__(f"{code}: {text}")
        self.code = code


def update_watch(w: dict, ranked: list[str], now: datetime, held=()) -> tuple[list[str], list[str]]:
    """감시 목록 갱신 → (편입, 제외). w = {"on": {종목: 연속 이탈 횟수}, "off": {종목: 제외 시각}}. ranked = 거를 것을 거른 거래대금 순위."""
    on, off = w.setdefault("on", {}), w.setdefault("off", {})
    near, gone = set(ranked[:TOP_OUT]), []
    for s in list(on):
        on[s] = 0 if s in near or s in held else on[s] + 1
        if on[s] >= MISSES:
            del on[s]
            off[s] = now.isoformat(timespec="seconds")
            gone.append(s)
    new = []
    for s in ranked[:TOP_IN]:
        if s in on or len(on) >= WATCH_MAX or (s in off and now - datetime.fromisoformat(off[s]) < timedelta(minutes=REJOIN_MIN)):
            continue
        on[s] = 0
        new.append(s)
    return new, gone


def signal(bars_1m: list[dict], now: datetime, session, min_volume_x: float, cfg: dict) -> dict:
    """국장 스킬 진입 판정 그대로 (15분 시가 범위, 5분봉)."""
    return sk._vendor_module("trader-kr-entry", "entry").evaluate(
        {"symbol": "", "bars": bars_1m}, now, session, min_volume_x=min_volume_x or None, cfg=cfg)


def check_price(price, level: float, age_min: int) -> None:
    if age_min > FRESH_MIN:
        raise Hold("STALE_SIGNAL", f"신호 뒤 {age_min}분")
    if price <= level:
        raise Hold("BACK_BELOW", "범위 고가 아래로 되돌아옴")
    if price > level * (1 + CHASE_PCT / 100):
        raise Hold("CHASE", f"범위 고가보다 {(float(price) / level - 1) * 100:.1f}% 위")


def check_slots(sym: str, entries: list[dict], n_open: int, cfg: dict) -> None:
    if any(e["symbol"] == sym for e in entries):
        raise Hold("DUPLICATE", "오늘 이미 산 종목")
    if n_open >= MAX_POS:
        raise Hold("MAX_POSITIONS", f"보유 {n_open}종목")
    if len(entries) >= int(cfg["max_trades_per_day"]):
        raise Hold("MAX_TRADES", f"오늘 {len(entries)}번 삼")


def plan(sym: str, price, cfg: dict, cash: int, used_loss: int, *, book=None, upper=None, stop=STOP_PCT, target=TARGET_PCT) -> dict:
    """손절·목표(스킬 exit.compute)와 수량(스킬 size_trade). used_loss = 오늘 진입들이 이미 쓴 손실 한도."""
    if price < 1000:
        raise Hold("PLAN", "1,000원 아래 종목 (국장 스킬 scan --min-price)")
    ex, sz = sk._vendor_module("trader-kr-exit", "exit"), sk._vendor_module("trader-kr-budget", "size")
    try:
        p = ex.compute(price, "pct", stop, "price", float(price) * (1 + target / 100), upper_limit=upper,
                       commission_rate=cfg["commission_rate"], sell_tax_rate=cfg["sell_tax_rate"])
        s = sz.size_trade({**p, "symbol": sym}, cfg, cash=cash, book=book)
    except (ex.PlanError, sz.SizeError) as e:
        raise Hold("PLAN", str(e)) from e
    if s["refusal"]:
        raise Hold("CASH" if s["bound_by"] == "현금" and not s["qty"] else "SIZE", s["refusal"])
    if used_loss + s["max_loss"] > cfg["max_daily_loss_krw"]:
        raise Hold("DAILY_LOSS", f"오늘 쓴 {used_loss:,}원 + 이번 {int(s['max_loss']):,}원")
    return {**p, "qty": s["qty"], "max_loss": int(s["max_loss"])}


def used_loss(entries: list[dict], closed: list[dict]) -> int:
    """오늘 쓴 손실 한도: 진입마다 계획한 손절 손실과 실제로 난 손실 중 큰 쪽의 합 (밀려 체결된 손절도 센다)."""
    real = {c["id"]: -int(c["pnl"]) for c in closed}
    return sum(max(int(e["max_loss"]), real.get(e["order_id"], 0)) for e in entries)


# ---------------------------------------------------------------- 모의 봇

class SurgeQuotes(QuoteOnlyToss):
    """모의용 조회 전용 클라이언트 + 국장 순위·종목 정보·유의사항·가격제한·장 달력 (모두 GET, 계좌·주문은 그대로 막힘)."""
    MORE = re.compile(r"/api/v1/(rankings|stocks|stocks/[0-9A-Z]{6}/warnings|price-limits|market-calendar/KR)")

    def _allowed(self, path: str) -> bool:
        return super()._allowed(path) or bool(self.MORE.fullmatch(path))

    def get(self, path: str, **params):
        return self._call("GET", path, params=params or None, retry=False)["result"]

    def candles(self, symbol, interval="1m", count=200, before=None):
        """vendor bars.fetch_1m 이 부르는 모양: (봉 목록 최신순, nextBefore)."""
        r = self.get("/api/v1/candles", symbol=symbol, interval=interval, count=count, adjusted="true", before=before)
        return r.get("candles") or [], r.get("nextBefore")


class SurgeTrader(KrTrader):
    """장부·손절 감시·정리·일지는 KrTrader 그대로. 감시 목록, 진입, 매수1호가 매도, 장 마감 요약만 다르다."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.q = self.skill.quote_toss
        self._forget()

    def _forget(self) -> None:
        """하루짜리 기억 (재시작하면 다시 받는다)."""
        self._ses = self._ses_at = self._rank_at = self._ranked = self._slot = None
        self._info, self._hi, self._done = {}, {}, set()  # 종목 정보, 시가 범위 고가, 오늘은 더 볼 것 없는 종목

    def _new_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        if (self.st.get("surge") or {}).get("date") != today:
            self.st["surge"] = {"date": today, "watch": {}, "seen": {}, "adds": 0, "buys": 0, "fails": {}}
            self._forget()
            for f in (self.dir / "1m").glob("*.json"):  # 어제 봉이 남아 있으면 fetch_1m 이 그 사이를 다 받는다
                f.unlink()
        super()._new_day(now)

    def _session(self, now: datetime):
        """오늘 장 시간 (krx.Session). 휴장이거나 아직 못 받았으면 None → 아무것도 안 한다."""
        if now.weekday() >= 5 or now.hour < 8:
            return None
        if self._ses is None and (self._ses_at is None or (now - self._ses_at).total_seconds() >= 60):
            self._ses_at = now
            try:
                doc = self.q.get("/api/v1/market-calendar/KR")["today"]
                if doc["date"] != now.date().isoformat():
                    raise krx.KrxError(f"장 달력 날짜가 오늘이 아님: {doc['date']}")
                self._ses = (krx.session_from_calendar_day(doc),)
                log.info("장 달력: %s", self._ses[0].to_doc() if self._ses[0] else "휴장")
            except (TossError, krx.KrxError, KeyError, TypeError) as e:
                self._fail("장 달력", e)
        return self._ses[0] if self._ses else None

    def _fail(self, what: str, e: Exception) -> str:
        code = "API_429" if getattr(e, "status", None) == 429 else "QUOTE_FAIL"
        n = self.st["surge"]["fails"]
        n[code] = n.get(code, 0) + 1
        log.warning("%s 조회 실패 (%s): %s", what, code, e)
        return code

    def _maybe_scan(self, now: datetime) -> None:
        ses = self._session(now)
        if ses is None or not ses.open_dt + timedelta(minutes=2) <= now < ses.auction_dt:
            return
        if self.kt.surge_until and now > datetime.combine(now.date(), time.fromisoformat(self.kt.surge_until)) + timedelta(minutes=FRESH_MIN + 1):
            return  # 살 시간이 지났음: 순위·봉 조회를 안 한다 (보유 감시는 따로 돈다)
        if self._rank_at is None or (now - self._rank_at).total_seconds() >= RANK_SEC:
            self._rank_at = now
            self._rank(now)
        cfg = self.skill.config()
        slot = int((now - ses.open_dt).total_seconds() - 10) // 300  # 5분봉이 끝나고 10초 뒤 한 번 (매분 4초쯤 429 가 몰린다, 2026-12-24 오전 krgap1)
        if slot == self._slot or self._closed_window(now, ses, cfg):
            return
        self._slot = slot
        todo = [s for s in self.st["surge"]["watch"].get("on", {}) if s not in self._done]
        if not todo:
            return
        try:
            last = {x["symbol"]: float(x["lastPrice"]) for x in self.q.get("/api/v1/prices", symbols=",".join(todo))}
        except (TossError, KeyError, TypeError, ValueError) as e:
            self._fail("현재가", e)
            return
        for sym in todo:
            self._watch_every(self.kt.watch_sec)  # 훑는 동안에도 손절 감시
            if sym in last and last[sym] > self._hi.get(sym, 0):  # 범위 고가 아래면 봉을 받을 필요 없음
                self._check(sym, last[sym], ses, cfg)

    @staticmethod
    def _closed_window(now, ses, cfg) -> list[str]:
        return sk._vendor_module("trader-kr-risk", "check").window_check(now, ses, cfg)[0]

    # ------------------------------------------------------------ 감시 목록

    def _rank(self, now: datetime) -> None:
        """거래대금 순위로 감시 목록 갱신. 실패·모자란 응답·앞과 같은 응답은 없던 일로 (이탈로 세지 않음)."""
        try:
            r = self.q.get("/api/v1/rankings", type="MARKET_TRADING_AMOUNT", marketCountry="KR", duration="1d",
                           excludeInvestmentCaution="true", count=100)
            # 1d = 오늘 누적 (realtime 은 최근 몇 분만의 순위라 비교 때 쓴 누적 거래대금과 다르다, 2026-12-24 확인)
            syms, at = [x["symbol"] for x in r["rankings"]], r["rankedAt"]
            if at == self._ranked:
                return
            if ask := [s for s in syms if s not in self._info]:
                got = {x["symbol"]: x for x in self.q.get("/api/v1/stocks", symbols=",".join(ask))}
                self._info.update({s: got.get(s, {}) for s in ask})
        except (TossError, KeyError, TypeError) as e:
            self._fail("거래대금 순위", e)
            return
        ok = sk._vendor_module("trader-kr-scanner", "scan").stock_ok
        good = [s for s in syms if ok(self._info[s]) and "스팩" not in self._info[s].get("name", "")
                and self._info[s].get("listDate") != self.st["day"]]  # 상장 첫날은 가격제한폭이 달라(60~400%) 뺀다: 비교 자료에도 없음
        if len(good) < TOP_OUT:
            log.warning("거래대금 순위가 모자람 (%d종목): 이번은 건너뜀", len(good))
            return
        self._ranked, d = at, self.st["surge"]
        new, gone = update_watch(d["watch"], good, now, {p["symbol"] for p in self.st["positions"]})
        pos = {s: i for i, s in enumerate(good)}
        d["watch"]["on"] = dict(sorted(d["watch"]["on"].items(), key=lambda x: pos.get(x[0], 999)))  # 자리가 모자라면 순위 높은 것부터 (비교와 같게)
        d["adds"] += len(new)
        for kind, syms in (("편입", new), ("제외", gone)):
            for s in syms:
                name = d["seen"].setdefault(s, self._info.get(s, {}).get("name") or s)
                journal.append(self.dir / "watch.jsonl", {"at": now.isoformat(timespec="seconds"), "kind": kind, "symbol": s, "name": name,
                                                          "rank": good.index(s) + 1 if s in good else None}, fields=None)
        if new or gone:
            log.info("감시 %d종목: 편입 %s, 제외 %s", len(d["watch"]["on"]), new, gone)

    # ------------------------------------------------------------ 진입

    def _check(self, sym: str, last: float, ses, cfg: dict) -> None:
        c = {"symbol": sym, "name": self.st["surge"]["seen"].get(sym), "signal_time": None}
        try:
            now = self.clock()
            bars, _ = kbars.fetch_1m(self.q, sym, ses.open_dt, now, str(self.dir / "1m"), now_kst=now)
            r = signal(bars, now, ses, self.kt.min_volume_x, cfg)
            if (r["opening_range"] or {}).get("complete"):
                self._hi[sym] = r["level"]
            t = r["trigger"]
            if not t:
                b = r["_bars"][-1] if r["_bars"] else None
                if r["level"] and b and b["slot"] * 5 >= r["or_minutes"] and b["c"] > r["level"]:
                    c["signal_time"] = krx.hm(b["end"].time())
                    raise Hold("VOLUME_LOW", "범위 고가 위에서 끝났지만 거래량이 모자람")
                return
            if (self.kt.surge_from and t["time"] < self.kt.surge_from) or (self.kt.surge_until and t["time"] > self.kt.surge_until):
                self._done.add(sym)  # 첫 돌파만 본다: 시간대 밖이면 오늘 이 종목은 끝
                return
            c.update(signal_time=t["time"], signal_price=t["price"], age=r["minutes_since"])
            if r["minutes_since"] > FRESH_MIN:
                self._done.add(sym)  # 첫 돌파가 이미 지나감
            self._buy(c, r["level"], last, ses, cfg)
            self._done.add(sym)
        except Hold as h:
            self._reject(c, str(h))
        except (TossError, krx.KrxError, kbars.BarError, KeyError, TypeError, ValueError) as e:
            self._reject(c, f"{self._fail(sym, e)}: {e}")

    def _buy(self, c: dict, level: float, last: float, ses, cfg: dict) -> None:
        sym, entries = c["symbol"], [o for o in self.st["orders"] if o.get("kind") == "entry"]
        check_slots(sym, entries, len(self.st["positions"]), cfg)
        check_price(last, level, c["age"])  # 조회를 더 하기 전에 먼저 거른다
        risk = sk._vendor_module("trader-kr-risk", "check")
        why, warns, _, upper = risk.status_reasons(sym, {
            "stock": (self.q.get("/api/v1/stocks", symbols=sym) or [None])[0],
            "warnings": self.q.get(f"/api/v1/stocks/{sym}/warnings"),
            "price_limits": self.q.get("/api/v1/price-limits", symbol=sym)}, self.st["day"], cfg)
        if why:
            raise Hold("VI" if any("VI 발동" in w for w in why) else "WARNING", why[0])
        self._watch_every(self.kt.watch_sec)
        book = self.q.orderbook(sym)
        now = self.clock()
        asks = liquidity.levels(book)[0]
        if not asks or not self._fresh(book, now):
            raise Hold("STALE_QUOTE", f"호가 시각 {book.get('timestamp')}, 매도 호가 {len(asks)}개")
        if out := self._closed_window(now, ses, cfg):
            raise Hold("STALE_SIGNAL", out[0])
        check_price(asks[0][0], level, c["age"])
        p = plan(sym, asks[0][0], cfg, int(self.st["cash"]),
                 used_loss(entries, self.st["closed"]), book=book, upper=upper, stop=self.kt.surge_stop_pct, target=self.kt.surge_target_pct)
        fill, stop, qty = int(p["entry"]), int(p["stop"]), int(p["qty"])
        fee = krx.trade_costs(fill, fill, qty, cfg["commission_rate"], 0)["buy_fee"]
        self._enter({**c, "plan": p, "sim": {"verdict": "안 봄"}}, now, fill, qty, stop, p["max_loss"], fee, warns)
        self.st["positions"][-1]["setup"] = "surge"
        self.st["surge"]["buys"] += 1

    @staticmethod
    def _fresh(book: dict, now: datetime) -> bool:
        return bool(book.get("timestamp")) and abs((now - krx.parse_iso(book["timestamp"])).total_seconds()) <= BOOK_SEC

    # ------------------------------------------------------------ 손절 감시: 보유 종목을 한 번에 조회

    def _watch(self, now: datetime) -> None:
        held = [p["symbol"] for p in self.st["positions"]]
        if held and now.second < BUSY_SEC:
            return
        px, err = {}, None
        if held:
            try:
                px = {x["symbol"]: Decimal(str(x["lastPrice"])) for x in self.q.get("/api/v1/prices", symbols=",".join(held)) if x.get("lastPrice")}
            except Exception as e:  # noqa: BLE001 — 아래 엔진이 종목마다 '시세 실패'로 다룬다 (정리 시각 판단은 그대로)
                err = e

        def price(sym):
            if err:
                raise err
            return px.get(sym)
        self.skill.price = price
        super()._watch(now)

    # ------------------------------------------------------------ 청산: 매수1호가

    def _exit(self, pos: dict, reason: str, fill: int, now: datetime, real: dict | None = None) -> None:
        """새 매수1호가에 판다. 호가를 못 받거나 오래됐으면 엔진 계산(현재가·목표가), 매수 호가가 하나도 없으면(하한가) 못 판 것으로 둔다.
        shortcut: VI 로 멈춘 2분에도 매수1호가에 팔린 것으로 친다, 실거래로 옮기면 단일가 체결로 바꿔야 함."""
        try:
            book = self.q.orderbook(pos["symbol"])
            if self._fresh(book, now):
                bids = liquidity.levels(book)[1]
                if not bids:
                    self._warn("매수 호가 없음", f"{pos['symbol']} 매수 호가가 없어 못 팔았습니다 (다음 바퀴에 다시)")
                    return
                fill = int(bids[0][0])
        except Exception as e:  # noqa: BLE001 — 호가가 어떻게 깨져도 손절·정리는 나간다
            self._fail(pos["symbol"] + " 매도 호가", e)
        super()._exit(pos, reason, fill, now, real)

    # ------------------------------------------------------------ 장 마감 요약

    def _maybe_close_day(self, now: datetime) -> None:
        today, d = now.date().isoformat(), self.st["surge"]
        if self.st.get("summary_sent") == today:
            return
        ses = self._session(now)
        if ses is None or now < ses.close_dt + timedelta(minutes=10):
            return
        self.st["summary_sent"] = today
        if not d["seen"] and not d["fails"]:
            return  # 장이 끝난 뒤에 켠 날
        closed = [x for x in self.st["closed"] if x["date"] == today]
        holds = Counter(k.rsplit("|", 1)[1] for k in self.st["logged"])
        self._send(Message(f"{self.tag} {today} 장 마감 요약", [
            f"감시 {len(d['seen'])}종목, 편입 {d['adds']}번, 매수 전환 {d['buys']}번",
            "보류 사유: " + (", ".join(f"{HOLD_KO.get(k, k)} {n}" for k, n in holds.most_common(5)) or "없음"),
            f"오늘 손익 {sum(int(x['pnl']) for x in closed):+,}원, 모의 장부 {self.equity():,}원. 조회 실패 {sum(d['fails'].values())}번 "
            f"(호출 한도 429 {d['fails'].get('API_429', 0)}번)",  # 디스코드 하루 요약에는 여기까지 세 줄이 간다 (PaperNotifier)
            *(l for x in closed for l in _review(x))], "info"))

    def status(self) -> Message:
        m, d = super().status(), self.st.get("surge") or {}
        m.lines[-1] = f"주문: 모의 (거래대금 상위 돌파). 감시 {len((d.get('watch') or {}).get('on', {}))}종목, 오늘 편입 {d.get('adds', 0)}번"
        return m


HOLD_KO = {"VOLUME_LOW": "거래량 부족", "CHASE": "너무 오름(+2% 넘음)", "STALE_SIGNAL": "신호가 늦음", "STALE_QUOTE": "호가가 오래됨",
           "BACK_BELOW": "다시 내려옴", "VI": "VI 발동", "WARNING": "투자경고·거래정지", "DUPLICATE": "오늘 이미 삼", "MAX_POSITIONS": "3종목 보유 중",
           "MAX_TRADES": "하루 횟수 끝", "DAILY_LOSS": "하루 손실 한도", "CASH": "현금 부족", "SIZE": "수량·손익비 안 맞음", "PLAN": "계획 불가",
           "API_429": "호출 한도(429)", "QUOTE_FAIL": "시세 조회 실패"}
