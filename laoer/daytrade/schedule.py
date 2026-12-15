"""장 일정 창. tzdata 없이 장 시작 시각에서 ET 오프셋을 뽑는다."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from laoer.bot import Session

_REGULAR = timedelta(hours=6, minutes=30)
_BAR = timedelta(minutes=5)


@dataclass(frozen=True)
class Window:
    date: str
    open: datetime
    close: datetime
    scan_start: datetime
    entry_end: datetime
    flat_by: datetime


def window(s: Session) -> Window:
    start_utc = s.start.astimezone(timezone.utc)
    # 정규 개장은 09:30 ET → 그날 ET 오프셋 = 09:30 - UTC 개장 시각
    off = timedelta(hours=9, minutes=30) - timedelta(hours=start_utc.hour, minutes=start_utc.minute)
    if off < timedelta(hours=-12):
        off += timedelta(days=1)
    tz = timezone(off)
    open_ = s.start.astimezone(tz)
    close = s.end.astimezone(tz)
    day = open_.date()

    def at(h: int, m: int) -> datetime:
        return datetime.combine(day, time(h, m), tzinfo=tz)

    if s.end - s.start != _REGULAR:
        entry_end = close - timedelta(minutes=30)
        flat_by = close - timedelta(minutes=5)
    else:
        entry_end, flat_by = at(15, 30), at(15, 55)
    return Window(s.date, open_, close, at(9, 50), entry_end, flat_by)


def next_bar_close(now: datetime, w: Window) -> datetime:
    """09:30 ET 기준 5분 격자에서 now 이후 첫 봉 종료 + 5초."""
    if now < w.open:
        return w.open + _BAR + timedelta(seconds=5)
    n = (now - w.open) // _BAR + 1
    return w.open + n * _BAR + timedelta(seconds=5)
