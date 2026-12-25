"""하루 한 번: 단타 거래 기록을 비공개 저장소 market-data 의 trade-logs/ 에 올린다 (작업 스케줄러가 부름).

올리는 것: state/daytrade·krtrade 의 journal.jsonl · book.jsonl · proposals.jsonl, 날짜별로 닫힌 daytrade.log.* · krtrade.log.*,
비트코인 모의(../btc-scalp 의 trades·daily·scalp.log, ../btc-paper 의 ledger) → trade-logs/btc/.
날짜 로그는 gzip 으로 줄여 .gz 로 올린다 (이미 올린 안 줄인 파일은 그대로 둠). jsonl 은 날마다 덧붙는 파일이라 git 이 차이만 저장하도록 그대로.
비밀 검사에 걸린 파일은 올리지 않고 건너뛴다 (파일 이름만 출력, 내용은 출력 안 함).
실패하거나 건너뛴 게 있으면 봇 알림 채널(디스코드/카톡, `py -m laoer notify`)로 한 번 알린다.
사용: py -3 tools/upload_trade_logs.py [market-data 폴더]   (기본 ../market-data, 환경변수 MARKET_DATA)
"""
from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("BOT_STATE") or ROOT / "state")
FILES = {  # 올릴 원본(state 기준) → trade-logs/ 아래 위치
    "daytrade/journal.jsonl": "us/journal.jsonl", "daytrade/book.jsonl": "us/book.jsonl", "daytrade/proposals.jsonl": "us/proposals.jsonl",
    "krtrade/journal.jsonl": "kr/journal.jsonl", "krtrade/proposals.jsonl": "kr/proposals.jsonl",
    # 비트코인 모의는 저장소 옆 폴더. scalp.log 는 market-data .gitignore 의 *.log 에 걸려 조용히 빠지므로 .txt 를 붙인다
    "../../btc-scalp/trades.jsonl": "btc/scalp/trades.jsonl", "../../btc-scalp/daily.jsonl": "btc/scalp/daily.jsonl",
    "../../btc-scalp/scalp.log": "btc/scalp/scalp.log.txt", "../../btc-paper/ledger.jsonl": "btc/paper/ledger.jsonl",
}
LOGS = (("daytrade.log.", "us"), ("krtrade.log.", "kr"))  # 날짜가 붙은 것 = 이미 닫힌 날
SECRET = re.compile(r"(?i)bearer\s+\S|authorization|api[_-]?key|secret|password|passwd|webhook|access[_-]?token|refresh[_-]?token"
                    r"|discord(?:app)?\.com/api|[A-Za-z0-9_\-]{40,}")

# 토스 주문번호(영숫자 31자 _ 54자)는 비밀이 아니라 검사 전에 뺀다. 다른 비밀 규칙은 그대로.
# shortcut: 이 모양만 뺌, 토스가 주문번호 모양을 바꾸면 그 파일은 다시 건너뛰고 알림이 옴 → 그때 모양 추가
ORDER_ID = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9]{31}_[A-Za-z0-9]{54}(?![A-Za-z0-9_\-])")


def has_secret(path: Path) -> bool:
    with open(path, encoding="utf-8", errors="replace") as f:
        return any(SECRET.search(ORDER_ID.sub(" ", line)) for line in f)


PROBLEMS: list[str] = []  # 알림으로 보낼 줄 (파일 이름·사유만, 내용·비밀 없음)


def problem(text: str) -> None:
    print(text)
    PROBLEMS.append(text)


def alert() -> None:
    """문제가 있었으면 봇 알림 채널로 한 줄. 알림이 실패해도 업로드 결과는 바뀌지 않는다."""
    if not PROBLEMS:
        return
    text = "거래 기록 업로드 문제\n" + "\n".join(PROBLEMS[:10]) + "\n자세히: state/upload-trade-logs.log"
    try:
        r = subprocess.run([sys.executable, "-m", "laoer", "notify", "--level", "warn", text], cwd=ROOT, capture_output=True, timeout=120)  # 출력(설정값)은 버림
        print("알림 보냄" if r.returncode == 0 else "알림 실패")
    except (OSError, subprocess.TimeoutExpired):
        print("알림 실패")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def main() -> int:
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MARKET_DATA") or ROOT.parent / "market-data")
    if not (repo / ".git").exists():
        problem(f"market-data 폴더가 아님: {repo}")
        return 1
    git(repo, "fetch", "-q", "origin", "main")
    git(repo, "merge", "--ff-only", "origin/main")  # 실패해도 그대로 (충돌 없이 중단됨)
    if git(repo, "rev-list", "--count", "origin/main..HEAD").stdout.strip() != "0":  # 다른 작업의 안 올린 커밋을 같이 올리지 않는다
        problem("market-data 에 안 올린 다른 커밋이 있어 오늘은 건너뜀")
        return 1
    out = repo / "trade-logs"
    jobs = [(STATE / src, out / dst, False) for src, dst in FILES.items()]
    for prefix, sub in LOGS:
        jobs += [(p, out / sub / "logs" / p.name, True) for p in sorted(STATE.glob(prefix + "*")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name[len(prefix):])]
    copied = skipped = 0
    for src, dst, gz in jobs:
        if not src.is_file():
            continue
        if gz:  # 닫힌 날 로그는 다시 안 바뀜: 예전 원본이든 .gz 든 이미 있으면 그대로
            if dst.exists() or dst.with_name(dst.name + ".gz").exists():
                continue
        elif dst.exists() and dst.stat().st_size == src.stat().st_size and dst.read_bytes() == src.read_bytes():
            continue
        if has_secret(src):
            problem(f"비밀로 보이는 내용이 있어 건너뜀: {src.name}")
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if gz:
            dst.with_name(dst.name + ".gz").write_bytes(gzip.compress(src.read_bytes(), mtime=0))
        else:
            shutil.copyfile(src, dst)
        copied += 1
    if not copied:
        print(f"올릴 변경 없음 (건너뜀 {skipped})")
        return 0
    git(repo, "add", "trade-logs")
    if git(repo, "diff", "--cached", "--quiet", "--", "trade-logs").returncode == 0:
        return 0
    msg = f"거래 기록 {STATE.name} {__import__('datetime').date.today().isoformat()}"
    c = git(repo, "commit", "-m", msg, "--only", "trade-logs")
    if c.returncode:
        print("커밋 실패:", c.stderr.strip()[:300])
        problem("market-data 커밋 실패")
        return 1
    p = git(repo, "push", "origin", "HEAD")
    if p.returncode:
        print("푸시 실패:", re.sub(r"https://[^@\s]*@", "https://***@", p.stderr).strip()[:300])
        problem("market-data 푸시 실패")
        return 1
    print(f"올림: 파일 {copied}개, 건너뜀 {skipped}")
    return 0


def run() -> int:
    try:
        code = main()
    except Exception as e:  # 예상 못 한 오류도 알림 (사유는 종류만)
        __import__("traceback").print_exc()
        problem(f"업로드 중 오류: {type(e).__name__}")
        code = 1
    alert()
    return code


if __name__ == "__main__":
    raise SystemExit(run())
