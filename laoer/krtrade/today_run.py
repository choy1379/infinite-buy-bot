"""trader-kr-today 를 거래량 조건과 함께: python today_run.py <min_volume_x> [today.py 인자...]

today.py 에는 이 옵션이 없어서, 진입 확인(entry.py check)에 스킬의 --min-volume-x 를 붙인다. vendor 는 고치지 않는다.
거래량에 걸린 후보는 판정을 '거래량 미달: 0.60배 < 1.5배' 로 남긴다 (엔진이 '판정: 사유' 로 journal 에 적음).
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "vendor" / "day-trader-skill-kr" / "trader-kr-today" / "today.py"
THIN = re.compile(r"거래량이 범위 평균의 ([\d.]+)배로 기준 ([\d.]+)배보다")


def load(min_volume_x: str):
    sys.path.insert(0, str(PATH.parents[1]))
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
    sys.exit(load(sys.argv[1]).main(sys.argv[2:]))
