import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from claude_usage import parse_limits, summarize  # noqa: E402

NOW = datetime(2026, 12, 18, 19, 0, tzinfo=timezone.utc)
BLK = {"isActive": True, "startTime": "2026-12-18T16:00:00.000Z", "endTime": "2026-12-18T21:00:00.000Z", "totalTokens": 50, "costUSD": 1.234,
       "tokenCounts": {}, "burnRate": {"tokensPerMinute": 3.4, "costPerHour": 2.0}, "projection": {"totalTokens": 80, "totalCost": 2}}


def test_active():
    u = summarize({"blocks": [BLK]}, {"daily": [{"totalTokens": 70, "totalCost": 3}]}, 100, NOW)
    assert u["remainingMin"] == 120 and u["limitPct"] == 50 and u["today"] == {"tokens": 70, "costUSD": 3}
    assert not {"path", "email", "models"} & set(u)  # 계정·경로·모델명은 안 넣음


def test_no_active_block():
    u = summarize({"blocks": []}, {"daily": []}, None, NOW)
    assert u["active"] is False and u["today"]["tokens"] == 0


def test_limits():
    d = {"limits": [{"kind": "session", "percent": 25, "percent_precise": 24.4, "resets_at": "z"},
                    {"kind": "weekly_scoped", "percent": 0, "scope": {"model": {"display_name": "Fable"}}, "resets_at": "z"}, {"kind": "x", "percent": 1}]}
    assert [(a["name"], a["pct"]) for a in parse_limits(d)] == [("현재 세션", 25), ("주간 · Fable", 0)]
