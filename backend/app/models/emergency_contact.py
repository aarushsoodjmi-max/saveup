from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.time_utils import ensure_aware, utc_now
from app.core.uuid_type import UUIDType


class EmergencyContact(Base):
    __tablename__ = "emergency_contacts"
    __table_args__ = (UniqueConstraint("user_id", "phone_number", name="uq_emergency_contacts_user_phone"),)

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)

    user_id: Mapped[UUID] = mapped_column(
        UUIDType,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    contact_name: Mapped[str] = mapped_column(String(100), nullable=False)

    relationship_label: Mapped[str] = mapped_column(String(50), nullable=False)

    phone_number: Mapped[str] = mapped_column(String(16), nullable=False)

    # True only after the contact proved control of the number by entering
    # an OTP sent to it.
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Not usable for a withdrawal before this moment (activation delay).
    activates_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    @property
    def is_usable(self) -> bool:
        """Verified and past its activation delay."""
        if not self.is_verified or self.activates_at is None:
            return False
        return ensure_aware(self.activates_at) <= utc_now()
