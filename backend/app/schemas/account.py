from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.time_utils import ensure_aware
from app.schemas.auth import normalize_phone
from app.schemas.types import UTCDateTime


def _otp(value: str) -> str:
    value = value.strip()
    if not value.isdigit():
        raise ValueError("otp must be numeric")
    return value


class DeleteAccountRequest(BaseModel):
    otp: str

    _check = field_validator("otp")(_otp)


class DeletionStatus(BaseModel):
    deletion_requested_at: UTCDateTime | None
    deletion_scheduled_for: UTCDateTime | None

    @field_validator("deletion_requested_at", "deletion_scheduled_for", mode="after")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return ensure_aware(value) if value is not None else None


class PhoneChangeRequest(BaseModel):
    new_phone_number: str

    _check = field_validator("new_phone_number")(normalize_phone)


class PhoneChangeConfirm(BaseModel):
    new_phone_number: str
    old_otp: str
    new_otp: str

    _phone = field_validator("new_phone_number")(normalize_phone)
    _old = field_validator("old_otp")(_otp)
    _new = field_validator("new_otp")(_otp)


class PhoneChangeSent(BaseModel):
    message: str
    debug_old_otp: str | None = None
    debug_new_otp: str | None = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: str | None
    device_name: str | None
    ip_address: str | None
    created_at: UTCDateTime
    last_used_at: UTCDateTime | None
    expires_at: UTCDateTime

    @field_validator("created_at", "last_used_at", "expires_at", mode="after")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return ensure_aware(value) if value is not None else None


class DeviceUpsertRequest(BaseModel):
    device_name: str | None = Field(default=None, max_length=100)
    platform: str = Field(pattern="^(ANDROID|IOS|WEB)$")
    push_token: str | None = Field(default=None, max_length=512)


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    device_id: str
    device_name: str | None
    platform: str
    has_push_token: bool = False
    last_seen_at: UTCDateTime

    @field_validator("last_seen_at", mode="after")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_aware(value)
