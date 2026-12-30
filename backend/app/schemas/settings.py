from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.timezones import is_valid_timezone

LANGUAGES = {"en", "hi"}
THEMES = {"dark", "light", "system"}


class SettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timezone: str
    language: str
    theme: str
    notify_reminders: bool
    notify_goals: bool
    notify_payments: bool
    notify_achievements: bool
    # Minutes after local midnight (0-1439); both null means off.
    quiet_hours_start: int | None
    quiet_hours_end: int | None


class SettingsUpdateRequest(BaseModel):
    """PUT semantics for the fields sent; omitted fields are unchanged.
    Withdrawal and security alerts cannot be switched off.
    """

    timezone: str | None = None
    language: str | None = None
    theme: str | None = None
    notify_reminders: bool | None = None
    notify_goals: bool | None = None
    notify_payments: bool | None = None
    notify_achievements: bool | None = None
    quiet_hours_start: int | None = Field(default=None, ge=0, le=1439)
    quiet_hours_end: int | None = Field(default=None, ge=0, le=1439)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str | None) -> str | None:
        if value is not None and not is_valid_timezone(value):
            raise ValueError("unknown timezone; use an IANA name such as Asia/Kolkata")
        return value

    @field_validator("language")
    @classmethod
    def _lang(cls, value: str | None) -> str | None:
        if value is not None and value not in LANGUAGES:
            raise ValueError(f"language must be one of {sorted(LANGUAGES)}")
        return value

    @field_validator("theme")
    @classmethod
    def _theme(cls, value: str | None) -> str | None:
        if value is not None and value not in THEMES:
            raise ValueError(f"theme must be one of {sorted(THEMES)}")
        return value
