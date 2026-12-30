"""Emergency contacts are the safety lock on MEDIUM/HARD goals, so a
contact only counts once it has been (1) verified by OTP, proving the
holder of that phone agreed, and (2) given time to "cool" after being
added, so a contact slipped in just before a withdrawal can't be used.
"""

import logging
from datetime import timedelta
from uuid import UUID

import redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.time_utils import utc_now
from app.models.emergency_contact import EmergencyContact
from app.models.user import User
from app.repositories.emergency_contact_repository import EmergencyContactRepository
from app.schemas.emergency_contact import EmergencyContactCreateRequest
from app.services.notification_service import NotificationService
from app.services.otp_service import OTPService
from app.services.rate_limit_service import RateLimitService
from app.services.sms_provider import SMSProvider
from app.services.sms_provider import sms_provider as default_sms_provider

logger = logging.getLogger("saveup.contacts")


def _subject(contact_id: UUID) -> str:
    return f"contact:{contact_id}"


class EmergencyContactService:
    def __init__(self, db: Session, redis_client: redis.Redis, sms: SMSProvider = default_sms_provider):
        self.db = db
        self.sms = sms
        self.repo = EmergencyContactRepository(db)
        self.otp = OTPService(redis_client, sms)
        self.rate_limit = RateLimitService(redis_client)
        self.notifications = NotificationService(db)

    # ------------------------------------------------------------------
    def create(self, user: User, payload: EmergencyContactCreateRequest) -> tuple[EmergencyContact, str | None]:
        """Adds a contact (unverified, not yet active) and texts it a code."""
        if payload.phone_number == user.phone_number:
            raise ValidationAppError(
                "Your emergency contact must be someone else; you cannot use your own number",
                error_code="CONTACT_IS_SELF",
            )
        existing = self.repo.list_for_user(user.id)
        if len(existing) >= settings.emergency_contact_max_per_user:
            raise ConflictError(
                f"You can have at most {settings.emergency_contact_max_per_user} emergency contacts",
                error_code="CONTACT_LIMIT_REACHED",
            )
        if any(c.phone_number == payload.phone_number for c in existing):
            raise ConflictError("You already added a contact with this phone number", error_code="CONTACT_EXISTS")

        contact = EmergencyContact(
            user_id=user.id,
            contact_name=payload.contact_name,
            relationship_label=payload.relationship_label,
            phone_number=payload.phone_number,
            is_verified=False,
            activates_at=utc_now() + timedelta(hours=settings.emergency_contact_activation_hours),
        )
        try:
            self.repo.create(contact)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise ConflictError("You already added a contact with this phone number", error_code="CONTACT_EXISTS") from None
        self.db.refresh(contact)

        debug_otp = self._send_verification(user, contact)
        self._tell_owner(
            user,
            title="Emergency contact added",
            message=(
                f"{contact.contact_name} was added as an emergency contact. They can be used for "
                f"withdrawals once verified and after {settings.emergency_contact_activation_hours:g} hours. "
                "If this wasn't you, secure your account."
            ),
        )
        return contact, debug_otp

    def resend_verification(self, user: User, contact_id: UUID) -> str | None:
        contact = self._owned(user, contact_id)
        if contact.is_verified:
            raise ConflictError("This contact is already verified", error_code="CONTACT_ALREADY_VERIFIED")
        self.rate_limit.hit(f"contact_verify_send:{contact.id}", limit=5, window_seconds=3600)
        return self._send_verification(user, contact)

    def verify(self, user: User, contact_id: UUID, otp: str) -> EmergencyContact:
        contact = self._owned(user, contact_id)
        if contact.is_verified:
            return contact
        self.rate_limit.hit(f"contact_verify_try:{contact.id}", limit=15, window_seconds=3600)
        self.otp.verify_otp(contact.phone_number, otp, subject=_subject(contact.id))
        contact.is_verified = True
        contact.verified_at = utc_now()
        self.db.commit()
        self.db.refresh(contact)
        return contact

    def list_for_user(self, user: User) -> list[EmergencyContact]:
        return self.repo.list_for_user(user.id)

    def delete(self, user: User, contact_id: UUID) -> None:
        contact = self._owned(user, contact_id)
        name = contact.contact_name
        try:
            self.repo.delete(contact)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise ConflictError(
                "This contact is linked to an active withdrawal request and cannot be deleted"
            ) from None
        self._tell_owner(
            user,
            title="Emergency contact removed",
            message=f"{name} was removed as an emergency contact. If this wasn't you, secure your account.",
        )

    # ------------------------------------------------------------------
    def _owned(self, user: User, contact_id: UUID) -> EmergencyContact:
        contact = self.repo.get_for_user(contact_id, user.id)
        if contact is None:
            raise NotFoundError("Emergency contact not found")
        return contact

    def _send_verification(self, user: User, contact: EmergencyContact) -> str | None:
        message = (
            f"SaveUp: {user.name or 'Someone'} wants to add you as their emergency contact. "
            "Share this code with them only if you agree: {otp}"
        )
        _, _, debug_otp = self.otp.send_otp(contact.phone_number, subject=_subject(contact.id), message=message)
        return debug_otp

    def _tell_owner(self, user: User, *, title: str, message: str) -> None:
        """In-app notification plus an SMS to the owner's own number, so a
        hijacked session can't quietly swap the safety contact.
        """
        self.notifications.notify(user_id=user.id, title=title, message=message, type_="SYSTEM")
        try:
            self.sms.send(user.phone_number, f"SaveUp: {message}")
        except Exception:  # a failed alert must not undo the change
            logger.exception("Could not SMS the owner about an emergency-contact change")
