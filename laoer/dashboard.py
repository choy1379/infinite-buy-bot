"""모니터링 페이지용 dashboard.json 생성 + GitHub 업로드.

공개 저장소에 올라가므로 두 부분으로 나눈다.
  - public : T값, 수익률(%), 체결 여부, 봇 상태 — 누구나 볼 수 있음
  - secret : 금액·수량·평단·잔고·주문가 — 비밀번호로 암호화 (페이지에서 비밀번호를 넣으면 풀림)

암호화 (표준 라이브러리만, 브라우저 WebCrypto 로 풀 수 있게):
  key = PBKDF2-HMAC-SHA256(password, salt, iter, 64바이트) → enc_key(32) + mac_key(32)
  keystream 블록 i = HMAC-SHA256(enc_key, nonce || i(4바이트 big-endian))   (HMAC 카운터 모드)
  ct = plaintext XOR keystream,  mac = HMAC-SHA256(mac_key, nonce || ct)
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import __version__
from .attrib import load as attrib_load
from . import aigate
from .daytrade import journal as dt_journal
from .daytrade.journal import public_text, risk_why, vol_why
from .daytrade.tuning import volume_table
from .realized import sync_view as realized_view
from .tax import sync_view as tax_view

log = logging.getLogger(__name__)

PBKDF2_ITER = 200_000
USER_AGENT = f"tecl-infinite-buy/{__version__}"


# ------------------------------------------------------------------ crypto
def _keystream(enc_key: bytes, nonce: bytes, n: int) -> bytes:
    out = bytearray()
    i = 0
    while len(out) < n:
        out += hmac.new(enc_key, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
        i += 1
    return bytes(out[:n])


def _derive(password: str, salt: bytes, iterations: int) -> tuple[bytes, bytes]:
    k = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=64)
    return k[:32], k[32:]


def encrypt(password: str, plaintext: bytes, *, iterations: int = PBKDF2_ITER, salt: bytes | None = None) -> dict:
    salt = salt or os.urandom(16)
    nonce = os.urandom(16)
    enc_key, mac_key = _derive(password, salt, iterations)
    ct = bytes(a ^ b for a, b in zip(plaintext, _keystream(enc_key, nonce, len(plaintext))))
    mac = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    b64 = lambda b: base64.b64encode(b).decode("ascii")
    return {"alg": "pbkdf2-sha256/hmac-ctr", "iter": iterations, "salt": b64(salt), "nonce": b64(nonce), "ct": b64(ct), "mac": b64(mac)}


def decrypt(password: str, box: dict) -> bytes:
    d = lambda k: base64.b64decode(box[k])
    salt, nonce, ct, mac = d("salt"), d("nonce"), d("ct"), d("mac")
    enc_key, mac_key = _derive(password, salt, int(box["iter"]))
    if not hmac.compare_digest(hmac.new(mac_key, nonce + ct, hashlib.sha256).digest(), mac):
        raise ValueError("비밀번호가 틀렸습니다")
    return bytes(a ^ b for a, b in zip(ct, _keystream(enc_key, nonce, len(ct))))


def pc_memory() -> dict:
    """이 PC의 메모리(ram)·그래픽 메모리(vram) [사용, 전체] 바이트. 못 읽으면 None. 암호화되는 /api/account 에만 싣는다."""
    out = {"ram": None, "vram": None}
    try:
        class Status(ctypes.Structure):  # Windows MEMORYSTATUSEX
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ae")]

        s = Status(length=ctypes.sizeof(Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            out["ram"] = [s.total - s.avail, s.total]
    except (AttributeError, OSError):
        pass
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # 30초마다 콘솔 창이 깜빡이지 않게
        out["vram"] = [int(v) * 1024 * 1024 for v in r.stdout.splitlines()[0].split(",")]  # 첫 번째 GPU (MiB)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return out


def live_account_fetcher(toss, password: str):
    """/api/account 용: 계좌 전체 + 매수가능 현금을 조회해 대시보드 비밀번호로 암호화해 돌려준다.
    금액이라 터널 주소를 아는 사람이 봐도 안 보이게 암호문만 내보낸다. 솔트는 실행마다 하나라 브라우저가 키를 재사용한다."""
    salt = os.urandom(16)

    def fetch() -> dict:
        body = {
            "account": account_items(toss.holdings_all()) or [],
            "cash": _s(toss.buying_power("USD")),
            "fx": _s(_fx_now(toss)),
            "pc": pc_memory(),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        return encrypt(password, json.dumps(body, ensure_ascii=False).encode("utf-8"), salt=salt)

    return fetch


DT_CONFIG: Path | None = None  # 봇이 켤 때 설정 파일 경로를 넣는다


def _fresh(dt):
    """단타 설정을 파일에서 다시 읽는다: 모의↔실거래 전환이 TECL 봇 재시작 없이 화면에 보이게."""
    if DT_CONFIG is None or dt is None:
        return dt
    try:
        from .config import load_config
        return load_config(DT_CONFIG).daytrade or dt
    except Exception:  # noqa: BLE001
        return dt


def live_daytrade_fetcher(state_dir, dt, password: str, kt=None):
    """/api/daytrade 용: 공개 단타 기록(금액 없음) + 보유 상세(현재가·진입·손절·목표)를 대시보드 비밀번호로 암호화한 secret.
    엔진이 watch_sec 마다 적는 현재가를 화면이 짧게 받아 가게 (dashboard.json 은 최대 5분 늦음)."""
    salt = os.urandom(16)

    def fetch() -> dict | None:
        pub = daytrade_public(state_dir, dt)
        if pub is not None:
            pub["krtradeLog"] = krtrade_public(state_dir, kt)
        if pub is not None and password:
            body = {"daytrade": daytrade_view(state_dir, dt), "krtrade": krtrade_view(state_dir, kt), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            pub["secret"] = encrypt(password, json.dumps(body, ensure_ascii=False).encode("utf-8"), salt=salt)
        return pub

    return fetch


def _fx_now(toss):
    """지금 원/달러 환율 (보유 종목 원화 실손익용). 실패하면 None."""
    try:
        return toss.exchange_rate()
    except Exception as e:
        log.warning("환율 조회 실패: %s", e)
        return None


# ----------------------------------------------------------------- payload
def _s(v) -> str | None:
    return None if v is None else str(v)


def _order_status(e: dict) -> str:
    if e.get("error"):
        return "error"
    if not e.get("order_id"):
        return "planned"
    fq = Decimal(str(e.get("filled_qty") or 0))
    if fq <= 0:
        return "pending" if not e.get("final") else "unfilled"
    return "filled" if fq >= Decimal(str(e.get("qty") or 0)) else "partial"


def account_items(result: dict | None) -> list[dict] | None:
    """토스 보유 종목 원본 → 페이지용 (금액이라 secret 쪽에만 넣음). 통화는 종목마다 다름(KRW/USD)."""
    if result is None:
        return None
    out = []
    for it in result.get("items") or []:
        mv, pl, dpl = it.get("marketValue") or {}, it.get("profitLoss") or {}, it.get("dailyProfitLoss") or {}
        out.append(
            {
                "symbol": it.get("symbol"),
                "name": it.get("name"),
                "market": it.get("marketCountry"),
                "currency": it.get("currency"),
                "qty": _s(it.get("quantity")),
                "avg": _s(it.get("averagePurchasePrice")),
                "last": _s(it.get("lastPrice")),
                "purchase": _s(mv.get("purchaseAmount")),
                "value": _s(mv.get("amount")),
                "pl": _s(pl.get("amount")),
                "plRate": _s(pl.get("rate")),  # 소수비율 0.1077 = 10.77%
                "dayPl": _s(dpl.get("amount")),
                "dayRate": _s(dpl.get("rate")),
            }
        )
    return out


def _ny_hm(iso) -> str | None:
    from .daytrade.skill import to_ny  # 순환 import 방지
    try:
        return to_ny(datetime.fromisoformat(iso)).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


WATCH_NOTES = ("pending", "paused", "max_trades", "no_watchlist", "late", "no_signal")


def _live_pcts(v) -> dict:
    """실전 장부 누적·그날 손익을 장부 대비 % 로만 (금액 없음)."""
    try:
        b = Decimal(v["budget"])
        return {k: str((Decimal(v[src]) / b * 100).quantize(Decimal("0.01"))) for k, src in (("pct", "realized"), ("todayPct", "todayPnl"))}
    except (KeyError, TypeError, ArithmeticError):
        return {}


def gap_public(day) -> dict | None:
    g = day.get("gap")
    if not isinstance(g, dict):
        return None
    note = g.get("note")
    return {"gapPct": g.get("gapPct") if isinstance(g.get("gapPct"), str) and len(g["gapPct"]) < 12 else None,
            "macd": g.get("macd") if g.get("macd") in (1, -1) else None, "side": g.get("side") if g.get("side") in (1, -1, 0) else 0,
            "note": note if isinstance(note, str) and len(note) < 80 else None}


def daytrade_public(state_dir, dt) -> dict | None:
    """비밀번호 없이 읽는 단타 기록 (복기용). 금액·수량·장부는 빼고 종목·시각(뉴욕)·사유·R 배수·근거(%)만. 저장소가 공개라 누구나 본다."""
    dt = _fresh(dt)
    v = daytrade_view(state_dir, dt)
    if v is None:
        return None
    key = "paper" if dt.dry_run else "live"
    def load(name):  # 따로 읽는다: 장부(daytrade.json)는 첫 청산 전엔 없어서, 같이 읽으면 감시 현황까지 비었다
        try:
            return json.loads((Path(state_dir) / name).read_text(encoding="utf-8")).get(key) or {}
        except (OSError, ValueError, AttributeError):
            return {}

    led, day = load("daytrade.json"), load("daytrade_engine.json").get("day") or {}

    def r_mult(t):  # 수수료 전, 진입가-손절가 = 1R
        try:
            risk = Decimal(t["entry"]) - Decimal(t["stop"])
            return str(((Decimal(t["exit"]) - Decimal(t["entry"])) / risk).quantize(Decimal("0.01"))) if risk > 0 else None
        except (KeyError, TypeError, ArithmeticError):
            return None

    def basis(b):
        if not b:
            return None
        out = {k: b.get(k) for k in ("bar", "pctOver", "volX", "minVolX", "stopRule", "target", "entryMode", "movePct")}
        try:
            out["tossPctOver"] = str(((Decimal(b["tossClose"]) / Decimal(b["tossOrHigh"]) - 1) * 100).quantize(Decimal("0.01")))
        except (KeyError, TypeError, ArithmeticError):
            out["tossPctOver"] = None
        return out

    def watch(w):  # 감시 현황: 허용한 키·값만 (가격·수량 없음, % 와 배수만)
        if not isinstance(w, dict):
            return None
        keys = ("symbol", "pctOver", "volX", "needVolX", "breakout", "volumeOk", "error")

        def pcts(xs):  # 5분봉 종가의 레인지 고가 대비 % 만 (숫자가 아니면 버림)
            try:
                ds = [Decimal(str(x)).quantize(Decimal("0.01")) for x in (xs or [])][-24:]
                return [str(d) for d in ds] if all(d.is_finite() for d in ds) else []
            except ArithmeticError:
                return []

        def num(x):  # NaN·inf 는 JSON 을 깨므로 버림
            try:
                v = float(x)
            except (TypeError, ValueError):
                return None
            return v if v == v and abs(v) < 1e6 else None

        def iso(x):
            try:
                return datetime.fromisoformat(x).isoformat(timespec="seconds")
            except (TypeError, ValueError):
                return None

        return {"at": _ny_hm(w.get("at")), "bar": w.get("bar"),
                "atIso": iso(w.get("at")), "until": iso(w.get("until")), "scanSec": num(w.get("scanSec")),
                "note": w.get("note") if w.get("note") in WATCH_NOTES else None,
                "items": [{**{k: it.get(k) for k in keys}, "error": it.get("error") if it.get("error") in ("fetch", "no_data") else None,
                           "news": it.get("news") if it.get("news") in ("earnings", "halt", "fail") else None,
                           "spent": bool(it.get("spent")), "bars": pcts(it.get("bars"))}
                          for it in (w.get("items") or []) if isinstance(it, dict)]}

    def fast():  # 1분 갱신 (표시 전용): 오늘 것만, 종목·% 와 배수만
        try:
            f = json.loads((Path(state_dir) / "daytrade" / "watch-fast.json").read_text(encoding="utf-8"))
            if f["date"] != day.get("date"):
                return None
            return {"atIso": datetime.fromisoformat(f["at"]).isoformat(timespec="seconds"),
                    "items": [{k: it.get(k) for k in ("symbol", "pctOver", "volX", "breakout", "volumeOk")} for it in f["items"]]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    rows = dt_journal.public(dt_journal.read(Path(state_dir) / "daytrade" / "journal.jsonl"))
    wv = watch(day.get("watch"))
    if wv and (fv := fast()):
        wv["fast"] = fv
    return {
        "paper": v["paper"], "status": v["status"], "date": v["date"],
        "entries": v["entries"], **_gap_flags(dt),
        # 오늘 갭 판단 (SOXX 시가 갭 %·전날 MACD 방향·신호 여부만, 가격·종목 없음). 09:31 판단 전이면 gap 이 없음
        "gap": gap_public(day), "gapDone": bool(day.get("gap_done")),
        **_live_pcts(v),
        "labs": paper_labs(state_dir, dt),  # 모의 실험실 (건수·% 만)
        # 보유 종목마다 종목·진입 시각(뉴욕)·근거(%) 만 (가격·수량 없음)
        "positions": [{"symbol": p.get("symbol"), "opened": _ny_hm(p.get("opened")), "basis": basis(p.get("basis"))}
                      for p in v["positions"]],
        "trades": [{"date": t.get("date"), "symbol": t.get("symbol"), "opened": _ny_hm(t.get("opened")),
                    "closed": _ny_hm(t.get("closed")), "reason": t.get("reason"), "r": r_mult(t), "basis": basis(t.get("basis"))}
                   for t in (led.get("trades") or [])[-30:][::-1]],
        "skipped": [{"symbol": s.get("symbol"), "at": _ny_hm(s.get("at")),
                     "reason": public_text(s.get("reason")), **({"risk": w} if (w := risk_why(s.get("reason"))) else {}),
                     **({"vol": x} if (x := vol_why(s.get("reason"))) else {})}
                    for s in (day.get("skipped") or [])[-40:]],
        # 감시 현황 (5분 봉마다 엔진이 남김): 마지막 확인 시각·지켜보는 종목·진입까지 남은 조건
        "watch": wv,
        # 날짜별 복기 (journal 로 규칙 기반 계산, 금액·수량 없음): journal 이 덧붙기만 하니 날마다 쌓인다
        "recaps": dt_journal.recaps(rows, paper=bool(dt.dry_run)),
        "ai": aigate.public(Path(state_dir) / "daytrade"),  # 토론룸: 사기 직전 AI 토론
        "aiScore": aigate.score(Path(state_dir) / "daytrade", bool(dt.dry_run)),
        "weekly": aigate.latest_proposal(Path(state_dir) / "daytrade") if dt.dry_run else None,
        # 거래량 기준(min_volume_x)과 배수 구간별 성과 (R 만, 금액·수량 없음). 판단 표시만, 바꾸는 건 사용자가 config 에서
        "volume": volume_table([r for r in rows if r.get("paper", bool(dt.dry_run)) == bool(dt.dry_run)], dt.min_volume_x),
    }


def _krtrade_watch(w, day) -> dict | None:
    """국장 감시 현황 공개본: 허용한 키·값만 (가격·수량 없음, % 와 배수·시각만). 지난 거래일 것은 안 올림."""
    if not isinstance(w, dict) or not str(w.get("at") or "").startswith(f"{day}T"):
        return None

    def num(x):
        try:
            d = Decimal(str(x))
        except ArithmeticError:
            return None
        return str(d.quantize(Decimal("0.01"))) if d.is_finite() and abs(d) < 10000 else None

    def iso(x):
        try:
            return datetime.fromisoformat(x).replace(tzinfo=None).isoformat(timespec="seconds") + "+09:00"
        except (TypeError, ValueError):
            return None

    items = []
    for it in w.get("items") or []:
        if not (isinstance(it, dict) and re.fullmatch(r"[0-9A-Z]{6}", str(it.get("symbol") or ""))):
            continue
        hit = str(it.get("hitAt") or "")
        ok = re.fullmatch(r"\d\d:\d\d", hit) and isinstance(it.get("age"), int)
        items.append({"symbol": it["symbol"], "pctOver": num(it.get("pctOver")), "volX": num(it.get("volX")),
                      "hitAt": hit if ok else None, "age": it["age"] if ok else None,
                      "bars": [p for p in map(num, (it.get("bars") or [])[-24:]) if p is not None]})
    sec = w.get("scanSec")
    return {"atIso": iso(w.get("at")), "until": iso(w.get("until")),
            "scanSec": sec if isinstance(sec, int) and 0 <= sec < 86400 else None, "items": items}


def _gap_flags(dt) -> dict:
    """지금 실전 규칙 표시용 스위치 (값이 아니라 어떤 규칙이 도는지만). 갭 규칙만이면 하루 1번."""
    mode, follow = getattr(dt, "entry_mode", "first"), bool(getattr(dt, "gap_follow", False))
    only = follow and mode == "none"
    return {"entryMode": mode, "gapFollow": follow, "gapOnly": only, "gapRiskLimits": bool(getattr(dt, "gap_risk_limits", False)),
            "maxTrades": 1 if only else dt.max_trades_per_day}


def paper_labs(state_dir, dt, secret=False) -> list:
    """모의 실험실(state-paper/<이름>): 공개(secret=False)는 건수·% 만 (종목·$ 없음), secret=True 면 장부·손익 $ 와 종목까지.
    장부(daytrade.json)는 청산 때만 바뀌어서, 엔진 상태(daytrade_engine.json)의 오늘 진입·건너뜀·보유를 같이 읽는다. 못 읽는 폴더는 건너뜀."""
    out = []
    try:
        base, budget = Path(state_dir).parent / "state-paper", Decimal(str(dt.budget_usd))
        dirs = sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() and budget > 0 else []
    except (OSError, ArithmeticError, AttributeError):
        return out

    def load(d, name):
        return json.loads((d / name).read_text(encoding="utf-8")).get("paper") or {}

    for d in dirs:
        try:
            led, eng = load(d, "daytrade.json"), load(d, "daytrade_engine.json")
            trades = led.get("trades") or []
            pnls = [Decimal(t["pnl"]) for t in trades]
            day = eng.get("day") or {}
            today = sum((Decimal(t["pnl"]) for t in trades if day and t.get("date") == day.get("date")), Decimal(0))
            try:  # 랩 설정에서 하루 진입 수·예산만 (비밀 값은 읽지 않음). 없으면 실전 설정값
                import tomllib
                lc = tomllib.loads((Path(state_dir).parent / "paper-lab" / f"{d.name}.toml").read_text(encoding="utf-8"))["daytrade"]
            except (OSError, ValueError, KeyError, TypeError):
                lc = {}
            mt = lc.get("max_trades_per_day", dt.max_trades_per_day)
            budget = Decimal(str(lc.get("budget_usd", dt.budget_usd)))
            if budget <= 0:
                continue
            pos = [p for p in (eng.get("positions") or []) if isinstance(p, dict)]
            row = {"name": d.name, "entryMode": (led.get("params") or {}).get("entry_mode"), "status": led.get("mode", "active"),
                   "date": day.get("date"), "entries": len(day.get("entries") or []), "maxTrades": mt,
                   "trades": len(pnls), "wins": sum(1 for x in pnls if x > 0),
                   "pct": str((sum(pnls) / budget * 100).quantize(Decimal("0.01"))),
                   "todayPct": str((today / budget * 100).quantize(Decimal("0.01"))),
                   "lastBar": _ny_hm(day.get("last_bar")), "pend": len(day.get("retest_pend") or {}),
                   "updatedAt": datetime.fromtimestamp((d / "daytrade_engine.json").stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
                   "positions": [{"opened": _ny_hm(p.get("opened")), "basis": {k: (p.get("basis") or {}).get(k) for k in ("bar", "stopRule", "target", "entryMode", "pctOver", "movePct")},
                                  **({k: p.get(k) for k in ("symbol", "entry", "stop", "last")} | {"qty": int(p.get("qty") or 0) - int(p.get("exit_qty") or 0)} if secret else {})}
                                 for p in pos],
                   "skipped": [{"at": _ny_hm(x.get("at")), "reason": public_text(x.get("reason")), **({"symbol": x.get("symbol")} if secret else {})}
                               for x in (day.get("skipped") or [])[-30:] if isinstance(x, dict)]}
            if secret:
                row.update({"budget": _s(budget), "equity": _s(budget + sum(pnls, Decimal(0))), "todayPnl": _s(today)})
            out.append(row)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
            continue
    return out


def krtrade_public(state_dir, kt, secret=False) -> dict | None:
    """국장 단타 공개 상태 (미장 daytradeLog 와 따로, 섞지 않음). 금액·수량·가격 없이 종목·시각(한국)·사유·R·근거(%)만.
    실전 종목은 공개(secret=False)에 안 싣는다: 실전 중이면 보유·오늘 것 전부, 모의로 돌아가도 실전 거래 줄은 뺌. secret=True 는 암호문용 전체.
    지금 화면(픽셀 오피스 포함)은 아직 안 그린다: 나중에 서울 팀을 붙일 때 이 키만 읽으면 된다."""
    if kt is None or not kt.enabled:
        return None
    d = Path(state_dir) / "krtrade"
    try:
        eng = json.loads((d / "engine.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        eng = {}
    rows = dt_journal.public(dt_journal.read(d / "journal.jsonl"))
    day = eng.get("day")
    watch = _krtrade_watch(eng.get("watch"), day)
    positions, closed, gap = eng.get("positions") or [], eng.get("closed") or [], eng.get("gap")
    # 엔진 상태 파일의 모드가 기준: TECL 봇의 kt 는 켤 때 읽은 설정이라 늦을 수 있다
    live = (eng.get("mode") == "live" if eng else kt.live_orders) or bool(eng.get("live_entry")) or any(p.get("live") for p in positions)
    entries = sum(1 for o in eng.get("orders") or [] if o.get("kind") == "entry" and o.get("date") == day and (secret or o.get("paper") is not False))
    hide = live and not secret
    if not secret:  # 실전으로 사고판 (날짜, 종목): 같은 날 모의로 바꿔도 안 싣는다
        real = {(r.get("date"), r.get("symbol")) for r in rows if r.get("paper") is False} \
            | {(o.get("date"), o.get("symbol")) for o in eng.get("orders") or [] if o.get("paper") is False} \
            | {(o.get("date"), o.get("symbol")) for o in eng.get("orphans") or [] if o.get("live")}  # 토스 앱에서 직접 판 것
        rows = [r for r in rows if r.get("paper") is not False and (r.get("date"), r.get("symbol")) not in real and not (live and r.get("date") == day)]
        closed = [c for c in closed if (c.get("date"), c.get("symbol")) not in real]
        if gap and (live or (gap.get("date"), gap.get("symbol")) in real):
            gap = {**gap, "side": None, "symbol": None, "level": None, "fade": None}
    if hide:
        positions, closed, watch, entries = [], [], None, 0
    shown = {r.get("symbol") for r in rows[-200:]} | {p.get("symbol") for p in positions} \
        | {i["symbol"] for i in (watch or {}).get("items", [])}
    names = {s: n for s, n in (eng.get("names") or {}).items() if s in shown and isinstance(n, str)}
    for s in (x for x in shown - names.keys() if isinstance(x, str) and x.isalnum()):  #엔진이 이름을 기억하기 전 기록: 오늘 스캔 폴더의 종목 상태(스킬 status.json)에서
        try:
            n = json.loads((d / "trader-kr" / "today" / s / "status.json").read_text(encoding="utf-8"))[s]["stock"]["name"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(n, str) and n:
            names[s] = n
    return {
        "market": "KR", "paper": not live, "tz": "Asia/Seoul", "date": day,
        "entries": entries,
        "positions": [{k: p.get(k) for k in ("symbol", "name", "entry_time", "flat_by", "stop_rule", "target_r", "odds", "tm", "evidence", "setup")}
                      for p in positions],
        # 오늘 갭 판정 (코스닥150 시가 대비 %, 산 쪽, 손절선 지수값, 안 산 사유는 계좌 수량·오류 원문이 섞여 뺌): 금액 아님. 토론 대사에 실제 숫자로 씀
        "gap": {k: g.get(k) for k in ("date", "gapPct", "side", "symbol", "fade", "level")} if (g := gap) else None,
        "gapMin": getattr(kt, "gap_min_pct", None),
        "closed": [{"symbol": c.get("symbol"), "reason": c.get("reason"), "r": c.get("pnl_r"),
                    **{k: c[k] for k in dt_journal.CTX if c.get(k) is not None}} for c in closed],
        "skipped": [{"symbol": r.get("symbol"), "time": r.get("entry_time"), "reason": r.get("reject_reason"),
                     **({"risk": r["risk_why"]} if r.get("risk_why") else {}),
                     "ageMin": r.get("age_min"), "rrNet": r.get("rr_net")}
                    for r in rows if r.get("kind") == "candidate" and r.get("date") == day][-20:],
        "recaps": dt_journal.recaps(rows, paper=not live, limit=10),
        "ai": [] if hide else aigate.public(d),
        "aiScore": None if hide else aigate.score(d),
        "weekly": None if hide else aigate.latest_proposal(d),
        # 화면 토론룸·거래 분석용 공개 journal 줄 (미장 daytrade-journal.json 과 같은 공개본: fill_price 빼고 사유는 분류만)
        # shortcut: 최근 200줄만 (dashboard.json 크기), 더 길게 보려면 미장처럼 따로 파일로
        "journal": rows[-200:],
        "lastScan": eng.get("last_scan"),  # 마지막 후보 훑기(today.py) 시작 시각, 서울
        "watch": watch,  # 감시 현황 (% 와 배수만)
        # 종목코드 → 종목명 (화면에 '삼성전자(005930)'로). 공개 기록에 나오는 종목만
        "names": names,
    }


def krtrade_view(state_dir, kt) -> dict | None:
    """국장 단타(모의) 금액: 장부·보유 현재가·손절·목표·최근 거래. 금액이라 secret 쪽에만 넣는다."""
    if kt is None or not kt.enabled:
        return None
    try:  # 상태 파일이 깨져도 TECL 봇의 대시보드 발행은 계속
        v = _krtrade_view(state_dir, kt)
        pub, full = krtrade_public(state_dir, kt), krtrade_public(state_dir, kt, secret=True)
        v["log"] = {k: x for k, x in full.items() if pub[k] != x}  # 공개에서 뺀 것: 잠금 해제 화면이 덮어씀
        if "journal" in v["log"]:  # 200줄을 두 번 싣지 않게 뺀 줄만 (화면이 합침)
            v["log"]["journal"] = [r for r in full["journal"] if r not in pub["journal"]]
        return v
    except Exception as e:  # noqa: BLE001
        log.warning("국장 금액 표시 실패: %s", e)
        return None


def _krtrade_view(state_dir, kt) -> dict:
    eng = json.loads((Path(state_dir) / "krtrade" / "engine.json").read_text(encoding="utf-8"))
    day, names = eng.get("day"), eng.get("names") or {}
    pos = [p for p in eng.get("positions") or [] if isinstance(p, dict)]
    trades = (eng.get("trades") or [])[::-1]
    closed = [c for c in eng.get("closed") or [] if c.get("date") == day]
    return {
        "budget": kt.budget_krw,
        "equity": int(eng.get("cash", kt.budget_krw)) + sum(int(p["qty"]) * int(p.get("last") or p["entry"]) for p in pos),
        "cash": int(eng.get("cash", kt.budget_krw)),
        "date": day, "todayPnl": sum(int(c.get("pnl") or 0) for c in closed), "closedToday": len(closed),
        "entries": sum(1 for o in eng.get("orders") or [] if o.get("kind") == "entry" and o.get("date") == day),
        "positions": [{k: p.get(k) for k in ("symbol", "name", "qty", "entry", "stop", "target", "entry_time", "flat_by", "last", "last_at",
                                             "stop_rule", "target_r", "odds", "evidence")}   # 뒤 넷: 실전은 공개본에 보유가 없어 근거도 여기서
                      for p in pos],
        "trades": [{**t, "name": names.get(t.get("symbol"))} for t in trades],
    }


JOURNAL_JSON, JOURNAL_CSV = "daytrade-journal.json", "daytrade-journal.csv"


def journal_files(state_dir, dt) -> dict[str, bytes]:
    """공개 journal (fill_price 빼고, 사유는 허용 목록만). 단타가 꺼져 있으면 없음."""
    if not (dt and dt.enabled):
        return {}
    rows = dt_journal.public(dt_journal.read(Path(state_dir) / "daytrade" / "journal.jsonl"))
    doc = {"version": 1, "paper": bool(dt.dry_run), "fields": [f for f in dt_journal.FIELDS if f not in dt_journal.PRIVATE] + list(dt_journal.CTX),
           "rows": rows}
    try:  # 장중 '샀다면' (엔진이 봉마다 덮어씀, 공개해도 되는 값만: 종목·시각·배수·R)
        live = json.loads((Path(state_dir) / "daytrade" / "whatif-live.json").read_text(encoding="utf-8"))
        doc["whatifLive"] = {"date": live["date"], "at": live["at"], "rows": [
            {k: x.get(k) for k in ("symbol", "entry_time", "volX", "reject_reason", "exit_reason", "exit_time", "pnl_r", "mae_r", "mfe_r")}
            for x in live["rows"]]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {JOURNAL_JSON: json.dumps(doc, ensure_ascii=False).encode("utf-8"),
            JOURNAL_CSV: ("\ufeff" + dt_journal.to_csv(rows)).encode("utf-8")}  # BOM: 엑셀에서 한글이 안 깨지게


def daytrade_view(state_dir, dt) -> dict | None:
    """단타 탭: 장부(daytrade.json)·엔진 상태(daytrade_engine.json)에서 지금 모드(모의/실거래) 것만. 금액이라 secret 쪽."""
    dt = _fresh(dt)
    if not (dt and dt.enabled):
        return None
    key = "paper" if dt.dry_run else "live"
    try:
        livetest = str(json.loads((Path(state_dir) / "daytrade" / "livetest.json").read_text(encoding="utf-8"))["text"])
    except (OSError, ValueError, KeyError, TypeError):
        livetest = None

    def read(name: str) -> dict:
        try:
            return json.loads((Path(state_dir) / name).read_text(encoding="utf-8")).get(key) or {}
        except (OSError, ValueError):
            return {}

    led, eng = read("daytrade.json"), read("daytrade_engine.json")
    realized = Decimal(led.get("realized") or "0")
    day = eng.get("day") or {}
    trades = led.get("trades") or []
    today = [t for t in trades if day and t.get("date") == day.get("date")]
    # 엔진 상태: positions 목록 (예전 상태 파일이면 position 하나)
    positions = eng.get("positions") or ([eng["position"]] if eng.get("position") else [])
    return {
        "paper": bool(dt.dry_run),
        "livetest": livetest,  # 1주 실주문 시험 결과 한 줄 (비공개 쪽에만)
        "status": led.get("mode", "active"),  # active | half | paused
        "pausedUntil": led.get("paused_until"),
        "budget": _s(dt.budget_usd),
        "equity": _s(dt.budget_usd + realized),
        "realized": _s(realized),
        "date": day.get("date"),
        "entries": len(day.get("entries") or []),
        "skipped": len(day.get("skipped") or []),
        **_gap_flags(dt),
        "labs": paper_labs(state_dir, dt, secret=True),
        "maxDailyLoss": _s(dt.max_daily_loss),
        # 대시보드가 R 을 대략 달러로 바꿀 때 씀. 손실 뒤 재개(half)면 한도 절반 (ledger.loss_limit 과 같게)
        "maxLoss": _s(None if getattr(dt, "max_loss_per_trade", None) is None
                      else dt.max_loss_per_trade / (2 if led.get("mode") == "half" else 1)),
        "todayPnl": _s(sum((Decimal(t.get("pnl") or "0") for t in today), Decimal(0))),
        "positions": [{**{k: p.get(k) for k in ("symbol", "entry", "stop", "target", "opened", "basis", "last", "last_at", "flat_by")},
                       "qty": int(p.get("qty") or 0) - int(p.get("exit_qty") or 0)}  # 남은 수량
                      for p in positions if isinstance(p, dict)],
        "trades": [{k: t.get(k) for k in ("date", "symbol", "qty", "entry", "exit", "pnl", "reason", "basis")}
                   for t in trades[-30:][::-1]],
    }


def build_payload(
    bot, *, holding=None, price=None, cash=None, session=None, plan=None, password: str = "", days: int = 120, account=None, realized=None, tax=None, fx=None
) -> dict:
    """bot.state + 실시간 조회값으로 공개/비공개 데이터를 만든다."""
    from .bot import _d, kst  # 순환 import 방지
    from .strategy import t_value

    cfg = bot.cfg
    state = bot.state
    cycle = state.cycle
    unit = _d(cycle["unit"]) if cycle else Decimal(0)
    now = datetime.now(timezone.utc)

    t = None
    if holding and int(holding.qty) >= 1 and unit > 0:
        t = str(t_value(holding.qty, holding.avg, unit))

    pub_days, sec_days = [], []
    for date in sorted(state.days)[-days:][::-1]:
        day = state.days[date]
        orders = [e for e in day.get("orders", []) if not e.get("replaced")]
        pub_days.append(
            {
                "date": date,
                "status": day.get("status"),
                "phase": day.get("phase"),
                "t": day.get("t"),
                "starPct": day.get("star_pct"),
                "reported": bool(day.get("reported")),
                "dailyPct": day.get("daily_pct"),
                "orders": [
                    {"leg": e["leg"], "side": e["side"], "tif": e["tif"], "status": _order_status(e)} for e in orders
                ],
            }
        )
        sec_days.append(
            {
                "date": date,
                "price": day.get("price"),
                "qtyBefore": day.get("qty_before"),
                "avgBefore": day.get("avg_before"),
                "qtyAfter": day.get("qty_after"),
                "avgAfter": day.get("avg_after"),
                "close": day.get("close"),
                "prevClose": day.get("prev_close"),
                "fx": day.get("fx"),
                "pnl": day.get("pnl"),
                "orders": [
                    {
                        "leg": e["leg"],
                        "price": e.get("price"),
                        "qty": e.get("qty"),
                        "filledQty": e.get("filled_qty"),
                        "filledAvg": e.get("filled_avg"),
                        "error": e.get("error"),
                    }
                    for e in orders
                ],
            }
        )

    history_pub, history_sec = [], []
    for c in state.history[::-1][:50]:
        seed = _d(c.get("seed"))
        profit = _d(c.get("profit"))
        history_pub.append(
            {
                "id": c["id"],
                "started": c.get("started"),
                "ended": c.get("ended"),
                "tradingDays": c.get("trading_days", 0),
                "returnPct": None if c.get("alert") or not seed else str((profit / seed * 100).quantize(Decimal("0.01"))),
            }
        )
        history_sec.append({"id": c["id"], "seed": c.get("seed"), "bought": c.get("bought"), "sold": c.get("sold"), "fees": c.get("fees"), "profit": c.get("profit")})

    public = {
        "version": 1,
        "attrib": attrib_load(cfg.run.state_dir / "attrib.json"),  # SOXL vs TECL 차이 (시세·비중만)
        "symbol": cfg.symbol,
        "daytrade": bool(getattr(cfg, "daytrade", None) and cfg.daytrade.enabled),  # 단타 탭을 보일지만 (금액은 secret)
        "daytradeLog": daytrade_public(cfg.run.state_dir, getattr(cfg, "daytrade", None)),  # 금액 없는 단타 기록 (복기용)
        "krtradeLog": krtrade_public(cfg.run.state_dir, getattr(cfg, "krtrade", None)),  # 국장 단타 (모의, 금액 없음). 미장과 따로
        "updatedAt": now.isoformat(),
        "mode": bot.mode_label(),
        "splits": cfg.params.splits,
        "buyPaused": not cfg.params.buy,
        "targetPct": str(cfg.params.target_pct),
        "bot": {
            "lastError": bot.last_error,
            "lastErrorAt": bot.last_error_at,
        },
        "position": {
            "hasPosition": bool(holding and int(holding.qty) >= 1),
            "t": t,
            "plRate": _s(holding.pl_rate) if holding else None,
        },
        "cycle": None
        if not cycle
        else {"id": cycle["id"], "started": cycle.get("started"), "tradingDays": cycle.get("trading_days", 0)},
        "nextSession": None
        if not session
        else {
            "date": session.date,
            "start": session.start.isoformat(),
            "end": session.end.isoformat(),
            "orderAt": bot.order_time(session).isoformat(),
        },
        "days": pub_days,
        "history": history_pub,
        # 다음 정규장에 낼 주문 (아직 안 낸 경우만). 가격·수량은 secret 쪽
        "nextPlan": None
        if not (plan and session)
        else {
            "date": session.date,
            "phase": plan.phase,
            "t": _s(plan.t),
            "starPct": _s(plan.star_pct),
            "orders": [{"leg": o.leg, "side": o.side, "tif": o.tif} for o in plan.orders],
        },
        "secret": None,
    }
    if password:
        secret = {
            "holding": None
            if not holding
            else {
                "qty": _s(holding.qty),
                "avg": _s(holding.avg),
                "lastPrice": _s(holding.last_price),
                "purchaseAmount": _s(holding.purchase_amount),
            },
            "price": _s(price),
            "cash": _s(cash),
            "liveUrl": getattr(bot, "live_url", None),
            "account": account_items(account),
            "realized": realized,
            "tax": tax,
            "fx": _s(fx),
            "daytrade": daytrade_view(cfg.run.state_dir, getattr(cfg, "daytrade", None)),
            "krtrade": krtrade_view(cfg.run.state_dir, getattr(cfg, "krtrade", None)),
            "cycle": None if not cycle else {k: cycle.get(k) for k in ("seed", "unit", "bought", "sold", "fees", "adopted")},
            "days": sec_days,
            "history": history_sec,
            "nextPlan": None
            if not (plan and session)
            else {
                "avg": _s(plan.avg),
                "lastPrice": _s(plan.last_price),
                "unit": _s(plan.unit),
                "starPrice": _s(plan.star_price),
                "orders": [{"leg": o.leg, "price": _s(o.price), "qty": o.qty} for o in plan.orders],
                "notes": plan.notes,
            },
        }
        public["secret"] = encrypt(password, json.dumps(secret, ensure_ascii=False).encode("utf-8"))
    return public


# --------------------------------------------------------------- publisher
class GitHubPublisher:
    """GitHub Git Data API 로 한 파일을 브랜치에 덮어쓴다 (git 설치 불필요)."""

    def __init__(self, token: str, repo: str, branch: str, path: str = "dashboard.json", *, opener=None, timeout: float = 20):
        self.token = token
        self.repo = repo
        self.branch = branch
        self.path = path
        self._opener = opener or urllib.request.build_opener()
        self.timeout = timeout

    def _api(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
                **({"Content-Type": "application/json"} if body is not None else {}),
            },
        )
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, {"message": raw[:200].decode("utf-8", "replace")}

    @staticmethod
    def _blob(path: str, content: bytes) -> dict:
        return {"path": path, "mode": "100644", "type": "blob", "content": content.decode("utf-8")}

    def put(self, content: bytes, message: str, extra: dict[str, bytes] | None = None) -> None:
        """브랜치를 이 파일(과 extra 의 파일들)만 든 새 커밋으로 덮어쓴다 (부모 없음).
        5분마다 올려도 데이터 브랜치에 커밋 기록이 쌓이지 않게 하려고 (페이지는 최신 파일만 읽음)."""
        files = [self._blob(self.path, content)] + [self._blob(p, c) for p, c in (extra or {}).items()]
        self._commit({"tree": files}, message)

    def touch(self, path: str, content: bytes, message: str) -> None:
        """브랜치의 다른 파일은 그대로 두고 한 파일만 바꿔 다시 한 커밋으로 덮어쓴다 (살아있음 시각 5분 갱신용)."""
        status, ref = self._api("GET", f"/git/ref/heads/{urllib.parse.quote(self.branch, safe='')}")
        if status != 200:
            raise RuntimeError(f"살아있음 갱신 실패 {status}: {ref.get('message')} (브랜치가 아직 없으면 대시보드가 먼저 올라가야 합니다)")
        status, base = self._api("GET", f"/git/commits/{ref['object']['sha']}")
        if status != 200:
            raise RuntimeError(f"살아있음 갱신 실패 {status}: {base.get('message')}")
        self._commit({"base_tree": base["tree"]["sha"], "tree": [self._blob(path, content)]}, message)

    def _commit(self, tree_body: dict, message: str) -> None:
        status, tree = self._api("POST", "/git/trees", tree_body)
        if status != 201:
            raise RuntimeError(f"대시보드 업로드 실패 {status}: {tree.get('message')} — 토큰 권한(Contents: Read and write)을 확인하세요")
        status, commit = self._api("POST", "/git/commits", {"message": message, "tree": tree["sha"], "parents": []})
        if status != 201:
            raise RuntimeError(f"대시보드 업로드 실패 {status}: {commit.get('message')}")
        ref = f"heads/{urllib.parse.quote(self.branch, safe='')}"
        status, res = self._api("PATCH", f"/git/refs/{ref}", {"sha": commit["sha"], "force": True})
        if status in (404, 422):  # 브랜치가 아직 없음
            status, res = self._api("POST", "/git/refs", {"ref": f"refs/heads/{self.branch}", "sha": commit["sha"]})
            if status in (200, 201):
                log.info("대시보드 브랜치 %s 생성", self.branch)
        if status not in (200, 201):
            raise RuntimeError(f"대시보드 업로드 실패 {status}: {res.get('message')}")


def _tax_at(bot) -> str | None:
    try:
        return json.loads((bot.cfg.run.state_dir / "tax.json").read_text(encoding="utf-8")).get("at")
    except Exception:
        return None


class Dashboard:
    ALIVE_PATH = "alive.json"

    def __init__(
        self, publisher: GitHubPublisher, password: str, heartbeat_minutes: int = 180, account_minutes: int = 5, alive_minutes: int = 5
    ):
        self.publisher = publisher
        self.password = password
        self.heartbeat_minutes = heartbeat_minutes
        self.alive_minutes = alive_minutes  # '살아있음' 시각을 이 간격으로 따로 올림 (0 = 끔). 계좌가 그대로라 대시보드를 안 올리는 때도 PC 밖 감시가 볼 수 있게
        self.last_alive: datetime | None = None
        self.account_minutes = account_minutes  # 계좌 전체를 이 간격으로 확인, 바뀌었으면 올림 (0 = 끔)
        self.last_published: datetime | None = None
        self.last_checked: datetime | None = None
        self._account_key: str | None = None  # 마지막으로 올린 계좌 전체 + 현금

    def due(self, now: datetime) -> bool:
        return self.last_published is None or (now - self.last_published).total_seconds() >= self.heartbeat_minutes * 60

    def account_due(self, now: datetime) -> bool:
        if self.account_minutes <= 0:
            return False
        seen = [t for t in (self.last_checked, self.last_published) if t]
        if not seen:
            return True
        last = max(seen)
        # 30초 여유: 봇은 5분마다 깨는데 그 사이 다른 이유로 올리면(터널 등) 280초째에 깨 한 바퀴(5분)를 더 미뤘다
        return (now - last).total_seconds() >= self.account_minutes * 60 - 30

    def alive_due(self, now: datetime) -> bool:
        if self.alive_minutes <= 0:
            return False
        # 대기가 정확히 간격이라 몇 초 모자라 한 틱을 거르는 일이 없게 1분 여유를 둔다
        return self.last_alive is None or (now - self.last_alive).total_seconds() >= max(self.alive_minutes * 60 - 60, 30)

    def alive_bytes(self, bot) -> bytes:
        """PC 밖 감시(GitHub Actions)가 읽는 파일. 터널 주소는 대시보드 비밀번호로 잠가서 넣는다 (비밀번호가 있는 쪽만 열어 봄)."""
        now = bot.clock()
        self.last_alive = now
        url = getattr(bot, "live_url", None)
        tunnel = encrypt(self.password, url.encode("utf-8")) if url and self.password else None
        doc = {"aliveAt": now.isoformat(), "symbol": bot.symbol, "tunnel": tunnel}
        cfg = getattr(bot, "cfg", None)
        dt = getattr(cfg, "daytrade", None)
        if dt is not None and dt.enabled:  # 단타만 죽은 경우도 PC 밖 감시가 잡게: 켜져 있어야 할 때 프로세스가 살아 있는지만 (true/false)
            from .__main__ import live_daytrade_pid  # 순환 import 방지
            doc["daytrade"] = live_daytrade_pid(cfg.run.state_dir / "daytrade.pid") is not None
        kt = getattr(cfg, "krtrade", None)
        if kt is not None and kt.enabled:  # 국장 단타도 따로 (시장별로 꺼진 것을 PC 밖 감시가 잡게)
            from .__main__ import live_daytrade_pid  # 순환 import 방지
            doc["krtrade"] = live_daytrade_pid(cfg.run.state_dir / "krtrade.pid", "krtrade") is not None
        return json.dumps(doc, ensure_ascii=False).encode("utf-8")

    def beat(self, bot) -> None:
        """살아있음 시각만 올린다. 대시보드 본문(dashboard.json)은 건드리지 않는다."""
        if self.alive_minutes <= 0:
            return
        try:
            self.publisher.touch(self.ALIVE_PATH, self.alive_bytes(bot), "alive")
        except Exception:
            self.last_alive = bot.clock()  # 실패해도 다음 간격에 다시 (매 틱 두드리지 않게)
            raise

    @staticmethod
    def _key(account, cash, tax_at=None, daytrade=None) -> str:
        return json.dumps([account_items(account), _s(cash), tax_at, daytrade], sort_keys=True, default=str)

    @staticmethod
    def _daytrade(bot) -> list:
        # 공개 기록(감시 현황·건너뛴 후보 등)도 비교: 장부가 그대로여도 5분 봉마다 바뀌는 감시 현황이 올라가게
        sd, dt = bot.cfg.run.state_dir, getattr(bot.cfg, "daytrade", None)
        kt = getattr(bot.cfg, "krtrade", None)
        return [daytrade_view(sd, dt), daytrade_public(sd, dt), krtrade_public(sd, kt), krtrade_view(sd, kt)]

    def refresh_account(self, bot) -> None:
        """계좌 전체·현금만 가볍게 조회해서, 마지막으로 올린 것과 다르면 대시보드를 다시 올린다.
        장이 닫혀 값이 그대로면 GitHub 에 올리지 않는다."""
        self.last_checked = bot.clock()
        account = bot.toss.holdings_all()
        cash = bot.toss.buying_power("USD")
        # 양도세·체결 목록은 뒤에서 다시 계산되니, 끝났으면(at 바뀜) 계좌가 그대로여도 올린다.
        # 단타(모의)는 계좌를 안 건드리니 단타 장부·포지션이 바뀌어도 올린다
        if self._key(account, cash, _tax_at(bot), self._daytrade(bot)) != self._account_key:
            self.publish(bot, "account", account=account, cash=cash)

    def publish(self, bot, reason: str, *, account=None, cash=None) -> None:
        h = price = session = plan = None
        try:
            h = bot.toss.holding(bot.symbol)
            price = bot.toss.price(bot.symbol)
            if cash is None:
                cash = bot.toss.buying_power("USD")
            session = bot.next_session()
        except Exception as e:  # 조회가 실패해도 상태만이라도 올린다
            log.warning("대시보드용 조회 실패: %s", e)
        try:  # 계좌 전체 보유 (봇 종목 외 포함). 실패해도 나머지는 올린다
            if account is None:
                account = bot.toss.holdings_all()
        except Exception as e:
            log.warning("대시보드용 계좌 전체 조회 실패: %s", e)
        realized = realized_view(bot, fetch=reason != "account")  # 봇 밖에서 판 종목의 실현 손익 (5분 갱신 땐 저장된 것만)
        tax = tax_view(bot)  # 올해 양도세 대략치 (저장된 값, 오래되면 뒤에서 갱신)
        fx = _fx_now(bot.toss)
        if session and session.date not in bot.state.days:
            try:  # 다음 장 주문 미리 계산 (상태는 바꾸지 않음)
                plan, _, _ = bot.make_plan(session.date, mutate=False)
            except Exception as e:
                log.warning("대시보드용 다음 주문 계산 실패: %s", e)
        payload = build_payload(
            bot, holding=h, price=price, cash=cash, session=session, plan=plan, password=self.password, account=account, realized=realized, tax=tax, fx=fx
        )
        extra = {self.ALIVE_PATH: self.alive_bytes(bot)} if self.alive_minutes > 0 else {}
        extra.update(journal_files(bot.cfg.run.state_dir, getattr(bot.cfg, "daytrade", None)))
        extra = extra or None
        self.publisher.put(json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8"), f"dashboard: {reason}", extra)
        self.last_published = bot.clock()
        self._account_key = self._key(account, cash, tax and tax.get("at"), self._daytrade(bot))
        log.info("대시보드 갱신 (%s)", reason)
