"""인프라룸용 상태 JSON 만들기 + 대시보드 올리기 (서버 PC 에서 30초마다). 회의실 파일·포트는 읽기만 한다.

  py tools/meeting_infra.py --once        한 번 계산해 JSON 만 출력 (올리지 않음)
  py tools/meeting_infra.py               30초마다 올리기 (infra-data 브랜치, config.toml 의 [dashboard] 토큰)

공개 주소로 나가므로 질문 제목·내용은 절대 넣지 않는다: 번호·단계·숫자만 (Muse 답·승인 항목 글도 안 읽음).
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import tomllib
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MR = Path(os.environ.get("MR_DIR", r"C:\mode\meeting-room"))
BRANCH, FILE, INTERVAL, MAX_ROUNDS = "infra-data", "infra.json", 30, 3
STEPS = ["접수", "토론", "결론", "승인", "처리", "완료"]


def handoff_state(path: Path) -> dict:
    """handoff.jsonl 은 같은 id 의 나중 줄이 이기는 추가 전용 로그. {id: {q, status}} (글은 안 가져옴)."""
    out: dict = {}
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            h = out.setdefault(o.get("id"), {"q": None, "status": "pending"})
            if o.get("q") is not None:
                h["q"] = o["q"]
            if o.get("status"):
                h["status"] = o["status"]
    except OSError:
        pass
    return out


def task_stage(t: dict, rounds: int, concluded: bool, appr_open: int, hand: list[str]) -> dict:
    """질문 하나의 현재 단계(0~5)와 멈춤 여부. 글은 안 쓰고 번호·단계만."""
    kind = "debate" if rounds or t["path"] == "debate" else "duet" if hand or t["owner"] == "Duet" else "muse" if t["owner"] == "Muse" else "etc"
    done = t["status"] == "done"
    if hand and any(h == "failed" for h in hand) or t["status"] == "failed":
        bad = True
    else:
        bad = False
    if hand and all(h == "done" for h in hand) and not appr_open or done and not appr_open and (concluded or kind != "debate"):
        s = 5
    elif hand and any(h in ("pending", "working", "failed") for h in hand):
        s = 4
    elif appr_open:
        s = 3
    elif concluded:
        s = 2
    elif kind == "debate" and rounds:
        s = 1
    else:
        s = 0
    return {"id": t["id"], "kind": kind, "step": s, "round": rounds if s == 1 else None, "bad": bad}


def route_today(path: Path, day0: int) -> dict:
    """data/route.jsonl(전달자 판단 기록)에서 오늘 갈래별 건수·오분류 표시 건수만 센다(글은 안 가져옴)."""
    out = {"muse": 0, "chat": 0, "work": 0, "debate": 0, "miss": 0}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
                if not isinstance(r, dict) or not isinstance(r.get("ts"), (int, float)) or r["ts"] < day0:
                    continue
                if r.get("ev") == "miss":
                    out["miss"] += 1
                elif r.get("route") in out:
                    out[r["route"]] += 1
            except (ValueError, TypeError):
                continue
    except OSError:
        pass
    return out


def build(db: sqlite3.Connection, hand: dict, now_ms: int, health_ok: bool, queue: int | None, watcher: bool, route: dict | None = None) -> dict:
    db.row_factory = sqlite3.Row
    q = lambda sql, *a: [dict(r) for r in db.execute(sql, a)]
    day0 = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    tasks = q("SELECT id,status,owner,path,created,updated,done FROM tasks WHERE status IN ('pending','working') OR COALESCE(done,updated)>?", now_ms - 3600_000)
    live_ids = [t["id"] for t in tasks if t["status"] in ("pending", "working")]
    audits = q("SELECT task_id,round,status FROM audits WHERE kind='debate' AND task_id IN (SELECT id FROM tasks WHERE status IN ('pending','working') OR COALESCE(done,updated)>?)", now_ms - 3600_000)
    concl = {r["task_id"] for r in q("SELECT DISTINCT task_id FROM messages WHERE kind='answer' AND text LIKE '### 토론 결론%'")}
    appr: dict = {}
    for m in q("SELECT task_id,meta FROM messages WHERE kind='approval' AND ts>?", day0):  # 어제 이전 미처리 카드는 안 셈
        try:
            st = json.loads(m["meta"] or "{}").get("state")
        except ValueError:
            st = None
        if st == "open":
            appr[m["task_id"]] = appr.get(m["task_id"], 0) + 1
    by_q: dict = {}
    for h in hand.values():
        by_q.setdefault(h["q"], []).append(h["status"])
    items = []
    for t in tasks:
        rs = [a["round"] for a in audits if a["task_id"] == t["id"]]
        it = task_stage(t, max(rs, default=0), t["id"] in concl, appr.get(t["id"], 0), by_q.get(t["id"], []))
        if t["status"] in ("pending", "working") and now_ms - (t["updated"] or t["created"]) > 30 * 60000:
            it["bad"] = True  # 30분째 소식 없음 = 멈춘 것으로 봄
        it["live"] = t["status"] in ("pending", "working")
        items.append(it)
    items.sort(key=lambda x: -x["id"])
    items = [i for i in items if i["live"]] + [i for i in items if not i["live"]][:3]
    pa = q("SELECT status,COUNT(*) n FROM audits GROUP BY status")
    cnt = {r["status"]: r["n"] for r in pa}
    debating = [i for i in items if i["live"] and i["kind"] == "debate" and i["step"] == 1]
    dq = [i for i in items if i["live"] and i["kind"] == "debate"]
    muse_waiting = queue if queue is not None else cnt.get("pending", 0)
    h_pending = sum(1 for h in hand.values() if h["status"] in ("pending", "working") and h["q"] in live_ids)
    failed_today = q("SELECT COUNT(*) n FROM tasks WHERE status='failed' AND COALESCE(done,updated)>?", day0)[0]["n"]
    ok_sub = lambda cond: q(f"SELECT COUNT(*) n FROM tasks WHERE status='done' AND done>? AND {cond}", day0)[0]["n"]
    any_bad = any(i["bad"] and i["live"] for i in items)
    light = "red" if not health_ok or any_bad else "yellow" if any(i["live"] for i in items) or muse_waiting or h_pending else "green"
    return {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rack": light,
        "claude": {"state": "debate" if debating else "idle", "round": debating[0]["round"] if debating else None, "max": MAX_ROUNDS,
                   "writing": bool(dq) and not muse_waiting},
        "muse": {"state": "writing" if cnt.get("claimed") else "waiting" if muse_waiting else "idle", "waiting": muse_waiting},
        "watcher": {"watching": watcher},
        "duet": {"approvals": sum(appr.values()), "handoffs": h_pending},
        "tasks": items[:8],
        "today": {"museWaiting": muse_waiting, "approvals": sum(appr.values()), "debatesDone": ok_sub("path='debate'"),
                  "handoffsDone": ok_sub("owner='Duet'"), "failed": failed_today},
        "router": route or {},
    }


def probe() -> tuple[bool, int | None, bool]:
    def get(url):
        with urllib.request.urlopen(url, timeout=4) as r:
            return json.loads(r.read())
    try:
        ok = bool(get("http://127.0.0.1:8780/health").get("ok"))
    except Exception:
        ok = False
    try:
        queue = int(get("http://127.0.0.1:8781/queue/v1/pending-count")["pending"])
    except Exception:
        queue = None
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Process -Filter \"Name='node.exe'\").CommandLine"],
                           capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        watcher = "handoff-watch" in r.stdout
    except Exception:
        watcher = False
    return ok, queue, watcher


def collect() -> dict:
    db = sqlite3.connect(f"file:{(MR / 'data' / 'room.db').as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        ok, queue, watcher = probe()
        return build(db, handoff_state(MR / "data" / "handoff.jsonl"), int(time.time() * 1000), ok, queue, watcher,
                     route_today(MR / "data" / "route.jsonl", int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)))
    finally:
        db.close()


def publisher():
    cfg = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8")).get("dashboard", {}) if (ROOT / "config.toml").exists() else {}
    token = cfg.get("github_token") or os.environ.get("TECL_DASHBOARD_TOKEN", "")
    if not token:
        return None
    sys.path.insert(0, str(ROOT))
    from laoer.dashboard import GitHubPublisher

    return GitHubPublisher(token, cfg.get("repo", "choy1379/infinite-buy-bot"), BRANCH, FILE)


def write_live(body: bytes, name: str = "infra.json") -> None:
    d = ROOT / "state" / "live"
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{name}.tmp"
    tmp.write_bytes(body)
    tmp.replace(d / name)  # 읽는 쪽이 반쯤 쓴 파일을 보지 않게


def main():
    if "--once" in sys.argv:
        print(json.dumps(collect(), ensure_ascii=False, indent=1))
        return
    import socket

    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 47654))  # 한 번에 하나만 (중복 올리기 방지)
    except OSError:
        sys.exit("이미 실행 중입니다")
    pub = publisher()
    if not pub:
        sys.exit("config.toml [dashboard] 토큰이 없어 올릴 수 없습니다")
    while True:
        try:
            body = json.dumps(collect(), ensure_ascii=False).encode("utf-8")
            try:
                write_live(body)  # moonz 가 GitHub 캐시(5분) 없이 바로 읽는 사본 (실패해도 GitHub 올리기는 계속)
            except OSError:
                pass
            pub.put(body, "infra")
        except Exception as e:
            print(f"올리기 실패: {str(e)[:80]}", flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
