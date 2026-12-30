"""Payment order creation + idempotent, signature-verified webhook."""

from decimal import Decimal

from app.models.goal import Goal
from app.services.payment_provider import payment_provider


def _create_goal(db_session, user, target="500.00"):
    goal = Goal(
        user_id=user.id,
        title="Webhook Goal",
        category="General",
        target_amount=Decimal(target),
        lock_type="EASY",
        status="ACTIVE",
    )
    db_session.add(goal)
    db_session.commit()
    db_session.refresh(goal)
    return goal


def _sign(payload: dict) -> str:
    import json

    canonical = json.dumps(payload, sort_keys=True, default=str)
    return payment_provider.sign(canonical)


def test_create_payment_order(client, make_user, auth_headers, db_session):
    user = make_user()
    goal = _create_goal(db_session, user)

    response = client.post(
        "/api/v1/payments/create-order",
        json={"goal_id": str(goal.id), "amount": "100.00"},
        headers={**auth_headers(user), "Idempotency-Key": "create-order-test-key-1"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "CREATED"
    assert body["provider_order_id"].startswith("mock_order_")


def test_webhook_rejects_invalid_signature(client, make_user, db_session):
    user = make_user()
    goal = _create_goal(db_session, user)

    from app.services.payment_service import PaymentService

    order = PaymentService(db_session).create_order(
        user=user, goal_id=goal.id, amount=Decimal("50.00"), idempotency_key=None
    )

    response = client.post(
        "/api/v1/payments/webhook",
        json={
            "event": "payment.captured",
            "provider_order_id": order.provider_order_id,
            "provider_payment_id": "pay_fake",
            "signature": "not-a-real-signature",
            "status": "SUCCESS",
        },
    )
    assert response.status_code == 401


def test_webhook_success_moves_money_exactly_once_even_if_redelivered(client, make_user, db_session):
    from app.services.payment_service import PaymentService

    user = make_user()
    goal = _create_goal(db_session, user)

    order = PaymentService(db_session).create_order(
        user=user, goal_id=goal.id, amount=Decimal("75.00"), idempotency_key=None
    )

    webhook_body = {
        "event": "payment.captured",
        "provider_order_id": order.provider_order_id,
        "provider_payment_id": "pay_12345",
        "status": "SUCCESS",
    }
    webhook_body["signature"] = _sign(webhook_body)

    first = client.post("/api/v1/payments/webhook", json=webhook_body)
    assert first.status_code == 200
    assert first.json()["status"] == "SUCCESS"

    db_session.refresh(goal)
    assert goal.saved_amount == Decimal("75.00")

    # Simulate the gateway redelivering the exact same webhook.
    second = client.post("/api/v1/payments/webhook", json=webhook_body)
    assert second.status_code == 200

    db_session.refresh(goal)
    assert goal.saved_amount == Decimal("75.00")  # unchanged -- not double-applied


def test_webhook_failure_marks_order_failed_without_moving_money(client, make_user, db_session):
    from app.services.payment_service import PaymentService

    user = make_user()
    goal = _create_goal(db_session, user)
    order = PaymentService(db_session).create_order(
        user=user, goal_id=goal.id, amount=Decimal("20.00"), idempotency_key=None
    )

    webhook_body = {
        "event": "payment.failed",
        "provider_order_id": order.provider_order_id,
        "provider_payment_id": "pay_failed",
        "status": "FAILED",
    }
    webhook_body["signature"] = _sign(webhook_body)

    response = client.post("/api/v1/payments/webhook", json=webhook_body)
    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"

    db_session.refresh(goal)
    assert goal.saved_amount == Decimal("0.00")


def test_order_idempotency_key_is_not_shared_between_users(client, make_user, auth_headers):
    responses = []
    for user in (make_user(), make_user()):
        goal = client.post(
            "/api/v1/goals",
            headers=auth_headers(user),
            json={"title": "Trip", "category": "Travel", "target_amount": "500.00", "lock_type": "EASY"},
        ).json()
        responses.append(
            client.post(
                "/api/v1/payments/create-order",
                headers={**auth_headers(user), "Idempotency-Key": "shared-order-key"},
                json={"goal_id": goal["id"], "amount": "50.00"},
            )
        )

    assert [r.status_code for r in responses] == [201, 409]


def _order(client, user, goal, auth_headers, key="sandbox-order-key-0001"):
    response = client.post(
        "/api/v1/payments/create-order",
        json={"goal_id": str(goal.id), "amount": "75.00"},
        headers={**auth_headers(user), "Idempotency-Key": key},
    )
    assert response.status_code == 201
    return response.json()


def test_sandbox_complete_credits_the_goal_without_any_client_signature(
    client, make_user, auth_headers, db_session, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "payment_sandbox_enabled", True)
    user = make_user()
    goal = _create_goal(db_session, user)
    order = _order(client, user, goal, auth_headers)

    done = client.post(f"/api/v1/payments/orders/{order['id']}/sandbox-complete", headers=auth_headers(user))
    assert done.status_code == 200
    assert done.json()["status"] == "PAID"

    # Calling it again (a retry) must not credit twice.
    again = client.post(f"/api/v1/payments/orders/{order['id']}/sandbox-complete", headers=auth_headers(user))
    assert again.status_code == 200
    db_session.refresh(goal)
    assert goal.saved_amount == Decimal("75.00")


def test_sandbox_complete_is_off_by_default_and_only_for_your_own_orders(
    client, make_user, auth_headers, db_session, monkeypatch
):
    from app.core.config import settings

    user, other = make_user(), make_user()
    goal = _create_goal(db_session, user)
    order = _order(client, user, goal, auth_headers)
    url = f"/api/v1/payments/orders/{order['id']}/sandbox-complete"

    assert client.post(url, headers=auth_headers(user)).status_code == 404  # disabled

    monkeypatch.setattr(settings, "payment_sandbox_enabled", True)
    assert client.post(url, headers=auth_headers(other)).status_code == 404  # not their order
    assert client.post(url).status_code == 401  # not signed in


def test_a_non_ascii_signature_is_a_401_not_a_500(client):
    response = client.post(
        "/api/v1/payments/webhook",
        json={
            "event": "payment.captured",
            "provider_order_id": "mock_order_x",
            "provider_payment_id": "pay_1",
            "signature": "sïgnature-€",
            "status": "SUCCESS",
        },
    )
    assert response.status_code == 401
