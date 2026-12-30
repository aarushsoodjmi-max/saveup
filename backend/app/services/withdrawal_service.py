"""Emergency withdrawal workflow for MEDIUM/HARD lock goals.

    PENDING --(contact approves w/ OTP)--> APPROVED -> COOLDOWN --(cooldown elapses)--> COMPLETED
       |                                                  |
       +--(contact rejects w/ OTP)--> REJECTED             +--(release fails)--> FAILED
       |
       +--(user cancels, EASY/MEDIUM only, pre-completion)--> CANCELLED

EASY lock goals never enter this workflow -- they're withdrawn
directly through the ledger (``LedgerService.withdraw``) since they
carry no lock guarantee to begin with.

The OTP proving contact approval/rejection is sent to the *emergency
contact's* phone, not the account owner's, and is verified through an
endpoint that intentionally does not require the account owner's JWT
(the contact has no SaveUp account of their own) -- knowledge of the
request's UUID plus the one-time OTP is the credential.
"""

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.approval_links import approval_url, parse_approval_token
from app.core.config import settings
from app.core.enums import LOCK_TYPE_COOLDOWN_HOURS, LOCK_TYPES_CANCELLABLE_AFTER_APPROVAL
from app.core.exceptions import (
    AppError,
    ConflictError,
    InsufficientBalanceError,
    InvalidOTPError,
    NotFoundError,
    OTPExpiredError,
    RateLimitedError,
    ValidationAppError,
)
from app.core.security import generate_otp, hash_otp, verify_otp_hash
from app.core.time_utils import ensure_aware, utc_now
from app.models.emergency_contact import EmergencyContact
from app.models.user import User
from app.models.withdrawal_request import WithdrawalRequest
from app.repositories.emergency_contact_repository import EmergencyContactRepository
from app.repositories.goal_repository import GoalRepository
from app.repositories.withdrawal_repository import WithdrawalRepository
from app.schemas.withdrawal import WithdrawalRequestCreate
from app.services.fraud_service import FraudService
from app.services.ledger_service import LedgerService
from app.services.notification_service import NotificationService
from app.services.sms_provider import SMSProvider
from app.services.sms_provider import sms_provider as default_sms_provider

logger = logging.getLogger("saveup.withdrawals")


class WithdrawalService:
    def __init__(self, db: Session, sms: SMSProvider = default_sms_provider):
        self.db = db
        self.sms = sms
        self.repo = WithdrawalRepository(db)
        self.goal_repo = GoalRepository(db)
        self.contact_repo = EmergencyContactRepository(db)
        self.ledger_service = LedgerService(db)
        self.notification_service = NotificationService(db)

    # ------------------------------------------------------------------
    # Approval code (sent to the emergency contact)
    # ------------------------------------------------------------------
    def _send_approval_code(self, request: WithdrawalRequest, contact: EmergencyContact, owner: User) -> str | None:
        """Issues a fresh code and texts it with the signed approval link.

        Deliberately does **not** reset ``otp_attempts``: wrong guesses
        count against the request for its whole life, so re-sending can
        never buy more guesses (DEF-03).
        """
        otp = generate_otp()
        now = utc_now()
        request.otp_hash = hash_otp(contact.phone_number, otp)
        request.otp_expires_at = now + timedelta(seconds=settings.otp_expire_seconds)
        request.otp_last_sent_at = now
        self.db.commit()

        self.sms.send(
            contact.phone_number,
            f"SaveUp: {owner.name or 'Someone'} asked you to approve an emergency withdrawal of "
            f"₹{request.amount}. Review it at {approval_url(request.id)} and enter code {otp}. "
            f"The code expires in {settings.otp_expire_seconds // 60} minutes. "
            "If you don't know about this, ignore this message or reject it.",
        )
        return otp if (settings.otp_debug_expose and not settings.is_production) else None

    def _check_can_resend(self, request: WithdrawalRequest) -> None:
        if request.locked_at is not None:
            raise ConflictError("This request is locked after too many incorrect codes", error_code="APPROVAL_LOCKED")
        if request.otp_resend_count >= settings.withdrawal_otp_max_resends:
            raise ConflictError(
                "The code has been re-sent too many times for this request; cancel it and start a new one",
                error_code="RESEND_LIMIT_REACHED",
            )
        if request.otp_last_sent_at is not None and settings.withdrawal_otp_resend_cooldown_seconds > 0:
            # MySQL DATETIME has whole-second precision, so the stored value
            # can be rounded up to half a second into the future.
            elapsed = max((utc_now() - ensure_aware(request.otp_last_sent_at)).total_seconds(), 0)
            wait = settings.withdrawal_otp_resend_cooldown_seconds - elapsed
            if wait > 0:
                raise RateLimitedError(
                    "Please wait before requesting another code",
                    details={"retry_after_seconds": int(wait) + 1},
                )

    def _verify_otp(self, request: WithdrawalRequest, contact_phone: str, otp: str) -> None:
        if request.locked_at is not None:
            raise ConflictError("This request is locked after too many incorrect codes", error_code="APPROVAL_LOCKED")
        if request.otp_hash is None or request.otp_expires_at is None:
            raise OTPExpiredError("There is no active code; ask for a new one")
        if ensure_aware(request.otp_expires_at) < utc_now():
            raise OTPExpiredError("The code has expired; ask for a new one")

        if not verify_otp_hash(contact_phone, otp, request.otp_hash):
            request.otp_attempts += 1
            locked_now = request.otp_attempts >= settings.withdrawal_otp_max_total_failures
            if locked_now:
                request.locked_at = utc_now()
                request.otp_hash = None
                request.otp_expires_at = None
            self.db.commit()
            if locked_now:
                self._alert_repeated_failures(request)
                raise ConflictError(
                    "Too many incorrect codes; this request is now locked", error_code="APPROVAL_LOCKED"
                )
            raise InvalidOTPError("Incorrect code")

        # One-time use.
        request.otp_hash = None
        request.otp_expires_at = None

    def _alert_repeated_failures(self, request: WithdrawalRequest) -> None:
        logger.warning(
            "withdrawal request %s locked after %s incorrect approval codes (user=%s)",
            request.id,
            request.otp_attempts,
            request.user_id,
        )
        goal = self.goal_repo.get_by_id(request.goal_id)
        self.notification_service.notify(
            user_id=request.user_id,
            title="Withdrawal request locked",
            message=(
                f"Someone entered too many wrong approval codes for your withdrawal from "
                f"'{goal.title if goal else 'your goal'}'. The request is locked. "
                "If this was not you or your contact, cancel it and review your account."
            ),
            type_="WITHDRAWAL",
        )

    # ------------------------------------------------------------------
    def request_withdrawal(
        self, user: User, payload: WithdrawalRequestCreate, idempotency_key: str | None = None
    ) -> tuple[WithdrawalRequest, str | None]:
        if idempotency_key:
            replay = self.repo.get_by_idempotency_key(idempotency_key)
            if replay is not None:
                same = (
                    replay.user_id == user.id
                    and replay.goal_id == payload.goal_id
                    and replay.emergency_contact_id == payload.emergency_contact_id
                    and replay.amount == payload.amount
                    and replay.reason == payload.reason
                )
                if not same:
                    raise ConflictError("This idempotency key was already used for a different request")
                return replay, None

        goal = self.goal_repo.get_for_user(payload.goal_id, user.id)
        if goal is None:
            raise NotFoundError("Goal not found")

        if goal.lock_type == "EASY":
            raise ConflictError(
                "EASY lock goals can be withdrawn directly via the deposit/withdrawal "
                "endpoint; the emergency workflow only applies to MEDIUM and HARD lock goals"
            )

        if payload.amount > goal.saved_amount:
            raise InsufficientBalanceError(
                "Requested amount exceeds the goal's saved balance",
                details={"saved_amount": str(goal.saved_amount)},
            )

        contact = self.contact_repo.get_for_user(payload.emergency_contact_id, user.id)
        if contact is None:
            raise NotFoundError("Emergency contact not found")
        if contact.phone_number == user.phone_number:
            raise ValidationAppError("An emergency contact cannot be your own number", error_code="CONTACT_IS_SELF")
        if not contact.is_verified:
            raise ConflictError(
                "This emergency contact has not been verified yet", error_code="CONTACT_NOT_VERIFIED"
            )
        if not contact.is_usable:
            raise ConflictError(
                "This emergency contact was added recently and cannot be used yet",
                error_code="CONTACT_NOT_YET_ACTIVE",
                details={"activates_at": contact.activates_at.isoformat() if contact.activates_at else None},
            )

        if self.repo.get_open_for_goal(goal.id) is not None:
            raise ConflictError("There is already an active withdrawal request for this goal")

        FraudService(self.db).check_velocity(user)

        request = WithdrawalRequest(
            user_id=user.id,
            goal_id=goal.id,
            emergency_contact_id=contact.id,
            amount=payload.amount,
            reason=payload.reason,
            reason_notes=payload.reason_notes,
            status="PENDING",
            idempotency_key=idempotency_key,
        )
        try:
            self.repo.create(request)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            if idempotency_key:
                replay = self.repo.get_by_idempotency_key(idempotency_key)
                if replay is not None and replay.user_id == user.id:
                    return replay, None
            raise ConflictError("There is already an active withdrawal request for this goal") from None
        self.db.refresh(request)
        FraudService(self.db).review_new_request(request, contact)

        debug_otp = self._send_approval_code(request, contact, user)
        self.notification_service.notify_withdrawal_event(
            user_id=user.id, goal_title=goal.title, status="PENDING"
        )
        return request, debug_otp

    def resend_otp(self, user: User, request_id: UUID) -> str | None:
        """Owner-triggered resend (authenticated)."""
        request = self.repo.get_for_user(request_id, user.id)
        if request is None:
            raise NotFoundError("Withdrawal request not found")
        if request.status != "PENDING":
            raise ConflictError(f"Cannot resend an approval code for a request with status {request.status}")
        self._check_can_resend(request)

        contact = self.contact_repo.get_for_user(request.emergency_contact_id, user.id)
        if contact is None:
            raise NotFoundError("Emergency contact not found")
        request.otp_resend_count += 1
        return self._send_approval_code(request, contact, user)

    # ------------------------------------------------------------------
    # Public (emergency contact, no account) -- addressed by signed token
    # ------------------------------------------------------------------
    def _invalid_link(self) -> AppError:
        return NotFoundError("This approval link is invalid or has expired", error_code="APPROVAL_LINK_INVALID")

    def _load_pending_for_token(self, token: str, *, lock: bool) -> tuple[WithdrawalRequest, EmergencyContact, User]:
        """Unknown, forged, expired, already-decided and cancelled links all
        produce the *same* error, so a probe learns nothing about which
        request ids exist.
        """
        request_id = parse_approval_token(token)
        if request_id is None:
            raise self._invalid_link()
        request = self.repo.get_locked(request_id) if lock else self.repo.get_by_id(request_id)
        if request is None or request.status != "PENDING":
            raise self._invalid_link()
        age = utc_now() - ensure_aware(request.requested_at)
        if age > timedelta(hours=settings.approval_link_ttl_hours):
            raise self._invalid_link()
        contact = self.contact_repo.get_by_id(request.emergency_contact_id)
        owner = self.db.get(User, request.user_id)
        if contact is None or owner is None:
            raise self._invalid_link()
        return request, contact, owner

    def public_summary(self, token: str) -> dict:
        request, contact, owner = self._load_pending_for_token(token, lock=False)
        goal = self.goal_repo.get_by_id(request.goal_id)
        expires_at = ensure_aware(request.requested_at) + timedelta(hours=settings.approval_link_ttl_hours)
        return {
            "requester_name": owner.name or "A SaveUp user",
            "contact_name": contact.contact_name,
            "amount": request.amount,
            "reason": request.reason,
            "reason_notes": request.reason_notes,
            "lock_type": goal.lock_type if goal else None,
            "requested_at": request.requested_at,
            "link_expires_at": expires_at,
            "locked": request.locked_at is not None,
            "code_active": bool(
                request.otp_hash and request.otp_expires_at and ensure_aware(request.otp_expires_at) > utc_now()
            ),
        }

    def public_resend(self, token: str) -> str | None:
        request, contact, owner = self._load_pending_for_token(token, lock=True)
        self._check_can_resend(request)
        request.otp_resend_count += 1
        return self._send_approval_code(request, contact, owner)

    def approve_by_token(self, token: str, otp: str) -> WithdrawalRequest:
        request, contact, _ = self._load_pending_for_token(token, lock=True)
        self._verify_otp(request, contact.phone_number, otp)
        return self._approve_locked(request)

    def reject_by_token(self, token: str, otp: str, rejection_reason: str) -> WithdrawalRequest:
        request, contact, _ = self._load_pending_for_token(token, lock=True)
        self._verify_otp(request, contact.phone_number, otp)

        request.status = "REJECTED"
        request.rejection_reason = rejection_reason
        self.db.commit()
        self.db.refresh(request)

        goal = self.goal_repo.get_by_id(request.goal_id)
        if goal is not None:
            self.notification_service.notify_withdrawal_event(
                user_id=request.user_id, goal_title=goal.title, status="REJECTED"
            )
        return request

    def _approve_locked(self, request: WithdrawalRequest) -> WithdrawalRequest:
        goal = self.goal_repo.get_by_id(request.goal_id)
        cooldown_hours = LOCK_TYPE_COOLDOWN_HOURS.get(goal.lock_type, 0) if goal else 0

        request.approved_at = utc_now()
        if cooldown_hours > 0:
            request.status = "COOLDOWN"
            request.cooldown_ends_at = utc_now() + timedelta(hours=cooldown_hours)
        else:
            request.status = "APPROVED"

        self.db.commit()
        self.db.refresh(request)

        if goal is not None:
            self.notification_service.notify_withdrawal_event(
                user_id=request.user_id, goal_title=goal.title, status=request.status
            )
        return request

    # ------------------------------------------------------------------
    def cancel_withdrawal(self, user: User, request_id: UUID) -> WithdrawalRequest:
        request = self.repo.get_locked(request_id)
        if request is None or request.user_id != user.id:
            raise NotFoundError("Withdrawal request not found")

        goal = self.goal_repo.get_by_id(request.goal_id)
        lock_type = goal.lock_type if goal else "HARD"

        cancellable_statuses = {"PENDING"} | (
            {"APPROVED", "COOLDOWN"} if lock_type in LOCK_TYPES_CANCELLABLE_AFTER_APPROVAL else set()
        )
        if request.status not in cancellable_statuses:
            raise ConflictError(
                f"A {lock_type}-lock withdrawal cannot be cancelled once it reaches status {request.status}"
            )

        request.status = "CANCELLED"
        self.db.commit()
        self.db.refresh(request)

        if goal is not None:
            self.notification_service.notify_withdrawal_event(
                user_id=user.id, goal_title=goal.title, status="CANCELLED"
            )
        return request

    # ------------------------------------------------------------------
    def complete_withdrawal(self, user: User, request_id: UUID) -> WithdrawalRequest:
        """Releases the funds once the cooldown period has elapsed.
        Idempotent: calling this again after a successful completion
        just returns the already-completed request.
        """
        request = self.repo.get_locked(request_id)
        if request is None or request.user_id != user.id:
            raise NotFoundError("Withdrawal request not found")

        if request.status == "COMPLETED":
            return request

        if FraudService(self.db).has_open_flag(request.id):
            raise ConflictError(
                "This withdrawal is being reviewed and cannot be released yet", error_code="UNDER_REVIEW"
            )

        if request.status == "COOLDOWN":
            if request.cooldown_ends_at is not None and ensure_aware(request.cooldown_ends_at) > utc_now():
                raise ConflictError(
                    "Withdrawal is still in its cooling-off period",
                    details={"cooldown_ends_at": request.cooldown_ends_at.isoformat()},
                )
        elif request.status != "APPROVED":
            raise ConflictError(f"Cannot complete a request with status {request.status}")

        goal = self.goal_repo.get_locked(request.goal_id)
        if goal is None:
            raise NotFoundError("Goal not found")

        idempotency_key = f"withdrawal_request:{request.id}"

        try:
            transaction = self.ledger_service.apply_withdrawal_locked(
                goal=goal,
                user_id=request.user_id,
                amount=request.amount,
                reference_type="withdrawal_request",
                reference_id=request.id,
                idempotency_key=idempotency_key,
            )
        except InsufficientBalanceError:
            request.status = "FAILED"
            self.db.commit()
            raise

        request.status = "COMPLETED"
        request.transaction_id = transaction.id
        request.completed_at = utc_now()

        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            existing = self.ledger_service.transaction_repo.get_by_idempotency_key(idempotency_key)
            reloaded = self.repo.get_by_id(request_id)
            if reloaded is None:
                raise NotFoundError("Withdrawal request not found") from None
            request = reloaded
            if existing is not None:
                request.status = "COMPLETED"
                request.transaction_id = existing.id
                request.completed_at = existing.created_at
                self.db.commit()

        self.db.refresh(request)
        self.notification_service.notify_withdrawal_event(
            user_id=request.user_id, goal_title=goal.title, status="COMPLETED"
        )
        return request

    # ------------------------------------------------------------------
    def admin_approve_withdrawal(self, request_id: UUID) -> WithdrawalRequest:
        """Support/ops override: an authenticated admin approves a stuck
        request directly (e.g. the emergency contact is unreachable).
        Skips OTP verification since the admin is already authenticated
        and authorized via RBAC, but still goes through the normal
        lock-type cooldown.
        """
        request = self.repo.get_locked(request_id)
        if request is None:
            raise NotFoundError("Withdrawal request not found")
        if request.status != "PENDING":
            raise ConflictError(f"Cannot approve a request with status {request.status}")

        return self._approve_locked(request)

    def admin_reject_withdrawal(self, request_id: UUID, rejection_reason: str) -> WithdrawalRequest:
        request = self.repo.get_locked(request_id)
        if request is None:
            raise NotFoundError("Withdrawal request not found")
        if request.status not in ("PENDING", "APPROVED", "COOLDOWN"):
            raise ConflictError(f"Cannot reject a request with status {request.status}")

        request.status = "REJECTED"
        request.rejection_reason = rejection_reason
        self.db.commit()
        self.db.refresh(request)

        goal = self.goal_repo.get_by_id(request.goal_id)
        if goal is not None:
            self.notification_service.notify_withdrawal_event(
                user_id=request.user_id, goal_title=goal.title, status="REJECTED"
            )
        return request

    # ------------------------------------------------------------------
    def get_for_user(self, user: User, request_id: UUID) -> WithdrawalRequest:
        request = self.repo.get_for_user(request_id, user.id)
        if request is None:
            raise NotFoundError("Withdrawal request not found")
        return request

    def list_for_user(self, user: User, *, offset: int, limit: int) -> tuple[list[WithdrawalRequest], int]:
        return self.repo.list_for_user(user.id, offset=offset, limit=limit)
