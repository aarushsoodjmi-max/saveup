from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Date, DateTime, Enum, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType


class ReconciliationRun(Base):
    """One comparison of a day's PSP report against our own records."""

    __tablename__ = "reconciliation_runs"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    business_date: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(Enum("OK", "EXCEPTIONS", "FAILED", name="reconciliation_status"), nullable=False)
    psp_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    exceptions_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)


class ReconciliationException(Base):
    """A difference someone must look at. Stays OPEN until resolved with a note."""

    __tablename__ = "reconciliation_exceptions"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    run_id: Mapped[UUID | None] = mapped_column(UUIDType, ForeignKey("reconciliation_runs.id"), index=True, nullable=True)
    # Dedupes the same problem found again on a later run.
    fingerprint: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    provider_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payment_order_id: Mapped[UUID | None] = mapped_column(UUIDType, nullable=True)
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    actual_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    detail: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(Enum("OPEN", "RESOLVED", name="reconciliation_exception_status"), default="OPEN", nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(UUIDType, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
