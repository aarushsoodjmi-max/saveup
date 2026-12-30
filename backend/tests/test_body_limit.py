from app.core.config import settings


def test_oversized_bodies_are_rejected_with_413(client, monkeypatch):
    big = {"phone_number": "+15551234567", "padding": "x" * (settings.max_request_body_bytes + 10)}
    response = client.post("/api/v1/auth/send-otp", json=big)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_a_streamed_oversized_body_is_rejected_too(client):
    def chunks():
        for _ in range(settings.max_request_body_bytes // 1000 + 5):
            yield b"x" * 1000

    response = client.post("/api/v1/auth/send-otp", content=chunks(), headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_normal_bodies_still_work(client):
    assert client.post("/api/v1/auth/send-otp", json={"phone_number": "+15551234567"}).status_code == 200
