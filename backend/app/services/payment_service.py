"""Deposit-via-payment-gateway workflow: create an order, then trust
only a signature-verified webhook to actually move money.

The webhook handler is the second-most safety-critical path in the
app after the ledger itself, so it follows the same rules: row-lock
first, one atomic commit, idempotent under duplicate delivery.
"""

import json
import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from app.core.time_utils import utc_now
from app.models.payment import PaymentAttempt, PaymentOrder
from app.models.payment_event import PaymentEvent
from app.models.reconciliation import ReconciliationException
from app.models.user import User
from app.repositories.goal_repository import GoalRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.user_repository import UserRepository
from app.schemas.payment import PaymentWebhookPayload
from app.services.journal_service import JournalService
from app.services.ledger_service import LedgerService
from app.services.limit_service import LimitService
from app.services.notification_service import NotificationService
from app.services.payment_provider import MockPaymentProvider, PaymentProvider
from app.services.payment_provider import payment_provider as default_provider
from app.services.post_deposit_service import PostDepositService

logger = logging.getLogger("saveup.payments")


def _canonical_payload(payload: PaymentWebhookPayload) -> str:
    """A stable, order-independent string to sign/verify -- excludes
    the signature field itself.
    """
    data = payload.model_dump(exclude={"signature"}, exclude_none=True)
    return json.dumps(data, sort_keys=True, default=str)


class PaymentService:
    def __init__(self, db: Session, provider: PaymentProvider = default_provider):
        self.db = db
        self.provider = provider
        self.payment_repo = PaymentRepository(db)
        self.goal_repo = GoalRepository(db)
        self.ledger_service = LedgerService(db)

    def create_order(
        self, *, user: User, goal_id: UUID, amount: Decimal, idempotency_key: str | None
    ) -> PaymentOrder:
        LimitService(self.db).check_deposit(user, amount)
        if idempotency_key:
            existing = self._replayed_order(idempotency_key, user.id, goal_id, amount)
            if existing is not None:
                return existing

        goal = self.goal_repo.get_for_user(goal_id, user.id)
        if goal is None:
            raise NotFoundError("Goal not found")
        if goal.status != "ACTIVE":
            raise ConflictError(f"Cannot create a payment order for a goal with status {goal.status}")

        provider_order_id = self.provider.create_order(
            amount=amount, currency="INR", receipt=f"goal:{goal_id}"
        )

        order = PaymentOrder(
            user_id=user.id,
            goal_id=goal_id,
            amount=amount,
            currency="INR",
            provider=self.provider.name,
            provider_order_id=provider_order_id,
            status="CREATED",
            idempotency_key=idempotency_key,
        )
        try:
            self.payment_repo.create_order(order)
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            if idempotency_key:
                existing = self._replayed_order(idempotency_key, user.id, goal_id, amount)
                if existing is not None:
                    return existing
            raise ConflictError("A payment order for this request already exists") from None

        self.db.refresh(order)
        return order

    def _replayed_order(
        self, idempotency_key: str, user_id: UUID, goal_id: UUID, amount: Decimal
    ) -> PaymentOrder | None:
        order = self.payment_repo.get_order_by_idempotency_key(idempotency_key)
        if order is not None and (order.user_id, order.goal_id, order.amount) != (user_id, goal_id, amount):
            raise ConflictError("This idempotency key was already used for a different request")
        return order

    def get_order_for_user(self, order_id: UUID, user: User) -> PaymentOrder:
        order = self.payment_repo.get_order(order_id)
        if order is None or order.user_id != user.id:
            raise NotFoundError("Payment order not found")
        return order

    # ------------------------------------------------------------------
    def sandbox_complete(self, order_id: UUID, user: User) -> PaymentOrder:
        """Local/staging stand-in for the gateway: the *server* signs and
        delivers the "payment captured" event for the caller's own order.

        The client never produces a signature (DEF-01); it just asks, while
        authenticated, for its order to be completed. Disabled unless
        ``PAYMENT_SANDBOX_ENABLED`` is on, and the API refuses to boot in
        production with it on. Goes through ``process_webhook`` so the
        ledger path is identical to a real payment and equally idempotent.
        """
        if not settings.payment_sandbox_enabled or not isinstance(self.provider, MockPaymentProvider):
            raise NotFoundError("Not found")
        order = self.get_order_for_user(order_id, user)
        if order.status == "PAID":
            return order

        payload = PaymentWebhookPayload(
            event="payment.captured",
            provider_order_id=order.provider_order_id,
            provider_payment_id=f"mock_pay_{order.id.hex[:20]}",
            signature="",
            status="SUCCESS",
        )
        payload.signature = self.provider.sign(_canonical_payload(payload))
        self.process_webhook(payload)
        self.db.refresh(order)
        return order

    # ------------------------------------------------------------------
    def process_webhook(self, payload: PaymentWebhookPayload) -> PaymentAttempt:
        """The only place a payment becomes money in the ledger.

        - the signature must verify (the provider is the authority, never the client);
        - a provider ``event_id`` is processed at most once (replay protection);
        - ``amount``/``currency``, when the provider sends them, must match our order;
        - a capture that cannot be credited is *never* dropped: the order goes to
          NEEDS_REFUND, the money is parked in suspense, and a job refunds it (DEF-05).
        """
        canonical = _canonical_payload(payload)
        if not self.provider.verify_signature(payload=canonical, signature=payload.signature):
            raise UnauthorizedError("Invalid webhook signature")

        order = self.payment_repo.get_order_by_provider_id_locked(payload.provider_order_id)
        if order is None:
            raise NotFoundError("Payment order not found for provider_order_id")

        def log_attempt(status: str, reason: str | None = None) -> PaymentAttempt:
            attempt = PaymentAttempt(
                payment_order_id=order.id,
                provider_payment_id=payload.provider_payment_id,
                status=status,
                signature=payload.signature,
                signature_valid=True,
                failure_reason=reason,
                raw_payload=canonical,
            )
            self.payment_repo.create_attempt(attempt)
            return attempt

        # Replay protection: an event id we have seen is acknowledged, not re-applied.
        if payload.event_id:
            try:
                with self.db.begin_nested():
                    self.db.add(PaymentEvent(provider=self.provider.name, event_id=payload.event_id))
                    self.db.flush()
            except IntegrityError:
                attempt = log_attempt("SUCCESS" if order.status in ("PAID", "NEEDS_REFUND", "REFUNDED") else "FAILED", "Replayed event")
                self.db.commit()
                self.db.refresh(attempt)
                return attempt

        # Already settled one way or another: just record the redelivery.
        if order.status in ("PAID", "NEEDS_REFUND", "REFUNDED"):
            attempt = log_attempt("SUCCESS")
            self.db.commit()
            self.db.refresh(attempt)
            return attempt

        if payload.status.upper() != "SUCCESS":
            if order.status in ("FAILED", "EXPIRED"):
                attempt = log_attempt("FAILED", f"Provider reported status={payload.status}")
            else:
                attempt = log_attempt("FAILED", f"Provider reported status={payload.status}")
                order.status = "FAILED"
            self.db.commit()
            self.db.refresh(attempt)
            return attempt

        # --- A capture: money has reached us. From here it must never vanish. ---
        mismatch = None
        if payload.amount is not None and payload.amount != order.amount:
            mismatch = f"Captured {payload.amount} but the order was for {order.amount}"
        elif payload.currency is not None and payload.currency != order.currency:
            mismatch = f"Captured in {payload.currency} but the order was in {order.currency}"
        if mismatch is not None:
            return self._park_capture(order, payload, canonical, mismatch, actual_amount=payload.amount)

        idempotency_key = f"payment_order:{order.id}"
        try:
            with self.db.begin_nested():
                goal = self.goal_repo.get_locked(order.goal_id)
                if goal is None:
                    raise NotFoundError("Goal not found for this payment order")
                transaction = self.ledger_service.apply_deposit_locked(
                    goal=goal,
                    user_id=order.user_id,
                    amount=order.amount,
                    reference_type="payment_order",
                    reference_id=order.id,
                    idempotency_key=idempotency_key,
                    metadata={"provider_payment_id": payload.provider_payment_id},
                )
        except (ConflictError, NotFoundError) as exc:
            return self._park_capture(order, payload, canonical, f"Could not be credited: {exc.message}")

        attempt = log_attempt("SUCCESS")
        order.status = "PAID"
        order.transaction_id = transaction.id
        order.captured_payment_id = payload.provider_payment_id

        try:
            self.db.commit()
        except IntegrityError:
            # Extremely narrow race: a concurrent delivery already inserted a
            # transaction with this idempotency_key between our check and our
            # commit. Roll back this attempt's write and let the committed one stand.
            self.db.rollback()
            logger.warning("Duplicate webhook delivery detected for order %s", order.id)
            existing = self.ledger_service.transaction_repo.get_by_idempotency_key(idempotency_key)
            reloaded = self.payment_repo.get_order(order.id)
            if existing is not None and reloaded is not None and reloaded.status != "PAID":
                reloaded.status = "PAID"
                reloaded.transaction_id = existing.id
                self.db.commit()
            attempt = PaymentAttempt(
                payment_order_id=reloaded.id if reloaded else None,
                provider_payment_id=payload.provider_payment_id,
                status="SUCCESS",
                signature=payload.signature,
                signature_valid=True,
                raw_payload=canonical,
            )
            self.payment_repo.create_attempt(attempt)
            self.db.commit()
            self.db.refresh(attempt)
            return attempt

        self.db.refresh(attempt)

        # --- Best-effort follow-ups (each commits/rolls back on its own) ---
        user = UserRepository(self.db).get_by_id(order.user_id)
        credited_goal = self.goal_repo.get_by_id(order.goal_id)
        if user is not None and credited_goal is not None:
            PostDepositService(self.db).run(user_id=order.user_id, goal=credited_goal, amount=order.amount)

        return attempt

    # ------------------------------------------------------------------
    def _park_capture(
        self,
        order: PaymentOrder,
        payload: PaymentWebhookPayload,
        canonical: str,
        reason: str,
        *,
        actual_amount: Decimal | None = None,
    ) -> PaymentAttempt:
        """Money was captured but cannot go to the goal. Park it in suspense,
        flag it for operations, and queue the refund. The person is told.
        """
        attempt = PaymentAttempt(
            payment_order_id=order.id,
            provider_payment_id=payload.provider_payment_id,
            status="SUCCESS",
            signature=payload.signature,
            signature_valid=True,
            failure_reason=reason[:255],
            raw_payload=canonical,
        )
        self.payment_repo.create_attempt(attempt)
        order.status = "NEEDS_REFUND"
        order.captured_payment_id = payload.provider_payment_id
        captured = actual_amount if actual_amount is not None else order.amount
        JournalService(self.db).post_uncredited_capture(order.id, captured)
        fingerprint = f"UNCREDITED_CAPTURE:{order.id}"
        if self.db.execute(select(ReconciliationException).where(ReconciliationException.fingerprint == fingerprint)).first() is None:
            self.db.add(
                ReconciliationException(
                    fingerprint=fingerprint,
                    kind="UNCREDITED_CAPTURE",
                    provider_order_id=order.provider_order_id,
                    provider_payment_id=payload.provider_payment_id,
                    payment_order_id=order.id,
                    expected_amount=order.amount,
                    actual_amount=captured,
                    detail=reason[:500],
                )
            )
        self.db.commit()
        self.db.refresh(attempt)
        logger.error("payment captured but not credited order=%s reason=%s", order.id, reason)
        NotificationService(self.db).notify(
            user_id=order.user_id,
            title="Payment will be refunded",
            message=f"We received ₹{captured} but could not add it to your goal ({reason}). It will be refunded.",
            type_="PAYMENT",
        )
        return attempt

    def refund_uncredited(self, order_id: UUID) -> bool:
        """Gives back a parked capture. Idempotent; safe to retry after a
        provider error (the order simply stays NEEDS_REFUND).
        """
        order = self.payment_repo.get_order_locked(order_id)
        if order is None or order.status != "NEEDS_REFUND" or not order.captured_payment_id:
            self.db.rollback()
            return False
        try:
            refund_id = self.provider.refund(
                provider_payment_id=order.captured_payment_id, amount=order.amount, idempotency_key=f"refund:{order.id}"
            )
        except Exception:
            self.db.rollback()
            logger.exception("refund failed for order %s; will retry", order_id)
            return False
        order.status = "REFUNDED"
        order.refund_id = refund_id
        JournalService(self.db).post_suspense_refunded(order.id, order.amount)
        exception = self.db.execute(
            select(ReconciliationException).where(ReconciliationException.fingerprint == f"UNCREDITED_CAPTURE:{order.id}")
        ).scalar_one_or_none()
        if exception is not None and exception.status == "OPEN":
            exception.status = "RESOLVED"
            exception.note = f"Refunded automatically ({refund_id})"
            exception.resolved_at = utc_now()
        self.db.commit()
        NotificationService(self.db).notify(
            user_id=order.user_id,
            title="Payment refunded",
            message=f"₹{order.amount} was refunded to your payment method.",
            type_="PAYMENT",
        )
        return True
