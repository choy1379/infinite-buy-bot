"""국장 갭 실전 주문 켜기/끄기 (사용자가 직접 실행). py -3 tools/kr_live.py on|off
config.toml 의 [krtrade] live_orders 한 줄만 바꾸고 국장 단타만 다시 켠다. 새 설정이 안 읽히면 원래대로 되돌린다."""
import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BUSY = (("08:55", "09:15"), ("15:10", "15:25"))  # auto-deploy.ps1 의 국장 시간대와 같게


def flip(text: str, on: bool) -> str:
    """[krtrade] 표 안의 live_orders 값만 바꾼 설정 글."""
    out, n = re.subn(r"(?ms)(^\[krtrade\][^\n]*\n(?:(?!\[)[^\n]*\n)*?live_orders\s*=\s*)(?:true|false)", rf"\g<1>{str(on).lower()}", text)
    if n != 1:
        raise SystemExit("config.toml [krtrade] 에서 live_orders 줄을 찾지 못했습니다. 아무것도 안 바꿨습니다.")
    return out


def blocked(st: dict, now: datetime) -> str | None:
    """지금 바꾸면 안 되는 이유."""
    if st.get("positions") or st.get("live_entry"):
        return "국장 단타가 주식을 들고 있거나 매수 확인 중입니다. 판 뒤에 다시 하세요."
    if now.weekday() < 5 and any(a <= f"{now:%H:%M}" <= b for a, b in BUSY):
        return "매매 시간대(08:55~09:15, 15:10~15:25)입니다. 지난 뒤에 다시 하세요."
    return None


def write(path: Path, data: bytes) -> None:
    from laoer.fsutil import replace_file
    tmp = ROOT / "state/config.toml.new"  # 비밀 값이 있으니 깃이 무시하는 폴더에
    tmp.write_bytes(data)
    replace_file(tmp, path)


def restart() -> bool:
    """국장 단타만 다시 켜고 10초 뒤에도 살아 있나."""
    try:  # 출력을 파이프로 받으면 봇이 그 파이프를 물고 있어 안 끝난다
        subprocess.run(["cmd", "/c", str(ROOT / "start-krtrade.cmd")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=90)
        time.sleep(10)
        pid = int((ROOT / "state/krtrade.pid").read_text(encoding="utf-8-sig"))
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, errors="replace").stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def main(arg: str) -> None:
    from laoer.config import load_config
    on, cfg, eng = arg == "on", ROOT / "config.toml", ROOT / "state/krtrade/engine.json"
    if why := blocked(json.loads(eng.read_text(encoding="utf-8")) if eng.exists() else {}, datetime.now()):
        raise SystemExit(why)
    old = cfg.read_bytes()
    new = flip(old.decode("utf-8"), on).encode("utf-8")
    shutil.copy2(cfg, ROOT / "state/config.toml.bak-kr-live")
    write(cfg, new)
    try:
        c = load_config(cfg)
        kt = c.krtrade
        if kt is None or kt.live_orders is not on:
            raise ValueError(c.krtrade_error or "값이 안 바뀜")
    except Exception as e:  # noqa: BLE001 — 어떤 오류든 원래 설정으로
        write(cfg, old)
        raise SystemExit(f"새 설정을 읽지 못해 되돌렸습니다: {e}")
    if not restart():
        write(cfg, old)
        raise SystemExit("국장 단타가 다시 안 켜져 설정을 되돌렸습니다. " + ("원래 설정으로 다시 켰습니다." if restart() else "⚠️ 봇이 꺼져 있습니다. state/krtrade.log 를 보세요."))
    stop = "손절 없음" if not kt.gap_stop_back else "갭 절반 손절"
    print(f"국장 갭 실전 켜짐: {kt.live_budget_krw:,}원, 갭 {kt.gap_min_pct}% 이상, {stop}, 15:18 정리" if on else "국장 갭 실전 꺼짐 (모의로 돕니다)")


if __name__ == "__main__":
    if sys.argv[1:] not in (["on"], ["off"]):
        raise SystemExit(__doc__)
    main(sys.argv[1])