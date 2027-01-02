"""일일 점검(매일 07:30) + 주간 총정리(토요일 10:00). weekly-check.vbs 가 호출. 기록을 Claude CLI 에게 읽혀 "고칠 것" 최대 3개를 **제안만** 받는다.

  py tools/weekly_check.py daily|weekly [--no-push]   → C:\\mode\\weekly-check\\{daily,weekly}-날짜.json 저장 + 대시보드 올리기 + ntfy 한 줄

코드·설정은 절대 바꾸지 않는다 (읽기 + 결과 파일 쓰기만). Claude 는 도구 없이 글만 쓰게 한다 (--tools ""). 공개 대시보드용 글은 scrub() 로 금액·토큰·비밀값 모양을 걸러낸다.
"""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("WEEKLY_OUT", r"C:\mode\weekly-check"))
CORR = Path.home() / ".claude" / "skills" / "meeting-room-worker" / "corrections.md"
ROUTE = Path(r"C:\mode\meeting-room\data\route.jsonl")
JOURNAL = Path(r"C:\mode\infinite-buy-bot\state\daytrade\journal.jsonl")
INDEX = Path(r"C:\mode\market-data\results\INDEX.md")
STUDIES = Path(r"C:\mode")  # 날짜 붙은 분석 폴더 (INDEX 에 안 적힌 결과가 있음)
NTFY_TOPIC = Path(r"C:\mode\meeting-room-secrets\ntfy-topic")
BRANCH, FILE = "weekly-data", "weekly.json"
FALLBACK = "(공개 화면에는 못 싣는 내용 · 서버 파일 참조)"


def _lines(p: Path) -> list[str]:
    return p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []


def new_results(since: datetime) -> list[str]:
    """since 뒤에 쓰인 백테스트 결과만: INDEX 줄이 있으면 그 줄, 없으면 파일 첫 몇 줄."""
    files = [f for pat in ("analysis-*.md", "analysis-*.txt") for f in INDEX.parent.glob(pat)]
    files += [f for n in ("result.md", "result.txt", "report.md") for f in STUDIES.glob(f"*-20??-??-??/{n}")]
    rows = [l for l in _lines(INDEX) if l.startswith("|")]
    out = []
    new = sorted((f for f in files if f.stat().st_mtime >= since.timestamp()), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in new[:30]:
        row = next((l for l in rows if l[1:].strip().startswith(f.name)), None) if f.parent == INDEX.parent else None
        head = " / ".join([l.strip() for l in _lines(f) if l.strip()][:4])
        out.append(row[:400] if row else f"{f.parent.name}/{f.name}: {head[:400]}")
    return out + ([f"외 {len(new) - 30}개"] if len(new) > 30 else [])


def gather(now: datetime, days: int = 7) -> str:
    """지난 N일 기록을 짧은 글로 (질문 제목은 읽지 않음: route 는 갈래·이유 건수만)."""
    since = now - timedelta(days=days)
    day = since.strftime("%Y-%m-%d")
    out = [f"기간 {day} ~ {now:%Y-%m-%d}"]
    corr = [l for l in _lines(CORR) if re.match(r"\d{4}-\d\d-\d\d", l) and l[:10] >= day]
    out.append("## 지적 기록 (처리 세션)\n" + ("\n".join(corr) or "없음"))
    route, miss = collections.Counter(), collections.Counter()
    for l in _lines(ROUTE):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("ts", 0) / 1000 < since.timestamp():
            continue
        if r.get("route"):
            route[f"{r['route']}/{r.get('why', '')}"] += 1
        elif r.get("ev") == "miss":
            miss[r.get("kind", "?")] += 1
    out.append(f"## 회의실 분류 (갈래/이유: 건수)\n{dict(route) or '없음'}\n오분류 표시: {dict(miss) or '없음'}")
    skip, trades, wi = collections.Counter(), [], []
    for l in _lines(JOURNAL):
        try:
            j = json.loads(l)
        except ValueError:
            continue
        if j.get("date", "") < day:
            continue
        if j.get("kind") == "candidate":
            skip[re.sub(r"[:：].*", "", j.get("reject_reason") or "승인")] += 1
        elif j.get("kind") == "trade":
            trades.append(float(j.get("pnl_r") or 0))
        elif j.get("kind") == "whatif" and not j.get("approved") and j.get("pnl_r") is not None:
            wi.append(float(j["pnl_r"]))
    out.append(f"## 단타 저널\n건너뛴 이유별: {dict(skip) or '없음'}\n실거래·모의 {len(trades)}건 손익 합 {sum(trades):.2f}R\n건너뛴 후보를 했다면(가상) {len(wi)}건 합 {sum(wi):.2f}R")
    out.append("## 이 기간에 새로 나온 백테스트 결과\n" + ("\n".join(new_results(since)) or "없음"))
    return "\n\n".join(out)


PROMPT = """아래는 {scope}입니다. "{goal}"을 최대 3개 제안하세요 (없으면 {"items":[]}).{extra} 제안만 하고, 코드·설정을 바꾸지 않습니다.
각 제안은 JSON 객체: {"what":"무엇을 (한 줄)","why":"왜 (근거 숫자·파일명 한 줄)","where":"어디를 고칠지 (파일·설정 한 줄)","money":돈·매매 규칙 관련이면 true,"public":"공개 대시보드용 한 줄 (일반 표현. 질문 제목·사람·회사 이름·금액·토큰·비밀값 쓰지 말고 "무엇을 어떻게 고치면 좋다" 같은 일반 표현만, 40자 안팎)"}
근거가 없으면 억지로 채우지 말고 적게. 출력은 {"items":[...]} JSON 하나만, 다른 글 없이.

"""


def ask(text: str, model: str, scope: str, goal: str, extra: str = "") -> list[dict]:
    r = subprocess.run([shutil.which("claude") or "claude", "-p", "--model", model, "--tools", ""], input=PROMPT.replace("{scope}", scope).replace("{goal}", goal).replace("{extra}", extra) + text, capture_output=True,
                       text=True, encoding="utf-8", timeout=600, cwd=tempfile.gettempdir(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError((r.stderr or "claude 실패").strip()[:200])
    m = re.search(r"\{.*\}", r.stdout, re.S)
    return [i for i in json.loads(m.group(0))["items"] if isinstance(i, dict)][:3]


def scrub(s: str) -> str:
    """공개 글: 금액·토큰·비밀값 모양이 있으면 통째로 안내 문구로 (일부만 지우면 새는 곳이 남음)."""
    if re.search(r"\$\s?\d|\d\s*(원|달러|토큰|tokens?)|토큰|비밀|password|secret|api|key|회사|[A-Za-z0-9_\-]{24,}|[/\\]\w+[/\\]|[\"'「」『』<>]", s, re.I):
        return FALLBACK
    return s.strip()[:80]


def public(items: list[dict], now: datetime) -> dict:
    return {"at": now.isoformat(timespec="seconds"),
            "items": [{"text": ("[돈] 승인 필요 · " if i.get("money") else "") + scrub(str(i.get("public", ""))), "money": bool(i.get("money"))} for i in items]}


def push_dashboard(card: dict) -> None:
    home = ROOT if (ROOT / "config.toml").exists() else Path(r"C:\mode\infinite-buy-bot")  # 작업 폴더(worktree)에는 설정 파일이 없을 수 있음
    cfg = tomllib.loads((home / "config.toml").read_text(encoding="utf-8")).get("dashboard", {})
    token = cfg.get("github_token") or os.environ.get("TECL_DASHBOARD_TOKEN", "")
    if not token:
        raise RuntimeError("대시보드 토큰 없음")
    sys.path.insert(0, str(home))
    from laoer.dashboard import GitHubPublisher

    GitHubPublisher(token, cfg.get("repo", "choy1379/infinite-buy-bot"), BRANCH, FILE).put(json.dumps(card, ensure_ascii=False).encode("utf-8"), "weekly")


def notify(msg: str) -> None:
    """ntfy 한 줄 (주제 이름은 서버 비밀 폴더에서 읽기만, 출력 안 함)."""
    tp = NTFY_TOPIC.read_text(encoding="utf-8").strip()
    title = "=?UTF-8?B?" + __import__("base64").b64encode("점검".encode()).decode() + "?="
    urllib.request.urlopen(urllib.request.Request(f"https://ntfy.sh/{tp}", data=msg.encode(), headers={"Title": title}), timeout=20)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("daily", "weekly") else "daily"
    now = datetime.now().astimezone()
    OUT.mkdir(parents=True, exist_ok=True)
    if mode == "daily":
        items = ask(gather(now, 1), "haiku", "지난 24시간 기록", "오늘 고칠 것")
    else:
        past = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(OUT.glob("daily-*.json"))[-7:]]
        digest = "\n".join(f"{d['at'][:10]}: " + " / ".join(f"{i.get('what')} (근거: {i.get('why')})" for i in d["items"]) for d in past)
        items = ask(f"## 이번 주 일일 점검 결과\n{digest or '없음'}\n\n{gather(now, 7)}", "sonnet", "이번 주 일일 점검 결과와 지난 7일 기록",
                    "이번 주 고칠 것", " 일일 점검에서 여러 날 반복된 것을 우선하고, why 에 며칠 반복됐는지 쓰세요.")
    pub = public(items, now)
    (OUT / f"{mode}-{now:%Y-%m-%d}.json").write_text(json.dumps({"at": pub["at"], "items": items, "public": pub}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(pub, ensure_ascii=False, indent=1))
    latest = OUT / "latest.json"  # 카드에 둘 다 보이게 마지막 일일·주간 공개글을 함께 올림
    card = json.loads(latest.read_text(encoding="utf-8")) if latest.exists() else {}
    card[mode] = pub
    latest.write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
    if "--no-push" in sys.argv:
        return
    for name, f in (("dashboard", lambda: push_dashboard(card)), ("ntfy", lambda: notify("일일 점검 나옴" if mode == "daily" else "주간 총정리 나옴"))):  # 하나가 실패해도 다른 하나는 시도
        try:
            f()
        except Exception as e:
            print(f"{name} 실패: {e}"[:120], file=sys.stderr)


if __name__ == "__main__":
    main()
