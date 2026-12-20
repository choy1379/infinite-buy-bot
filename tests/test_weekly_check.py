from datetime import datetime

from tools import weekly_check as w


def test_scrub_blocks_money_token_secret_company():
    for bad in ["손실 $300 줄이기", "토큰 아끼기", "sk-aaaaaaaaaaaaaaaaaaaaaaaaaaaa", "회사 소스 점검", "2,000원 한도"]:
        assert w.scrub(bad) == w.FALLBACK
    assert w.scrub("재시작 뒤 연결 복구 보강") == "재시작 뒤 연결 복구 보강"


def test_public_marks_money_and_caps_items():
    p = w.public([{"public": "규칙 재검토", "money": True}, {"public": "문구 정리"}], datetime(2026, 12, 20))
    assert p["items"][0]["text"].startswith("[돈] 승인 필요")
    assert not p["items"][1]["money"]
