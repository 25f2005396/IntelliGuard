"""Weekly time windows with exceptions for single dates, in the configured timezone."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Window:
    """Runs past midnight when it ends before it starts. Equal times mean the whole day."""

    days: frozenset[int]  # 0 is Monday. The day on which the window starts.
    start: time
    end: time


@dataclass(frozen=True)
class Schedule:
    name: str
    timezone: str
    windows: tuple[Window, ...]
    # Date -> active all day, or not at all. Replaces the windows that start on that date.
    exceptions: tuple[tuple[date, bool], ...] = ()

    def is_active(self, at: float) -> bool:
        local = datetime.fromtimestamp(at, ZoneInfo(self.timezone))
        today, clock = local.date(), local.time()
        exceptions = dict(self.exceptions)
        if exceptions.get(today):
            return True
        yesterday = today - timedelta(days=1)
        for window in self.windows:
            overnight = window.end <= window.start
            if (
                today not in exceptions
                and today.weekday() in window.days
                and clock >= window.start
                and (overnight or clock < window.end)
            ):
                return True
            if (
                overnight
                and yesterday not in exceptions
                and yesterday.weekday() in window.days
                and clock < window.end
            ):
                return True
        return False
