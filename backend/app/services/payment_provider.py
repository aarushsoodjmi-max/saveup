"""Payment gateway abstraction (mock).

Mirrors the shape of a real gateway integration (Razorpay/Stripe-style):
create an order server-side, hand the client an order id to complete
checkout with, then trust only a signature-verified webhook (or a
verify-call whose signature checks out) to actually move money.

Swapping to a real provider means writing a new class that implements
:class:`PaymentProvider` and pointing ``payment_provider`` at it --
``PaymentService`` never touches gateway specifics directly.
"""

import hashlib
import hmac
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.payment import PaymentAttempt, PaymentOrder


@dataclass(frozen=True)
class SettlementItem:
    """One line of the provider's own record of what happened on a day."""

    provider_order_id: str
    provider_payment_id: str
    amount: Decimal
    currency: str
    status: str  # CAPTURED | REFUNDED
    occurred_at: datetime


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    def create_order(self, *, amount: Decimal, currency: str, receipt: str) -> str:
        """Returns a provider-side order id."""

    @abstractmethod
    def verify_signature(self, *, payload: str, signature: str) -> bool:
        """Verifies a webhook/callback signature against a raw payload string."""

    @abstractmethod
    def refund(self, *, provider_payment_id: str, amount: Decimal, idempotency_key: str) -> str:
        """Gives a captured payment back. Must be idempotent on ``idempotency_key``;
        returns the provider's refund id.
        """

    @abstractmethod
    def settlement_report(self, day: date, *, db: Session | None = None) -> list[SettlementItem]:
        """The provider's own record of captures and refunds on ``day`` (UTC),
        used for reconciliation. A real provider calls its settlement API and
        ignores ``db``.
        """


class MockPaymentProvider(PaymentProvider):
    name = "mock"

    def __init__(self, secret: str):
        self._secret = secret

    def create_order(self, *, amount: Decimal, currency: str, receipt: str) -> str:
        return f"mock_order_{uuid4().hex[:20]}"

    def refund(self, *, provider_payment_id: str, amount: Decimal, idempotency_key: str) -> str:
        # Deterministic, so a retried refund returns the same id (idempotent).
        return "mock_refund_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:20]

    def settlement_report(self, day: date, *, db: Session | None = None) -> list[SettlementItem]:
        """Stands in for the gateway's settlement file. The mock "gateway" has no
        storage of its own, so its record is the payment attempts it reported
        and the refunds we asked it for. A real provider replaces this wholesale.
        """
        if db is None:
            raise ValueError("the mock provider reads its records from the database")
        start = datetime.combine(day, time.min, tzinfo=UTC)
        end = start + timedelta(days=1)
        items: list[SettlementItem] = []
        captured = db.execute(
            select(PaymentAttempt, PaymentOrder)
            .join(PaymentOrder, PaymentOrder.id == PaymentAttempt.payment_order_id)
            .where(PaymentAttempt.status == "SUCCESS", PaymentAttempt.created_at >= start, PaymentAttempt.created_at < end)
        ).all()
        seen: set[str] = set()
        for attempt, order in captured:
            key = attempt.provider_payment_id or order.provider_order_id
            if key in seen:  # a redelivered webhook is the same capture
                continue
            seen.add(key)
            items.append(SettlementItem(order.provider_order_id, key, order.amount, order.currency, "CAPTURED", attempt.created_at))
        refunded = db.execute(
            select(PaymentOrder).where(PaymentOrder.status == "REFUNDED", PaymentOrder.updated_at >= start, PaymentOrder.updated_at < end)
        ).scalars()
        for order in refunded:
            items.append(
                SettlementItem(order.provider_order_id, order.refund_id or "", order.amount, order.currency, "REFUNDED", order.updated_at)
            )
        return items

    def sign(self, payload: str) -> str:
        """Only the mock provider needs to *generate* signatures --
        it stands in for the gateway on both sides of the wire during
        local testing. A real provider signs on its own servers.
        """
        return hmac.new(self._secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def verify_signature(self, *, payload: str, signature: str) -> bool:
        # compare_digest raises TypeError on non-ASCII str, so compare bytes.
        expected = self.sign(payload).encode("utf-8")
        return hmac.compare_digest(expected, signature.encode("utf-8", errors="replace"))


payment_provider: PaymentProvider = MockPaymentProvider(secret=settings.payment_webhook_secret)
