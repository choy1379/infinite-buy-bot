"""Claude 사용량 위젯 + 대시보드 올리기. 로컬 로그만 읽는 ccusage 로 계산하므로 Claude 토큰을 쓰지 않는다.

  py tools/claude_usage.py            항상 위에 뜨는 작은 창 (1분마다 갱신) + 대시보드용 usage.json 올리기
  py tools/claude_usage.py --once     한 번 계산해 JSON 만 출력 (올리지 않음)
  py tools/claude_usage.py --no-window  창 없이 올리기만

올리는 값은 토큰 수·비용·남은 시간뿐 (계정·경로·모델명 없음). 봇 코드·설정은 읽기만 한다 (config.toml 의 [dashboard]).
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANCH, FILE = "usage-data", "usage.json"
INTERVAL = 60


def ccusage(*args: str):
    npx = shutil.which("npx") or "npx"
    r = subprocess.run([npx, "ccusage", *args, "--json"], capture_output=True, text=True, encoding="utf-8", timeout=90,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # pythonw 에서 1분마다 cmd 창이 뜨는 것 방지
    if r.returncode:
        raise RuntimeError((r.stderr or "ccusage 실패").strip()[:200])
    return json.loads(r.stdout)


def plan_limits() -> list[dict]:
    """claude.ai 설정 '사용량' 화면과 같은 실제 %. Claude Code 로그인 토큰으로 사용량 조회만 한다 (모델 호출 아님, 토큰 안 씀).
    토큰은 이 PC 안에서만 쓰고 퍼센트·이름·초기화 시각만 남긴다. 비공식 주소라 막히면 빈 목록 (shortcut: 만료된 토큰은 갱신 안 함, Claude Code 가 갱신)."""
    import urllib.request

    cred = Path.home() / ".claude" / ".credentials.json"
    if json.loads(cred.read_text(encoding="utf-8"))["claudeAiOauth"]["expiresAt"] < time.time() * 1000:
        # 토큰이 만료되면 조회가 429 로 막혀 막대가 사라짐. Claude Code 를 한 번 돌리면 토큰이 갱신된다 (haiku 한 마디, 하루 몇 번 이하)
        subprocess.run([shutil.which("claude") or "claude", "-p", "ok", "--model", "haiku"], capture_output=True, timeout=90, cwd=Path.home(),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    tok = json.loads(cred.read_text(encoding="utf-8"))["claudeAiOauth"]["accessToken"]
    req = urllib.request.Request("https://api.anthropic.com/api/oauth/usage",
                                 headers={"Authorization": f"Bearer {tok}", "anthropic-beta": "oauth-2025-04-20", "User-Agent": "claude-code/2.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return parse_limits(json.loads(r.read()))


def parse_limits(d: dict) -> list[dict]:
    names = {"session": "현재 세션", "weekly_all": "주간 · 모든 모델"}
    out = []
    for x in d.get("limits", []):
        k = x.get("kind")
        name = names.get(k) or (f"주간 · {x['scope']['model']['display_name']}" if k == "weekly_scoped" and x.get("scope") and x["scope"].get("model") else None)
        if name and x.get("percent") is not None:
            out.append({"name": name, "pct": x["percent"], "resetsAt": x.get("resets_at")})
    return out


def _past_max(blocks: dict) -> int | None:
    """지난 5시간 블록 중 가장 많이 쓴 토큰 = 한도 추정치 (진짜 한도는 계정마다 달라 알 수 없음)."""
    done = [b["totalTokens"] for b in blocks.get("blocks", []) if not b.get("isActive") and not b.get("isGap") and b.get("totalTokens")]
    return max(done) if done else None


def summarize(active: dict, daily: dict, limit: int | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out: dict = {"at": now.isoformat(timespec="seconds"), "active": False, "today": {"tokens": 0, "costUSD": 0.0}}
    for d in daily.get("daily", [])[-1:]:  # --since 오늘이므로 있으면 오늘 하나
        t = d.get("totalTokens")
        if t is None:
            t = sum(d.get(k, 0) for k in ("inputTokens", "outputTokens", "cacheCreationTokens", "cacheReadTokens"))
        out["today"] = {"tokens": t, "costUSD": round(d.get("totalCost", d.get("costUSD", 0.0)), 2)}
    blocks = [b for b in active.get("blocks", []) if b.get("isActive")]
    if not blocks:
        return out
    b = blocks[0]
    end = datetime.fromisoformat(b["endTime"].replace("Z", "+00:00"))
    tc, br = b.get("tokenCounts", {}), b.get("burnRate") or {}
    out.update(
        active=True,
        start=b["startTime"], end=b["endTime"],
        remainingMin=max(0, int((end - now).total_seconds() // 60)),
        tokens=b["totalTokens"], costUSD=round(b["costUSD"], 2),
        io={"input": tc.get("inputTokens", 0), "output": tc.get("outputTokens", 0),
            "cacheWrite": tc.get("cacheCreationInputTokens", 0), "cacheRead": tc.get("cacheReadInputTokens", 0)},
        burn={"tokensPerMin": round(br.get("tokensPerMinute", 0)), "costPerHour": round(br.get("costPerHour", 0), 2)},
        projection={"tokens": (b.get("projection") or {}).get("totalTokens"), "costUSD": (b.get("projection") or {}).get("totalCost")},
        limitTokens=limit, limitPct=round(b["totalTokens"] / limit * 100) if limit else None,
    )
    return out


def collect(state: dict) -> dict:
    now = datetime.now()
    if now.timestamp() - state.get("limit_at", 0) > 1800:  # 지난 블록 최대치는 느리게 변하므로 30분마다
        state["limit"], state["limit_at"] = _past_max(ccusage("blocks")), now.timestamp()
    u = summarize(ccusage("blocks", "--active"), ccusage("daily", "--since", now.strftime("%Y%m%d")), state.get("limit"))
    if now.timestamp() - state.get("plan_at", 0) > 300:  # 1분마다 물으면 429(너무 잦음)로 막혀 막대가 사라졌음 → 5분마다, 실패해도 마지막 값 유지
        state["plan_at"] = now.timestamp()
        try:
            state["plan"] = plan_limits()
        except Exception:
            pass  # 조회 실패해도 ccusage 숫자·이전 막대는 계속
    u["limits"] = state.get("plan", [])
    return u


def publisher():
    """config.toml [dashboard] 의 토큰·저장소를 읽기만 한다. 토큰이 없으면 None (올리기 끔)."""
    cfg = {}
    p = ROOT / "config.toml"
    if p.exists():
        cfg = tomllib.loads(p.read_text(encoding="utf-8")).get("dashboard", {})
    token = cfg.get("github_token") or os.environ.get("TECL_DASHBOARD_TOKEN", "")
    if not token:
        return None
    sys.path.insert(0, str(ROOT))
    from laoer.dashboard import GitHubPublisher

    return GitHubPublisher(token, cfg.get("repo", "choy1379/infinite-buy-bot"), BRANCH, FILE)


def fmt_tok(n) -> str:
    n = n or 0
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)


def fmt_min(m) -> str:
    return f"{m // 60}시간 {m % 60:02d}분"


def lines(u: dict) -> list[str]:
    t = u["today"]
    if not u["active"]:
        return ["진행 중인 5시간 블록 없음", f"오늘 합계  {fmt_tok(t['tokens'])}  ${t['costUSD']:.2f}"]
    pct = f"  (한도 약 {u['limitPct']}%)" if u.get("limitPct") is not None else ""
    return [f"5시간 블록  {fmt_tok(u['tokens'])}  ${u['costUSD']:.2f}{pct}",
            f"남은 시간  {fmt_min(u['remainingMin'])}",
            f"소모 속도  {fmt_tok(u['burn']['tokensPerMin'])}/분  ${u['burn']['costPerHour']:.2f}/시간",
            f"오늘 합계  {fmt_tok(t['tokens'])}  ${t['costUSD']:.2f}"]


def step(state: dict, pub) -> tuple[dict | None, str]:
    """한 번 계산 + 올리기. 실패해도 창은 계속 (오류는 한 줄로)."""
    try:
        u = collect(state)
    except Exception as e:
        return None, f"ccusage 오류: {e}"[:80]
    body = json.dumps(u, ensure_ascii=False).encode("utf-8")
    try:  # moonz 가 GitHub 캐시(5분) 없이 바로 읽는 사본 (올리기 설정과 무관)
        d = ROOT / "state" / "live"
        d.mkdir(parents=True, exist_ok=True)
        (d / "usage.json.tmp").write_bytes(body)
        (d / "usage.json.tmp").replace(d / "usage.json")
    except OSError:
        pass
    if pub:
        try:
            pub.put(body, "usage")
        except Exception as e:
            return u, f"대시보드 올리기 실패: {e}"[:80]
    return u, ""


def draw_bars(cv, limits: list[dict]):
    cv.delete("all")
    cv.config(height=max(1, len(limits) * 46))
    for i, x in enumerate(limits):
        y = i * 46
        reset = ""
        if x.get("resetsAt"):
            reset = datetime.fromisoformat(x["resetsAt"]).astimezone().strftime("%m/%d %H:%M 초기화")
        cv.create_text(0, y + 8, anchor="w", text=x["name"], fill="#e6e8eb", font=("Malgun Gothic", 9, "bold"))
        cv.create_text(300, y + 8, anchor="e", text=f"{x['pct']}% 사용", fill="#e6e8eb", font=("Malgun Gothic", 9))
        cv.create_rectangle(0, y + 20, 300, y + 28, fill="#262a31", width=0)
        cv.create_rectangle(0, y + 20, 3 * min(100, x["pct"]), y + 28, fill="#f85149" if x["pct"] >= 90 else "#2f81f7", width=0)
        cv.create_text(0, y + 38, anchor="w", text=reset, fill="#7d8590", font=("Malgun Gothic", 7))


def window(pub):
    import tkinter as tk

    root = tk.Tk()
    try:  # 요금제 이름은 이 창 제목에만 (대시보드·올리는 데이터에는 안 넣음)
        plan = json.loads((Path.home() / ".claude" / ".credentials.json").read_text(encoding="utf-8"))["claudeAiOauth"].get("subscriptionType")
    except Exception:
        plan = None
    root.title(f"Claude 사용량 · {plan.capitalize()}" if plan else "Claude 사용량")
    root.configure(bg="#14161a")
    X, Y = 3442, 530  # 서버 PC 모니터 배치에서 고른 자리. 모니터가 바뀌어 화면 밖이면 왼쪽 위로
    ok = root.winfo_vrootx() <= X < root.winfo_vrootx() + root.winfo_vrootwidth() - 100 and 0 <= Y < root.winfo_vrootheight() - 100
    root.geometry(f"+{X}+{Y}" if ok else "+40+40")
    bars = tk.Canvas(root, width=300, height=1, bg="#14161a", highlightthickness=0)
    bars.pack(fill="x", padx=12, pady=(8, 0))
    lab = tk.Label(root, text="불러오는 중…", justify="left", anchor="w", font=("Malgun Gothic", 10), fg="#e6e8eb", bg="#14161a", padx=12, pady=8)
    lab.pack(fill="x")
    note = tk.Label(root, text="위 막대는 실제 사용률 · 아래 한도 %는 추정치", font=("Malgun Gothic", 7), fg="#7d8590", bg="#14161a", padx=12)
    note.pack(fill="x", pady=(0, 6))
    state: dict = {}
    busy = threading.Lock()

    def work():
        if not busy.acquire(blocking=False):
            return
        try:
            u, err = step(state, pub)
            text = "\n".join(lines(u)) if u else "계산 못함"
            root.after(0, lambda: (draw_bars(bars, (u or {}).get("limits", [])), lab.config(text=text), note.config(text=err or "위 막대는 실제 사용률 · 아래 한도 %는 추정치", fg="#f85149" if err else "#7d8590")))
        finally:
            busy.release()

    def tick():
        threading.Thread(target=work, daemon=True).start()
        root.after(INTERVAL * 1000, tick)

    tick()
    root.mainloop()


def main():
    if "--once" in sys.argv:
        print(json.dumps(collect({}), ensure_ascii=False, indent=1))
        return
    try:
        lock = socket.socket()
        lock.bind(("127.0.0.1", 47653))  # 한 번에 하나만 (창이 두 개 뜨고 두 번 올리는 것 방지)
    except OSError:
        sys.exit("이미 실행 중입니다")
    pub = publisher()
    if "--no-window" in sys.argv:
        import time

        state: dict = {}
        while True:
            step(state, pub)
            time.sleep(INTERVAL)
    window(pub)


if __name__ == "__main__":
    main()
