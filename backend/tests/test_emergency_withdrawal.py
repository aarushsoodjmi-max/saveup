"""Emergency withdrawal state machine for MEDIUM/HARD lock goals, and the
hardening around it: approval-code limits (DEF-03), the hosted approval
link (DEF-27) and the generic-error rule for bad links.
"""

import time
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.approval_links import make_approval_token, parse_approval_token
from app.core.config import settings
from app.core.time_utils import utc_now
from app.models.goal import Goal
from app.models.notification import Notification
from app.models.withdrawal_request import WithdrawalRequest
from app.services.ledger_service import LedgerService

PUBLIC = "/api/v1/public/approvals"


def _make_funded_goal(db_session, user, *, lock_type="MEDIUM", saved="500.00"):
    goal = Goal(
        user_id=user.id,
        title="Emergency Fund",
        category="Safety",
        target_amount=Decimal("1000.00"),
        lock_type=lock_type,
        status="ACTIVE",
    )
    db_session.add(goal)
    db_session.commit()
    db_session.refresh(goal)
    LedgerService(db_session).deposit(user=user, goal_id=goal.id, amount=Decimal(saved))
    db_session.refresh(goal)
    return goal


@pytest.fixture()
def start_request(client, auth_headers, idem, make_contact, db_session):
    """Creates a PENDING request and returns (headers, body, token, otp)."""

    def _start(user, goal, *, amount="100.00", reason="MEDICAL"):
        contact = make_contact(user)
        headers = auth_headers(user)
        response = client.post(
            "/api/v1/withdrawals",
            json={
                "goal_id": str(goal.id),
                "emergency_contact_id": str(contact.id),
                "amount": amount,
                "reason": reason,
            },
            headers=idem(headers),
        )
        assert response.status_code == 201, response.text
        body = response.json()
        return headers, body, make_approval_token(UUID(body["id"])), body["debug_otp"]

    return _start


def test_easy_lock_goal_cannot_use_emergency_workflow(client, make_user, auth_headers, idem, make_contact, db_session):
    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="EASY")
    contact = make_contact(user)

    response = client.post(
        "/api/v1/withdrawals",
        json={
            "goal_id": str(goal.id),
            "emergency_contact_id": str(contact.id),
            "amount": "50.00",
            "reason": "OTHER",
        },
        headers=idem(auth_headers(user)),
    )
    assert response.status_code == 409


def test_full_medium_lock_withdrawal_flow(client, make_user, db_session, start_request, idem, monkeypatch):
    from app.core import enums as enums_module

    # Shrink the cooldown so the test doesn't need to sleep for real hours.
    monkeypatch.setitem(enums_module.LOCK_TYPE_COOLDOWN_HOURS, "MEDIUM", 1 / 36000)

    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="MEDIUM", saved="200.00")
    headers, body, token, otp = start_request(user, goal)
    assert body["status"] == "PENDING"

    summary = client.get(f"{PUBLIC}/{token}")
    assert summary.status_code == 200
    assert Decimal(summary.json()["amount"]) == Decimal("100.00")
    assert summary.json()["requester_name"] == "Test User"
    assert "user_id" not in summary.json() and "goal_id" not in summary.json()

    approve = client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp})
    assert approve.status_code == 200
    assert approve.json()["status"] == "COOLDOWN"

    time.sleep(1)  # comfortably past the ~0.1s patched cooldown

    complete = client.post(f"/api/v1/withdrawals/{body['id']}/complete", headers=idem(headers))
    assert complete.status_code == 200
    assert complete.json()["status"] == "COMPLETED"

    db_session.refresh(goal)
    assert goal.saved_amount == Decimal("100.00")  # 200 - 100


def test_contact_can_reject_through_the_link(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, body, token, otp = start_request(user, goal)

    response = client.post(f"{PUBLIC}/{token}/reject", json={"otp": otp, "rejection_reason": "Not an emergency"})
    assert response.status_code == 200
    assert response.json()["status"] == "REJECTED"


def test_an_approval_link_works_only_once(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, _, token, otp = start_request(user, goal)

    assert client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp}).status_code == 200
    again = client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp})
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "APPROVAL_LINK_INVALID"


def test_withdrawal_wrong_otp_is_rejected(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="HARD", saved="300.00")
    _, _, token, _ = start_request(user, goal, reason="FAMILY")

    response = client.post(f"{PUBLIC}/{token}/approve", json={"otp": "000000"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_OTP"


def test_completing_before_cooldown_ends_is_rejected(client, make_user, db_session, start_request, idem):
    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="HARD", saved="300.00")
    headers, body, token, otp = start_request(user, goal, reason="FAMILY")

    approve = client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp})
    assert approve.json()["status"] == "COOLDOWN"  # HARD lock -> 72h cooldown, unpatched

    complete = client.post(f"/api/v1/withdrawals/{body['id']}/complete", headers=idem(headers))
    assert complete.status_code == 409


def test_hard_lock_withdrawal_not_cancellable_after_approval(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="HARD", saved="300.00")
    headers, body, token, otp = start_request(user, goal, amount="50.00", reason="OTHER")

    client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp})

    cancel = client.post(f"/api/v1/withdrawals/{body['id']}/cancel", headers=headers)
    assert cancel.status_code == 409


def test_pending_withdrawal_is_cancellable(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, lock_type="MEDIUM", saved="300.00")
    headers, body, _, _ = start_request(user, goal, amount="50.00", reason="OTHER")

    cancel = client.post(f"/api/v1/withdrawals/{body['id']}/cancel", headers=headers)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "CANCELLED"


def test_the_old_id_based_approve_endpoints_are_gone(client, make_user, db_session, start_request):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, body, _, otp = start_request(user, goal)

    for action in ("approve", "reject"):
        response = client.post(f"/api/v1/withdrawals/{body['id']}/{action}", json={"otp": otp})
        assert response.status_code in (404, 405)


# --- DEF-03: approval-code limits -------------------------------------------------------


def test_resending_never_resets_the_failure_count_and_the_request_locks(
    client, make_user, db_session, start_request, auth_headers, idem, monkeypatch
):
    monkeypatch.setattr(settings, "withdrawal_otp_resend_cooldown_seconds", 0)
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    headers, body, token, _ = start_request(user, goal)

    for _ in range(3):
        assert client.post(f"{PUBLIC}/{token}/approve", json={"otp": "000000"}).status_code == 400

    # A resend must not hand out fresh guesses.
    resend = client.post(f"/api/v1/withdrawals/{body['id']}/resend-otp", headers=headers)
    assert resend.status_code == 200
    fresh_otp = resend.json()["debug_otp"]

    assert client.post(f"{PUBLIC}/{token}/approve", json={"otp": "000000"}).status_code == 400
    locking = client.post(f"{PUBLIC}/{token}/approve", json={"otp": "000000"})
    assert locking.status_code == 409
    assert locking.json()["error"]["code"] == "APPROVAL_LOCKED"

    # Locked for good: even the right code no longer works, and no more codes are issued.
    assert client.post(f"{PUBLIC}/{token}/approve", json={"otp": fresh_otp}).status_code == 409
    assert client.post(f"/api/v1/withdrawals/{body['id']}/resend-otp", headers=headers).status_code == 409
    assert client.post(f"{PUBLIC}/{token}/resend-code").status_code == 409

    db_session.expire_all()
    request = db_session.get(WithdrawalRequest, UUID(body["id"]))
    assert request.status == "PENDING" and request.locked_at is not None

    # The owner is told, and can still cancel.
    titles = [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]
    assert "Withdrawal request locked" in titles
    assert client.post(f"/api/v1/withdrawals/{body['id']}/cancel", headers=headers).status_code == 200


def test_resends_are_capped_and_have_a_cooldown(client, make_user, db_session, start_request, monkeypatch):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    headers, body, token, _ = start_request(user, goal)

    too_soon = client.post(f"/api/v1/withdrawals/{body['id']}/resend-otp", headers=headers)
    assert too_soon.status_code == 429
    assert too_soon.json()["error"]["details"]["retry_after_seconds"] > 0

    monkeypatch.setattr(settings, "withdrawal_otp_resend_cooldown_seconds", 0)
    for _ in range(settings.withdrawal_otp_max_resends):
        assert client.post(f"/api/v1/withdrawals/{body['id']}/resend-otp", headers=headers).status_code == 200
    capped = client.post(f"/api/v1/withdrawals/{body['id']}/resend-otp", headers=headers)
    assert capped.status_code == 409
    assert capped.json()["error"]["code"] == "RESEND_LIMIT_REACHED"
    # The contact-side resend shares the same budget.
    assert client.post(f"{PUBLIC}/{token}/resend-code").status_code == 409


def test_the_contact_can_ask_for_a_new_code_themselves(client, make_user, db_session, start_request, monkeypatch):
    monkeypatch.setattr(settings, "withdrawal_otp_resend_cooldown_seconds", 0)
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, _, token, first_otp = start_request(user, goal)

    resend = client.post(f"{PUBLIC}/{token}/resend-code")
    assert resend.status_code == 200
    new_otp = resend.json()["debug_otp"]
    assert client.post(f"{PUBLIC}/{token}/approve", json={"otp": new_otp}).status_code == 200


def test_every_kind_of_bad_link_gets_the_same_error(client, make_user, db_session, start_request):
    import uuid

    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, body, token, otp = start_request(user, goal)

    expired_user = make_user(phone_number="+15559990001")
    expired_goal = _make_funded_goal(db_session, expired_user, saved="300.00")
    _, expired_body, expired_token, _ = start_request(expired_user, expired_goal)
    request = db_session.get(WithdrawalRequest, uuid.UUID(expired_body["id"]))
    request.requested_at = utc_now() - timedelta(hours=settings.approval_link_ttl_hours + 1)
    db_session.commit()

    decided = client.post(f"{PUBLIC}/{token}/approve", json={"otp": otp})
    assert decided.status_code == 200  # now the first link is spent

    bad_links = {
        "garbage": "not-a-token",
        "forged signature": token.split(".")[0] + ".AAAAAAAAAAAAAAAAAAAAAA",
        "unknown request id": make_approval_token(uuid.uuid4()),
        "already decided": token,
        "expired": expired_token,
    }
    errors = {}
    for name, link in bad_links.items():
        response = client.post(f"{PUBLIC}/{link}/approve", json={"otp": "123456"})
        errors[name] = (response.status_code, response.json()["error"]["code"], response.json()["error"]["message"])
        get_response = client.get(f"{PUBLIC}/{link}")
        assert (get_response.status_code, get_response.json()["error"]["code"]) == errors[name][:2]

    assert set(errors.values()) == {(404, "APPROVAL_LINK_INVALID", "This approval link is invalid or has expired")}


def test_public_approval_endpoints_are_throttled_per_request(client, make_user, db_session, start_request, monkeypatch):
    monkeypatch.setattr(settings, "approval_attempts_per_request_per_hour", 3)
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, _, token, _ = start_request(user, goal)

    statuses = [client.post(f"{PUBLIC}/{token}/approve", json={"otp": "000000"}).status_code for _ in range(4)]
    assert statuses == [400, 400, 400, 429]


def test_public_endpoints_are_throttled_per_ip(client, monkeypatch):
    import uuid

    monkeypatch.setattr(settings, "approval_attempts_per_ip_per_hour", 3)
    statuses = [client.get(f"{PUBLIC}/{make_approval_token(uuid.uuid4())}").status_code for _ in range(4)]
    assert statuses == [404, 404, 404, 429]


def test_the_sms_carries_the_link_and_the_code(client, make_user, db_session, start_request, sms_outbox):
    user = make_user(name="Asha")
    goal = _make_funded_goal(db_session, user, saved="300.00")
    _, body, token, otp = start_request(user, goal)

    phone, message = sms_outbox[-1]
    assert phone == "+15551230000"
    assert f"/approve/{token}" in message and otp in message and "Asha" in message


def test_approval_tokens_roundtrip_and_reject_tampering():
    import uuid

    request_id = uuid.uuid4()
    token = make_approval_token(request_id)
    assert parse_approval_token(token) == request_id
    head, sig = token.split(".")
    for tampered in (head + "." + sig[:-2] + "AA", "x" + token, head, "", "..", token + "é"):
        assert parse_approval_token(tampered) is None


# --- DEF-04 / idempotency on POST /withdrawals -----------------------------------------


def test_money_moving_requests_require_an_idempotency_key(client, make_user, db_session, auth_headers, make_contact):
    import uuid

    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    contact = make_contact(user)
    headers = auth_headers(user)
    payload = {
        "goal_id": str(goal.id),
        "emergency_contact_id": str(contact.id),
        "amount": "10.00",
        "reason": "OTHER",
    }
    calls = [
        ("/api/v1/withdrawals", payload),
        (f"/api/v1/withdrawals/{uuid.uuid4()}/complete", None),
        (f"/api/v1/goals/{goal.id}/withdraw", {"amount": "5.00"}),
        ("/api/v1/payments/create-order", {"goal_id": str(goal.id), "amount": "5.00"}),
    ]
    for url, body in calls:
        missing = client.post(url, json=body, headers=headers)
        assert missing.status_code == 422, url
        assert missing.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"
        for bad in ("short", "has spaces in it which is not allowed!", "x" * 200):
            response = client.post(url, json=body, headers={**headers, "Idempotency-Key": bad})
            assert response.status_code == 422, (url, bad)
            assert response.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"


def test_retrying_a_withdrawal_request_with_the_same_key_does_not_duplicate_it(
    client, make_user, db_session, auth_headers, make_contact, sms_outbox
):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    contact = make_contact(user)
    headers = {**auth_headers(user), "Idempotency-Key": "withdraw-retry-key-0001"}
    payload = {"goal_id": str(goal.id), "emergency_contact_id": str(contact.id), "amount": "10.00", "reason": "OTHER"}

    first = client.post("/api/v1/withdrawals", json=payload, headers=headers)
    second = client.post("/api/v1/withdrawals", json=payload, headers=headers)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["id"] == second.json()["id"]
    assert len(sms_outbox) == 1  # the contact is not texted twice

    different = client.post("/api/v1/withdrawals", json={**payload, "amount": "20.00"}, headers=headers)
    assert different.status_code == 409


def test_an_unverified_contact_cannot_be_used(client, make_user, db_session, auth_headers, idem, make_contact):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    contact = make_contact(user, verified=False)

    response = client.post(
        "/api/v1/withdrawals",
        json={"goal_id": str(goal.id), "emergency_contact_id": str(contact.id), "amount": "10.00", "reason": "OTHER"},
        headers=idem(auth_headers(user)),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONTACT_NOT_VERIFIED"


def test_a_freshly_verified_contact_is_blocked_until_its_activation_delay_passes(
    client, make_user, db_session, auth_headers, idem
):
    user = make_user()
    goal = _make_funded_goal(db_session, user, saved="300.00")
    headers = auth_headers(user)

    created = client.post(
        "/api/v1/emergency-contacts",
        json={"contact_name": "Sis", "relationship_label": "Sibling", "phone_number": "+15557770001"},
        headers=headers,
    )
    assert created.status_code == 201
    contact = created.json()
    assert contact["is_verified"] is False and contact["is_usable"] is False

    verify = client.post(
        f"/api/v1/emergency-contacts/{contact['id']}/verify", json={"otp": contact["debug_otp"]}, headers=headers
    )
    assert verify.status_code == 200
    assert verify.json()["is_verified"] is True and verify.json()["is_usable"] is False

    payload = {"goal_id": str(goal.id), "emergency_contact_id": contact["id"], "amount": "10.00", "reason": "OTHER"}
    early = client.post("/api/v1/withdrawals", json=payload, headers=idem(headers))
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "CONTACT_NOT_YET_ACTIVE"

    # Time passes.
    from app.models.emergency_contact import EmergencyContact

    row = db_session.get(EmergencyContact, UUID(contact["id"]))
    row.activates_at = utc_now() - timedelta(seconds=1)
    db_session.commit()

    ok = client.post("/api/v1/withdrawals", json=payload, headers=idem(headers))
    assert ok.status_code == 201
