import os
from datetime import datetime, timedelta

from tools import weekly_check as w


def test_scrub_blocks_money_token_secret_company():
    for bad in ["손실 $300 줄이기", "토큰 아끼기", "sk-aaaaaaaaaaaaaaaaaaaaaaaaaaaa", "회사 소스 점검", "2,000원 한도"]:
        assert w.scrub(bad) == w.FALLBACK
    assert w.scrub("재시작 뒤 연결 복구 보강") == "재시작 뒤 연결 복구 보강"


def test_public_marks_money_and_caps_items():
    p = w.public([{"public": "규칙 재검토", "money": True}, {"public": "문구 정리"}], datetime(2026, 12, 20))
    assert p["items"][0]["text"].startswith("[돈] 승인 필요")
    assert not p["items"][1]["money"]


def test_new_results_only_in_window(tmp_path, monkeypatch):
    res, study = tmp_path / "results", tmp_path / "x-2027-01-01"
    res.mkdir()
    study.mkdir()
    old, new = res / "analysis-old.md", res / "analysis-new.md"
    for f in (old, new, study / "result.md"):
        f.write_text("# 제목\n결론: 손해", encoding="utf-8")
    os.utime(old, (0, 0))
    (res / "INDEX.md").write_text("| analysis-old.md | 옛 줄 |\n| analysis-new.md | 새 줄 |\n", encoding="utf-8")
    monkeypatch.setattr(w, "INDEX", res / "INDEX.md")
    monkeypatch.setattr(w, "STUDIES", tmp_path)
    got = "\n".join(w.new_results(datetime.now() - timedelta(days=1)))
    assert "새 줄" in got and "x-2027-01-01/result.md: # 제목 / 결론: 손해" in got and "옛 줄" not in got
