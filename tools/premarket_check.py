"""장 시작 5분 전 자동 점검 (작업 스케줄러가 premarket-check.vbs 로 부름). 읽기만 한다: 설정·주문·봇 상태는 건드리지 않는다.

  py tools/premarket_check.py us|kr [--force] [--config 경로]

us = 뉴욕 09:25 (서머타임 따라감: 스케줄러가 22:25·23:25 KST 둘 다 부르고, 뉴욕 시각이 09:15~09:45 일 때만 점검) / kr = 08:55 KST.
거래일이 아니면 조용히 끝. 이상이 있을 때만 `py -m laoer notify` (--level error) 로 알리고, 정상이면 아무것도 안 보낸다. 종료 코드 1 = 이상 있음.
점검: 봇 8개 프로세스 · 그 시장 설정이 기대값과 같은지 · TECL 매수 꺼짐 · 토스 시세 한 번 조회 · 최근 로그의 SSL 오류·Traceback.
알림·출력에는 비밀 값을 싣지 않는다 (설정 키 이름·기대값·실제값과 예외 이름만).
"""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")

# 기대값: 지금 실전 설정 (CLAUDE.md 2026-12-20·21 결정). 일부러 바꾼 뒤에는 여기도 같이 바꿀 것.
EXPECT = {
    "us": {"enabled": True, "dry_run": False, "entry_mode": "none", "gap_follow": True, "gap_risk_limits": False,
           "budget_usd": 7200, "watch_sec": 1},
    "kr": {"enabled": True, "live_orders": True, "live_budget_krw": 1000000, "entry_mode": "none", "gap_follow": True,
           "gap_fade": False, "gap_min_pct": 1.5, "gap_stop_back": 0, "watch_sec": 5},
}
QUOTE = {"us": "SOXX", "kr": "229200"}  # 각 갭 규칙이 보는 종목 (시세 한 번 호출용)
# (이름, pid 파일(state 기준), 명령줄에 있어야 할 것, 있으면 안 되는 것)
BOTS = (
    ("TECL 봇", "bot.pid", ("laoer", " run"), ()),
    ("미장 단타", "daytrade.pid", ("laoer", "daytrade"), ("paper-lab",)),
    ("국장 단타", "krtrade.pid", ("laoer", "krtrade"), ("paper-lab",)),
    ("모의 retest", "../state-paper/retest/daytrade.pid", ("laoer", "paper-lab", "retest"), ()),
    ("모의 lasthour", "../state-paper/lasthour/daytrade.pid", ("laoer", "paper-lab", "lasthour"), ()),
    ("모의 gaptqqq", "../state-paper/gaptqqq/daytrade.pid", ("laoer", "paper-lab", "gaptqqq"), ()),
    ("모의 regime", "../state-paper/regime/daytrade.pid", ("laoer", "paper-lab", "regime"), ()),
    ("모의 gaporb", "../state-paper/gaporb/daytrade.pid", ("laoer", "paper-lab", "gaporb"), ()),
    ("모의 krlev", "../state-paper/krlev/krtrade.pid", ("laoer", "paper-lab", "krlev"), ()),
    ("모의 krgap1", "../state-paper/krgap1/krtrade.pid", ("laoer", "paper-lab", "krgap1"), ()),
    ("모의 krsurge", "../state-paper/krsurge/krtrade.pid", ("laoer", "paper-lab", "krsurge"), ()),
)
LOG_MINUTES = 60
BAD_LOG = re.compile(r"SSL|Traceback")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
INFO = re.compile(r"^\S+ \S+ (INFO|DEBUG) ")  # 알림·배포 문구가 'SSL'·'Traceback' 단어를 담을 수 있어 INFO 줄은 안 봄


def due(market: str, now: datetime) -> bool:
    """점검할 시각·요일인가 (now 는 tz 있는 시각). 휴장은 따로 (market_open)."""
    if market == "us":
        t = now.astimezone(NY)
        return t.weekday() < 5 and (9, 15) <= (t.hour, t.minute) < (9, 45)
    t = now.astimezone(ZoneInfo("Asia/Seoul"))
    return t.weekday() < 5 and (8, 50) <= (t.hour, t.minute) < (9, 5)


def running() -> dict[int, str]:
    """laoer 가 들어간 프로세스의 pid → 명령줄."""
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | Where-Object CommandLine -match 'laoer' | "
           "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, encoding="utf-8", timeout=60).stdout
    return {int(p): c for p, _, c in (l.partition("\t") for l in out.splitlines()) if p.isdigit()}


def check_procs(state: Path, procs: dict[int, str]) -> list[str]:
    bad = []
    for name, pidfile, must, mustnot in BOTS:
        try:
            cmd = procs.get(int((state / pidfile).read_text().strip()), "")
        except (OSError, ValueError):
            cmd = ""
        if not (cmd and all(m in cmd for m in must) and not any(m in cmd for m in mustnot)):
            bad.append(f"{name} 프로세스가 꺼져 있습니다")
    return bad


def check_config(market: str, cfg) -> list[str]:
    """설정 값 비교 (TECL 매수 꺼짐은 두 시장 공통)."""
    bad = [] if cfg.params.buy is False else ["TECL 신규 매수가 켜져 있습니다 (strategy.buy 가 false 여야 함)"]
    sec = cfg.daytrade if market == "us" else cfg.krtrade
    if sec is None:
        return bad + [f"{market} 설정을 읽지 못했습니다: {getattr(cfg, 'daytrade_error' if market == 'us' else 'krtrade_error')}"]
    for k, want in EXPECT[market].items():
        got = getattr(sec, k)
        if got != want:  # Decimal("7200") == 7200
            bad.append(f"설정 {market}.{k} 가 {got} (기대 {want})")
    return bad


def check_logs(paths: list[Path], now: datetime) -> list[str]:
    """최근 LOG_MINUTES 분의 SSL 오류·Traceback 줄 수. now 는 서버 지역 시각(naive) — 로그 시각과 같은 기준."""
    cutoff, n = now - timedelta(minutes=LOG_MINUTES), 0
    for p in paths:
        try:
            with p.open("rb") as f:  # 꼬리 2MB 만 (로그가 클 수 있음)
                f.seek(max(0, p.stat().st_size - 2_000_000))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        ts = None
        for line in text.splitlines():
            m = STAMP.match(line)
            if m:
                ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            if ts and ts >= cutoff and BAD_LOG.search(line) and not INFO.match(line):
                n += 1
    return [f"최근 {LOG_MINUTES}분 로그에 SSL 오류·Traceback {n}줄"] if n else []


def market_open(market: str, state: Path, now: datetime, toss=None) -> bool:
    """오늘이 거래일인가. 미장 = 토스 일정(조회 실패는 예외로 올림 → 점검 이상), 국장 = 봇이 받아 둔 장 일정 캐시 (없으면 평일)."""
    if market == "us":
        from laoer.bot import parse_sessions

        today = now.astimezone(NY).date().isoformat()
        return any(s.date == today for s in parse_sessions(toss.market_calendar_us()))
    try:
        sys.path.insert(0, str(ROOT / "vendor" / "day-trader-skill-kr"))
        from krcommon import krx

        cal = krx.load_calendar(str(state / "krtrade" / "trader-kr" / "cache" / "calendar.json"))
        return cal.session(now.astimezone(ZoneInfo("Asia/Seoul")).date()) is not None
    except Exception:  # shortcut: 캐시를 못 읽으면 평일로 봄, 휴장일에 헛 점검이 돌 수 있음 → 시세 조회가 통과하면 조용
        return True


def quote_ok(market: str, cfg, toss) -> list[str]:
    try:
        if market == "us":
            toss.quote(QUOTE[market])
        else:
            from laoer.krtrade.skill import KrSkill

            if KrSkill(cfg.run.state_dir / "krtrade", cfg.krtrade, cfg.toss.client_id, cfg.toss.client_secret).price(QUOTE[market]) is None:
                return ["토스 시세 조회에 값이 없습니다"]
    except Exception as e:  # 예외 문구에 응답 본문이 섞일 수 있어 이름과 상태 코드만 쓴다
        return [f"토스 시세 조회 실패: {type(e).__name__} {getattr(e, 'status', '')}".strip()]
    return []


def run(market: str, cfg, *, now: datetime, procs: dict[int, str], toss=None) -> list[str] | None:
    """문제 목록 (없으면 []). 거래일이 아니면 None."""
    state = cfg.run.state_dir
    problems, cal_failed = [], False
    try:
        if not market_open(market, state, now, toss):
            return None
    except Exception as e:
        cal_failed = True
        problems.append(f"토스 일정 조회 실패: {type(e).__name__} {getattr(e, 'status', '')}".strip())
    problems += check_procs(state, procs) + check_config(market, cfg)
    if not cal_failed:  # 일정 조회가 이미 실패했으면 시세 조회는 같은 원인이라 건너뜀
        problems += quote_ok(market, cfg, toss)
    logs = [state / "bot.log", state / ("daytrade.log" if market == "us" else "krtrade.log")]
    return problems + check_logs(logs, now.astimezone().replace(tzinfo=None))


def main(argv: list[str]) -> int:
    market = argv[0] if argv and argv[0] in ("us", "kr") else sys.exit(__doc__)
    cfg_path = Path(argv[argv.index("--config") + 1]) if "--config" in argv else ROOT / "config.toml"
    now = datetime.now().astimezone()
    if "--force" not in argv and not due(market, now):
        return 0
    sys.path.insert(0, str(ROOT))
    from laoer.__main__ import toss_token_path
    from laoer.config import load_config
    from laoer.toss import TossClient

    cfg = load_config(cfg_path)
    toss = TossClient(cfg.toss.client_id, cfg.toss.client_secret, base_url=cfg.toss.base_url,
                      token_path=toss_token_path(cfg), account_seq=cfg.toss.account_seq)
    problems = run(market, cfg, now=now, procs=running(), toss=toss)
    if problems is None:
        return 0
    label = "미장" if market == "us" else "국장"
    if not problems:
        print(f"{now:%F %T} {label} 정상")
        return 0
    text = "\n".join([f"장 시작 전 점검 [{label}] 이상 {len(problems)}건", *problems])
    print(f"{now:%F %T} {text}")
    subprocess.run([sys.executable, "-m", "laoer", "-c", str(cfg_path), "notify", text, "--level", "error"], cwd=ROOT, timeout=120)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
