from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType

MONEY = Numeric(12, 2)


class AutoSavePlan(Base):
    """A standing instruction to deposit ``amount`` into a goal on a schedule.

    In simulated-money mode the deposit goes straight into the ledger; with
    real money this becomes a mandate with the payment provider (Phase 4).
    """

    __tablename__ = "auto_save_plans"
    __table_args__ = (CheckConstraint("amount > 0", name="ck_auto_save_plans_amount_positive"),)

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    goal_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("goals.id", ondelete="CASCADE"), index=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    frequency: Mapped[str] = mapped_column(Enum("WEEKLY", "MONTHLY", name="auto_save_frequency"), nullable=False)
    # WEEKLY: 0 = Monday ... 6 = Sunday. MONTHLY: 1..28 (28 keeps every month valid).
    day_of_week: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    day_of_month: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    status: Mapped[str] = mapped_column(
        Enum("ACTIVE", "PAUSED", "CANCELLED", name="auto_save_status"), default="ACTIVE", nullable=False, index=True
    )
    # The occurrence that will run next, and (after a failure) when to retry it.
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pause_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC), nullable=False
    )


class AutoSaveRun(Base):
    __tablename__ = "auto_save_runs"
    __table_args__ = (UniqueConstraint("plan_id", "scheduled_for", name="uq_auto_save_runs_plan_scheduled"),)

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("auto_save_plans.id", ondelete="CASCADE"), index=True, nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("SUCCESS", "FAILED", "SKIPPED", "MISSED", name="auto_save_run_status"), nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    transaction_id: Mapped[UUID | None] = mapped_column(UUIDType, ForeignKey("transactions.id"), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
