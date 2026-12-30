"""Deposit limits by KYC tier.

Verified people get higher caps. In simulated mode the caps are only a guard
rail; with real money they are a regulatory control, and the numbers here
would come from counsel. Limits apply to *new* deposits only: money a payment
provider has already captured is never refused (see PaymentService).
"""

from datetime import UTC, datetime, time
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError
from app.core.time_utils import utc_now
from app.core.timezones import get_zone
from app.models.transaction import Transaction
from app.models.user import User
from app.services.settings_service import SettingsService


class LimitService:
    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def tier(user: User) -> str:
        return "VERIFIED" if user.kyc_status == "VERIFIED" else "PENDING"

    def caps(self, user: User) -> tuple[Decimal, Decimal]:
        if self.tier(user) == "VERIFIED":
            return Decimal(settings.limit_single_deposit_verified), Decimal(settings.limit_monthly_deposit_verified)
        return Decimal(settings.limit_single_deposit_pending), Decimal(settings.limit_monthly_deposit_pending)

    def deposited_this_month(self, user: User) -> Decimal:
        zone = get_zone(SettingsService(self.db).timezone_for(user.id))
        local_now = utc_now().astimezone(zone)
        month_start = datetime.combine(local_now.date().replace(day=1), time.min, tzinfo=zone).astimezone(UTC)
        total = self.db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.user_id == user.id,
                Transaction.transaction_type == "DEPOSIT",
                Transaction.status == "SUCCESS",
                Transaction.created_at >= month_start,
            )
        ).scalar_one()
        return Decimal(total)

    def check_deposit(self, user: User, amount: Decimal) -> None:
        single, monthly = self.caps(user)
        tier = self.tier(user)
        if amount > single:
            raise ConflictError(
                f"A single deposit can be at most ₹{single:,.0f} at your verification level",
                error_code="LIMIT_EXCEEDED",
                details={"limit": "single_deposit", "max": str(single), "tier": tier},
            )
        used = self.deposited_this_month(user)
        if used + amount > monthly:
            raise ConflictError(
                f"This would take you over your monthly deposit limit of ₹{monthly:,.0f}",
                error_code="LIMIT_EXCEEDED",
                details={"limit": "monthly_deposit", "max": str(monthly), "used": str(used), "tier": tier},
            )
