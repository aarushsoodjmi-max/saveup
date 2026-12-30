"""Account lifecycle: deletion (with a cooling-off period), phone change and
sessions.

Deletion is *soft*: personal data is anonymised, but ledger rows (goals,
transactions, withdrawals) are kept because financial records must be
retained. It is blocked while money is held or a withdrawal is open, so
nobody can delete their way out of an in-flight emergency flow.
"""

import logging
import secrets
from datetime import timedelta
from uuid import UUID

import redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.time_utils import utc_now
from app.models.achievement import UserAchievement
from app.models.auto_save import AutoSavePlan
from app.models.device import Device
from app.models.emergency_contact import EmergencyContact
from app.models.goal import Goal
from app.models.notification import Notification
from app.models.refresh_token import RefreshToken
from app.models.streak import Streak
from app.models.user import User
from app.models.user_settings import UserSettings
from app.models.withdrawal_request import WithdrawalRequest
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.services.notification_service import NotificationService
from app.services.otp_service import OTPService
from app.services.rate_limit_service import RateLimitService
from app.services.sms_provider import SMSProvider
from app.services.sms_provider import sms_provider as default_sms_provider

logger = logging.getLogger("saveup.account")

OPEN_WITHDRAWAL_STATUSES = ("PENDING", "APPROVED", "COOLDOWN")


class AccountService:
    def __init__(self, db: Session, redis_client: redis.Redis, sms: SMSProvider = default_sms_provider):
        self.db = db
        self.sms = sms
        self.otp = OTPService(redis_client, sms)
        self.rate_limit = RateLimitService(redis_client)
        self.tokens = RefreshTokenRepository(db)
        self.users = UserRepository(db)

    # ------------------------------------------------------------ deletion
    def _blockers(self, user_id: UUID) -> str | None:
        held = self.db.execute(select(func.coalesce(func.sum(Goal.saved_amount), 0)).where(Goal.user_id == user_id)).scalar_one()
        if held > 0:
            return "ACCOUNT_HAS_BALANCE"
        open_requests = self.db.execute(
            select(func.count()).select_from(WithdrawalRequest).where(
                WithdrawalRequest.user_id == user_id, WithdrawalRequest.status.in_(OPEN_WITHDRAWAL_STATUSES)
            )
        ).scalar_one()
        return "OPEN_WITHDRAWAL" if open_requests else None

    def request_deletion(self, user: User, otp: str) -> User:
        """Needs a fresh login-style code sent to the account's own phone, so a
        stolen unlocked session alone cannot delete the account.
        """
        self.rate_limit.hit(f"account_delete:{user.id}", limit=5, window_seconds=3600)
        self.otp.verify_otp(user.phone_number, otp)
        if user.deletion_scheduled_for is not None and user.deleted_at is None:
            return user  # already scheduled; idempotent

        blocker = self._blockers(user.id)
        if blocker == "ACCOUNT_HAS_BALANCE":
            raise ConflictError(
                "Withdraw or release the money in your goals before deleting your account", error_code=blocker
            )
        if blocker == "OPEN_WITHDRAWAL":
            raise ConflictError("Finish or cancel your open withdrawal request first", error_code=blocker)

        now = utc_now()
        user.deletion_requested_at = now
        user.deletion_scheduled_for = now + timedelta(days=settings.account_deletion_cooloff_days)
        self.db.execute(
            update(AutoSavePlan).where(AutoSavePlan.user_id == user.id, AutoSavePlan.status != "CANCELLED").values(status="CANCELLED")
        )
        self.db.commit()
        self._tell(
            user,
            f"Your SaveUp account is scheduled for deletion on {user.deletion_scheduled_for:%d %b %Y}. "
            "Sign in and cancel before then if you changed your mind.",
        )
        return user

    def cancel_deletion(self, user: User) -> User:
        if user.deleted_at is not None:
            raise ConflictError("This account has already been deleted")
        user.deletion_requested_at = None
        user.deletion_scheduled_for = None
        self.db.commit()
        return user

    def finalize_deletion(self, user_id: UUID) -> bool:
        """Anonymises the account once the cooling-off has ended. Re-checks the
        blockers: a deposit or request made during the cool-off cancels it.
        """
        user = self.db.execute(select(User).where(User.id == user_id).with_for_update()).scalar_one_or_none()
        if user is None or user.deleted_at is not None or user.deletion_scheduled_for is None:
            self.db.rollback()
            return False
        if self._blockers(user.id) is not None:
            user.deletion_requested_at = None
            user.deletion_scheduled_for = None
            self.db.commit()
            NotificationService(self.db).notify(
                user_id=user.id,
                title="Account deletion cancelled",
                message="Your account was not deleted because it now holds money or has an open withdrawal.",
                type_="SYSTEM",
            )
            return False

        tag = secrets.token_hex(6)
        user.name = "Deleted user"
        user.phone_number = f"del:{tag}"  # 16 chars: fits the column, can never be a real number
        user.email = None
        user.profile_picture = None
        user.date_of_birth = None
        user.is_active = False
        user.deleted_at = utc_now()

        for contact in self.db.execute(select(EmergencyContact).where(EmergencyContact.user_id == user.id)).scalars():
            contact.contact_name = "Deleted"
            contact.relationship_label = "Deleted"
            contact.phone_number = f"del:{secrets.token_hex(6)}"
        for goal in self.db.execute(select(Goal).where(Goal.user_id == user.id)).scalars():
            goal.title = "Deleted goal"
            goal.description = None
            goal.goal_image = None
        for model in (Device, UserSettings, Streak, UserAchievement, Notification, AutoSavePlan, RefreshToken):
            self.db.execute(delete(model).where(model.user_id == user.id))
        self.db.commit()
        logger.info("account %s anonymised", user.id)
        return True

    # ------------------------------------------------------------- sessions
    def list_sessions(self, user: User) -> list[RefreshToken]:
        stmt = (
            select(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.is_active.is_(True), RefreshToken.expires_at > utc_now())
            .order_by(RefreshToken.created_at.desc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def revoke_session(self, user: User, session_id: UUID) -> None:
        token = self.db.get(RefreshToken, session_id)
        if token is None or token.user_id != user.id:
            raise NotFoundError("Session not found")
        if token.is_active:
            self.tokens.revoke(token)
            self.db.commit()

    def logout_all(self, user: User) -> int:
        count = len(self.list_sessions(user))
        self.tokens.revoke_all_for_user(user.id)
        self.db.commit()
        return count

    # --------------------------------------------------------- phone change
    def request_phone_change(self, user: User, new_phone: str) -> tuple[str | None, str | None]:
        """Texts a code to the *old* number and one to the *new* number; both are needed."""
        self.rate_limit.hit(f"phone_change:{user.id}", limit=5, window_seconds=3600)
        if new_phone == user.phone_number:
            raise ValidationAppError("That is already your number", error_code="PHONE_UNCHANGED")
        if self.users.get_by_phone(new_phone) is not None:
            raise ConflictError("That number is already registered", error_code="PHONE_IN_USE")
        if self.db.execute(
            select(func.count()).select_from(EmergencyContact).where(
                EmergencyContact.user_id == user.id, EmergencyContact.phone_number == new_phone
            )
        ).scalar_one():
            raise ConflictError("That number is one of your emergency contacts", error_code="CONTACT_IS_SELF")

        _, _, old_otp = self.otp.send_otp(
            user.phone_number,
            subject=f"phone_change_old:{user.id}",
            message=f"SaveUp: code to confirm changing your number to {new_phone}: {{otp}}",
        )
        _, _, new_otp = self.otp.send_otp(
            new_phone,
            subject=f"phone_change_new:{user.id}:{new_phone}",
            message="SaveUp: code to confirm this number for your account: {otp}",
        )
        return old_otp, new_otp

    def confirm_phone_change(self, user: User, new_phone: str, old_otp: str, new_otp: str) -> User:
        self.rate_limit.hit(f"phone_change_try:{user.id}", limit=10, window_seconds=3600)
        self.otp.verify_otp(user.phone_number, old_otp, subject=f"phone_change_old:{user.id}")
        self.otp.verify_otp(new_phone, new_otp, subject=f"phone_change_new:{user.id}:{new_phone}")
        if self.users.get_by_phone(new_phone) is not None:
            raise ConflictError("That number is already registered", error_code="PHONE_IN_USE")
        old_phone = user.phone_number
        user.phone_number = new_phone
        self.db.commit()
        try:
            self.sms.send(old_phone, "SaveUp: the phone number on your account was changed. If this wasn't you, contact support.")
        except Exception:
            logger.exception("Could not SMS the old number about a phone change")
        return user

    def _tell(self, user: User, message: str) -> None:
        NotificationService(self.db).notify(user_id=user.id, title="Account deletion", message=message, type_="SYSTEM")
        try:
            self.sms.send(user.phone_number, f"SaveUp: {message}")
        except Exception:
            logger.exception("Could not SMS about account deletion")
