"""미국장 아침 요약 → morning.json (대시보드 '아침 신문' 카드). GitHub Actions 에서만 돌고 봇과 무관.

출처는 무료·키 없음: 야후 일봉(지수·반도체), daytrader 스킬 trader-news(야후 헤드라인), ForexFactory 주간 일정(미국 이벤트).
못 받은 값은 null 로 남기고 화면이 "확인 못함"으로 표시한다. 개인·계좌 정보는 넣지 않는다.

    python .github/scripts/morning.py out/morning.json
    python .github/scripts/morning.py --self-test
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0"}
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=7d&interval=1d"
CAL = ("https://nfs.faireconomy.media/ff_calendar_thisweek.json", "https://nfs.faireconomy.media/ff_calendar_nextweek.json")
NEWS = Path(__file__).resolve().parents[2] / "vendor" / "day-trader-skill" / "trader-news" / "news.py"
INDICES = [("^GSPC", "S&P 500"), ("^IXIC", "나스닥"), ("^DJI", "다우"), ("^SOX", "필라델피아 반도체"),
           ("^VIX", "VIX"), ("^TNX", "미 10년물 금리"), ("TECL", "TECL")]
SEMIS = [("NVDA", "엔비디아"), ("AVGO", "브로드컴"), ("AMD", "AMD"), ("TSM", "TSMC"), ("MU", "마이크론"),
         ("ASML", "ASML"), ("QCOM", "퀄컴"), ("INTC", "인텔")]
NEWS_TICKERS = ["SPY", "QQQ", "SOXX", "NVDA"]
CAL_HOURS = 72   # 지금부터 3일 안의 미국 일정 (금요일 밤에 돌아도 월요일 일정이 보이게)


def get_json(url: str, timeout: float = 8):   # 15종목 + 일정 2개가 job 시간(10분) 안에 끝나게
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.load(r)


def quote(chart: dict) -> dict:
    """야후 일봉 → 마지막 종가·전일 종가·등락률·그 종가의 뉴욕 날짜. 종가가 2개 안 되면 값 없음."""
    r = chart["chart"]["result"][0]
    pts = [(t, c) for t, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []) if c is not None]
    if len(pts) < 2:
        return {"close": None, "prev": None, "pct": None, "date": None}
    (_, prev), (t, close) = pts[-2], pts[-1]
    return {"close": round(close, 4), "prev": round(prev, 4), "pct": round((close / prev - 1) * 100, 2),
            "date": datetime.fromtimestamp(t, timezone.utc).date().isoformat()}  # 일봉 시각 = 뉴욕 09:30 개장 → UTC 날짜가 곧 뉴욕 날짜


def quotes(pairs) -> list[dict]:
    out = []
    for sym, name in pairs:
        try:
            q = quote(get_json(CHART.format(urllib.request.quote(sym))))
        except Exception as e:  # noqa: BLE001 — 한 종목 실패는 그 칸만 "확인 못함"
            print(f"{sym} 시세 실패: {e}", file=sys.stderr)
            q = {"close": None, "prev": None, "pct": None, "date": None}
        out.append({"symbol": sym, "name": name, **q})
    return out


def headlines(doc: dict, limit: int = 6) -> list[dict]:
    """trader-news --json 결과 → 최근 헤드라인 (제목 중복 제거, 최신순). 본문 요약은 안 씀."""
    seen, out = set(), []
    for it in sorted(doc.get("items") or [], key=lambda x: str(x.get("time") or ""), reverse=True):
        title = str(it.get("title") or "").strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({"title": title[:200], "link": it.get("link") if str(it.get("link") or "").startswith("https://") else None,
                    "time": it.get("time"), "ticker": it.get("ticker"), "tags": list(it.get("tags") or [])[:3]})
    return out[:limit]


def news() -> tuple[list[dict] | None, str | None]:
    try:
        p = subprocess.run([sys.executable, str(NEWS), "--tickers", *NEWS_TICKERS, "--no-sec", "--no-moves", "--all",
                            "--hours", "24", "--dry-run", "--json"], capture_output=True, text=True, timeout=90)
        doc = json.loads(p.stdout)
    except Exception as e:  # noqa: BLE001
        return None, f"헤드라인 실패: {e}"[:200]
    bad = [str(n) for n in doc.get("notes") or [] if str(n).startswith("headlines for")]
    items = headlines(doc)
    return (items or None), ("; ".join(bad)[:200] or None)


def events(rows: list[dict], now: datetime, hours: int = CAL_HOURS) -> list[dict]:
    """ForexFactory 일정 → 지금부터 hours 안의 미국(USD) 중요도 High·Medium, 시각순. 시각 없는(종일) 일정도 날짜로 넣음."""
    out = []
    for e in rows:
        if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
            continue
        try:
            at = datetime.fromisoformat(str(e["date"]))
        except (KeyError, ValueError):
            continue
        if now - timedelta(hours=1) <= at <= now + timedelta(hours=hours):
            out.append({"at": at.astimezone(timezone.utc).isoformat(timespec="minutes"), "title": str(e.get("title") or "")[:120],
                        "impact": e["impact"], "forecast": e.get("forecast") or None, "previous": e.get("previous") or None})
    return sorted(out, key=lambda x: x["at"])[:14]


def calendar(now: datetime) -> list[dict] | None:
    rows, ok = [], False
    for url in CAL:
        try:
            rows += get_json(url)
            ok = True
        except Exception as e:  # noqa: BLE001 — 다음 주 파일은 주 초엔 없을 수 있음
            print(f"일정 실패 {url}: {e}", file=sys.stderr)
    return events(rows, now) if ok else None


def build(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    idx, semis = quotes(INDICES), quotes(SEMIS)
    items, note = news()
    dates = [q["date"] for q in idx + semis if q["date"]]
    return {"version": 1, "at": now.isoformat(timespec="seconds"), "session": max(dates) if dates else None,
            "indices": idx, "semis": semis, "news": items, "newsNote": note, "calendar": calendar(now),
            "sources": "야후 일봉 · daytrader 스킬 trader-news(야후 헤드라인) · ForexFactory 경제 일정"}


def self_test() -> None:
    ch = {"chart": {"result": [{"timestamp": [1797258600, 1797345000, 1797431400],
                                "indicators": {"quote": [{"close": [100.0, 110.0, None]}]}}]}}
    q = quote(ch)
    assert q["close"] == 110.0 and q["prev"] == 100.0 and q["pct"] == 10.0 and q["date"] == "2026-12-15", q
    assert quote({"chart": {"result": [{"timestamp": [1], "indicators": {"quote": [{"close": [5.0]}]}}]}})["pct"] is None
    h = headlines({"items": [{"title": "B", "time": "2026-12-16T01:00", "link": "javascript:x", "tags": ["macro"]},
                             {"title": "A", "time": "2026-12-16T02:00", "link": "https://x"}, {"title": "a", "time": "1"}]})
    assert [x["title"] for x in h] == ["A", "B"] and h[1]["link"] is None, h
    now = datetime(2026, 12, 15, 21, 40, tzinfo=timezone.utc)
    ev = events([{"country": "USD", "impact": "High", "date": "2026-12-16T08:30:00-05:00", "title": "CPI"},
                 {"country": "USD", "impact": "Low", "date": "2026-12-16T08:30:00-05:00", "title": "low"},
                 {"country": "EUR", "impact": "High", "date": "2026-12-16T08:30:00-05:00", "title": "eur"},
                 {"country": "USD", "impact": "Medium", "date": "2026-12-01T08:30:00-05:00", "title": "old"}], now)
    assert [e["title"] for e in ev] == ["CPI"] and ev[0]["at"] == "2026-12-16T13:30+00:00", ev
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        out = Path(sys.argv[1] if len(sys.argv) > 1 else "morning.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(build(), ensure_ascii=False), encoding="utf-8")
        print(f"wrote {out}")
