from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    language: Mapped[str] = mapped_column(String(8), default="en", nullable=False)
    theme: Mapped[str] = mapped_column(String(10), default="dark", nullable=False)
    # Per-type push/in-app toggles. Security and withdrawal alerts are never optional.
    notify_reminders: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_goals: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_payments: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_achievements: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Quiet hours as minutes after local midnight; both null = off. May wrap midnight.
    quiet_hours_start: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    quiet_hours_end: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC), nullable=False
    )
