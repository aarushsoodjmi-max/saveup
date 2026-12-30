"""Creates in-app notifications and (best-effort) pushes them.

Deliberately decoupled from the money-moving services: callers invoke
this *after* the ledger/goal/withdrawal transaction has already
committed, and a failure here is logged and swallowed rather than
propagated -- a missed notification should never roll back money that
has already moved.
"""

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.time_utils import utc_now
from app.core.timezones import local_minutes
from app.models.notification import Notification
from app.models.user_settings import UserSettings
from app.repositories.device_repository import DeviceRepository
from app.repositories.notification_repository import NotificationRepository
from app.services.push_provider import PushProvider
from app.services.push_provider import push_provider as default_push_provider

logger = logging.getLogger("saveup.notifications")


class NotificationService:
    def __init__(self, db: Session, push: PushProvider = default_push_provider):
        self.db = db
        self.repo = NotificationRepository(db)
        self.push = push

    # Which per-type switch (if any) governs each notification type. Withdrawal
    # and system/security alerts have none: they can't be turned off.
    PREFERENCE_FOR_TYPE = {
        "REMINDER": "notify_reminders",
        "GOAL": "notify_goals",
        "PAYMENT": "notify_payments",
        "ACHIEVEMENT": "notify_achievements",
    }

    def notify(
        self,
        *,
        user_id: UUID,
        title: str,
        message: str,
        type_: str,
        deep_link: str | None = None,
    ) -> Notification | None:
        """Records the notification in the inbox and pushes it to the person's
        devices, subject to their preferences.

        - A switched-off *reminder* is not created at all (it is noise).
        - Other switched-off types still land in the inbox but are not pushed.
        - Quiet hours hold back pushes (not the inbox), except for withdrawal/system alerts.
        """
        try:
            prefs = self.db.get(UserSettings, user_id)
            preference = self.PREFERENCE_FOR_TYPE.get(type_)
            enabled = True if preference is None or prefs is None else getattr(prefs, preference)
            if type_ == "REMINDER" and not enabled:
                return None

            notification = Notification(user_id=user_id, title=title, message=message, type=type_, deep_link=deep_link)
            self.repo.create(notification)
            self.db.commit()

            if enabled and not self._in_quiet_hours(prefs, type_):
                tokens = DeviceRepository(self.db).push_tokens_for_user(user_id)
                data = {"deep_link": deep_link} if deep_link else None
                self.push.send(str(user_id), title, message, tokens=tokens, data=data)
            return notification
        except Exception:
            logger.exception("Failed to create/send notification for user %s", user_id)
            self.db.rollback()
            return None

    @staticmethod
    def _in_quiet_hours(prefs: UserSettings | None, type_: str) -> bool:
        if prefs is None or prefs.quiet_hours_start is None or prefs.quiet_hours_end is None:
            return False
        if type_ in ("WITHDRAWAL", "SYSTEM"):
            return False
        now = local_minutes(utc_now(), prefs.timezone)
        start, end = prefs.quiet_hours_start, prefs.quiet_hours_end
        if start == end:
            return False
        return start <= now < end if start < end else (now >= start or now < end)

    def notify_deposit(self, *, user_id: UUID, goal_title: str, amount: Decimal) -> None:
        self.notify(
            user_id=user_id,
            title="Deposit successful",
            message=f"You added ₹{amount} to '{goal_title}'. Keep it up!",
            type_="PAYMENT",
        )

    def notify_goal_milestone(
        self, *, user_id: UUID, goal_title: str, progress_percentage: float, deep_link: str | None = None
    ) -> None:
        self.notify(
            user_id=user_id,
            title="Milestone reached 🎉",
            message=f"'{goal_title}' is now {progress_percentage:.0f}% funded.",
            type_="GOAL",
            deep_link=deep_link,
        )

    def notify_goal_completed(self, *, user_id: UUID, goal_title: str, deep_link: str | None = None) -> None:
        self.notify(
            user_id=user_id,
            title="Goal completed! 🎉",
            message=f"You've fully funded '{goal_title}'. Congratulations!",
            type_="GOAL",
            deep_link=deep_link,
        )

    def notify_withdrawal_event(self, *, user_id: UUID, goal_title: str, status: str) -> None:
        messages = {
            "PENDING": f"Your emergency withdrawal request for '{goal_title}' has been submitted.",
            "APPROVED": f"Your withdrawal for '{goal_title}' was approved by your emergency contact.",
            "REJECTED": f"Your withdrawal request for '{goal_title}' was rejected.",
            "COOLDOWN": f"Your withdrawal for '{goal_title}' is now in its cooling-off period.",
            "COMPLETED": f"Your withdrawal for '{goal_title}' has been completed.",
            "CANCELLED": f"Your withdrawal request for '{goal_title}' was cancelled.",
            "FAILED": f"Your withdrawal for '{goal_title}' could not be completed. Please contact support.",
        }
        self.notify(
            user_id=user_id,
            title="Withdrawal update",
            message=messages.get(status, f"Your withdrawal for '{goal_title}' is now {status}."),
            type_="WITHDRAWAL",
        )

    def notify_achievement_unlocked(self, *, user_id: UUID, achievement_title: str) -> None:
        self.notify(
            user_id=user_id,
            title="Achievement unlocked 🏆",
            message=f"You've unlocked '{achievement_title}'.",
            type_="ACHIEVEMENT",
        )
