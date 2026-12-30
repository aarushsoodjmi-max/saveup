from datetime import date
from decimal import Decimal

from app.core.time_utils import utc_now
from app.core.timezones import local_date
from app.models.goal import Goal

# Behind linear pace by more than this share counts as off track.
OFF_TRACK_TOLERANCE = Decimal("0.10")


def goal_insights(goal: Goal, tz_name: str, today: date | None = None) -> tuple[int | None, bool]:
    """(days_left, off_track), evaluated on the person's own calendar (DEF-23).

    ``days_left`` is negative once the deadline has passed. A goal is off
    track when, by the deadline's linear pace from the day it was created,
    it should have more saved than it does (10 % tolerance).
    """
    if goal.deadline is None:
        return None, False
    today = today or local_date(utc_now(), tz_name)
    days_left = (goal.deadline - today).days
    if goal.status != "ACTIVE":
        return days_left, False

    if days_left < 0:
        return days_left, goal.saved_amount < goal.target_amount

    created = local_date(goal.created_at, tz_name)
    total_days = (goal.deadline - created).days
    elapsed_days = (today - created).days
    if total_days <= 0 or elapsed_days <= 0:
        return days_left, False
    expected = goal.target_amount * Decimal(elapsed_days) / Decimal(total_days)
    return days_left, goal.saved_amount < expected * (1 - OFF_TRACK_TOLERANCE)
