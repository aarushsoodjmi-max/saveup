"""Everything that should happen after a deposit has committed, whichever
path made it (a captured payment or an auto-save run): the "deposit
successful" notice, milestones, the streak and achievements.

Every step is best-effort and swallows its own errors. Money has already
moved; none of this may undo it.
"""

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.goal import Goal
from app.models.goal_milestone import GoalMilestone
from app.services.achievement_service import AchievementService
from app.services.notification_service import NotificationService
from app.services.streak_service import StreakService

logger = logging.getLogger("saveup.post_deposit")

MILESTONES = (25, 50, 75, 100)


class PostDepositService:
    def __init__(self, db: Session, notifications: NotificationService | None = None):
        self.db = db
        self.notifications = notifications or NotificationService(db)

    def run(self, *, user_id: UUID, goal: Goal, amount: Decimal, announce_deposit: bool = True) -> None:
        link = f"/goals/{goal.id}"
        if announce_deposit:
            self.notifications.notify(
                user_id=user_id,
                title="Deposit successful",
                message=f"You added ₹{amount} to '{goal.title}'. Keep it up!",
                type_="PAYMENT",
                deep_link=link,
            )
        self.fire_milestones(user_id=user_id, goal=goal)
        StreakService(self.db).record_deposit(user_id)
        AchievementService(self.db, self.notifications).evaluate_and_unlock_for_user(user_id)

    def fire_milestones(self, *, user_id: UUID, goal: Goal) -> list[int]:
        """Records each newly crossed threshold once (the unique constraint
        is the guard) and notifies. 100 % is announced as "goal completed".
        """
        fired: list[int] = []
        try:
            self.db.refresh(goal)
            progress = (goal.saved_amount / goal.target_amount) * 100 if goal.target_amount else Decimal(0)
            reached = set(
                self.db.execute(select(GoalMilestone.threshold).where(GoalMilestone.goal_id == goal.id)).scalars().all()
            )
            for threshold in MILESTONES:
                if progress < threshold or threshold in reached:
                    continue
                try:
                    self.db.add(GoalMilestone(goal_id=goal.id, threshold=threshold))
                    self.db.commit()
                except IntegrityError:
                    self.db.rollback()  # another request fired it first
                    continue
                fired.append(threshold)
                link = f"/goals/{goal.id}"
                if threshold == 100:
                    self.notifications.notify_goal_completed(user_id=user_id, goal_title=goal.title, deep_link=link)
                else:
                    self.notifications.notify_goal_milestone(
                        user_id=user_id, goal_title=goal.title, progress_percentage=threshold, deep_link=link
                    )
        except Exception:
            logger.exception("Failed to fire milestones for goal %s", goal.id)
            self.db.rollback()
        return fired
