"""The jobs themselves. Each takes a :class:`JobContext` and returns the
number of items it handled. Every job is idempotent: running it twice, or
from two replicas, never duplicates an effect.
"""

import logging
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import case, delete, func, select, update

from app.core.time_utils import ensure_aware
from app.core.timezones import local_date, local_minutes
from app.jobs.runner import JobContext, JobSpec
from app.models.goal import Goal
from app.models.payment import PaymentOrder
from app.models.refresh_token import RefreshToken
from app.models.streak import Streak
from app.models.transaction import Transaction
from app.models.user import User
from app.models.user_settings import UserSettings
from app.models.withdrawal_request import WithdrawalRequest
from app.services.auto_save_service import AutoSaveService
from app.services.fraud_service import FraudService
from app.services.journal_checks import backfill_journal, check_journal
from app.services.notification_service import NotificationService
from app.services.payment_service import PaymentService
from app.services.reconciliation_service import ReconciliationService
from app.services.settings_service import SettingsService
from app.services.streak_service import StreakService
from app.services.withdrawal_service import WithdrawalService

logger = logging.getLogger("saveup.jobs")

PAYMENT_ORDER_TTL_MINUTES = 30


def _once(ctx: JobContext, key: str, ttl_seconds: int) -> bool:
    """True the first time ``key`` is seen within ``ttl_seconds``: reminders
    are sent once per period no matter how often the job runs.
    """
    return bool(ctx.redis.set(f"sent:{key}", "1", nx=True, ex=ttl_seconds))


def _active_user(db, user_id) -> User | None:
    user = db.get(User, user_id)
    return user if user is not None and user.is_active and user.deleted_at is None else None


# --- money -------------------------------------------------------------------------


def complete_due_withdrawals(ctx: JobContext) -> int:
    """Releases funds for approved emergency withdrawals whose cooling-off ended."""
    ids = list(
        ctx.db.execute(
            select(WithdrawalRequest.id).where(
                WithdrawalRequest.status.in_(("COOLDOWN", "APPROVED")),
                (WithdrawalRequest.cooldown_ends_at.is_(None)) | (WithdrawalRequest.cooldown_ends_at <= ctx.now),
            )
        ).scalars()
    )
    done = 0
    for request_id in ids:
        try:
            request = ctx.db.get(WithdrawalRequest, request_id)
            user = ctx.db.get(User, request.user_id) if request else None
            if request is None or user is None:
                continue
            if FraudService(ctx.db).has_open_flag(request_id):
                continue  # held for review; a person decides
            WithdrawalService(ctx.db).complete_withdrawal(user, request_id)
            done += 1
        except Exception:
            logger.exception("could not auto-complete withdrawal %s", request_id)
            ctx.db.rollback()
    return done


def run_auto_saves(ctx: JobContext) -> int:
    return AutoSaveService(ctx.db).run_due(ctx.now)


def expire_payment_orders(ctx: JobContext) -> int:
    cutoff = ctx.now - timedelta(minutes=PAYMENT_ORDER_TTL_MINUTES)
    result = ctx.db.execute(
        update(PaymentOrder)
        .where(PaymentOrder.status.in_(("CREATED", "ATTEMPTED")), PaymentOrder.created_at < cutoff)
        .values(status="EXPIRED")
    )
    ctx.db.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def check_ledger_invariants(ctx: JobContext) -> int:
    """For every goal: successful deposits minus successful withdrawals must
    equal ``saved_amount``. (A refunded deposit is marked REVERSED, so it is
    already out of the sum.) Returns the number of goals that disagree, and
    logs each at ERROR so an alert can key on it.
    """
    net = func.coalesce(
        func.sum(
            case(
                (Transaction.transaction_type == "DEPOSIT", Transaction.amount),
                (Transaction.transaction_type == "WITHDRAWAL", -Transaction.amount),
                else_=Decimal(0),
            )
        ),
        0,
    )
    rows = ctx.db.execute(
        select(Goal.id, Goal.saved_amount, net)
        .select_from(Goal)
        .outerjoin(Transaction, (Transaction.goal_id == Goal.id) & (Transaction.status == "SUCCESS"))
        .group_by(Goal.id, Goal.saved_amount)
        .having(Goal.saved_amount != net)
    ).all()
    for goal_id, saved, ledger_net in rows:
        logger.error("LEDGER INVARIANT VIOLATED goal=%s saved_amount=%s ledger_net=%s", goal_id, saved, ledger_net)
    return len(rows)


def purge_stale_auth_data(ctx: JobContext) -> int:
    expired = ctx.db.execute(
        delete(RefreshToken).where(
            (RefreshToken.expires_at < ctx.now - timedelta(days=7))
            | (RefreshToken.revoked_at.is_not(None) & (RefreshToken.revoked_at < ctx.now - timedelta(days=30)))
        )
    )
    cleared = ctx.db.execute(
        update(WithdrawalRequest)
        .where(WithdrawalRequest.otp_expires_at.is_not(None), WithdrawalRequest.otp_expires_at < ctx.now)
        .values(otp_hash=None, otp_expires_at=None)
    )
    ctx.db.commit()
    return int((expired.rowcount or 0) + (cleared.rowcount or 0))  # type: ignore[attr-defined]


def purge_deleted_accounts(ctx: JobContext) -> int:
    from app.services.account_service import AccountService

    ids = list(
        ctx.db.execute(
            select(User.id).where(
                User.deletion_scheduled_for.is_not(None), User.deletion_scheduled_for <= ctx.now, User.deleted_at.is_(None)
            )
        ).scalars()
    )
    done = 0
    for user_id in ids:
        try:
            if AccountService(ctx.db, ctx.redis).finalize_deletion(user_id):
                done += 1
        except Exception:
            logger.exception("could not finalise deletion of %s", user_id)
            ctx.db.rollback()
    return done


def refund_uncredited_payments(ctx: JobContext) -> int:
    """Gives back every captured payment that could not be credited (DEF-05)."""
    ids = list(ctx.db.execute(select(PaymentOrder.id).where(PaymentOrder.status == "NEEDS_REFUND")).scalars())
    done = 0
    for order_id in ids:
        try:
            if PaymentService(ctx.db).refund_uncredited(order_id):
                done += 1
        except Exception:
            logger.exception("refund of order %s failed", order_id)
            ctx.db.rollback()
    return done


def reconcile_payments(ctx: JobContext) -> int:
    """Reconciles the last three UTC days (so a missed run catches up).
    Returns the number of days that have open exceptions or failed.
    """
    problems = 0
    for days_back in (3, 2, 1):
        day = (ctx.now - timedelta(days=days_back)).date()
        run = ReconciliationService(ctx.db).reconcile_day(day)
        if run.status != "OK":
            problems += 1
    return problems


def check_journal_integrity(ctx: JobContext) -> int:
    """Books must balance and agree with goal balances. Returns the problem count."""
    return len(check_journal(ctx.db))


def backfill_journal_entries(ctx: JobContext) -> int:
    return backfill_journal(ctx.db)


# --- reminders ---------------------------------------------------------------------


def _users_with_reminders(ctx: JobContext):
    """Active users who haven't turned reminders off."""
    for user in ctx.db.execute(select(User).where(User.is_active.is_(True), User.deleted_at.is_(None))).scalars():
        prefs = ctx.db.get(UserSettings, user.id)
        if prefs is None or prefs.notify_reminders:
            yield user, (prefs.timezone if prefs else "Asia/Kolkata")


def send_deposit_reminders(ctx: JobContext) -> int:
    """A nudge, at most weekly, to people with an active goal who haven't saved for 7 days."""
    sent = 0
    notifications = NotificationService(ctx.db)
    for user, tz in _users_with_reminders(ctx):
        hour = local_minutes(ctx.now, tz) // 60
        if not 9 <= hour < 20:
            continue
        has_goal = ctx.db.execute(
            select(func.count()).select_from(Goal).where(Goal.user_id == user.id, Goal.status == "ACTIVE")
        ).scalar_one()
        if not has_goal:
            continue
        last_deposit = ctx.db.execute(
            select(func.max(Transaction.created_at)).where(
                Transaction.user_id == user.id, Transaction.transaction_type == "DEPOSIT", Transaction.status == "SUCCESS"
            )
        ).scalar_one()
        if last_deposit is not None and ensure_aware(last_deposit) > ctx.now - timedelta(days=7):
            continue
        if not _once(ctx, f"deposit-reminder:{user.id}", 7 * 86400):
            continue
        notifications.notify(
            user_id=user.id,
            title="Time to save",
            message="You haven't added to your goals in a week. Even a small deposit keeps you on track.",
            type_="REMINDER",
            deep_link="/deposit",
        )
        sent += 1
    return sent


def send_goal_deadline_reminders(ctx: JobContext) -> int:
    sent = 0
    notifications = NotificationService(ctx.db)
    goals = ctx.db.execute(select(Goal).where(Goal.status == "ACTIVE", Goal.deadline.is_not(None))).scalars().all()
    for goal in goals:
        user = _active_user(ctx.db, goal.user_id)
        if user is None or goal.deadline is None:
            continue
        tz = SettingsService(ctx.db).timezone_for(user.id)
        days_left = (goal.deadline - local_date(ctx.now, tz)).days
        if days_left not in (7, 3, 1):
            continue
        if not _once(ctx, f"deadline:{goal.id}:{days_left}", 3 * 86400):
            continue
        notifications.notify(
            user_id=user.id,
            title="Goal deadline approaching",
            message=f"'{goal.title}' is due in {days_left} day{'s' if days_left != 1 else ''}: ₹{goal.target_amount - goal.saved_amount} to go.",
            type_="REMINDER",
            deep_link=f"/goals/{goal.id}",
        )
        sent += 1
    return sent


def send_streak_warnings(ctx: JobContext) -> int:
    sent = 0
    notifications = NotificationService(ctx.db)
    streaks = ctx.db.execute(select(Streak).where(Streak.current_streak >= 2)).scalars().all()
    for streak in streaks:
        user = _active_user(ctx.db, streak.user_id)
        if user is None:
            continue
        tz = SettingsService(ctx.db).timezone_for(user.id)
        if local_minutes(ctx.now, tz) < 18 * 60:
            continue
        view = StreakService(ctx.db).view_for_user(user.id)
        if not view.at_risk:
            continue
        today = local_date(ctx.now, tz)
        if not _once(ctx, f"streak:{user.id}:{today}", 86400):
            continue
        notifications.notify(
            user_id=user.id,
            title="Keep your streak alive",
            message=f"Save something today to keep your {view.current_streak}-day streak going.",
            type_="REMINDER",
            deep_link="/deposit",
        )
        sent += 1
    return sent


HOUR, DAY = 3600, 86400

JOBS: dict[str, JobSpec] = {
    spec.name: spec
    for spec in [
        JobSpec("complete_due_withdrawals", complete_due_withdrawals, 60, "Release funds when a withdrawal's cooling-off ends"),
        JobSpec("run_auto_saves", run_auto_saves, 60, "Execute due auto-save plans"),
        JobSpec("expire_payment_orders", expire_payment_orders, 5 * 60, "Expire unpaid payment orders"),
        JobSpec("refund_uncredited_payments", refund_uncredited_payments, 5 * 60, "Refund captured payments that could not be credited"),
        JobSpec("reconcile_payments", reconcile_payments, DAY, "Compare the provider's record with ours"),
        JobSpec("check_journal_integrity", check_journal_integrity, DAY, "Books balance and match goal balances"),
        JobSpec("backfill_journal_entries", backfill_journal_entries, DAY, "Journal ledger rows that predate the journal"),
        JobSpec("check_ledger_invariants", check_ledger_invariants, DAY, "Goal balance must equal its ledger"),
        JobSpec("purge_stale_auth_data", purge_stale_auth_data, DAY, "Delete old refresh tokens and spent codes"),
        JobSpec("purge_deleted_accounts", purge_deleted_accounts, HOUR, "Anonymise accounts whose deletion cool-off ended"),
        JobSpec("send_deposit_reminders", send_deposit_reminders, HOUR, "Weekly nudge to save"),
        JobSpec("send_goal_deadline_reminders", send_goal_deadline_reminders, HOUR, "7/3/1 days before a goal deadline"),
        JobSpec("send_streak_warnings", send_streak_warnings, HOUR, "Evening warning when a streak is at risk"),
    ]
}
