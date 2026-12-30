from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user, get_db, require_idempotency_key
from app.core.exceptions import NotFoundError
from app.models.user import User
from app.schemas.payment import (
    CreatePaymentOrderRequest,
    PaymentOrderResponse,
    PaymentWebhookPayload,
    VerifyPaymentRequest,
)
from app.services.payment_service import PaymentService

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post("/create-order", response_model=PaymentOrderResponse, status_code=201)
def create_payment_order(
    payload: CreatePaymentOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    idempotency_key: str = Depends(require_idempotency_key),
):
    return PaymentService(db).create_order(
        user=current_user,
        goal_id=payload.goal_id,
        amount=payload.amount,
        idempotency_key=idempotency_key,
    )


@router.post("/verify")
def verify_payment(
    payload: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deprecated for the sandbox flow (use ``sandbox-complete``); to be
    removed with Phase 4's real PSP integration (DEF-02).

    Client-side checkout-completion callback. Internally reuses the
    exact same signature-verified, idempotent code path as the webhook
    (:meth:`PaymentService.process_webhook`) so a deposit can never be
    double-applied regardless of whether it arrives via this endpoint,
    the webhook, or both (duplicate delivery is common with real
    gateways).
    """
    if not settings.payment_legacy_verify_enabled:
        # A client asserting that its own payment succeeded is not evidence (DEF-02).
        raise NotFoundError("Not found")
    service = PaymentService(db)
    order = service.get_order_for_user(payload.payment_order_id, current_user)
    webhook_payload = PaymentWebhookPayload(
        event="payment.captured",
        provider_order_id=order.provider_order_id,
        provider_payment_id=payload.provider_payment_id,
        signature=payload.signature,
        status="SUCCESS",
    )
    attempt = service.process_webhook(webhook_payload)
    return {"status": attempt.status, "payment_order_id": str(order.id)}


@router.post("/orders/{order_id}/sandbox-complete", response_model=PaymentOrderResponse)
def sandbox_complete_order(
    order_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Sandbox only (404 unless ``PAYMENT_SANDBOX_ENABLED``): asks the server
    to complete the caller's mock payment. Replaces the client-computed
    signature that ``/verify`` used to require.
    """
    return PaymentService(db).sandbox_complete(order_id, current_user)


@router.post("/webhook")
def payment_webhook(payload: PaymentWebhookPayload, db: Session = Depends(get_db)):
    """Called by the payment gateway itself -- deliberately unauthenticated
    (no user JWT available), trust is established entirely via
    ``payload.signature``.
    """
    attempt = PaymentService(db).process_webhook(payload)
    return {"status": attempt.status}


@router.get("/orders/{order_id}", response_model=PaymentOrderResponse)
def get_payment_order(
    order_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return PaymentService(db).get_order_for_user(order_id, current_user)
