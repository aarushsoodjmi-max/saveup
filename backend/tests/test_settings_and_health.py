"""Production fail-closed settings (DEF-09) and health probes (DEF-25)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

STRONG = {
    "ENVIRONMENT": "production",
    "DATABASE_URL": "mysql+pymysql://app:Zk8%23fQ2mXv9LpR4t@db.internal:3306/saveup",
    "REDIS_URL": "redis://redis.internal:6379/0",
    "JWT_SECRET_KEY": "j" * 40,
    "OTP_HASH_SECRET": "o" * 40,
    "PAYMENT_WEBHOOK_SECRET": "p" * 40,
    "APPROVAL_LINK_SECRET": "a" * 40,
    "ADMIN_MFA_KEY": "m" * 40,
    "CORS_ORIGINS": "https://app.saveup.example",
    "PUBLIC_WEB_URL": "https://saveup.example",
}


def _production(monkeypatch, **overrides):
    for key in list(STRONG) + [
        "DEBUG",
        "OTP_DEBUG_EXPOSE",
        "PAYMENT_SANDBOX_ENABLED",
        "PAYMENT_LEGACY_VERIFY_ENABLED",
        "MONEY_MODE",
        "MEDIUM_LOCK_COOLDOWN_HOURS",
        "HARD_LOCK_COOLDOWN_HOURS",
        "EMERGENCY_CONTACT_ACTIVATION_HOURS",
    ]:
        monkeypatch.delenv(key, raising=False)
    for key, value in {**STRONG, **overrides}.items():
        monkeypatch.setenv(key, str(value))
    return Settings(_env_file=None)


def test_a_fully_configured_production_boots(monkeypatch):
    assert _production(monkeypatch).is_production


def test_defaults_are_fail_closed(monkeypatch):
    for key in ("DEBUG", "OTP_DEBUG_EXPOSE", "PAYMENT_SANDBOX_ENABLED", "ENVIRONMENT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://u:p@h/db")
    monkeypatch.setenv("REDIS_URL", "redis://h/0")
    s = Settings(_env_file=None)
    assert (s.debug, s.otp_debug_expose, s.payment_sandbox_enabled) == (False, False, False)


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"JWT_SECRET_KEY": "CHANGE_ME_IN_PRODUCTION_super_secret_key"}, "JWT_SECRET_KEY"),
        ({"OTP_HASH_SECRET": "CHANGE_ME_OTP_PEPPER"}, "OTP_HASH_SECRET"),
        ({"PAYMENT_WEBHOOK_SECRET": "CHANGE_ME_PAYMENT_WEBHOOK_SECRET"}, "PAYMENT_WEBHOOK_SECRET"),
        ({"APPROVAL_LINK_SECRET": "CHANGE_ME_APPROVAL_LINK_SECRET"}, "APPROVAL_LINK_SECRET"),
        ({"JWT_SECRET_KEY": "short"}, "at least 32"),
        ({"OTP_HASH_SECRET": "j" * 40}, "must all differ"),
        ({"DEBUG": "true"}, "DEBUG must be false"),
        ({"OTP_DEBUG_EXPOSE": "true"}, "OTP_DEBUG_EXPOSE"),
        ({"PAYMENT_LEGACY_VERIFY_ENABLED": "true"}, "PAYMENT_LEGACY_VERIFY_ENABLED"),
        ({"CORS_ORIGINS": "https://a.example,http://localhost:3000"}, "localhost"),
        ({"PUBLIC_WEB_URL": "http://saveup.example"}, "https"),
        ({"DATABASE_URL": "mysql+pymysql://saveup:saveup_dev_password@db/saveup"}, "DATABASE_URL"),
        ({"DATABASE_URL": "mysql+pymysql://root:root@db/saveup"}, "DATABASE_URL"),
        ({"MEDIUM_LOCK_COOLDOWN_HOURS": "0.01"}, "cooldown"),
        ({"EMERGENCY_CONTACT_ACTIVATION_HOURS": "0"}, "ACTIVATION"),
    ],
)
def test_production_refuses_unsafe_values(monkeypatch, override, expected):
    with pytest.raises(ValidationError, match=expected):
        _production(monkeypatch, **override)


def test_the_sandbox_is_allowed_in_production_only_because_money_is_simulated(monkeypatch):
    """A public practice-mode launch needs the server-completed sandbox payment."""
    assert _production(monkeypatch, PAYMENT_SANDBOX_ENABLED="true").payment_sandbox_enabled is True


def test_non_production_may_use_dev_defaults(monkeypatch):
    s = _production(monkeypatch, ENVIRONMENT="development", JWT_SECRET_KEY="CHANGE_ME_IN_PRODUCTION_super_secret_key")
    assert not s.is_production


def test_liveness_never_touches_dependencies(client, monkeypatch):
    monkeypatch.setattr("app.main._dependency_status", lambda: (False, False))
    assert client.get("/health/live").status_code == 200


def test_readiness_is_503_when_a_dependency_is_down(client, monkeypatch):
    assert client.get("/health/ready").status_code == 200
    for state in [(False, True), (True, False)]:
        monkeypatch.setattr("app.main._dependency_status", lambda state=state: state)
        for path in ("/health/ready", "/health"):
            response = client.get(path)
            assert response.status_code == 503
            assert response.json()["status"] == "degraded"
