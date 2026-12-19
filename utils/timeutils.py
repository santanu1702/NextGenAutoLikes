"""IST (UTC+05:30, India has no daylight saving) helpers — no tzdata dependency."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def parse_hhmm(value: str) -> tuple[int, int]:
    h, m = value.split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(value)
    return h, m


def slot_for(day: datetime, hhmm: str) -> datetime:
    h, m = parse_hhmm(hhmm)
    return day.astimezone(IST).replace(hour=h, minute=m, second=0, microsecond=0)


def pretty_time(hhmm: str) -> str:
    """'04:00' -> '04:00 AM IST'"""
    h, m = parse_hhmm(hhmm)
    return f"{(h % 12) or 12:02d}:{m:02d} {'AM' if h < 12 else 'PM'} IST"
