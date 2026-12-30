"""Daily comparison of the payment provider's record against ours.

A payment is only "right" when three records agree: the provider says it was
captured, our ``payment_orders`` row is PAID (or parked/refunded), and the
ledger holds a deposit for the same amount. Anything else becomes an
exception that stays OPEN, and is logged at ERROR for alerting, until a
person resolves it with a note.
"""

import logging
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.core.time_utils import utc_now
from app.models.payment import PaymentAttempt, PaymentOrder
from app.models.reconciliation import ReconciliationException, ReconciliationRun
from app.models.transaction import Transaction
from app.services.payment_provider import PaymentProvider, SettlementItem
from app.services.payment_provider import payment_provider as default_provider

logger = logging.getLogger("saveup.reconciliation")

KINDS = (
    "MISSING_LOCAL",  # the provider took money for an order we do not know
    "MISSING_AT_PSP",  # we show a payment the provider does not
    "AMOUNT_MISMATCH",
    "STATUS_MISMATCH",  # captured at the provider, but our order is not paid/parked/refunded
    "CREDIT_MISSING",  # order is PAID but the ledger has no matching deposit
    "UNCREDITED_CAPTURE",  # raised by the payment flow itself
)


class ReconciliationService:
    def __init__(self, db: Session, provider: PaymentProvider = default_provider):
        self.db = db
        self.provider = provider

    def reconcile_day(self, day: date) -> ReconciliationRun:
        run = self.db.execute(select(ReconciliationRun).where(ReconciliationRun.business_date == day)).scalar_one_or_none()
        if run is None:
            run = ReconciliationRun(business_date=day, status="OK")
            self.db.add(run)
            self.db.flush()
        try:
            items = self.provider.settlement_report(day, db=self.db)
        except Exception as exc:
            logger.exception("could not fetch the settlement report for %s", day)
            run.status, run.error = "FAILED", f"{type(exc).__name__}: {exc}"[:2000]
            self.db.commit()
            return run

        found: list[tuple[str, SettlementItem | None, PaymentOrder | None, str, Decimal | None, Decimal | None]] = []
        matched = 0
        reported_orders: set[str] = set()
        for item in items:
            reported_orders.add(item.provider_order_id)
            order = self.db.execute(select(PaymentOrder).where(PaymentOrder.provider_order_id == item.provider_order_id)).scalar_one_or_none()
            problem = self._check_item(item, order)
            if problem is None:
                matched += 1
            else:
                found.append((problem[0], item, order, problem[1], problem[2], problem[3]))

        for order in self._our_captures(day):
            if order.provider_order_id not in reported_orders:
                found.append(
                    ("MISSING_AT_PSP", None, order, "We recorded a successful payment the provider has no record of", order.amount, None)
                )

        new_exceptions = 0
        for kind, found_item, order, detail, expected, actual in found:
            if self._raise(run, kind, found_item, order, detail, expected, actual):
                new_exceptions += 1

        run.psp_items = len(items)
        run.matched = matched
        run.exceptions_found = len(found)
        run.error = None
        run.status = "EXCEPTIONS" if found else "OK"
        self.db.commit()
        if new_exceptions:
            logger.error("RECONCILIATION %s: %s new exception(s), %s matched", day, new_exceptions, matched)
        return run

    # ------------------------------------------------------------------
    def _check_item(self, item: SettlementItem, order: PaymentOrder | None):
        if order is None:
            return ("MISSING_LOCAL", "The provider reports a payment for an order we do not have", None, item.amount)
        if item.amount != order.amount:
            return ("AMOUNT_MISMATCH", f"Provider says {item.amount}, our order is {order.amount}", order.amount, item.amount)
        if item.status == "REFUNDED":
            if order.status != "REFUNDED":
                return ("STATUS_MISMATCH", f"Refunded at the provider but our order is {order.status}", order.amount, item.amount)
            return None
        if order.status in ("NEEDS_REFUND", "REFUNDED"):
            return None  # captured and handled by the safety net
        if order.status != "PAID":
            return ("STATUS_MISMATCH", f"Captured at the provider but our order is {order.status}", order.amount, item.amount)
        credit = self.db.get(Transaction, order.transaction_id) if order.transaction_id else None
        if credit is None or credit.amount != order.amount or credit.transaction_type != "DEPOSIT":
            return ("CREDIT_MISSING", "The order is PAID but the ledger has no matching deposit", order.amount, credit.amount if credit else None)
        return None

    def _our_captures(self, day: date):
        start = datetime.combine(day, time.min, tzinfo=UTC)
        end = start + timedelta(days=1)
        rows = self.db.execute(
            select(PaymentOrder, PaymentAttempt)
            .join(PaymentAttempt, PaymentAttempt.payment_order_id == PaymentOrder.id)
            .where(PaymentAttempt.status == "SUCCESS", PaymentAttempt.created_at >= start, PaymentAttempt.created_at < end)
        ).all()
        seen: set[UUID] = set()
        for order, _attempt in rows:
            if order.id not in seen:
                seen.add(order.id)
                yield order

    def _raise(self, run, kind, item, order, detail, expected, actual) -> bool:
        subject = (item.provider_payment_id if item else None) or (order.provider_order_id if order else "?")
        fingerprint = f"{kind}:{subject}"[:200]
        if self.db.execute(select(ReconciliationException).where(ReconciliationException.fingerprint == fingerprint)).first():
            return False
        self.db.add(
            ReconciliationException(
                run_id=run.id,
                fingerprint=fingerprint,
                kind=kind,
                provider_order_id=item.provider_order_id if item else (order.provider_order_id if order else None),
                provider_payment_id=item.provider_payment_id if item else None,
                payment_order_id=order.id if order else None,
                expected_amount=expected,
                actual_amount=actual,
                detail=detail[:500],
            )
        )
        return True

    # ------------------------------------------------------------- operations
    def list_exceptions(self, status: str | None = None) -> list[ReconciliationException]:
        stmt = select(ReconciliationException).order_by(ReconciliationException.created_at.desc()).limit(500)
        if status:
            stmt = stmt.where(ReconciliationException.status == status)
        return list(self.db.execute(stmt).scalars())

    def list_runs(self, limit: int = 60) -> list[ReconciliationRun]:
        return list(self.db.execute(select(ReconciliationRun).order_by(ReconciliationRun.business_date.desc()).limit(limit)).scalars())

    def resolve(self, exception_id: UUID, *, admin_id: UUID, note: str) -> ReconciliationException:
        exception = self.db.get(ReconciliationException, exception_id)
        if exception is None:
            raise NotFoundError("Exception not found")
        if exception.status == "RESOLVED":
            raise ConflictError("Already resolved")
        exception.status = "RESOLVED"
        exception.note = note[:500]
        exception.resolved_by = admin_id
        exception.resolved_at = utc_now()
        self.db.commit()
        self.db.refresh(exception)
        return exception
