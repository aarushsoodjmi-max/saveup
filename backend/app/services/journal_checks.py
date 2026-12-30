"""Integrity checks and the one-off backfill for the journal."""

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.goal import Goal
from app.models.journal import JournalEntry, LedgerAccount
from app.models.transaction import Transaction
from app.services.journal_service import PSP_RECEIVABLE, SUSPENSE, JournalService

logger = logging.getLogger("saveup.journal")


def check_journal(db: Session) -> list[str]:
    """Returns a list of human-readable problems; empty means the books are sound.

    1. every entry balances;
    2. what the journal says we owe each user equals the sum of their goal balances;
    3. assets equal liabilities: PSP_RECEIVABLE == sum(user liabilities) + SUSPENSE.
    """
    journal = JournalService(db)
    problems = [f"unbalanced journal entry {entry_id}" for entry_id in journal.unbalanced_entries()]

    owed: dict[UUID | None, Decimal] = {
        account.user_id: journal.balance(account)
        for account in db.execute(select(LedgerAccount).where(LedgerAccount.code.like("USER:%"))).scalars()
    }
    held: dict[UUID | None, Decimal] = {
        user_id: total
        for user_id, total in db.execute(select(Goal.user_id, func.coalesce(func.sum(Goal.saved_amount), 0)).group_by(Goal.user_id)).all()
    }
    for user_id in set(owed) | {u for u, v in held.items() if v}:
        if owed.get(user_id, Decimal(0)) != held.get(user_id, Decimal(0)):
            problems.append(f"user {user_id}: journal owes {owed.get(user_id, 0)} but goals hold {held.get(user_id, 0)}")

    psp = db.execute(select(LedgerAccount).where(LedgerAccount.code == PSP_RECEIVABLE)).scalar_one_or_none()
    suspense = db.execute(select(LedgerAccount).where(LedgerAccount.code == SUSPENSE)).scalar_one_or_none()
    assets = journal.balance(psp) if psp else Decimal(0)
    liabilities = sum(owed.values(), Decimal(0)) + (journal.balance(suspense) if suspense else Decimal(0))
    if assets != liabilities:
        problems.append(f"assets {assets} != liabilities {liabilities}")
    for problem in problems:
        logger.error("JOURNAL CHECK FAILED: %s", problem)
    return problems


def backfill_journal(db: Session) -> int:
    """Posts journal entries for ledger rows that predate the journal
    (idempotent: each transaction posts at most once). Returns how many were posted.
    """
    journal = JournalService(db)
    posted = 0
    existing = set(db.execute(select(JournalEntry.reference_id).where(JournalEntry.reference_type == "transaction")).scalars())
    rows = db.execute(
        select(Transaction).where(Transaction.status.in_(("SUCCESS", "REVERSED"))).order_by(Transaction.created_at)
    ).scalars()
    for txn in rows:
        if txn.id in existing:
            continue
        if txn.transaction_type == "DEPOSIT":
            journal.post_deposit(txn)
        elif txn.transaction_type == "WITHDRAWAL":
            journal.post_withdrawal(txn)
        elif txn.transaction_type == "REFUND":
            journal.post_refund(txn)
        else:
            continue
        posted += 1
    db.commit()
    return posted
