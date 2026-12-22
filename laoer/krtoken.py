"""국장 스킬 시세 클라이언트(vendor krcommon.toss.Client)가 봇과 같은 토큰 잠금을 쓰게 하는 어댑터. vendor 는 고치지 않는다.

vendor 는 401 을 받으면 토큰 파일을 지우고 잠금 없이 새로 받는다. 토스 토큰은 키당 하나만 유효해서 그러면 같은 키를 쓰는
TECL·미장 봇의 새 토큰이 지워지거나 무효가 된다. 여기서는 토큰만 laoer.toss.TossClient 에 맡긴다
(파일 잠금 + 받기 직전 디스크 재확인, 파일은 안 지움). 시세 GET 은 vendor 그대로다.

서브프로세스로 도는 스킬 스크립트는 `python krtoken.py <script.py> [인자...]` 로 감싼다 (krtrade/skill.py _cmd).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    sys.path[0] = ROOT  # 파일로 부르면 맨 앞이 laoer/ 폴더라 'import laoer' 가 안 된다
VENDOR = os.path.join(ROOT, "vendor", "day-trader-skill-kr")
if VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

import functools  # noqa: E402
import runpy  # noqa: E402
import time  # noqa: E402

from krcommon import toss  # noqa: E402
from laoer.toss import READ_LIMITS, TossClient, TossError  # noqa: E402,F401


class SharedTokenClient(toss.Client):
    """limits = laoer.toss.READ_LIMITS 이면 조회 하나를 짧게 끊는다 (손절 감시용). 없으면 vendor 의 시간 제한 그대로 (스캔·실험실)."""

    def __init__(self, credentials=None, transport=None, sleep=time.sleep, clock=time.time, token_path=None, base=toss.BASE,
                 *, limits=None):
        self._limits, self._until, self._real_sleep = limits or {}, None, sleep
        if limits and transport is None:
            transport = functools.partial(toss._urllib_transport, timeout=limits["read_timeout"])
        super().__init__(credentials, transport, self._nap, clock, token_path="", base=base)  # "" = vendor 가 토큰 파일을 안 만진다
        self._file = token_path or os.path.join(toss.home_dir(), "token.json")
        self._bot = self._sent = None

    def get(self, *args, **kw):
        if self._limits:
            self._until = self.clock() + self._limits["read_total"]
        return super().get(*args, **kw)

    def _nap(self, sec):
        if self._until is not None and self.clock() + sec > self._until:
            raise toss.TossError(f"토스증권 재시도가 {self._limits['read_total']:g}초를 넘어 이번 조회를 그만둡니다", 429)
        self._real_sleep(sec)

    def token(self, **kw):
        if self._bot is None:
            cid, secret = self._cred or toss.find_credentials()
            self._bot = TossClient(cid, secret, base_url=self.base, token_path=self._file, **self._limits)
        try:
            self._sent = self._bot._token(**kw)
        except TossError as e:
            raise toss.TossError(f"토큰을 못 받았습니다: {e}", e.status, e.code) from e
        return self._sent

    def _issue_token(self):  # vendor get() 이 401 때 부른다
        self.token(force=True, stale=self._sent)


if __name__ == "__main__":
    toss.Client = SharedTokenClient
    sys.argv = sys.argv[1:]
    sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
    runpy.run_path(sys.argv[0], run_name="__main__")
