"""Double-entry journal: every rupee is a debit and an equal credit between
named accounts, so the books must balance and any discrepancy is visible.

Entries and lines are **append-only** (see ``app.services.journal_service``):
a mistake is corrected with a new reversing entry, never an edit.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.uuid_type import UUIDType

MONEY = Numeric(14, 2)


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    # PSP_RECEIVABLE, SUSPENSE, FEES, or USER:<user id> for what we owe a person.
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # ASSET: money we hold or are owed; LIABILITY: money we owe users; INCOME: fees.
    account_type: Mapped[str] = mapped_column(Enum("ASSET", "LIABILITY", "INCOME", name="ledger_account_type"), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(UUIDType, ForeignKey("users.id"), index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reference_id: Mapped[UUID | None] = mapped_column(UUIDType, nullable=True, index=True)
    # One business event posts at most one entry.
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True, nullable=False)


class JournalLine(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0", name="ck_journal_lines_non_negative"),
        CheckConstraint("(debit = 0) <> (credit = 0)", name="ck_journal_lines_one_side"),
    )

    id: Mapped[UUID] = mapped_column(UUIDType, primary_key=True, default=uuid4)
    entry_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("journal_entries.id"), index=True, nullable=False)
    account_id: Mapped[UUID] = mapped_column(UUIDType, ForeignKey("ledger_accounts.id"), index=True, nullable=False)
    debit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
    credit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
