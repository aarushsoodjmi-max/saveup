"""Phase 5: abuse limits, transport, admin hardening, privacy, abuse cases."""

import logging

import pytest

from app import admin_cli
from app.core.config import settings
from app.core.net import forwarded_client
from app.core.redaction import redact_path
from app.models.admin_security import AdminAuditLog
from app.services import totp
from app.services.sms_provider import MockSMSProvider

API = "/api/v1"


def _goal(client, headers):
    body = {"title": "Trip", "category": "Travel", "target_amount": 1000, "lock_type": "EASY"}
    response = client.post(f"{API}/goals", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


# --- rate limiting and SMS pumping --------------------------------------------------


def test_per_address_limit_covers_every_route_but_not_health(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_ip_per_minute", 3)
    codes = [client.get(f"{API}/meta/lock-rules").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert client.get("/health/live").status_code == 200


def test_signed_in_user_has_their_own_budget(client, make_user, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_user_per_minute", 2)
    headers = auth_headers(make_user())
    codes = [client.get(f"{API}/users/me", headers=headers).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.get(f"{API}/users/me", headers=auth_headers(make_user())).status_code == 200


def test_rotating_phone_numbers_does_not_evade_the_sms_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "sms_otp_per_ip_per_hour", 2)
    codes = [
        client.post(f"{API}/auth/send-otp", json={"phone_number": f"+91987654321{i}"}).status_code for i in range(3)
    ]
    assert codes == [200, 200, 429]


def test_sms_country_allow_list_and_daily_budget(client, monkeypatch):
    monkeypatch.setattr(settings, "sms_allowed_country_codes", "+91")
    blocked = client.post(f"{API}/auth/send-otp", json={"phone_number": "+15551234567"})
    assert blocked.json()["error"]["code"] == "COUNTRY_NOT_SUPPORTED"
    monkeypatch.setattr(settings, "sms_daily_budget", 1)
    assert client.post(f"{API}/auth/send-otp", json={"phone_number": "+919876543210"}).status_code == 200
    over = client.post(f"{API}/auth/send-otp", json={"phone_number": "+919876543211"})
    assert over.json()["error"]["code"] == "SMS_BUDGET_EXHAUSTED"


# --- transport, keys, logs ------------------------------------------------------------


def test_security_headers(client):
    headers = client.get(f"{API}/meta/lock-rules").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]


def test_forwarded_for_is_only_believed_from_a_trusted_proxy():
    spoofed = "1.2.3.4, 203.0.113.9"
    assert forwarded_client("198.51.100.1", spoofed, "10.0.0.0/8") == "198.51.100.1"
    assert forwarded_client("10.0.0.2", spoofed, "10.0.0.0/8") == "203.0.113.9"


def test_rotated_signing_key_still_verifies_until_dropped(client, make_user, auth_headers, monkeypatch):
    old_secret = settings.jwt_secret_key
    headers = auth_headers(make_user())
    monkeypatch.setattr(settings, "jwt_key_id", "k2")
    monkeypatch.setattr(settings, "jwt_secret_key", "n" * 40)
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    monkeypatch.setattr(settings, "jwt_previous_keys", f"k1:{old_secret}")
    assert client.get(f"{API}/users/me", headers=headers).status_code == 200


def test_logs_hide_codes_numbers_and_approval_tokens(monkeypatch, caplog):
    monkeypatch.setattr(settings, "otp_debug_expose", False)
    with caplog.at_level(logging.INFO, logger="saveup.sms"):
        MockSMSProvider().send("+919876543210", "Your code is 123456")
    assert "123456" not in caplog.text and "9876543210" not in caplog.text
    assert redact_path("/api/v1/public/approvals/abc.def/approve") == "/api/v1/public/approvals/[redacted]/approve"


def test_datetimes_carry_a_utc_marker(client, make_user, auth_headers):
    goal = _goal(client, auth_headers(make_user()))
    assert goal["created_at"].endswith("Z")


# --- admin --------------------------------------------------------------------------


def test_kyc_change_is_audited_and_the_log_is_append_only(client, db_session, make_user, auth_headers):
    admin, user = make_user(role="ADMIN"), make_user()
    response = client.patch(
        f"{API}/admin/users/{user.id}/kyc", headers=auth_headers(admin), json={"kyc_status": "REJECTED"}
    )
    assert response.status_code == 200
    row = db_session.query(AdminAuditLog).one()
    assert (row.action, row.before, row.after) == (
        "kyc.update",
        {"kyc_status": "VERIFIED"},
        {"kyc_status": "REJECTED"},
    )
    row.action = "tampered"
    with pytest.raises(RuntimeError):
        db_session.commit()
    db_session.rollback()


def test_four_eyes_needs_a_different_admin(client, db_session, make_user, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "admin_four_eyes_required", True)
    first, second, user = make_user(role="ADMIN"), make_user(role="ADMIN"), make_user()
    proposed = client.patch(
        f"{API}/admin/users/{user.id}/kyc", headers=auth_headers(first), json={"kyc_status": "REJECTED"}
    )
    assert proposed.status_code == 202
    db_session.refresh(user)
    assert user.kyc_status == "VERIFIED"

    url = f"{API}/admin/approvals/{proposed.json()['approval_id']}/approve"
    assert client.post(url, headers=auth_headers(first)).json()["error"]["code"] == "SECOND_ADMIN_REQUIRED"
    assert client.post(url, headers=auth_headers(second)).status_code == 200
    db_session.refresh(user)
    assert user.kyc_status == "REJECTED"
    assert client.post(url, headers=auth_headers(second)).status_code == 409


def test_admin_needs_a_second_factor_and_codes_work_once(client, make_user, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "admin_mfa_required", True)
    admin = make_user(role="ADMIN")
    admin.totp_version = 1
    db_session.commit()
    headers = auth_headers(admin)
    assert client.get(f"{API}/admin/dashboard", headers=headers).json()["error"]["code"] == "MFA_REQUIRED"
    code = totp.code_at(totp.secret_for(admin.id, 1), int(__import__("time").time() // totp.STEP))
    assert client.post(f"{API}/admin/mfa/verify", headers=headers, json={"code": code}).status_code == 200
    assert client.get(f"{API}/admin/dashboard", headers=headers).status_code == 200
    assert client.post(f"{API}/admin/mfa/verify", headers=headers, json={"code": code}).status_code == 400


def test_totp_matches_the_rfc_6238_vector():
    assert totp.code_at(b"12345678901234567890", 59 // totp.STEP) == "287082"


def test_admin_network_allow_list(client, make_user, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "admin_ip_allowlist", "10.0.0.0/8")
    response = client.get(f"{API}/admin/dashboard", headers=auth_headers(make_user(role="ADMIN")))
    assert response.json()["error"]["code"] == "ADMIN_IP_BLOCKED"


def test_admins_are_created_from_the_command_line(session_factory, db_session, capsys):
    assert admin_cli.main(["enroll-totp", "+919800000001"], session_factory) == 1
    assert admin_cli.main(["create-admin", "+919800000001"], session_factory) == 0
    assert admin_cli.main(["enroll-totp", "+919800000001"], session_factory) == 0
    assert "otpauth://totp/" in capsys.readouterr().out
    assert db_session.query(AdminAuditLog).count() == 2


# --- abuse cases and privacy ----------------------------------------------------------


def test_one_user_cannot_read_or_change_anothers_goal(client, make_user, auth_headers):
    goal = _goal(client, auth_headers(make_user()))
    intruder = auth_headers(make_user())
    url = f"{API}/goals/{goal['id']}"
    assert client.get(url, headers=intruder).status_code in (403, 404)
    assert client.patch(url, headers=intruder, json={"title": "mine"}).status_code in (403, 404)
    assert client.delete(url, headers=intruder).status_code in (403, 404)


def test_profile_update_cannot_grant_a_role_or_kyc(client, db_session, make_user, auth_headers):
    user = make_user()
    user.kyc_status = "PENDING"
    db_session.commit()
    client.patch(f"{API}/users/me", headers=auth_headers(user), json={"role": "ADMIN", "kyc_status": "VERIFIED"})
    db_session.refresh(user)
    assert (user.role, user.kyc_status) == ("USER", "PENDING")


def test_data_export_has_only_my_data_and_no_secrets(client, make_user, auth_headers):
    mine, other = make_user(), make_user()
    _goal(client, auth_headers(mine))
    _goal(client, auth_headers(other))
    data = client.get(f"{API}/account/export", headers=auth_headers(mine)).json()
    assert data["profile"]["id"] == str(mine.id)
    assert [g["user_id"] for g in data["goals"]] == [str(mine.id)]
    assert "totp_version" not in data["profile"]
