"""Per-user timezone helpers. Everything stored is UTC; "today", streaks,
deadlines and reminders are evaluated on the person's own calendar.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Kolkata"


def get_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def to_local(moment: datetime, tz_name: str | None) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(get_zone(tz_name))


def local_date(moment: datetime, tz_name: str | None) -> date:
    return to_local(moment, tz_name).date()


def local_minutes(moment: datetime, tz_name: str | None) -> int:
    local = to_local(moment, tz_name)
    return local.hour * 60 + local.minute
