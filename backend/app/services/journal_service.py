"""Double-entry bookkeeping on top of the transaction ledger.

``transactions`` records what happened to a goal; the journal records where
the money *is*. Every posting is a debit and an equal credit, so the books
balance by construction and any drift (a goal balance that disagrees with
what the journal says we owe that user, a payment captured but never
credited) shows up as a number that is not zero.

Accounts
    PSP_RECEIVABLE (asset)   money held for us at the payment provider
    SUSPENSE (liability)     money received that belongs to no goal yet
    USER:<id> (liability)    what we owe that person (sum of their goals)
    FEES (income)            reserved for fees (none are charged yet)

Postings (the *same database transaction* as the ledger row they describe)
    deposit               DR PSP_RECEIVABLE   CR USER:<id>
    withdrawal / release  DR USER:<id>        CR PSP_RECEIVABLE
    refund of a deposit   DR USER:<id>        CR PSP_RECEIVABLE
    capture, not credited DR PSP_RECEIVABLE   CR SUSPENSE
    suspense refunded     DR SUSPENSE         CR PSP_RECEIVABLE

Entries are append-only: an ORM guard rejects any update or delete, and a
mistake is fixed with a new reversing entry.
"""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.journal import JournalEntry, JournalLine, LedgerAccount
from app.models.transaction import Transaction

PSP_RECEIVABLE = "PSP_RECEIVABLE"
SUSPENSE = "SUSPENSE"
FEES = "FEES"

ZERO = Decimal("0.00")


class JournalImmutableError(RuntimeError):
    pass


@event.listens_for(Session, "before_flush")
def _journal_is_append_only(session, flush_context, instances):
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, (JournalEntry, JournalLine)) and (obj in session.deleted or session.is_modified(obj)):
            raise JournalImmutableError("Journal entries are append-only; post a reversing entry instead")


@dataclass
class Line:
    account: LedgerAccount
    debit: Decimal = ZERO
    credit: Decimal = ZERO


class JournalService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------ accounts
    def account(self, code: str, name: str, account_type: str, user_id: UUID | None = None) -> LedgerAccount:
        existing = self.db.execute(select(LedgerAccount).where(LedgerAccount.code == code)).scalar_one_or_none()
        if existing is not None:
            return existing
        try:
            with self.db.begin_nested():
                account = LedgerAccount(code=code, name=name, account_type=account_type, user_id=user_id)
                self.db.add(account)
                self.db.flush()
            return account
        except IntegrityError:
            # Another request created it first. Under MySQL's REPEATABLE READ a plain
            # SELECT would still show our old snapshot (no such row); a locking
            # read sees the latest committed data.
            return self.db.execute(select(LedgerAccount).where(LedgerAccount.code == code).with_for_update()).scalar_one()

    def psp(self) -> LedgerAccount:
        return self.account(PSP_RECEIVABLE, "Held at payment provider", "ASSET")

    def suspense(self) -> LedgerAccount:
        return self.account(SUSPENSE, "Received, not yet attributable", "LIABILITY")

    def user_account(self, user_id: UUID) -> LedgerAccount:
        return self.account(f"USER:{user_id}", f"Owed to user {user_id}", "LIABILITY", user_id=user_id)

    # -------------------------------------------------------------- posting
    def post(
        self,
        *,
        kind: str,
        description: str,
        lines: list[Line],
        idempotency_key: str,
        reference_type: str | None = None,
        reference_id: UUID | None = None,
    ) -> JournalEntry:
        """Adds one balanced entry to the caller's transaction (no commit).
        Posting the same ``idempotency_key`` twice returns the first entry.
        """
        existing = self.db.execute(select(JournalEntry).where(JournalEntry.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing is not None:
            return existing
        debits = sum((line.debit for line in lines), ZERO)
        credits = sum((line.credit for line in lines), ZERO)
        if debits != credits or debits <= 0:
            raise ValueError(f"unbalanced journal entry: debits {debits} != credits {credits}")

        entry = JournalEntry(
            kind=kind, description=description[:255], reference_type=reference_type,
            reference_id=reference_id, idempotency_key=idempotency_key,
        )
        self.db.add(entry)
        self.db.flush()
        for line in lines:
            self.db.add(JournalLine(entry_id=entry.id, account_id=line.account.id, debit=line.debit, credit=line.credit))
        self.db.flush()
        return entry

    def _move(self, *, kind, description, debit_account, credit_account, amount, key, reference_type, reference_id):
        return self.post(
            kind=kind, description=description, idempotency_key=key,
            reference_type=reference_type, reference_id=reference_id,
            lines=[Line(debit_account, debit=amount), Line(credit_account, credit=amount)],
        )

    def post_deposit(self, transaction: Transaction) -> JournalEntry:
        return self._move(
            kind="DEPOSIT", description=f"Deposit {transaction.amount}",
            debit_account=self.psp(), credit_account=self.user_account(transaction.user_id),
            amount=transaction.amount, key=f"txn:{transaction.id}",
            reference_type="transaction", reference_id=transaction.id,
        )

    def post_withdrawal(self, transaction: Transaction) -> JournalEntry:
        return self._move(
            kind="WITHDRAWAL", description=f"Withdrawal {transaction.amount}",
            debit_account=self.user_account(transaction.user_id), credit_account=self.psp(),
            amount=transaction.amount, key=f"txn:{transaction.id}",
            reference_type="transaction", reference_id=transaction.id,
        )

    def post_refund(self, transaction: Transaction) -> JournalEntry:
        return self._move(
            kind="REFUND", description=f"Refund of a deposit {transaction.amount}",
            debit_account=self.user_account(transaction.user_id), credit_account=self.psp(),
            amount=transaction.amount, key=f"txn:{transaction.id}",
            reference_type="transaction", reference_id=transaction.id,
        )

    def post_uncredited_capture(self, order_id: UUID, amount: Decimal) -> JournalEntry:
        return self._move(
            kind="SUSPENSE_IN", description=f"Captured {amount}, could not be credited",
            debit_account=self.psp(), credit_account=self.suspense(), amount=amount,
            key=f"order-capture:{order_id}", reference_type="payment_order", reference_id=order_id,
        )

    def post_suspense_refunded(self, order_id: UUID, amount: Decimal) -> JournalEntry:
        return self._move(
            kind="SUSPENSE_OUT", description=f"Refunded {amount} from suspense",
            debit_account=self.suspense(), credit_account=self.psp(), amount=amount,
            key=f"order-refund:{order_id}", reference_type="payment_order", reference_id=order_id,
        )

    # --------------------------------------------------------------- reads
    def balance(self, account: LedgerAccount) -> Decimal:
        """Natural balance: debits - credits for assets, credits - debits for liabilities/income."""
        debit, credit = self.db.execute(
            select(func.coalesce(func.sum(JournalLine.debit), 0), func.coalesce(func.sum(JournalLine.credit), 0)).where(
                JournalLine.account_id == account.id
            )
        ).one()
        return (debit - credit) if account.account_type == "ASSET" else (credit - debit)

    def unbalanced_entries(self) -> list[UUID]:
        """Entries whose debits and credits differ. Must always be empty."""
        rows = self.db.execute(
            select(JournalLine.entry_id)
            .group_by(JournalLine.entry_id)
            .having(func.sum(JournalLine.debit) != func.sum(JournalLine.credit))
        ).scalars()
        return list(rows)
