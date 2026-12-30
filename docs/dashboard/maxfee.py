"""'MAX 구독료 벌기' 카드: 실제 돈 규칙 2개(SOXL·SOXS 당일매매, SOXL 급락 5일)의 상황과 성적을 대시보드에 올린다. 주문 기능 없음, 읽기만.

py -3 -B docs/dashboard/maxfee.py     (예약 dashboard-cards: 10분마다. 등록은 cards-task.ps1, 기록은 state/cards.log)

공개분은 횟수·승패, SOXX 등락률(시세), 급락 5일 켜짐/꺼짐만. 금액·보유·매매 진행은 암호문(secret)에만 들어간다. 매매 %도 금액이 역산돼 안 올린다.
오늘 상황은 alert.log 에서만 읽는다: state.json·trades/*.json 은 매매 프로그램이 재시도 없이 바꿔치기해서, 여기서 열고 있으면 주문 도중 저장이 실패한다.
tools/ 가 아니라 여기 두는 이유: docs/ 밖이 바뀌면 서버 자동 배포가 봇을 재시작한다."""
import datetime as dt
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

DESK = Path(r"C:\mode\soxl-drop-alert")
JOURNAL, LOG = DESK / "매매기록.md", DESK / "alert.log"
DIP = Path(r"C:\mode\soxl-dip-live")
EXT = Path(r"C:\mode\exthours-live")
SURGE = Path(r"C:\mode\krsurge-live")
ENGINE = ROOT / "state" / "krtrade" / "engine.json"
NOTES = ROOT / "state" / "rule-compare.json"      # 비교표와 국장 메모. 금액이 있어 저장소 밖(깃이 무시)에만 둔다
BRANCH, FILE = "maxfee-data", "maxfee.json"
OPEN = ("held", "stop", "left", "unknown")       # 아직 들고 있을 수 있는 상태
NY, KST = ZoneInfo("America/New_York"), ZoneInfo("Asia/Seoul")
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
    public = dict(error=None, n=len(pnl), win=sum(x > 0 for x in pnl), loss=sum(x < 0 for x in pnl), bad=bad)
    return public, dict(pnl=round(sum(pnl), 2) if pnl else None, worst=min(losses, default=None), noWorst=unknown)


def both(path):
    """SOXS 성적과 두 종목이 같이 굴리는 돈. 매매 프로그램의 계산을 그대로 쓴다. 못 읽으면 None."""
    try:
        sys.path.insert(0, str(DESK))
        import drop_alert as A
        good, bad = A.read_trades(path, soxs=True)
        gain = [g[4] for g in good]
        soxs = dict(n=len(gain), win=sum(x > 0 for x in gain), loss=sum(x < 0 for x in gain), bad=bad)
    except Exception:  # noqa: BLE001
        return None, None, None
    try:
        pot = float(A.pot("실제", path))
    except Exception:  # noqa: BLE001  못 읽은 줄이 있으면 매매 프로그램도 금액을 안 믿는다
        pot = None
    return soxs, round(sum(gain), 2), pot


def today(path, now):
    """(공개: 뉴욕 날짜·SOXX 등락률·한국 시각들, 잠글 것: 매매 진행). 로그에 하루 시작이 없으면 (None, None)."""
    pub = deal = None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None, None
    for line in lines:
        m = re.match(r"\d{4}-\d\d-\d\d (\d\d:\d\d):\S+ [A-Z]+ (.*)", line)
        if not m:
            continue
        at, s = m.groups()
        if x := re.match(r"(\d{4}-\d\d-\d\d) (시작|건너뜀.*)", s):
            ny = lambda h, mi: dt.datetime.combine(dt.date.fromisoformat(x[1]), dt.time(h, mi), NY)
            kst = lambda h, mi: f"{ny(h, mi).astimezone(KST):%H:%M}"
            pub = dict(day=x[1], skip=x[2].startswith("건너뜀"), slot=None, drop=None, fail=False, check=kst(9, 29), soxs=kst(9, 31), again=kst(10, 50), soxl=kst(11, 0),
                       past=x[1] != f"{now.astimezone(NY):%Y-%m-%d}", late=now > ny(11, 5))
            deal = {**deal, "old": True} if deal and deal.get("state") in OPEN else None       # 못 판 채 날이 바뀌면 계속 보여 준다
        elif not pub:
            continue
        elif x := re.match(r"(open|buy) SOXX 프리장 ([+-][\d.]+)%", s):
            pub.update(slot=x[1], drop=float(x[2]), fail=False)
        elif x := re.match(r"(open|buy) 시세 실패", s):
            pub["fail"] = pub["fail"] or x[1] != pub["slot"]       # 같은 확인을 이미 했으면 다시 받다 실패한 것은 괜찮다
        elif re.match(r"SOX[LS] 지난 매매 정리", s):
            deal = None if deal and deal.get("old") else deal
        elif x := re.match(r"(SOX[LS]) (\d+)주 매수 완료 \| 산 가격 (\$[\d,.]+)", s):
            deal = dict(sym=x[1], state="held", qty=int(x[2]), buy=x[3], at=at)
        elif x := re.match(r"(SOX[LS]) (안 샀음|0주 체결|판 것 없음|매수 결과 확인|손절:|전량 매도 완료|⚠️ \d+주 못 팖)", s):
            state = {"안": "none", "0": "none", "판": "none", "매": "unknown", "손": "stop", "전": "sold", "⚠": "left"}[x[2][0]]
            deal = {**(deal or {}), "sym": x[1], "state": state, "at": at}
            deal.pop("error", None)
            if g := re.search(r"실현 손익 (-?\$[\d,.]+)", s):
                deal["gain"] = money(MONEY.match(g[1]))
        elif re.match(r"실제 (매수|매수 확인|매도|손절) 실패", s):
            deal = {**(deal or {}), "error": True}
    if pub and pub["past"] and deal and deal.get("state") in OPEN:       # 그 뒤로 프로그램이 안 돌았음
        deal["old"] = True
    return pub, dict(deal=deal)


def dip(folder, now):
    """급락 5일: (공개: 끝난 횟수·승패, 잠글 것: 손익·보유). 못 읽으면 (None, None).
    매수분 파일은 매매 프로그램이 재시도 없이 바꿔치기해서, 그 프로그램이 쓰는 시간(마감 12분 전~1시간 뒤)에는 열지 않는다."""
    ny = now.astimezone(NY)
    t = ny.time()
    if not folder.is_dir() or any(a <= t <= b for a, b in ((dt.time(12, 45), dt.time(14, 5)), (dt.time(15, 45), dt.time(17, 5)))):     # 조기 폐장일, 보통 날
        return None, None
    gain, held = [], []
    try:
        for p in sorted((folder / "lots").glob("*.json")):
            st = json.loads(p.read_text(encoding="utf-8"))
            if st["done"]:
                r = st["result"]        # None = 산 것 없음
                if r:
                    gain.append(r["gain"])
                qty = r["left"] if r else 0
            else:
                if not all(o["closed"] for o in st["orders"].values()):     # 체결을 아직 모르는 주문
                    return None, None
                n = {s: sum(o["filled"] for o in st["orders"].values() if o["side"] == s) for s in ("BUY", "SELL")}
                qty = int(n["BUY"] - n["SELL"])
            if qty > 0:
                due = st.get("due")
                late = bool(due) and (due < f"{ny:%Y-%m-%d}" or due == f"{ny:%Y-%m-%d}" and t > dt.time(17, 5))
                held.append(dict(day=p.stem, qty=qty, due=due, left=st["done"] or late))
    except (OSError, ValueError, KeyError, TypeError):
        return None, None
    public = dict(n=len(gain), win=sum(x > 0 for x in gain), loss=sum(x < 0 for x in gain))
    return public, dict(pnl=round(sum(gain), 2), held=held[-4:])


def switch(folder):
    """급락 5일: (LIVE 파일 있음?, 마지막 SOXX 확인). 둘 다 공개. 폴더·기록을 못 읽으면 None."""
    if not folder.is_dir():
        return None, None
    last = None
    try:
        for line in (folder / "dip.log").read_text(encoding="utf-8", errors="replace").splitlines():
            if x := re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ INFO SOXX [\d.]+ ([+-][\d.]+)%$", line):
                last = dict(at=x[1], pct=float(x[2]), fail=False)     # at: 한국 시각
            elif x := re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ INFO SOXL 급락 5일 · 신호를 확인 못 함", line):
                last = dict(at=x[1], pct=None, fail=True)
    except OSError:
        pass
    return (folder / "LIVE").exists(), last


def after_hours(folder):
    """시간외 단타: LIVE 파일 있음?, 프리장(pre)·애프터장(aft)의 마지막 SOXX 확인. 모두 공개. 폴더가 없으면 None."""
    if not folder.is_dir():
        return None
    out = dict(live=(folder / "LIVE").exists(), pre=None, aft=None)
    try:
        for line in (folder / "ext.log").read_text(encoding="utf-8", errors="replace").splitlines():
            if x := re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ INFO (pre|aft) SOXX [\d.]+ 기준 [\d.]+ ([+-][\d.]+)%$", line):
                out[x[2]] = dict(at=x[1], pct=float(x[3]), fail=False)     # at: 한국 시각
            elif x := re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ INFO (프리장|애프터장) .*신호를 확인 못 함", line):
                out["pre" if x[2] == "프리장" else "aft"] = dict(at=x[1], pct=None, fail=True)
    except OSError:
        pass
    return out


def ext_deals(folder):
    """시간외 두 규칙의 (공개: 규칙마다 끝난 횟수·승패, 잠글 것: 손익·보유·마지막 매매). 못 읽으면 (None, None).
    lots/*.json 이 아니라 ext.log 를 읽는다: 못 판 것은 5분마다 다시 팔아서, 파일을 열고 있으면 매매 프로그램의 저장이 실패할 수 있다."""
    try:
        lines = (folder / "ext.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None, None
    held, done = {}, {}       # (뉴욕 날짜, pre|aft) -> 매매
    for line in lines:
        x = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\S+ INFO (\d{4}-\d\d-\d\d) (SOX[LS]) (.*)", line)
        if not x:
            continue
        at, day, sym, text = x.groups()
        title = text.split(" | ")[0]
        buy = re.match(r"(\d+)주 매수 완료", title)
        if buy or title == "매수 결과 확인 필요":     # 산 시각(뉴욕 낮 12시 앞이면 프리장)으로 어느 규칙인지 가른다
            ny = dt.datetime.fromisoformat(at).replace(tzinfo=KST).astimezone(NY)
            kind = "pre" if ny.hour < 12 else "aft"
            if (day, kind) not in done and (buy or (day, kind) not in held):
                held[day, kind] = dict(day=day, sym=sym, qty=int(buy[1]) if buy else None, state="held" if buy else "unknown")
            continue
        key = next((k for k, v in held.items() if k[0] == day and v["sym"] == sym), None)
        if not key:
            continue
        gain = re.search(r"실현 손익 (-?\$[\d,.]+)", text)
        if title == "전량 매도 완료" or title.startswith("지난 매매 정리") and gain:
            done[key] = dict(day=day, sym=sym, gain=money(MONEY.match(gain[1])) if gain else None)
            del held[key]
        elif title in ("안 샀음", "0주 체결, 끝냄", "판 것 없음, 끝냄", "지난 매매 정리: 산 것 없음") and held[key]["state"] == "unknown":   # 같은 날 애프터장 '안 샀음'이 산 것을 지우지 않게
            del held[key]
        elif "못 팖" in title:
            held[key]["state"] = "left"
    public, secret = {}, {}
    for kind in ("pre", "aft"):
        rows = [done[k] for k in sorted(done) if k[1] == kind]
        gains = [r["gain"] for r in rows if r["gain"] is not None]
        public[kind] = dict(n=len(rows), win=sum(g > 0 for g in gains), loss=sum(g < 0 for g in gains))
        secret[kind] = dict(pnl=round(sum(gains), 2), last=rows[-1] if rows else None, held=[held[k] for k in sorted(held) if k[1] == kind][-2:])
    return public, secret


def kr_live(engine):
    """국장 갭 봇이 지금 실제 돈 모드로 도는가. 못 읽으면 None. (화면 자료의 paper 는 TECL 봇이 켜질 때 읽은 설정이라 늦을 수 있다)"""
    try:
        return json.loads(engine.read_text(encoding="utf-8")).get("mode") == "live"
    except (OSError, ValueError, AttributeError):
        return None


def notes(path):
    """(공개: 비교표의 규칙 이름·승/거래·국장 첫 거래일, 잠글 것: 금액). 파일이 없거나 틀리면 ({}, {})."""
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
        rows, kr = d["rows"], d.get("kr") or {}
        public = dict(cmp=dict(since=d["from"], until=d["to"], rows=[dict(name=r["name"], n=int(r["n"]), win=int(r["win"])) for r in rows]), krFirst=kr.get("first"))
        secret = dict(cmp=[[r["pnl"], r.get("per"), r["bad"]] for r in rows], krw=None if kr.get("krw") is None else dict(v=kr["krw"], at=kr["at"]))
        return public, secret
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, {}


def pack(path, now, password, encrypt, log=LOG, folder=DIP, ext=EXT, surge=SURGE, engine=ENGINE, note=NOTES):
    with tempfile.TemporaryDirectory() as d:        # 원본은 한 번만 잠깐 연다 (매매 프로그램이 바꿔치기하는 파일)
        snap = Path(d) / path.name
        try:
            shutil.copyfile(path, snap)
        except OSError:
            pass
        public, secret = parse(snap)
        soxs, soxs_pnl, pot = both(snap)
    day, deal = today(log, now)
    dips, dip_secret = dip(folder, now)
    live, soxx = switch(folder)
    hours, (deals, deals_secret) = after_hours(ext), ext_deals(ext)
    if hours:
        hours["score"] = deals
    pub_note, sec_note = notes(note)
    doc = dict(at=now.isoformat(timespec="seconds"), **public, soxs=soxs, today=day, dip=dips, dipLive=live, dipSoxx=soxx, ext=hours,
               surgeLive=(surge / "LIVE").exists() if surge.is_dir() else None, krLive=kr_live(engine), **pub_note)
    if secret is not None:      # 길이를 맞춰 암호문 길이로 자릿수·보유 여부가 안 드러나게
        secret |= dict(soxsPnl=soxs_pnl, pot=pot, today=deal, dip=dip_secret, ext=deals_secret, **sec_note)
        plain = json.dumps(secret, ensure_ascii=False).encode("utf-8").ljust(4096)
        if len(plain) > 4096:
            raise ValueError("잠글 내용이 4096바이트를 넘음")
        doc["secret"] = encrypt(password, plain)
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
