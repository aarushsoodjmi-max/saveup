from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType


class ReviewFlag(Base):
    """A risk rule fired on something a human should look at before money moves."""

    __tablename__ = "review_flags"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("users.id"), index=True, nullable=False)
    withdrawal_request_id: Mapped[UUID | None] = mapped_column(UUIDType, ForeignKey("withdrawal_requests.id"), index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    detail: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(Enum("OPEN", "CLEARED", "BLOCKED", name="review_flag_status"), default="OPEN", nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(UUIDType, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
