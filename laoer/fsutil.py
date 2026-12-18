"""상태 파일 저장 공용 — tmp 를 본 파일로 바꿔치기(os.replace). Windows 에서 다른 프로그램이 파일을 잠깐 열면 막히므로 기다렸다 재시도."""

from __future__ import annotations

import os
import time

RETRIES, WAIT = 20, 0.25  # 최대 약 5초. 그래도 막히면 예외를 그대로 올려 오류 알림이 나가게 한다


def replace_file(tmp, dst) -> None:
    for i in range(RETRIES):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == RETRIES - 1:
                raise
            time.sleep(WAIT)
