from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import ValidationAppError
from app.models.user_settings import UserSettings
from app.schemas.settings import SettingsUpdateRequest


class SettingsService:
    def __init__(self, db: Session):
        self.db = db

    def get(self, user_id: UUID) -> UserSettings:
        """The person's settings, created with defaults on first use."""
        settings_row = self.db.get(UserSettings, user_id)
        if settings_row is None:
            settings_row = UserSettings(
                user_id=user_id,
                timezone="Asia/Kolkata",
                language="en",
                theme="dark",
                notify_reminders=True,
                notify_goals=True,
                notify_payments=True,
                notify_achievements=True,
            )
            self.db.add(settings_row)
            self.db.commit()
            self.db.refresh(settings_row)
        return settings_row

    def timezone_for(self, user_id: UUID) -> str:
        row = self.db.get(UserSettings, user_id)
        return row.timezone if row is not None else "Asia/Kolkata"

    def update(self, user_id: UUID, payload: SettingsUpdateRequest) -> UserSettings:
        row = self.get(user_id)
        data = payload.model_dump(exclude_unset=True)
        start = data.get("quiet_hours_start", row.quiet_hours_start)
        end = data.get("quiet_hours_end", row.quiet_hours_end)
        if (start is None) != (end is None):
            raise ValidationAppError("quiet_hours_start and quiet_hours_end must be set together")
        for field, value in data.items():
            setattr(row, field, value)
        self.db.commit()
        self.db.refresh(row)
        return row
