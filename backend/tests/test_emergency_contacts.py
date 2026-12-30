"""Emergency-contact integrity (DEF-04)."""

from app.models.notification import Notification


def _add(client, headers, phone="+15557770001", name="Sis"):
    return client.post(
        "/api/v1/emergency-contacts",
        json={"contact_name": name, "relationship_label": "Sibling", "phone_number": phone},
        headers=headers,
    )


def test_your_own_number_cannot_be_a_contact(client, make_user, auth_headers):
    user = make_user(phone_number="+15558880001")
    response = _add(client, auth_headers(user), phone="+15558880001")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTACT_IS_SELF"


def test_duplicate_and_excess_contacts_are_rejected(client, make_user, auth_headers, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "emergency_contact_max_per_user", 2)
    headers = auth_headers(make_user())
    assert _add(client, headers, "+15557770001").status_code == 201
    dup = _add(client, headers, "+15557770001")
    assert (dup.status_code, dup.json()["error"]["code"]) == (409, "CONTACT_EXISTS")
    assert _add(client, headers, "+15557770002").status_code == 201
    over = _add(client, headers, "+15557770003")
    assert (over.status_code, over.json()["error"]["code"]) == (409, "CONTACT_LIMIT_REACHED")


def test_a_wrong_code_does_not_verify_and_the_right_one_does(client, make_user, auth_headers):
    headers = auth_headers(make_user())
    contact = _add(client, headers).json()
    url = f"/api/v1/emergency-contacts/{contact['id']}/verify"

    wrong = client.post(url, json={"otp": "000000"}, headers=headers)
    assert wrong.status_code == 400
    assert client.get("/api/v1/emergency-contacts", headers=headers).json()[0]["is_verified"] is False

    assert client.post(url, json={"otp": contact["debug_otp"]}, headers=headers).json()["is_verified"] is True


def test_contact_codes_cannot_be_used_across_contacts_or_as_login_codes(client, make_user, auth_headers, redis_client):
    headers = auth_headers(make_user())
    first = _add(client, headers, "+15557770001").json()
    second = _add(client, headers, "+15557770002").json()
    cross = client.post(
        f"/api/v1/emergency-contacts/{second['id']}/verify", json={"otp": first["debug_otp"]}, headers=headers
    )
    assert cross.status_code == 400 or first["debug_otp"] == second["debug_otp"]
    # Stored under its own namespace, not the login key for that number.
    assert redis_client.exists("otp:+15557770001") == 0


def test_the_owner_is_alerted_when_contacts_change(client, make_user, auth_headers, db_session, sms_outbox):
    user = make_user(phone_number="+15558880002")
    headers = auth_headers(user)
    contact = _add(client, headers).json()
    assert client.delete(f"/api/v1/emergency-contacts/{contact['id']}", headers=headers).status_code == 204

    titles = [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]
    assert "Emergency contact added" in titles and "Emergency contact removed" in titles
    owner_sms = [m for phone, m in sms_outbox if phone == "+15558880002"]
    assert len(owner_sms) == 2
    assert any(phone == "+15557770001" for phone, _ in sms_outbox)  # the contact got its code


def test_another_users_contact_is_not_reachable(client, make_user, auth_headers):
    contact = _add(client, auth_headers(make_user())).json()
    intruder = auth_headers(make_user())
    assert client.post(
        f"/api/v1/emergency-contacts/{contact['id']}/verify", json={"otp": "123456"}, headers=intruder
    ).status_code == 404
    assert client.delete(f"/api/v1/emergency-contacts/{contact['id']}", headers=intruder).status_code == 404
