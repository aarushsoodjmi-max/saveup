"""Consecutive-day saving streaks, evaluated on the person's own calendar.

Updated best-effort after a deposit's own transaction has committed: a
streak hiccup must never roll back money that already moved. The stored
``current_streak`` is only a high-water mark for the run that was live at
the last deposit; what the person *sees* is computed on read, so a streak
that lapsed yesterday shows 0 today instead of lingering (DEF-11).
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time_utils import utc_now
from app.core.timezones import local_date
from app.models.streak import Streak
from app.models.transaction import Transaction
from app.repositories.streak_repository import StreakRepository
from app.services.settings_service import SettingsService

logger = logging.getLogger("saveup.streaks")


@dataclass
class StreakView:
    current_streak: int
    best_streak: int
    last_saved_date: date | None
    weekly_streak: int
    monthly_streak: int
    # Streak is alive but nothing saved yet today: saving today keeps it.
    at_risk: bool


class StreakService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = StreakRepository(db)
        self.settings = SettingsService(db)

    def record_deposit(self, user_id: UUID) -> Streak | None:
        try:
            tz = self.settings.timezone_for(user_id)
            streak = self.repo.get_or_create(user_id)
            today = local_date(utc_now(), tz)

            if streak.last_saved_date == today:
                pass  # already counted today
            elif streak.last_saved_date == today - timedelta(days=1):
                streak.current_streak += 1
            else:
                streak.current_streak = 1

            streak.last_saved_date = today
            streak.best_streak = max(streak.best_streak, streak.current_streak)

            self.db.commit()
            self.db.refresh(streak)
            return streak
        except Exception:
            logger.exception("Failed to update streak for user %s", user_id)
            self.db.rollback()
            return None

    def get_for_user(self, user_id: UUID) -> Streak | None:
        return self.repo.get_for_user(user_id)

    def view_for_user(self, user_id: UUID) -> StreakView:
        tz = self.settings.timezone_for(user_id)
        today = local_date(utc_now(), tz)
        streak = self.repo.get_for_user(user_id)

        current = streak.current_streak if streak else 0
        last = streak.last_saved_date if streak else None
        if last is None or last < today - timedelta(days=1):
            current = 0  # lapsed
        at_risk = current > 0 and last == today - timedelta(days=1)

        weekly, monthly = self._period_streaks(user_id, tz, today)
        return StreakView(
            current_streak=current,
            best_streak=streak.best_streak if streak else 0,
            last_saved_date=last,
            weekly_streak=weekly,
            monthly_streak=monthly,
            at_risk=at_risk,
        )

    def deposit_dates(self, user_id: UUID, tz: str, *, since_days: int = 800) -> set[date]:
        cutoff = utc_now() - timedelta(days=since_days)
        stmt = select(Transaction.created_at).where(
            Transaction.user_id == user_id,
            Transaction.transaction_type == "DEPOSIT",
            Transaction.status == "SUCCESS",
            Transaction.created_at >= cutoff,
        )
        return {local_date(moment, tz) for moment in self.db.execute(stmt).scalars().all()}

    def _period_streaks(self, user_id: UUID, tz: str, today: date) -> tuple[int, int]:
        """Consecutive ISO weeks / calendar months with at least one deposit,
        counting back from this period (or last, if nothing yet this period).
        """
        days = self.deposit_dates(user_id, tz)
        weeks = {(d.isocalendar().year, d.isocalendar().week) for d in days}
        months = {(d.year, d.month) for d in days}

        def run(periods: set, start, step_back) -> int:
            cursor = start if start in periods else step_back(start)
            count = 0
            while cursor in periods:
                count += 1
                cursor = step_back(cursor)
            return count

        def prev_week(key):
            monday = date.fromisocalendar(key[0], key[1], 1) - timedelta(days=7)
            return (monday.isocalendar().year, monday.isocalendar().week)

        def prev_month(key):
            return (key[0] - 1, 12) if key[1] == 1 else (key[0], key[1] - 1)

        this_week = (today.isocalendar().year, today.isocalendar().week)
        return run(weeks, this_week, prev_week), run(months, (today.year, today.month), prev_month)
