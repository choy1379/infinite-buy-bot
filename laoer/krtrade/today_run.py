"""trader-kr-today 를 거래량 조건과 함께: python today_run.py <min_volume_x> [today.py 인자...]
(0 이면 거래량 조건 없음. 첫 체결 전 거래량 0 봉 버리기는 항상.)

today.py 에는 이 옵션이 없어서, 진입 확인(entry.py check)에 스킬의 --min-volume-x 를 붙인다. vendor 는 고치지 않는다.
거래량에 걸린 후보는 판정을 '거래량 미달: 0.60배 < 1.5배' 로 남긴다 (엔진이 '판정: 사유' 로 journal 에 적음).
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "vendor" / "day-trader-skill-kr" / "trader-kr-today" / "today.py"


def drop_stale_open(day_bars, open_ts):
    """토스 1분봉은 거래 없는 분도 거래량 0 봉으로 주고, 그날 첫 체결 전에는 가격을 전날 종가로 채운다(2026-12-21 확인:
    122630 2026-03-09 09:00·09:01 봉이 전날 종가 84,000·거래량 0, 첫 체결 09:02 71,605). 그대로 두면 시초 VI·거래 지연
    종목의 시가 범위가 전날 종가로 잡힌다. 개장 뒤 첫 체결 전의 거래량 0 봉만 버린다(그 5분봉은 미완성 → 스캔에서 빠짐).
    거래량이 전부 0 이면(합성·오프라인 자료) 그대로 둔다."""
    first = min((b["t"] for b in day_bars if b["t"] >= open_ts and b.get("v", 0) > 0), default=None)
    if first is None:
        return day_bars
    return [b for b in day_bars if not (open_ts <= b["t"] < first and b.get("v", 0) <= 0)]


def patch_session_slots():
    """vendor krcommon.bars.session_slots 앞에 drop_stale_open 을 끼운다 (vendor 는 안 고침). 여러 번 불러도 한 번만."""
    from krcommon import bars, krx
    if getattr(bars.session_slots, "_stale_open", False):
        return
    orig = bars.session_slots

    def session_slots(day_bars, session, *a, **k):
        return orig(drop_stale_open(list(day_bars), krx.ts_of(session.open_dt)), session, *a, **k)

    session_slots._stale_open = True
    bars.session_slots = session_slots


THIN = re.compile(r"거래량이 범위 평균의 ([\d.]+)배로 기준 ([\d.]+)배보다")


def load(min_volume_x: str):
    sys.path.insert(0, str(PATH.parents[1]))
    patch_session_slots()
    spec = importlib.util.spec_from_file_location("laoer_kr_today", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    call, plan_one = mod.Log.call, mod.plan_one

    def call_with_volume(self, key, argv, title):
        if key == "entry" and argv[:1] == ["check"]:
            out = argv[argv.index("--write") + 1]
            if os.path.exists(out):
                os.remove(out)  # 확인이 오류로 끝났을 때 지난 스캔의 사유를 읽지 않게
            argv = [*argv, "--min-volume-x", min_volume_x]
        return call(self, key, argv, title)

    def plan_with_reason(*args):
        c = plan_one(*args)
        if c["verdict"] == "신호 아님":
            m = THIN.search(str((mod.read(c["dir"] + "/entry.json") or {}).get("reason") or ""))
            if m:
                c.update(verdict="거래량 미달", reasons=[f"{m[1]}배 < {float(m[2]):g}배"])
        return c

    mod.Log.call, mod.plan_one = call_with_volume, plan_with_reason
    return mod


if __name__ == "__main__":
    today = load(sys.argv[1])
    sys.path.append(str(PATH.parents[3]))
    from laoer import krtoken
    krtoken.toss.Client = krtoken.SharedTokenClient  # 토큰은 봇과 같은 잠금으로 (vendor 가 다른 봇 토큰을 지우지 않게)
    sys.exit(today.main(sys.argv[2:]))
