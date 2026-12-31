from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.types import UTCDateTime


class KYCUpdateRequest(BaseModel):
    kyc_status: str

    @field_validator("kyc_status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        allowed = {"PENDING", "VERIFIED", "REJECTED"}
        value = value.upper()
        if value not in allowed:
            raise ValueError(f"kyc_status must be one of {sorted(allowed)}")
        return value


class AdminWithdrawalRejectRequest(BaseModel):
    """Admin override rejection -- no OTP required since the admin is
    already authenticated and RBAC-authorized, unlike the emergency
    contact's own reject call which must prove receipt of the OTP.
    """

    rejection_reason: str = Field(min_length=1, max_length=255)


class AdminUserResponse(BaseModel):
    id: UUID
    phone_number: str
    name: str
    email: str | None
    kyc_status: str
    role: str
    is_active: bool
    created_at: UTCDateTime
    total_saved: Decimal


class DashboardSummaryResponse(BaseModel):
    total_users: int
    active_users: int
    total_goals: int
    active_goals: int
    completed_goals: int
    total_saved_amount: Decimal
    total_withdrawn_amount: Decimal
    pending_kyc_count: int
    pending_withdrawal_count: int


class AchievementAdminRequest(BaseModel):
    code: str = Field(min_length=2, max_length=50, pattern=r"^[A-Z0-9_]+$")
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    metric: str = Field(pattern="^(TOTAL_SAVED|STREAK_DAYS|GOALS_COMPLETED|DEPOSIT_COUNT|ACCOUNT_AGE_DAYS)$")
    required_value: Decimal = Field(gt=0)


class AchievementAdminUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    required_value: Decimal | None = Field(default=None, gt=0)


class AchievementAdminResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    title: str
    description: str
    metric: str
    required_value: Decimal


class JobHealthResponse(BaseModel):
    job: str
    interval_seconds: int
    last_ok_at: UTCDateTime | None
    last_ok_items: int | None
    last_failed_at: UTCDateTime | None
    last_error: str | None
    lag_seconds: int | None
    is_late: bool


class ReconciliationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_date: date
    status: str
    psp_items: int
    matched: int
    exceptions_found: int
    error: str | None


class ReconciliationExceptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    provider_order_id: str | None
    provider_payment_id: str | None
    payment_order_id: UUID | None
    expected_amount: Decimal | None
    actual_amount: Decimal | None
    detail: str
    status: str
    note: str | None
    created_at: UTCDateTime


class ReviewFlagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    withdrawal_request_id: UUID | None
    kind: str
    detail: str
    status: str
    note: str | None
    created_at: UTCDateTime
