"""day-trader-skill-kr 어댑터: vendor/day-trader-skill-kr 의 스크립트를 서브프로세스로 부르고 JSON 을 읽는다.

국장 봇의 나머지는 이 파일만 거쳐 국장 스킬을 쓴다. vendor 파일은 고치지 않는다
(원본: github.com/sinkytiger/day-trader-skill-kr @ vendor/day-trader-skill-kr/VERSION).
미국 스킬(vendor/day-trader-skill)과 섞지 않는다: 규칙(시간·호가·가격제한·비용·종목 상태·공시)은 모두 이 스킬이 정한다.

모든 스크립트는 cwd=workdir 로 돌아 기본 경로 trader-kr/... 가 workdir/trader-kr/... 가 된다.
HOME/USERPROFILE 을 workdir/home 으로 바꿔서, 스킬이 ~ 아래에 두는 토큰·키 파일이 미장 봇이나 사용자 파일과 섞이지 않는다.
키는 config.toml 에서 환경변수로만 넘긴다 (파일로 쓰지 않음). KRX 키는 넘기지 않아 스킬이 KRX 대신 토스 자료를 쓴다.

| 메서드 | 명령 | 쓰는 것 |
| --- | --- | --- |
| start_today | trader-kr-today/today.py --max 3 --sim 3 | trader-kr/today.json `{phase, candidates:[{symbol, verdict, reasons, warnings, signal_time, signal_price, age, plan, size, sim, dir}]}` |
| risk_again | trader-kr-risk/check.py --orders <dir>/orders.json --out <dir>/risk-recheck.json --json | `{results:[{verdict, reasons, warnings}]}` (주문 직전 다시: VI·거래정지·시간·하루 한도) |
| news | trader-kr-news/news.py --symbols S --all --dry-run --json | `{by_symbol:{S:[{hot, tags, report, rcept_no}]}}` 0=있음 1=없음 2=오류(DART 키 없음 등) |
| start_lab | trader-kr-lab/lab.py run --symbols ... --json | 주간 규칙 검증 (제안만) |
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

VENDOR = Path(__file__).resolve().parents[2] / "vendor" / "day-trader-skill-kr"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

from krcommon import krx  # noqa: E402  (vendor: 호가 단위·비용·한국 시간. GET 전용 토스 시세 클라이언트도 vendor 것)
from .. import krtoken  # noqa: E402
from .today_run import patch_session_slots  # noqa: E402

patch_session_slots()  # 봇 안에서 쓰는 session_slots(감시 현황·'샀다면'·손절 정황)도 첫 체결 전 거래량 0 봉을 버림

SKILL_KEYS = set(krx.CONFIG_DEFAULTS)
NEWS_TIMEOUT = 30
RISK_TIMEOUT = 60
TODAY_TIMEOUT = 900       # 처음 재생하는 종목은 1분봉 60거래일을 받느라 종목당 1~4분
LAB_TIMEOUT = 3 * 3600


def _hm(text: str) -> tuple[int, int]:
    h, m = str(text).split(":")[:2]
    return int(h), int(m)


class SkillError(Exception):
    pass


class KrSkill:
    def __init__(self, workdir: Path, kt, toss_id: str, toss_secret: str, *, python: str = sys.executable,
                 runner=subprocess.run, popen=subprocess.Popen):
        self.workdir = Path(workdir)
        self.kt = kt
        self.toss = (kt.toss_client_id or toss_id, kt.toss_client_secret or toss_secret)
        self.python = python
        self.runner = runner
        self.popen = popen

    @property
    def trader(self) -> Path:
        return self.workdir / "trader-kr"

    @property
    def home(self) -> Path:
        return self.workdir / "home"

    def env(self) -> dict:
        e = {k: v for k, v in os.environ.items()
             if k not in ("TOSS_CREDENTIALS", "DART_API_KEY", "KRX_API_KEY", "KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT")}
        e.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                 TOSS_CLIENT_ID=self.toss[0], TOSS_CLIENT_SECRET=self.toss[1])
        if self.kt.dart_api_key:
            e["DART_API_KEY"] = self.kt.dart_api_key
        return e  # KRX 키는 넘기지 않는다(시세·종목은 모두 토스), KIS 키도 안 넘김(실제 주문은 엔진의 broker 만)

    def _cmd(self, rel: str, args: list[str]) -> list[str]:
        if Path(rel).is_absolute():  # today_run.py 는 스스로 토큰 잠금을 끼운다
            return [self.python, rel, *args]
        return [self.python, krtoken.__file__, str(VENDOR / rel), *args]  # 토큰을 봇과 같은 잠금으로 받게 감싼다

    def _run(self, rel: str, args: list[str], timeout: float) -> subprocess.CompletedProcess:
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            return self.runner(self._cmd(rel, args), cwd=self.workdir, env=self.env(), capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise SkillError(f"{Path(rel).name} {timeout:.0f}초 초과") from e

    def _start(self, rel: str, args: list[str], log_name: str):
        self.home.mkdir(parents=True, exist_ok=True)
        self.trader.mkdir(parents=True, exist_ok=True)
        log = open(self.trader / log_name, "w", encoding="utf-8")  # 자식이 끝날 때까지 열어 둔다 (파이프가 차서 멈추지 않게)
        try:
            return self.popen(self._cmd(rel, args), cwd=self.workdir, env=self.env(), stdout=log,
                              stderr=subprocess.STDOUT)
        finally:
            log.close()  # 자식은 자기 핸들을 갖고 있다

    @staticmethod
    def _json(cp: subprocess.CompletedProcess):
        try:
            return json.loads(cp.stdout)
        except ValueError:
            return None

    # ------------------------------------------------------------ 입력 파일

    def write_inputs(self, cash: int, positions: list[dict], orders_today: list[dict]) -> None:
        """스킬이 읽는 설정·계좌·오늘 주문. send_orders 는 늘 false (스킬 broker 로 주문이 나가지 않게)."""
        cfg = {**self.kt.skill, "budget": self.kt.budget_krw, "send_orders": False}  # 나머지는 스킬 기본값
        krx.write_json(str(self.trader / "config.json"), cfg)
        krx.write_json(str(self.trader / "portfolio.json"), {"cash": cash, "positions": positions})
        krx.write_json(str(self.trader / "state" / "broker.json"), {"orders": orders_today})

    def config(self) -> dict:
        """지금 설정 (디스크의 지난 config.json 이 아니라 메모리 값: 재시작 직후에도 새 설정을 쓴다)."""
        return {**krx.CONFIG_DEFAULTS, **self.kt.skill, "budget": self.kt.budget_krw, "send_orders": False}

    # ------------------------------------------------------------ today (스캔부터 위험 점검·타임머신까지)

    def start_today(self):
        """today.py 를 띄운다 (끝날 때까지 기다리지 않음: 그동안 손절 감시를 계속한다)."""
        f = self.trader / "today.json"
        if f.exists():
            f.unlink()  # 지난 결과를 이번 결과로 읽지 않게
        # today.py 를 감싸 부른다 (절대 경로): 거래량 조건(today.py 에 없는 옵션) + 첫 체결 전 거래량 0 봉 버리기
        args = [f"{self.kt.min_volume_x:g}", "--max", "3", "--sim", "3"]  # PASS 후보마다 타임머신
        return self._start(str(Path(__file__).with_name("today_run.py")), args, "today.log")

    def read_today(self) -> dict:
        f = self.trader / "today.json"
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            tail = ""
            try:
                tail = (self.trader / "today.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1]
            except (OSError, IndexError):
                pass
            raise SkillError(f"today.json 없음: {tail or e}"[:300]) from e
        return doc if isinstance(doc, dict) else {}

    def risk_again(self, cand_dir: str) -> tuple[bool, list[str], list[str]]:
        """주문 직전 위험 점검 다시 (그 사이 VI·거래정지·투자경고·시간·하루 한도가 바뀌었을 수 있다)."""
        d = Path(cand_dir)
        cp = self._run("trader-kr-risk/check.py", ["--orders", str(d / "orders.json"), "--out", str(d / "risk-recheck.json"),
                                                   "--status-out", str(d / "status-recheck.json"), "--json"], RISK_TIMEOUT)
        res = ((self._json(cp) or {}).get("results")) or []
        if not res:
            raise SkillError(f"위험 점검 실패: {(cp.stderr or cp.stdout).strip()[-200:]}")
        r = res[0]
        return r.get("verdict") == "PASS", list(r.get("reasons") or []), list(r.get("warnings") or [])

    def news(self, symbol: str) -> list[dict]:
        """그 종목의 최근 DART 공시 (바로 앞 평일부터). DART 키가 없거나 실패하면 SkillError."""
        cp = self._run("trader-kr-news/news.py", ["--symbols", symbol, "--all", "--dry-run", "--json"], NEWS_TIMEOUT)
        doc = self._json(cp)
        if cp.returncode not in (0, 1) or not isinstance(doc, dict):
            raise SkillError(f"DART 공시 확인 실패: {(cp.stderr or cp.stdout).strip()[-200:]}")
        return list((doc.get("by_symbol") or {}).get(symbol) or [])

    def start_lab(self, symbols: list[str]):
        return self._start("trader-kr-lab/lab.py", ["run", "--symbols", ",".join(symbols), "--json"], "lab.log")

    def read_lab(self) -> dict:
        text = (self.trader / "lab.log").read_text(encoding="utf-8", errors="replace")
        i = text.find("{")
        if i < 0:
            raise SkillError(f"lab 결과 없음: {text.strip()[-200:]}")
        return json.loads(text[i:])

    def watch_rows(self, since: float, limit: int = 60) -> tuple[list[dict], dict]:  # 60 = 감시 목록 전체 (미장과 같은 상한, 표시 전용)
        """화면 '감시 현황'용 (표시 전용, % 와 배수만): (종목 행, 종목명). 방금 스캔(since 이후)이 받아 둔
        1분봉 캐시를 스킬 함수(세션·5분봉·시가 범위 돌파)로 다시 본다. 토스 호출 없음."""
        from krcommon import bars as kbars, data
        spec = importlib.util.spec_from_file_location("kr_scan", VENDOR / "trader-kr-scanner" / "scan.py")
        scan = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scan)
        doc = json.loads((self.trader / "today" / "watchlist.json").read_text(encoding="utf-8"))
        cutoff = datetime.strptime(doc["as_of"], "%Y-%m-%d %H:%M")
        session = data.session_for(cutoff.date(), online=False, path=str(self.trader / "cache" / "calendar.json"))
        n = int(doc["or_minutes"]) // 5
        open_ts = krx.ts_of(session.open_dt)
        cache_dir = self.trader / "cache" / "toss" / "1m"
        rows = []
        for f in cache_dir.glob("*.json"):
            if f.stat().st_mtime < since:  # 이번 스캔이 안 본 종목
                continue
            c = kbars.load_cache(str(cache_dir), f.stem)
            if not c:
                continue
            day = kbars.rows_to_bars({e: r for e, r in c["rows"].items() if e >= open_ts})
            slots = [b for b in kbars.session_slots(day, session, now_kst=cutoff) if b["complete"]]
            if len(slots) <= n or any(b["slot"] != k for k, b in enumerate(slots)):
                continue
            hit = scan.orb_hit(slots, n)
            top = max(b["h"] for b in slots[:n])
            or_vol = sum(b["v"] for b in slots[:n]) / n
            pct = lambda b: f"{(b['c'] / top - 1) * 100:.2f}"  # noqa: E731
            h, m = _hm(hit["at"]) if hit else (0, 0)
            rows.append({"symbol": f.stem, "pctOver": pct(slots[-1]),
                         "volX": f"{slots[-1]['v'] / or_vol:.2f}" if or_vol > 0 else None,
                         "hitAt": hit["at"] if hit else None,
                         "age": int((cutoff - cutoff.replace(hour=h, minute=m)).total_seconds() // 60) if hit else None,
                         "bars": [pct(b) for b in slots[n:]][-24:]})

        # 방금 돌파(15분 안, 새것 4개) → 아직 안 넘은 종목을 사는 가격에 가까운 순 → 남는 자리에 나머지 돌파
        hits = sorted((r for r in rows if r["hitAt"]), key=lambda r: r["age"])
        fresh = [r for r in hits if r["age"] <= 15][:4]
        near = sorted((r for r in rows if not r["hitAt"]), key=lambda r: -float(r["pctOver"]))
        rows = (fresh + near + [r for r in hits if r not in fresh])[:limit]
        names = {h["symbol"]: h["name"] for h in doc.get("hits") or [] if h.get("name")}
        return rows, names

    # ------------------------------------------------------------ 건너뛴 후보 '샀다면' (장 마감 뒤, 기록용)

    def whatif(self, symbol: str, date: str, signal_time, stop_label, target_r) -> dict:
        """그날 1분봉을 받아 replay(). 봉을 못 받거나 모자라면 예외."""
        from krcommon import bars as kbars, data
        session = data.session_for(krx.parse_day(date), online=False, path=str(self.trader / "cache" / "calendar.json"))
        got, _ = kbars.fetch_1m(self._quotes(), symbol, session.open_dt, session.auction_dt,
                                str(self.trader / "cache" / "toss" / "1m"))
        return replay(got, session, signal_time, stop_label, target_r, self.config())

    def stop_context(self, row: dict) -> dict:
        """손절 거래(journal 줄)의 청산 정황: 그 종목 시장 지수(KOSPI/KOSDAQ, 야후 5분봉) 변화 %, 직전 봉 거래량 배수(토스 1분봉),
        그날 DART 공시 유무. 장 마감 뒤 기록용, 못 구한 값은 없음."""
        from krcommon import bars as kbars, data
        from ..daytrade.journal import bar_ctx
        from ..market import Market
        sym, date = row["symbol"], row["date"]

        def get(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001 — 하나가 실패해도 나머지는 남긴다
                return None

        def session():
            return data.session_for(krx.parse_day(date), online=False, path=str(self.trader / "cache" / "calendar.json"))

        def hm(s):
            return row.get("entry_time"), row.get("exit_time"), s.open_t.hour * 60 + s.open_t.minute

        def index_pct(code):
            s = session()
            res = Market()._get(f"https://query1.finance.yahoo.com/v8/finance/chart/%5E{code}?range=5d&interval=5m")["chart"]["result"][0]
            t0 = krx.ts_of(s.open_dt)
            bars = {(t - t0) // 300: {"c": c} for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"])
                    if c and t >= t0 and (t - t0) % 300 == 0}
            return bar_ctx(bars, *hm(s))[0]

        def vol_x():
            s = session()
            got, _ = kbars.fetch_1m(self._quotes(), sym, s.open_dt, s.auction_dt, str(self.trader / "cache" / "toss" / "1m"))
            return bar_ctx({b["slot"]: b for b in kbars.session_slots(got, s)}, *hm(s))[1]

        market = get(lambda: self._quotes().stocks([sym])[0]["market"])
        code = {"KOSPI": "KS11", "KOSDAQ": "KQ11"}.get(market)
        return {"ctx_index": market if code else None, "ctx_index_pct": get(lambda: index_pct(code)) if code else None,
                "ctx_exit_vol_x": get(vol_x),
                "ctx_news": get(lambda: "있음" if any(i.get("date") == date for i in self.news(sym)) else "없음")}

    # ------------------------------------------------------------ 시세 (GET 전용)

    def _quotes(self):
        if not hasattr(self, "_client"):  # vendor 시세 클라이언트: GET 만 보낸다 (주문 함수가 없다). 토큰만 봇과 같은 잠금으로
            self._client = krtoken.SharedTokenClient(credentials=self.toss, token_path=str(self.home / ".tossinvest" / "token.json"),
                                                     limits=krtoken.READ_LIMITS)
        return self._client

    def names(self, symbols: list[str]) -> dict:
        """종목명 (화면 표시용)."""
        return {s["symbol"]: s["name"] for s in self._quotes().stocks(symbols) if s.get("symbol") and s.get("name")}

    def bars_1m(self, symbol: str) -> list[dict]:
        """최근 1분봉 200개 (토스 원본, 최신순). 갭 따라가기 신호용."""
        return self._quotes().candles(symbol, "1m", 200)[0]

    def price(self, symbol: str) -> Decimal | None:
        for q in self._quotes().prices([symbol]):
            if q.get("symbol") == symbol and q.get("lastPrice") not in (None, ""):
                return Decimal(str(q["lastPrice"]))
        return None


class PaperKrSkill(KrSkill):
    """모의 실험실용: 시세는 QuoteOnlyToss(실전 토큰 읽기 전용, 주문 API 차단)로만. vendor 스크립트·시세 클라이언트는 안 부른다
    (토큰을 새로 받으면 실전 봇 토큰이 무효가 된다)."""
    paper_lab = True

    def __init__(self, workdir: Path, kt, quote_toss):
        super().__init__(workdir, kt, "", "")
        self.quote_toss = quote_toss

    def bars_1m(self, symbol: str) -> list[dict]:
        return self.quote_toss._call("GET", "/api/v1/candles", params={"symbol": symbol, "interval": "1m", "count": 200,
                                                                     "adjusted": "true"}, retry=False)["result"]["candles"]

    def price(self, symbol: str) -> Decimal | None:
        return self.quote_toss.price(symbol)

    def whatif(self, *a):
        raise SkillError("모의 실험실은 '샀다면'을 안 잰다")

    def stop_context(self, row: dict) -> dict:
        return {}

    def _quotes(self):
        raise SkillError("모의 실험실은 vendor 시세 클라이언트를 안 쓴다")

    def _run(self, *a):
        raise SkillError("모의 실험실은 스킬 스크립트를 안 부른다")

    _start = _run


STOP_RULES = {"시가 범위 중간값": "or_mid", "시가 범위 저가": "or_low"}  # journal stop_rule(스킬 라벨) → 스킬 규칙 이름


def _vendor_module(folder: str, name: str):
    key = f"kr_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, VENDOR / folder / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[key] = mod
    return sys.modules[key]


def replay(bars_1m: list[dict], session, signal_time, stop_label, target_r, cfg: dict) -> dict:
    """신호 봉(signal_time = 5분봉이 끝난 시각) 종가에 샀다면. 진입·손절·목표는 스킬 exit.compute 그대로, 손절·목표가 한 5분봉에
    같이 닿으면 스킬 타임머신처럼 1분봉으로 가리고 못 가리면 손절, 둘 다 안 닿으면 flat_by 종가. R 은 비용 빼기 전, 가격은 안 돌려준다."""
    from krcommon import bars as kbars
    rule = STOP_RULES.get(stop_label)
    if not (rule and signal_time and target_r):
        return {"exit_reason": "no_plan"}
    opened = session.open_t.hour * 60 + session.open_t.minute
    slot_of = lambda t: (_hm(t)[0] * 60 + _hm(t)[1] - opened) // 5 - 1  # t 에 끝나는 봉  # noqa: E731
    k, last, n = slot_of(signal_time), slot_of(cfg["flat_by"]), int(cfg.get("or_minutes") or 15) // 5
    slots = {b["slot"]: b for b in kbars.session_slots(bars_1m, session)}
    if any(i not in slots for i in [*range(n), k]) or not slots or max(slots) < last:
        raise SkillError("그날 5분봉이 모자랍니다")
    ex = _vendor_module("trader-kr-exit", "exit")
    first_touch = _vendor_module("trader-kr-timemachine", "timemachine").first_touch
    orb = [slots[i] for i in range(n)]
    try:
        plan = ex.compute(slots[k]["c"], rule, None, "r", float(target_r), max(b["h"] for b in orb), min(b["l"] for b in orb))
    except ex.PlanError:
        return {"exit_reason": "no_plan"}
    entry, stop, target = plan["entry"], plan["stop"], plan["target"]
    lo = hi = entry
    out, at, px = "flat", last, entry
    for i in sorted(x for x in slots if k < x <= last):
        b = slots[i]
        lo, hi = min(lo, max(b["l"], stop)), max(hi, min(b["h"], target))
        px = b["c"]
        hs, ht = b["l"] <= stop, b["h"] >= target
        if hs and ht:
            out = first_touch([m for m in bars_1m if b["t"] <= m["t"] < b["t"] + 300], stop, target) or "stop"
        elif hs or ht:
            out = "stop" if hs else "target"
        if hs or ht:
            at, px = i, stop if out == "stop" else target
            break
    r = lambda x: f"{(x - entry) / plan['risk']:.2f}"  # noqa: E731
    end = opened + 5 * (at + 1)
    return {"exit_reason": out, "exit_time": f"{end // 60:02d}:{end % 60:02d}", "pnl_r": r(px), "mae_r": r(lo), "mfe_r": r(hi)}


def kill_tree(proc) -> None:
    """자식(today.py·lab.py)과 그 아래 스크립트까지 (고아가 다음 스캔 파일을 같이 쓰지 않게)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def costs(entry, exit_price, qty: int, cfg: dict) -> int:
    """수수료 + 매도 거래세 (스킬 계산 그대로, 원 미만 버림)."""
    return krx.trade_costs(entry, exit_price, qty, cfg.get("commission_rate"), cfg.get("sell_tax_rate"))["total"]


def buy_fill(price) -> int:
    """시장가 매수 모의 체결: 호가 사이 가격은 위 호가로 (스킬 exit 규칙과 같음)."""
    return krx.ceil_tick(price)


def sell_fill(price) -> int:
    return krx.floor_tick(price)


def kst_now():
    return krx.kst_now()
