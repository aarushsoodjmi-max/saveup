"""Import every model here so ``Base.metadata`` is fully populated.

Alembic's ``env.py`` imports this package (indirectly, via
``app.models.user`` historically and now via this ``__init__``) to
build ``target_metadata`` for autogeneration and offline migrations.
Anything not imported here is invisible to Alembic.
"""

from app.models.achievement import Achievement, UserAchievement
from app.models.admin_security import AdminApproval, AdminAuditLog
from app.models.auto_save import AutoSavePlan, AutoSaveRun
from app.models.device import Device
from app.models.emergency_contact import EmergencyContact
from app.models.goal import Goal
from app.models.goal_milestone import GoalMilestone
from app.models.job_run import JobRun
from app.models.journal import JournalEntry, JournalLine, LedgerAccount
from app.models.notification import Notification
from app.models.payment import PaymentAttempt, PaymentOrder
from app.models.payment_event import PaymentEvent
from app.models.reconciliation import ReconciliationException, ReconciliationRun
from app.models.refresh_token import RefreshToken
from app.models.review_flag import ReviewFlag
from app.models.streak import Streak
from app.models.transaction import Transaction
from app.models.user import User
from app.models.user_settings import UserSettings
from app.models.withdrawal_request import WithdrawalRequest

__all__ = [
    "Achievement",
    "AdminApproval",
    "AdminAuditLog",
    "AutoSavePlan",
    "AutoSaveRun",
    "Device",
    "GoalMilestone",
    "JobRun",
    "JournalEntry",
    "JournalLine",
    "LedgerAccount",
    "PaymentEvent",
    "ReconciliationException",
    "ReconciliationRun",
    "ReviewFlag",
    "UserSettings",
    "UserAchievement",
    "EmergencyContact",
    "Goal",
    "Notification",
    "PaymentAttempt",
    "PaymentOrder",
    "RefreshToken",
    "Streak",
    "Transaction",
    "User",
    "WithdrawalRequest",
]
