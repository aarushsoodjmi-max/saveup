"""Risk rules for emergency withdrawals. A rule either blocks the request
outright (velocity) or *holds* it for a human (a review flag): the money
stays where it is until an admin clears the flag.
"""

import logging
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import NotFoundError, RateLimitedError
from app.core.time_utils import ensure_aware, utc_now
from app.models.emergency_contact import EmergencyContact
from app.models.review_flag import ReviewFlag
from app.models.user import User
from app.models.withdrawal_request import WithdrawalRequest
from app.services.notification_service import NotificationService

logger = logging.getLogger("saveup.fraud")


class FraudService:
    def __init__(self, db: Session):
        self.db = db

    def check_velocity(self, user: User) -> None:
        """Too many requests in a day is blocked up front."""
        since = utc_now() - timedelta(days=1)
        count = self.db.execute(
            select(func.count()).select_from(WithdrawalRequest).where(
                WithdrawalRequest.user_id == user.id, WithdrawalRequest.requested_at >= since
            )
        ).scalar_one()
        if count >= settings.withdrawal_requests_per_day:
            raise RateLimitedError(
                "You have made several withdrawal requests today; please try again tomorrow",
                details={"limit": settings.withdrawal_requests_per_day, "window_hours": 24},
            )

    def review_new_request(self, request: WithdrawalRequest, contact: EmergencyContact) -> ReviewFlag | None:
        """Holds a request that uses a contact which only just became usable:
        the classic account-takeover shape is add contact, wait out the
        delay, withdraw straight away.
        """
        if contact.activates_at is None:
            return None
        usable_for = utc_now() - ensure_aware(contact.activates_at)
        if usable_for > timedelta(hours=settings.new_contact_review_hours):
            return None
        flag = ReviewFlag(
            user_id=request.user_id,
            withdrawal_request_id=request.id,
            kind="NEW_CONTACT_WITHDRAWAL",
            detail=f"Withdrawal of ₹{request.amount} using a contact that became usable {int(usable_for.total_seconds() // 3600)}h ago",
        )
        self.db.add(flag)
        self.db.commit()
        logger.warning("review flag %s: %s", flag.kind, flag.detail)
        NotificationService(self.db).notify(
            user_id=request.user_id,
            title="Withdrawal under review",
            message="As a routine safety check, your withdrawal will be released once it has been reviewed.",
            type_="WITHDRAWAL",
        )
        return flag

    def has_open_flag(self, withdrawal_request_id: UUID) -> bool:
        return (
            self.db.execute(
                select(func.count()).select_from(ReviewFlag).where(
                    ReviewFlag.withdrawal_request_id == withdrawal_request_id, ReviewFlag.status == "OPEN"
                )
            ).scalar_one()
            > 0
        )

    # ----------------------------------------------------------- admin queue
    def list_flags(self, status: str | None = "OPEN") -> list[ReviewFlag]:
        stmt = select(ReviewFlag).order_by(ReviewFlag.created_at.desc()).limit(500)
        if status:
            stmt = stmt.where(ReviewFlag.status == status)
        return list(self.db.execute(stmt).scalars())

    def resolve(self, flag_id: UUID, *, admin_id: UUID, decision: str, note: str) -> ReviewFlag:
        flag = self.db.get(ReviewFlag, flag_id)
        if flag is None:
            raise NotFoundError("Review flag not found")
        if flag.status != "OPEN":
            from app.core.exceptions import ConflictError

            raise ConflictError("This flag has already been resolved")
        flag.status = "CLEARED" if decision == "CLEARED" else "BLOCKED"
        flag.note = note[:500]
        flag.resolved_by = admin_id
        flag.resolved_at = utc_now()
        if flag.status == "BLOCKED" and flag.withdrawal_request_id:
            request = self.db.get(WithdrawalRequest, flag.withdrawal_request_id)
            if request is not None and request.status in ("PENDING", "APPROVED", "COOLDOWN"):
                request.status = "REJECTED"
                request.rejection_reason = "Declined after review"
        self.db.commit()
        self.db.refresh(flag)
        if flag.status == "BLOCKED":
            NotificationService(self.db).notify(
                user_id=flag.user_id,
                title="Withdrawal declined",
                message="Your withdrawal request was declined after review. Your money stays in your goal.",
                type_="WITHDRAWAL",
            )
        return flag
