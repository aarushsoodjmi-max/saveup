from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, String, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.time_utils import utc_now
from app.core.uuid_type import UUIDType


class AdminAuditLog(Base):
    """One row per state-changing admin action. Append-only."""

    __tablename__ = "admin_audit_log"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    actor_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("users.id"), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    target: Mapped[str] = mapped_column(String(80), nullable=False)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    request_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)


class AdminApproval(Base):
    """A sensitive action waiting for a second admin."""

    __tablename__ = "admin_approvals"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[UUID] = mapped_column(UUIDType, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    requested_by: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("users.id"), nullable=False)
    decided_by: Mapped[UUID | None] = mapped_column(UUIDType, ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(12), default="PENDING", index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


def _refuse_change(*_):
    raise RuntimeError("The admin audit log is append-only")


event.listen(AdminAuditLog, "before_update", _refuse_change)
event.listen(AdminAuditLog, "before_delete", _refuse_change)
