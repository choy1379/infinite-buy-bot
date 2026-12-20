"""하루 한 번: 단타 거래 기록을 비공개 저장소 market-data 의 trade-logs/ 에 올린다 (작업 스케줄러가 부름).

올리는 것: state/daytrade·krtrade 의 journal.jsonl · book.jsonl · proposals.jsonl, 날짜별로 닫힌 daytrade.log.* · krtrade.log.*.
비밀 검사에 걸린 파일은 올리지 않고 건너뛴다 (파일 이름만 출력, 내용은 출력 안 함).
사용: py -3 tools/upload_trade_logs.py [market-data 폴더]   (기본 ../market-data, 환경변수 MARKET_DATA)
"""
from __future__ import annotations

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
}
LOGS = (("daytrade.log.", "us"), ("krtrade.log.", "kr"))  # 날짜가 붙은 것 = 이미 닫힌 날
SECRET = re.compile(r"(?i)bearer\s+\S|authorization|api[_-]?key|secret|password|passwd|webhook|access[_-]?token|refresh[_-]?token"
                    r"|discord(?:app)?\.com/api|[A-Za-z0-9_\-]{40,}")


def has_secret(path: Path) -> bool:
    with open(path, encoding="utf-8", errors="replace") as f:
        return any(SECRET.search(line) for line in f)


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def main() -> int:
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MARKET_DATA") or ROOT.parent / "market-data")
    if not (repo / ".git").exists():
        print(f"market-data 폴더가 아님: {repo}")
        return 1
    git(repo, "fetch", "-q", "origin", "main")
    git(repo, "merge", "--ff-only", "origin/main")  # 실패해도 그대로 (충돌 없이 중단됨)
    if git(repo, "rev-list", "--count", "origin/main..HEAD").stdout.strip() != "0":  # 다른 작업의 안 올린 커밋을 같이 올리지 않는다
        print("market-data 에 안 올린 다른 커밋이 있어 오늘은 건너뜀")
        return 1
    out = repo / "trade-logs"
    jobs = [(STATE / src, out / dst) for src, dst in FILES.items()]
    for prefix, sub in LOGS:
        jobs += [(p, out / sub / "logs" / p.name) for p in sorted(STATE.glob(prefix + "*")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name[len(prefix):])]
    copied = skipped = 0
    for src, dst in jobs:
        if not src.is_file():
            continue
        if dst.exists() and dst.stat().st_size == src.stat().st_size and dst.read_bytes() == src.read_bytes():
            continue
        if has_secret(src):
            print(f"비밀로 보이는 내용이 있어 건너뜀: {src.name}")
            skipped += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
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
        return 1
    p = git(repo, "push", "origin", "HEAD")
    if p.returncode:
        print("푸시 실패:", re.sub(r"https://[^@\s]*@", "https://***@", p.stderr).strip()[:300])
        return 1
    print(f"올림: 파일 {copied}개, 건너뜀 {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
