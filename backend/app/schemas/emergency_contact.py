from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import normalize_phone
from app.schemas.types import UTCDateTime


class EmergencyContactCreateRequest(BaseModel):
    contact_name: str = Field(min_length=1, max_length=100)
    relationship_label: str = Field(min_length=1, max_length=50)
    phone_number: str

    @field_validator("phone_number")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        return normalize_phone(value)


class VerifyContactRequest(BaseModel):
    otp: str

    @field_validator("otp")
    @classmethod
    def _check_otp(cls, value: str) -> str:
        value = value.strip()
        if not value.isdigit():
            raise ValueError("otp must be numeric")
        return value


class EmergencyContactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    contact_name: str
    relationship_label: str
    phone_number: str
    is_verified: bool
    verified_at: UTCDateTime | None = None
    # Earliest moment this contact can be used for a withdrawal.
    activates_at: UTCDateTime | None = None
    # Verified AND past the activation delay.
    is_usable: bool = False
    created_at: UTCDateTime
    # Only on create / resend, and only outside production (see
    # settings.otp_debug_expose).
    debug_otp: str | None = None
