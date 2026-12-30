"""Auto-save: standing instructions to deposit into a goal on a schedule.

Simulated-money mode deposits straight into the ledger. With real money
this becomes a mandate/e-mandate with the payment provider (Phase 4); the
scheduling, retry and pause logic here stays the same.

Safety properties:
- Each occurrence deposits under the idempotency key
  ``autosave:{plan}:{scheduled_for}``, so a crash or a second worker can
  never deposit the same occurrence twice.
- A run that is too late is recorded MISSED, not deposited late.
- Failures retry with backoff and then pause the plan and tell the person.
"""

import logging
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.time_utils import ensure_aware, utc_now
from app.core.timezones import get_zone
from app.models.auto_save import AutoSavePlan, AutoSaveRun
from app.models.goal import Goal
from app.models.user import User
from app.schemas.auto_save import AutoSaveCreateRequest, AutoSaveUpdateRequest, _ScheduleFields
from app.services.ledger_service import LedgerService
from app.services.notification_service import NotificationService
from app.services.post_deposit_service import PostDepositService
from app.services.settings_service import SettingsService

logger = logging.getLogger("saveup.auto_save")

OPEN_STATUSES = ("ACTIVE", "PAUSED")


def next_occurrence(frequency: str, day_of_week: int | None, day_of_month: int | None, after: datetime, tz_name: str) -> datetime:
    """The first scheduled moment strictly after ``after`` (UTC in, UTC out),
    at the configured local hour on the person's calendar.
    """
    zone = get_zone(tz_name)
    run_time = time(hour=settings.auto_save_run_hour_local, tzinfo=zone)
    local_after = ensure_aware(after).astimezone(zone)
    day = local_after.date()

    for _ in range(0, 70):  # bounded search: at most ~2 months ahead
        candidate_ok = (
            day.weekday() == day_of_week if frequency == "WEEKLY" else day.day == day_of_month
        )
        if candidate_ok:
            candidate = datetime.combine(day, run_time)
            if candidate > local_after:
                return candidate.astimezone(UTC)
        day += timedelta(days=1)
    raise ValueError("could not compute the next occurrence")


def upcoming(plan: AutoSavePlan, tz_name: str, count: int = 3) -> list[datetime]:
    moments = [ensure_aware(plan.next_run_at)]
    while len(moments) < count:
        moments.append(next_occurrence(plan.frequency, plan.day_of_week, plan.day_of_month, moments[-1], tz_name))
    return moments


class AutoSaveService:
    def __init__(self, db: Session):
        self.db = db
        self.settings = SettingsService(db)
        self.notifications = NotificationService(db)

    # ------------------------------------------------------------------ CRUD
    def create(self, user: User, payload: AutoSaveCreateRequest) -> AutoSavePlan:
        goal = self.db.get(Goal, payload.goal_id)
        if goal is None or goal.user_id != user.id:
            raise NotFoundError("Goal not found")
        if goal.status != "ACTIVE":
            raise ConflictError(f"Auto-save needs an ACTIVE goal; this one is {goal.status}")

        open_count = self.db.execute(
            select(func.count()).select_from(AutoSavePlan).where(
                AutoSavePlan.user_id == user.id, AutoSavePlan.status.in_(OPEN_STATUSES)
            )
        ).scalar_one()
        if open_count >= settings.auto_save_max_plans_per_user:
            raise ConflictError("You have reached the maximum number of auto-save plans", error_code="AUTOSAVE_LIMIT_REACHED")
        existing = self.db.execute(
            select(AutoSavePlan).where(AutoSavePlan.goal_id == goal.id, AutoSavePlan.status.in_(OPEN_STATUSES))
        ).scalars().first()
        if existing is not None:
            raise ConflictError("This goal already has an auto-save plan; edit or cancel it", error_code="AUTOSAVE_EXISTS")

        tz = self.settings.timezone_for(user.id)
        plan = AutoSavePlan(
            user_id=user.id,
            goal_id=goal.id,
            amount=payload.amount,
            frequency=payload.frequency,
            day_of_week=payload.day_of_week,
            day_of_month=payload.day_of_month,
            status="ACTIVE",
            next_run_at=next_occurrence(payload.frequency, payload.day_of_week, payload.day_of_month, utc_now(), tz),
            failure_count=0,
        )
        self.db.add(plan)
        self.db.commit()
        self.db.refresh(plan)
        return plan

    def get(self, user: User, plan_id: UUID) -> AutoSavePlan:
        plan = self.db.get(AutoSavePlan, plan_id)
        if plan is None or plan.user_id != user.id or plan.status == "CANCELLED":
            raise NotFoundError("Auto-save plan not found")
        return plan

    def list_for_user(self, user: User) -> list[AutoSavePlan]:
        stmt = (
            select(AutoSavePlan)
            .where(AutoSavePlan.user_id == user.id, AutoSavePlan.status.in_(OPEN_STATUSES))
            .order_by(AutoSavePlan.created_at)
        )
        return list(self.db.execute(stmt).scalars().all())

    def recent_runs(self, plan_id: UUID, limit: int = 5) -> list[AutoSaveRun]:
        stmt = select(AutoSaveRun).where(AutoSaveRun.plan_id == plan_id).order_by(AutoSaveRun.scheduled_for.desc()).limit(limit)
        return list(self.db.execute(stmt).scalars().all())

    def update(self, user: User, plan_id: UUID, payload: AutoSaveUpdateRequest) -> AutoSavePlan:
        plan = self.get(user, plan_id)
        data = payload.model_dump(exclude_unset=True)

        frequency = data.get("frequency", plan.frequency)
        if "frequency" in data and frequency != plan.frequency:
            day_of_week = data.get("day_of_week")
            day_of_month = data.get("day_of_month")
        else:
            day_of_week = data.get("day_of_week", plan.day_of_week)
            day_of_month = data.get("day_of_month", plan.day_of_month)
        try:
            _ScheduleFields._check(frequency, day_of_week, day_of_month)
        except ValueError as exc:
            raise ValidationAppError(str(exc)) from None

        schedule_changed = (frequency, day_of_week, day_of_month) != (plan.frequency, plan.day_of_week, plan.day_of_month)
        if "amount" in data and data["amount"] is not None:
            plan.amount = data["amount"]
        plan.frequency, plan.day_of_week, plan.day_of_month = frequency, day_of_week, day_of_month

        new_status = data.get("status")
        if new_status == "PAUSED":
            plan.status = "PAUSED"
        elif new_status == "ACTIVE" and plan.status == "PAUSED":
            goal = self.db.get(Goal, plan.goal_id)
            if goal is None or goal.status != "ACTIVE":
                raise ConflictError("The goal must be ACTIVE to resume auto-save")
            plan.status = "ACTIVE"
            plan.failure_count = 0
            plan.retry_at = None
            plan.pause_reason = None
            schedule_changed = True  # never replay occurrences from before the pause
        if schedule_changed:
            tz = self.settings.timezone_for(user.id)
            plan.next_run_at = next_occurrence(frequency, day_of_week, day_of_month, utc_now(), tz)
            plan.retry_at = None
        self.db.commit()
        self.db.refresh(plan)
        return plan

    def cancel(self, user: User, plan_id: UUID) -> None:
        plan = self.get(user, plan_id)
        plan.status = "CANCELLED"
        self.db.commit()

    # ------------------------------------------------------------ execution
    def run_due(self, now: datetime | None = None, *, limit: int = 200) -> int:
        """Processes every plan that is due. Safe to call from several workers:
        each plan is row-locked and each occurrence is idempotent.
        """
        now = now or utc_now()
        due_expr = func.coalesce(AutoSavePlan.retry_at, AutoSavePlan.next_run_at)
        ids = list(
            self.db.execute(
                select(AutoSavePlan.id)
                .where(AutoSavePlan.status == "ACTIVE", due_expr <= now)
                .order_by(due_expr)
                .limit(limit)
            ).scalars()
        )
        done = 0
        for plan_id in ids:
            try:
                if self.process_plan(plan_id, now):
                    done += 1
            except Exception:
                logger.exception("auto-save plan %s failed unexpectedly", plan_id)
                self.db.rollback()
        return done

    def process_plan(self, plan_id: UUID, now: datetime) -> bool:
        plan = self.db.execute(select(AutoSavePlan).where(AutoSavePlan.id == plan_id).with_for_update()).scalar_one_or_none()
        if plan is None or plan.status != "ACTIVE":
            self.db.rollback()
            return False
        due_at = ensure_aware(plan.retry_at or plan.next_run_at)
        if due_at > now:
            self.db.rollback()
            return False

        # Whole seconds: MySQL stores no sub-second precision, and the value feeds the idempotency key.
        scheduled_for = ensure_aware(plan.next_run_at).replace(microsecond=0)
        user = self.db.get(User, plan.user_id)
        goal = self.db.get(Goal, plan.goal_id)
        tz = self.settings.timezone_for(plan.user_id)

        def advance(target: AutoSavePlan) -> None:
            target.next_run_at = next_occurrence(
                target.frequency, target.day_of_week, target.day_of_month, max(now, scheduled_for), tz
            )
            target.retry_at = None

        run = self.db.execute(
            select(AutoSaveRun).where(AutoSaveRun.plan_id == plan.id, AutoSaveRun.scheduled_for == scheduled_for)
        ).scalar_one_or_none()
        if run is not None and run.status in ("SUCCESS", "SKIPPED", "MISSED"):
            advance(plan)  # already handled (e.g. crashed before advancing)
            self.db.commit()
            return True

        if user is None or goal is None or user.deleted_at is not None or not user.is_active:
            plan.status = "CANCELLED"
            self.db.commit()
            return True
        if goal.status in ("COMPLETED", "ARCHIVED", "RELEASED"):
            plan.status = "CANCELLED"
            self._record(plan, scheduled_for, "SKIPPED", reason=f"Goal is {goal.status}")
            self.db.commit()
            self.notifications.notify(
                user_id=plan.user_id,
                title="Auto-save ended",
                message=f"Auto-save for '{goal.title}' was cancelled because the goal is {goal.status.lower()}.",
                type_="GOAL",
                deep_link=f"/goals/{goal.id}",
            )
            return True
        if goal.status == "PAUSED":
            self._record(plan, scheduled_for, "SKIPPED", reason="Goal is paused")
            advance(plan)
            self.db.commit()
            return True
        if now - scheduled_for > timedelta(hours=settings.auto_save_missed_grace_hours):
            self._record(plan, scheduled_for, "MISSED", reason="Run was too late to deposit")
            advance(plan)
            self.db.commit()
            return True

        key = f"autosave:{plan.id}:{scheduled_for.isoformat()}"
        try:
            transaction = LedgerService(self.db).deposit(
                user=user,
                goal_id=goal.id,
                amount=plan.amount,
                reference_type="auto_save_plan",
                reference_id=plan.id,
                idempotency_key=key,
            )
        except Exception as exc:
            self.db.rollback()
            self._handle_failure(plan_id, scheduled_for, now, str(exc)[:250])
            return True

        # The deposit committed in its own transaction; now record the run.
        locked = self.db.execute(select(AutoSavePlan).where(AutoSavePlan.id == plan_id).with_for_update()).scalar_one()
        self._record(locked, scheduled_for, "SUCCESS", transaction_id=transaction.id)
        locked.failure_count = 0
        advance(locked)
        self.db.commit()
        self.db.refresh(goal)
        PostDepositService(self.db, self.notifications).run(user_id=locked.user_id, goal=goal, amount=locked.amount)
        return True

    def _record(
        self,
        plan: AutoSavePlan,
        scheduled_for: datetime,
        status: str,
        *,
        reason: str | None = None,
        transaction_id: UUID | None = None,
    ) -> AutoSaveRun:
        run = self.db.execute(
            select(AutoSaveRun).where(AutoSaveRun.plan_id == plan.id, AutoSaveRun.scheduled_for == scheduled_for)
        ).scalar_one_or_none()
        if run is None:
            run = AutoSaveRun(plan_id=plan.id, scheduled_for=scheduled_for, status=status, attempts=1)
            self.db.add(run)
        else:
            run.status = status
            run.attempts += 1
        run.failure_reason = reason
        run.transaction_id = transaction_id
        return run

    def _handle_failure(self, plan_id: UUID, scheduled_for: datetime, now: datetime, reason: str) -> None:
        plan = self.db.execute(select(AutoSavePlan).where(AutoSavePlan.id == plan_id).with_for_update()).scalar_one()
        self._record(plan, scheduled_for, "FAILED", reason=reason)
        plan.failure_count += 1
        goal = self.db.get(Goal, plan.goal_id)
        title = goal.title if goal else "your goal"
        if plan.failure_count >= settings.auto_save_max_failures:
            plan.status = "PAUSED"
            plan.pause_reason = f"Paused after {plan.failure_count} failed attempts: {reason}"[:255]
            plan.retry_at = None
            self.db.commit()
            self.notifications.notify(
                user_id=plan.user_id,
                title="Auto-save paused",
                message=f"Auto-save for '{title}' failed {plan.failure_count} times and was paused. Check it and resume when ready.",
                type_="GOAL",
                deep_link=f"/goals/{plan.goal_id}",
            )
            return
        backoff = [int(x) for x in settings.auto_save_retry_minutes.split(",") if x.strip()]
        minutes = backoff[min(plan.failure_count - 1, len(backoff) - 1)] if backoff else 5
        plan.retry_at = now + timedelta(minutes=minutes)
        self.db.commit()
