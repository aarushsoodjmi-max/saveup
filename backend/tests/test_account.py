"""Account deletion (with cooling-off), sessions, new-device alerts and
phone-number change."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.config import settings
from app.core.time_utils import utc_now
from app.jobs import definitions
from app.jobs.runner import JobContext
from app.models.emergency_contact import EmergencyContact
from app.models.goal import Goal
from app.models.notification import Notification
from app.models.transaction import Transaction
from app.models.user import User
from app.models.withdrawal_request import WithdrawalRequest
from app.services.ledger_service import LedgerService


def _login(client, phone, **device):
    otp = client.post("/api/v1/auth/send-otp", json={"phone_number": phone}).json()["debug_otp"]
    response = client.post("/api/v1/auth/verify-otp", json={"phone_number": phone, "otp": otp, "name": "Asha", **device})
    assert response.status_code == 200, response.text
    return response.json()


def _otp(client, phone):
    return client.post("/api/v1/auth/send-otp", json={"phone_number": phone}).json()["debug_otp"]


def _bearer(body):
    return {"Authorization": f"Bearer {body['access_token']}"}


# --- sessions and devices -----------------------------------------------------------


def test_sessions_show_the_device_and_can_be_revoked(client, redis_client):
    phone = "+15557001001"
    first = _login(client, phone, device_id="phone-aaaa-0001", device_name="Pixel 8", platform="ANDROID")
    redis_client.flushdb()
    second = _login(client, phone, device_id="tablet-bbbb-02", device_name="iPad", platform="IOS")
    sessions = client.get("/api/v1/auth/sessions", headers=_bearer(second)).json()
    assert {s["device_name"] for s in sessions} == {"Pixel 8", "iPad"}

    pixel = next(s for s in sessions if s["device_name"] == "Pixel 8")
    assert client.delete(f"/api/v1/auth/sessions/{pixel['id']}", headers=_bearer(second)).status_code == 204
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 200


def test_a_session_survives_refresh_with_its_device_info(client):
    body = _login(client, "+15557001002", device_id="phone-cccc-0003", device_name="Moto")
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}).json()
    sessions = client.get("/api/v1/auth/sessions", headers=_bearer(refreshed)).json()
    assert [s["device_name"] for s in sessions] == ["Moto"]


def test_logout_all_ends_every_session(client, redis_client):
    phone = "+15557001003"
    a = _login(client, phone, device_id="phone-dddd-0004")
    redis_client.flushdb()
    b = _login(client, phone, device_id="phone-eeee-0005")
    assert client.post("/api/v1/auth/logout-all", headers=_bearer(b)).status_code == 200
    for body in (a, b):
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}).status_code == 401


def test_only_an_additional_new_device_raises_an_alert(client, redis_client, db_session, sms_outbox):
    phone = "+15557001004"
    first = _login(client, phone, device_id="phone-ffff-0006", device_name="Pixel")
    uid = UUID(client.get("/api/v1/users/me", headers=_bearer(first)).json()["id"])
    alerts = lambda: [n for n in db_session.query(Notification).filter_by(user_id=uid) if n.title == "New device sign-in"]  # noqa: E731
    assert alerts() == []  # first ever sign-in: nothing to compare with

    redis_client.flushdb()
    _login(client, phone, device_id="phone-ffff-0006")  # same device again
    assert alerts() == []
    redis_client.flushdb()
    _login(client, phone, device_id="laptop-gggg-007", device_name="Chrome on Mac")
    db_session.expire_all()
    assert len(alerts()) == 1
    assert any(p == phone and "Chrome on Mac" in m for p, m in sms_outbox)


# --- account deletion ---------------------------------------------------------------


@pytest.fixture()
def signed_up(client):
    phone = "+15557002001"
    body = _login(client, phone, device_id="phone-hhhh-0008")
    user_id = UUID(client.get("/api/v1/users/me", headers=_bearer(body)).json()["id"])
    return phone, body, user_id


def test_deleting_needs_a_fresh_code_and_schedules_after_a_cooloff(client, redis_client, signed_up, db_session):
    phone, body, uid = signed_up
    headers = _bearer(body)
    assert client.post("/api/v1/account/deletion", headers=headers, json={"otp": "000000"}).status_code in (400, 429)

    otp = _otp(client, phone)
    scheduled = client.post("/api/v1/account/deletion", headers=headers, json={"otp": otp})
    assert scheduled.status_code == 200
    when = scheduled.json()["deletion_scheduled_for"]
    assert when.endswith("Z") or "+" in when
    assert client.get("/api/v1/users/me", headers=headers).status_code == 200  # still usable during cool-off

    cancelled = client.delete("/api/v1/account/deletion", headers=headers).json()
    assert cancelled["deletion_scheduled_for"] is None


def test_deletion_is_blocked_while_money_is_held_or_a_withdrawal_is_open(client, signed_up, db_session, make_contact):
    phone, body, uid = signed_up
    headers = _bearer(body)
    goal = client.post("/api/v1/goals", headers=headers,
                       json={"title": "G", "category": "C", "target_amount": "500.00", "lock_type": "MEDIUM"}).json()
    user = db_session.get(User, uid)
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("100.00"))

    blocked = client.post("/api/v1/account/deletion", headers=headers, json={"otp": _otp(client, phone)})
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (409, "ACCOUNT_HAS_BALANCE")

    # Empty the goal, but leave a withdrawal request open.
    ledger_goal = db_session.get(Goal, UUID(goal["id"]))
    ledger_goal.saved_amount = Decimal("0.00")
    contact = make_contact(user)
    db_session.add(WithdrawalRequest(user_id=uid, goal_id=ledger_goal.id, emergency_contact_id=contact.id,
                                     amount=Decimal("1.00"), reason="OTHER", status="PENDING"))
    db_session.commit()
    open_one = client.post("/api/v1/account/deletion", headers=headers, json={"otp": _otp(client, phone)})
    assert (open_one.status_code, open_one.json()["error"]["code"]) == (409, "OPEN_WITHDRAWAL")


def test_after_the_cooloff_the_account_is_anonymised_but_the_ledger_is_kept(client, signed_up, db_session, redis_client, make_contact):
    phone, body, uid = signed_up
    headers = _bearer(body)
    goal = client.post("/api/v1/goals", headers=headers,
                       json={"title": "My secret goal", "category": "C", "target_amount": "500.00", "lock_type": "EASY"}).json()
    user = db_session.get(User, uid)
    ledger = LedgerService(db_session)
    ledger.deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("40.00"))
    ledger.withdraw(user=user, goal_id=UUID(goal["id"]), amount=Decimal("40.00"))
    make_contact(user, phone="+15559998888")

    client.post("/api/v1/account/deletion", headers=headers, json={"otp": _otp(client, phone)})
    user = db_session.get(User, uid)
    user.deletion_scheduled_for = utc_now() - timedelta(minutes=1)
    db_session.commit()

    ctx = JobContext(db=db_session, redis=redis_client, now=utc_now())
    assert definitions.purge_deleted_accounts(ctx) == 1
    assert definitions.purge_deleted_accounts(ctx) == 0

    db_session.expire_all()
    gone = db_session.get(User, uid)
    assert gone.name == "Deleted user" and gone.email is None and gone.is_active is False and gone.deleted_at is not None
    assert gone.phone_number.startswith("del:") and gone.phone_number != phone
    assert db_session.get(Goal, UUID(goal["id"])).title == "Deleted goal"
    assert db_session.query(Transaction).filter_by(goal_id=UUID(goal["id"])).count() == 2  # ledger retained
    assert all(c.phone_number.startswith("del:") for c in db_session.query(EmergencyContact).filter_by(user_id=uid))
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}).status_code == 401
    # The same number can sign up afresh as a new account.
    redis_client.flushdb()
    assert _login(client, phone)["is_new_user"] is True


def test_a_balance_arriving_during_the_cooloff_cancels_the_deletion(client, signed_up, db_session, redis_client):
    phone, body, uid = signed_up
    headers = _bearer(body)
    goal = client.post("/api/v1/goals", headers=headers,
                       json={"title": "G", "category": "C", "target_amount": "500.00", "lock_type": "EASY"}).json()
    client.post("/api/v1/account/deletion", headers=headers, json={"otp": _otp(client, phone)})
    user = db_session.get(User, uid)
    user.deletion_scheduled_for = utc_now() - timedelta(minutes=1)
    db_session.commit()
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("5.00"))

    assert definitions.purge_deleted_accounts(JobContext(db=db_session, redis=redis_client, now=utc_now())) == 0
    db_session.expire_all()
    survivor = db_session.get(User, uid)
    assert survivor.deleted_at is None and survivor.deletion_scheduled_for is None


# --- phone change -------------------------------------------------------------------


def test_changing_the_phone_number_needs_a_code_from_both_numbers(client, redis_client, signed_up, sms_outbox):
    phone, body, uid = signed_up
    headers = _bearer(body)
    new = "+15557003001"
    sent = client.post("/api/v1/users/me/phone/request", headers=headers, json={"new_phone_number": new})
    assert sent.status_code == 200
    old_otp = sent.json()["debug_old_otp"]

    wrong = client.post("/api/v1/users/me/phone/confirm", headers=headers,
                        json={"new_phone_number": new, "old_otp": old_otp, "new_otp": "000000"})
    assert wrong.status_code == 400
    # The old number's code was consumed by the failed attempt, so start over.
    redis_client.delete(f"cooldown:phone_change_old:{uid}", f"cooldown:phone_change_new:{uid}:{new}")
    redis_client.flushdb()
    sent = client.post("/api/v1/users/me/phone/request", headers=headers, json={"new_phone_number": new}).json()
    ok = client.post("/api/v1/users/me/phone/confirm", headers=headers,
                     json={"new_phone_number": new, "old_otp": sent["debug_old_otp"], "new_otp": sent["debug_new_otp"]})
    assert ok.status_code == 200 and ok.json()["phone_number"] == new
    assert any(p == phone and "changed" in m for p, m in sms_outbox)


def test_phone_change_refuses_taken_same_and_contact_numbers(client, signed_up, make_user, make_contact, db_session):
    phone, body, uid = signed_up
    headers = _bearer(body)
    taken = make_user(phone_number="+15557004001")
    make_contact(db_session.get(User, uid), phone="+15557004002")
    for number, code in ((phone, "PHONE_UNCHANGED"), (taken.phone_number, "PHONE_IN_USE"), ("+15557004002", "CONTACT_IS_SELF")):
        response = client.post("/api/v1/users/me/phone/request", headers=headers, json={"new_phone_number": number})
        assert response.json()["error"]["code"] == code, number
    assert settings.account_deletion_cooloff_days == 7
