"""End-to-end smoke test against a *running* API (Phase 2).

    python -m scripts.e2e_smoke [base_url]        # default http://localhost:8000

Walks the real journey over HTTP: sign up, create goals, deposit through the
sandbox payment, add + verify an emergency contact, request an emergency
withdrawal, approve it through the contact's signed link, wait out the
cooldown, complete it, and check balances. It needs the API started with
the dev conveniences (OTP_DEBUG_EXPOSE, PAYMENT_SANDBOX_ENABLED) and short
waiting periods:

    MEDIUM_LOCK_COOLDOWN_HOURS=0.0006 EMERGENCY_CONTACT_ACTIVATION_HOURS=0.0006 NEW_CONTACT_REVIEW_HOURS=0

and the same APPROVAL_LINK_SECRET in this process's environment (it builds
the link the SMS would carry).
"""

import os
import sys
import time
import uuid
from decimal import Decimal

import httpx

os.environ.setdefault("DATABASE_URL", "mysql+pymysql://unused:unused@localhost:3306/unused")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.core.approval_links import make_approval_token

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
API = f"{BASE}/api/v1"
WAIT_SECONDS = float(os.environ.get("SMOKE_WAIT_SECONDS", "3"))


def step(message: str) -> None:
    print(f"  - {message}", flush=True)


def key() -> dict:
    return {"Idempotency-Key": f"smoke-{uuid.uuid4().hex}"}


def expect(response: httpx.Response, status: int, what: str) -> dict:
    if response.status_code != status:
        sys.exit(f"FAIL {what}: expected {status}, got {response.status_code}: {response.text[:300]}")
    return response.json() if response.content else {}


def main() -> None:
    client = httpx.Client(timeout=15)
    phone = f"+9199{uuid.uuid4().int % 10**8:08d}"
    contact_phone = f"+9188{uuid.uuid4().int % 10**8:08d}"
    print(f"Smoke test against {BASE}")

    step("practice mode is advertised")
    config = expect(client.get(f"{API}/meta/app-config"), 200, "app-config")
    assert config["practice_mode"] is True and "not real money" in config["practice_label"].lower(), config

    step("readiness")
    health = expect(client.get(f"{BASE}/health/ready"), 200, "health/ready")
    assert health["status"] == "ok", health

    step("sign up with OTP")
    sent = expect(client.post(f"{API}/auth/send-otp", json={"phone_number": phone}), 200, "send-otp")
    if not sent.get("debug_otp"):
        sys.exit("FAIL: API is not exposing debug OTPs (start it with OTP_DEBUG_EXPOSE=true)")
    auth = expect(
        client.post(f"{API}/auth/verify-otp", json={"phone_number": phone, "otp": sent["debug_otp"], "name": "Smoke Tester"}),
        200,
        "verify-otp",
    )
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    step("refresh token rotation")
    rotated = expect(client.post(f"{API}/auth/refresh", json={"refresh_token": auth["refresh_token"]}), 200, "refresh")
    headers = {"Authorization": f"Bearer {rotated['access_token']}"}

    step("create a MEDIUM and an EASY goal")
    medium = expect(
        client.post(f"{API}/goals", headers=headers, json={"title": "Laptop", "category": "Tech", "target_amount": "1000.00", "lock_type": "MEDIUM"}),
        201,
        "create medium goal",
    )
    easy = expect(
        client.post(f"{API}/goals", headers=headers, json={"title": "Trip", "category": "Travel", "target_amount": "500.00", "lock_type": "EASY"}),
        201,
        "create easy goal",
    )

    step("deposit through the sandbox payment (and prove a retry doesn't double-credit)")
    order_headers = {**headers, **key()}
    order = expect(
        client.post(f"{API}/payments/create-order", headers=order_headers, json={"goal_id": medium["id"], "amount": "500.00"}),
        201,
        "create-order",
    )
    again = expect(
        client.post(f"{API}/payments/create-order", headers=order_headers, json={"goal_id": medium["id"], "amount": "500.00"}),
        201,
        "create-order retry",
    )
    assert again["id"] == order["id"], "retry created a second order"
    for _ in range(2):
        paid = expect(client.post(f"{API}/payments/orders/{order['id']}/sandbox-complete", headers=headers), 200, "sandbox-complete")
        assert paid["status"] == "PAID", paid
    goal = expect(client.get(f"{API}/goals/{medium['id']}", headers=headers), 200, "get goal")
    assert Decimal(goal["saved_amount"]) == Decimal("500.00"), goal

    step("money-moving calls without an Idempotency-Key are refused")
    expect(client.post(f"{API}/goals/{easy['id']}/withdraw", headers=headers, json={"amount": "1.00"}), 422, "withdraw without key")

    step("add and verify an emergency contact")
    contact = expect(
        client.post(f"{API}/emergency-contacts", headers=headers, json={"contact_name": "Mum", "relationship_label": "Parent", "phone_number": contact_phone}),
        201,
        "add contact",
    )
    expect(client.post(f"{API}/emergency-contacts/{contact['id']}/verify", headers=headers, json={"otp": contact["debug_otp"]}), 200, "verify contact")

    step("a brand-new contact is not usable until its activation delay passes")
    payload = {"goal_id": medium["id"], "emergency_contact_id": contact["id"], "amount": "100.00", "reason": "MEDICAL"}
    early = client.post(f"{API}/withdrawals", headers={**headers, **key()}, json=payload)
    if early.status_code == 409:
        assert early.json()["error"]["code"] == "CONTACT_NOT_YET_ACTIVE", early.text
        time.sleep(WAIT_SECONDS)
    else:
        sys.exit(f"FAIL: expected CONTACT_NOT_YET_ACTIVE (409), got {early.status_code}. Start the API with EMERGENCY_CONTACT_ACTIVATION_HOURS=0.0006")

    step("request the emergency withdrawal")
    request_headers = {**headers, **key()}
    created = expect(client.post(f"{API}/withdrawals", headers=request_headers, json=payload), 201, "request withdrawal")
    replay = expect(client.post(f"{API}/withdrawals", headers=request_headers, json=payload), 201, "request withdrawal retry")
    assert replay["id"] == created["id"], "retry created a second request"

    step("the contact opens their signed link and approves with the code")
    token = make_approval_token(uuid.UUID(created["id"]))
    summary = expect(client.get(f"{API}/public/approvals/{token}"), 200, "approval summary")
    assert summary["requester_name"] == "Smoke Tester" and Decimal(summary["amount"]) == Decimal("100.00"), summary
    expect(client.post(f"{API}/public/approvals/{token}/approve", json={"otp": "000000"}), 400, "wrong code")
    approved = expect(client.post(f"{API}/public/approvals/{token}/approve", json={"otp": created["debug_otp"]}), 200, "approve")
    assert approved["status"] == "COOLDOWN", approved
    spent = client.post(f"{API}/public/approvals/{token}/approve", json={"otp": created["debug_otp"]})
    assert spent.status_code == 404 and spent.json()["error"]["code"] == "APPROVAL_LINK_INVALID", spent.text

    step("cooldown, then complete")
    time.sleep(WAIT_SECONDS)
    done = expect(client.post(f"{API}/withdrawals/{created['id']}/complete", headers={**headers, **key()}), 200, "complete")
    assert done["status"] == "COMPLETED", done
    goal = expect(client.get(f"{API}/goals/{medium['id']}", headers=headers), 200, "get goal after withdrawal")
    assert Decimal(goal["saved_amount"]) == Decimal("400.00"), goal

    step("EASY goal: deposit, withdraw, and an idempotent retry")
    easy_order = expect(
        client.post(f"{API}/payments/create-order", headers={**headers, **key()}, json={"goal_id": easy["id"], "amount": "50.00"}),
        201,
        "easy order",
    )
    expect(client.post(f"{API}/payments/orders/{easy_order['id']}/sandbox-complete", headers=headers), 200, "easy sandbox-complete")
    withdraw_headers = {**headers, **key()}
    first = expect(client.post(f"{API}/goals/{easy['id']}/withdraw", headers=withdraw_headers, json={"amount": "20.00"}), 200, "withdraw")
    second = expect(client.post(f"{API}/goals/{easy['id']}/withdraw", headers=withdraw_headers, json={"amount": "20.00"}), 200, "withdraw retry")
    assert first["id"] == second["id"], "retry withdrew twice"
    goal = expect(client.get(f"{API}/goals/{easy['id']}", headers=headers), 200, "get easy goal")
    assert Decimal(goal["saved_amount"]) == Decimal("30.00"), goal

    step("lock-rule copy comes from the server and matches enforcement")
    rules = {r["lock_type"]: r for r in expect(client.get(f"{API}/meta/lock-rules"), 200, "lock-rules")["rules"]}
    assert rules["HARD"]["cooldown_hours"] > rules["MEDIUM"]["cooldown_hours"] > rules["EASY"]["cooldown_hours"] == 0, rules

    step("settings: timezone round-trips")
    expect(client.put(f"{API}/settings", headers=headers, json={"timezone": "Asia/Kolkata", "notify_reminders": True}), 200, "settings")

    step("auto-save: create, list, pause, cancel")
    plan = expect(
        client.post(f"{API}/auto-save", headers=headers, json={"goal_id": easy["id"], "amount": "10.00", "frequency": "WEEKLY", "day_of_week": 0}),
        201,
        "create auto-save",
    )
    assert len(plan["upcoming"]) == 3, plan
    expect(client.patch(f"{API}/auto-save/{plan['id']}", headers=headers, json={"status": "PAUSED"}), 200, "pause auto-save")
    expect(client.delete(f"{API}/auto-save/{plan['id']}", headers=headers), 204, "cancel auto-save")

    step("a completed goal is released in full, whatever its lock")
    done = expect(
        client.post(f"{API}/goals", headers=headers, json={"title": "Small", "category": "X", "target_amount": "20.00", "lock_type": "HARD"}),
        201,
        "create small goal",
    )
    small_order = expect(
        client.post(f"{API}/payments/create-order", headers={**headers, **key()}, json={"goal_id": done["id"], "amount": "20.00"}),
        201,
        "small order",
    )
    expect(client.post(f"{API}/payments/orders/{small_order['id']}/sandbox-complete", headers=headers), 200, "small sandbox-complete")
    assert expect(client.get(f"{API}/goals/{done['id']}", headers=headers), 200, "get small goal")["status"] == "COMPLETED"
    release_headers = {**headers, **key()}
    released = expect(client.post(f"{API}/goals/{done['id']}/release", headers=release_headers, json={}), 200, "release")
    again = expect(client.post(f"{API}/goals/{done['id']}/release", headers=release_headers, json={}), 200, "release retry")
    assert released["id"] == again["id"], "retry released twice"
    after = expect(client.get(f"{API}/goals/{done['id']}", headers=headers), 200, "get released goal")
    assert (after["status"], Decimal(after["saved_amount"])) == ("RELEASED", Decimal("0.00")), after

    step("streak and sessions")
    assert expect(client.get(f"{API}/streak", headers=headers), 200, "streak")["current_streak"] >= 1
    assert len(expect(client.get(f"{API}/auth/sessions", headers=headers), 200, "sessions")) >= 1

    step("the client-asserted payment callback is gone")
    expect(client.post(f"{API}/payments/verify", headers=headers, json={"payment_order_id": order["id"], "provider_payment_id": "x", "signature": "y"}), 404, "legacy verify")

    step("deposit limits are enforced by KYC tier")
    huge = client.post(f"{API}/payments/create-order", headers={**headers, **key()}, json={"goal_id": easy["id"], "amount": "99999999.00"})
    assert huge.status_code in (409, 422), huge.text

    step("dashboard reflects the total")
    dashboard = expect(client.get(f"{API}/dashboard", headers=headers), 200, "dashboard")
    assert Decimal(dashboard["total_saved"]) == Decimal("430.00"), dashboard

    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
