"""Settings, notification preferences, quiet hours and push routing."""

from datetime import UTC, datetime

import pytest

from app.models.device import Device
from app.models.notification import Notification
from app.models.user_settings import UserSettings
from app.services.notification_service import NotificationService
from app.services.push_provider import MockPushProvider


@pytest.fixture()
def pushes(monkeypatch):
    sent = []

    def fake_send(self, user_id, title, body, *, tokens=None, data=None):
        sent.append({"title": title, "tokens": tokens, "data": data})
        return True

    monkeypatch.setattr(MockPushProvider, "send", fake_send)
    return sent


def _settings(db_session, user, **fields):
    row = db_session.get(UserSettings, user.id) or UserSettings(
        user_id=user.id, timezone="UTC", language="en", theme="dark",
        notify_reminders=True, notify_goals=True, notify_payments=True, notify_achievements=True,
    )
    for key, value in fields.items():
        setattr(row, key, value)
    db_session.add(row)
    db_session.commit()
    return row


def test_defaults_are_created_on_first_read(client, make_user, auth_headers):
    body = client.get("/api/v1/settings", headers=auth_headers(make_user())).json()
    assert body["timezone"] == "Asia/Kolkata" and body["theme"] == "dark" and body["notify_reminders"] is True


def test_update_validates_and_keeps_unsent_fields(client, make_user, auth_headers):
    headers = auth_headers(make_user())
    ok = client.put("/api/v1/settings", headers=headers, json={"timezone": "Europe/London", "theme": "light"})
    assert ok.status_code == 200 and ok.json()["timezone"] == "Europe/London" and ok.json()["language"] == "en"
    for bad in ({"timezone": "Mars/Base"}, {"language": "xx"}, {"theme": "neon"}, {"quiet_hours_start": 2000, "quiet_hours_end": 5}):
        assert client.put("/api/v1/settings", headers=headers, json=bad).status_code == 422, bad
    # Quiet hours must be set as a pair.
    assert client.put("/api/v1/settings", headers=headers, json={"quiet_hours_start": 60}).status_code == 422
    paired = client.put("/api/v1/settings", headers=headers, json={"quiet_hours_start": 1320, "quiet_hours_end": 420})
    assert paired.status_code == 200


def test_a_switched_off_reminder_is_not_created_at_all(db_session, make_user):
    user = make_user()
    _settings(db_session, user, notify_reminders=False)
    assert NotificationService(db_session).notify(user_id=user.id, title="Nudge", message="m", type_="REMINDER") is None
    assert db_session.query(Notification).filter_by(user_id=user.id).count() == 0


def test_a_switched_off_category_still_reaches_the_inbox_but_is_not_pushed(db_session, make_user, pushes):
    user = make_user()
    _settings(db_session, user, notify_goals=False)
    NotificationService(db_session).notify(user_id=user.id, title="Milestone", message="m", type_="GOAL")
    assert db_session.query(Notification).filter_by(user_id=user.id).count() == 1
    assert pushes == []


def test_pushes_go_to_registered_devices_with_the_deep_link(db_session, make_user, pushes):
    user = make_user()
    db_session.add_all([Device(user_id=user.id, device_id="phone-aaaa-1", push_token="tok-1"),
                        Device(user_id=user.id, device_id="phone-bbbb-2", push_token=None)])
    db_session.commit()
    NotificationService(db_session).notify(user_id=user.id, title="Hi", message="m", type_="GOAL", deep_link="/goals/42")
    assert pushes == [{"title": "Hi", "tokens": ["tok-1"], "data": {"deep_link": "/goals/42"}}]
    assert db_session.query(Notification).one().deep_link == "/goals/42"


def test_quiet_hours_hold_pushes_but_not_the_inbox_and_never_block_security(db_session, make_user, pushes, monkeypatch):
    user = make_user()
    _settings(db_session, user, timezone="UTC", quiet_hours_start=22 * 60, quiet_hours_end=7 * 60)  # wraps midnight
    import app.services.notification_service as module

    monkeypatch.setattr(module, "utc_now", lambda: datetime(2026, 12, 23, 23, 30, tzinfo=UTC))
    service = NotificationService(db_session)
    service.notify(user_id=user.id, title="Quiet", message="m", type_="PAYMENT")
    service.notify(user_id=user.id, title="Alert", message="m", type_="SYSTEM")
    service.notify(user_id=user.id, title="Withdrawal", message="m", type_="WITHDRAWAL")
    assert db_session.query(Notification).filter_by(user_id=user.id).count() == 3
    assert [p["title"] for p in pushes] == ["Alert", "Withdrawal"]

    pushes.clear()
    monkeypatch.setattr(module, "utc_now", lambda: datetime(2026, 12, 23, 12, 0, tzinfo=UTC))
    service.notify(user_id=user.id, title="Daytime", message="m", type_="PAYMENT")
    assert [p["title"] for p in pushes] == ["Daytime"]


def test_devices_can_be_registered_listed_and_removed(client, make_user, auth_headers):
    headers = auth_headers(make_user())
    url = "/api/v1/devices/pixel-8-abcdef"
    created = client.put(url, headers=headers, json={"platform": "ANDROID", "device_name": "Pixel 8", "push_token": "fcm-token"})
    assert created.status_code == 200 and created.json()["has_push_token"] is True
    assert "push_token" not in created.json()
    assert len(client.get("/api/v1/devices", headers=headers).json()) == 1
    assert client.put("/api/v1/devices/bad id!", headers=headers, json={"platform": "ANDROID"}).status_code in (404, 422)
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get("/api/v1/devices", headers=headers).json() == []
