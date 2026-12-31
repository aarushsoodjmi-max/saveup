from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.time_utils import ensure_aware
from app.schemas.types import UTCDateTime


class _ScheduleFields(BaseModel):
    @staticmethod
    def _check(frequency: str, day_of_week: int | None, day_of_month: int | None) -> None:
        if frequency == "WEEKLY":
            if day_of_week is None or not 0 <= day_of_week <= 6:
                raise ValueError("WEEKLY plans need day_of_week 0 (Monday) to 6 (Sunday)")
            if day_of_month is not None:
                raise ValueError("day_of_month is only for MONTHLY plans")
        elif frequency == "MONTHLY":
            if day_of_month is None or not 1 <= day_of_month <= 28:
                raise ValueError("MONTHLY plans need day_of_month 1 to 28")
            if day_of_week is not None:
                raise ValueError("day_of_week is only for WEEKLY plans")


class AutoSaveCreateRequest(_ScheduleFields):
    goal_id: UUID
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    frequency: str = Field(pattern="^(WEEKLY|MONTHLY)$")
    day_of_week: int | None = None
    day_of_month: int | None = None

    @model_validator(mode="after")
    def _schedule(self):
        self._check(self.frequency, self.day_of_week, self.day_of_month)
        return self


class AutoSaveUpdateRequest(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    frequency: str | None = Field(default=None, pattern="^(WEEKLY|MONTHLY)$")
    day_of_week: int | None = None
    day_of_month: int | None = None
    status: str | None = Field(default=None, pattern="^(ACTIVE|PAUSED)$")


class AutoSaveRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    scheduled_for: UTCDateTime
    status: str
    attempts: int
    failure_reason: str | None
    transaction_id: UUID | None
    created_at: UTCDateTime

    @field_validator("scheduled_for", "created_at", mode="after")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_aware(value)


class AutoSavePlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    goal_id: UUID
    amount: Decimal
    frequency: str
    day_of_week: int | None
    day_of_month: int | None
    status: str
    next_run_at: UTCDateTime
    retry_at: UTCDateTime | None
    failure_count: int
    pause_reason: str | None
    created_at: UTCDateTime
    @field_validator("next_run_at", "retry_at", "created_at", mode="after")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        # MySQL hands back naive datetimes; say explicitly that they are UTC.
        return ensure_aware(value) if value is not None else None

    # Filled in by the API: the next few occurrences and recent outcomes.
    upcoming: list[datetime] = []
    recent_runs: list[AutoSaveRunResponse] = []
