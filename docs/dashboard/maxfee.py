"""'MAX 구독료 벌기' 카드: 손으로 한 SOXL 매매 기록을 읽어 대시보드에 올린다. 주문 기능 없음, 기록 파일은 읽기만.

py -3 -B docs/dashboard/maxfee.py     (예약 dashboard-cards: 10분마다. 등록은 cards-task.ps1, 기록은 state/cards.log)

공개분은 횟수·승패만. 금액(누적 손익, 보유 중 최대 손실, 1회 예산)은 암호문(secret)에만 들어간다. %도 금액이 역산돼 안 올린다.
tools/ 가 아니라 여기 두는 이유: docs/ 밖이 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

JOURNAL = Path(r"C:\mode\soxl-drop-alert\매매기록.md")
BRANCH, FILE = "maxfee-data", "maxfee.json"
MONEY = re.compile(r"([+\-−]?)\$([\d,]+(?:\.\d+)?)")


def money(m):
    return (-1 if m[1] in ("-", "−") else 1) * float(m[2].replace(",", ""))


def parse(path=JOURNAL):
    """(공개할 것, 잠글 것). 파일·표를 못 읽으면 숫자는 None (0 으로 꾸미지 않는다)."""
    fail = lambda why: (dict(error=why, n=None, win=None, loss=None, bad=None), None)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return fail("기록 파일이 없음")
    except (OSError, ValueError):
        return fail("기록 파일을 못 읽음")
    cells = lambda line: [x.strip() for x in line.strip().strip("|").split("|")]
    lines = text.splitlines()
    at = next((i for i, x in enumerate(lines) if x.lstrip().startswith("|") and {"한국 날짜", "순손익", "그때 손실"} <= set(cells(x))), None)
    if at is None:
        return fail("기록 파일에서 매매 표를 못 찾음")
    head = cells(lines[at])
    day, gain, low = (head.index(k) for k in ("한국 날짜", "순손익", "그때 손실"))
    pnl, losses, bad, unknown = [], [], 0, 0
    for line in lines[at + 1:]:
        if line.startswith("#"):
            break
        if "|" not in line or not line.strip(" |-:"):     # 글, 빈 줄, 구분선
            continue
        c = cells(line)
        try:
            dt.date.fromisoformat(c[day])
            m = MONEY.fullmatch(c[gain])
            if len(c) != len(head) or not m:
                raise ValueError
        except (IndexError, ValueError):
            bad += 1
            continue
        pnl.append(money(m))
        worst = MONEY.match(c[low])
        if worst:
            losses.append(min(money(worst), 0.0))
        else:
            unknown += 1
    budget = re.search(r"한 번에 (\$[\d,]+) 이내", text)
    public = dict(error=None, n=len(pnl), win=sum(x > 0 for x in pnl), loss=sum(x < 0 for x in pnl), bad=bad)
    return public, dict(pnl=round(sum(pnl), 2) if pnl else None, worst=min(losses, default=None), noWorst=unknown, budget=budget and budget[1])


def pack(path, now, password, encrypt):
    public, secret = parse(path)
    doc = dict(at=now.isoformat(timespec="seconds"), **public)
    if secret is not None:      # 길이를 맞춰 암호문 길이로 자릿수가 안 드러나게
        doc["secret"] = encrypt(password, json.dumps(secret, ensure_ascii=False).encode("utf-8").ljust(512))
    return json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")


def publish(branch, file, make, now):
    """make(now, 비밀번호, encrypt) 가 만든 것을 데이터 브랜치에 올린다 (krlab.py 도 쓴다)."""
    if sys.stdout is None:      # 예약은 창 없는 pyw 로 돈다
        (ROOT / "state").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(ROOT / "state" / "cards.log", "a", encoding="utf-8", buffering=1)
    try:
        from laoer.config import load_config
        from laoer.dashboard import GitHubPublisher, encrypt
        c = load_config(ROOT / "config.toml", require_toss=False).dashboard
        if not c or not c.password:
            raise RuntimeError("봇 설정에 대시보드 비밀번호가 없음: 올리지 않음")
        GitHubPublisher(c.github_token, c.repo, branch, file).put(make(now, c.password, encrypt), file)
    except Exception as e:  # noqa: BLE001 — 화면이 오래된 시각을 보고 알려 준다
        print(f"{now:%Y-%m-%d %H:%M} {file} 실패: {type(e).__name__}: {e}")
        return 1
    print(f"{now:%Y-%m-%d %H:%M} {file} 올림")
    return 0


def main():
    return publish(BRANCH, FILE, lambda now, pw, enc: pack(JOURNAL, now, pw, enc), dt.datetime.now(dt.timezone.utc))


if __name__ == "__main__":
    sys.exit(main())
