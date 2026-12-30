"""Shared pytest fixtures.

Requires a real, running MySQL and Redis -- consistent with the rest
of this project's "MySQL is the source of truth, Redis is cache/OTP/
rate-limiting only" architecture, and necessary for the concurrency
tests to exercise real InnoDB row locks (SQLite's ``FOR UPDATE`` is a
silent no-op, so it can't validate the ledger's core safety property).

Point ``TEST_DATABASE_URL`` / ``TEST_REDIS_URL`` at a *disposable*
database/Redis index before running the suite -- see README.md.
"""

import os
import uuid

import pytest
import redis as redis_lib
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

# The suite deletes every row in every table, so it must NEVER run against a
# database that holds anything you care about. It uses its own URLs, ignores a
# developer's DATABASE_URL / REDIS_URL, and refuses to start unless the target
# is clearly a test database and a non-default Redis index.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "mysql+pymysql://saveup:saveup_dev_password@localhost:3306/saveup_test"
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")

_db_name = make_url(TEST_DATABASE_URL).database or ""
if not _db_name.endswith("_test"):
    raise RuntimeError(
        f"Refusing to run the test suite against database {_db_name!r}: it wipes every table. "
        "Point TEST_DATABASE_URL at a database whose name ends in '_test'."
    )
if (make_url(TEST_REDIS_URL).database or "0") in ("", "0"):
    raise RuntimeError("Refusing to run the test suite against Redis db 0 (it flushes the database); use e.g. /15.")

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["REDIS_URL"] = TEST_REDIS_URL
os.environ.setdefault("ENVIRONMENT", "testing")
os.environ.setdefault("OTP_DEBUG_EXPOSE", "true")

from app.core.database import Base  # noqa: E402
from app.core.dependencies import get_db  # noqa: E402
from app.core.redis import get_redis  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.models.user import User  # noqa: E402


@pytest.fixture(scope="session")
def test_engine():
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(session_factory):
    """A plain, real session -- callers manage their own commits.

    Deliberately *not* a rollback-per-test wrapper: several tests below
    need changes to actually commit so a second thread/session can see
    them (that's the whole point of the concurrency tests). Cleanup
    happens by truncating tables after each test instead.
    """
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _clean_database(test_engine):
    yield
    with test_engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))


@pytest.fixture()
def redis_client():
    client = redis_lib.Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    client.flushdb()
    yield client
    client.flushdb()
    client.close()


@pytest.fixture()
def client(db_session, redis_client):
    def _override_get_db():
        yield db_session

    def _override_get_redis():
        yield redis_client

    fastapi_app.dependency_overrides[get_db] = _override_get_db
    fastapi_app.dependency_overrides[get_redis] = _override_get_redis
    with TestClient(fastapi_app) as test_client:
        yield test_client
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def make_user(db_session):
    """Factory fixture: create+commit a verified, active user directly
    (bypassing the OTP flow) for tests that just need an authenticated
    principal.
    """

    def _make(*, role: str = "USER", phone_number: str | None = None, name: str = "Test User") -> User:
        user = User(
            phone_number=phone_number or f"+1555{uuid.uuid4().int % 10_000_000:07d}",
            name=name,
            role=role,
            kyc_status="VERIFIED",
            is_active=True,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _make


@pytest.fixture()
def auth_headers():
    def _headers(user: User) -> dict:
        token, _ = create_access_token(user.id, user.role)
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture()
def idem():
    """Fresh, valid Idempotency-Key header factory: ``idem()`` or ``idem(headers)``."""

    def _make(headers: dict | None = None) -> dict:
        return {**(headers or {}), "Idempotency-Key": f"test-{uuid.uuid4().hex}"}

    return _make


@pytest.fixture()
def sms_outbox(monkeypatch):
    """Captures every SMS instead of logging it: list of (phone, message)."""
    from app.services.sms_provider import sms_provider

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(sms_provider, "send", lambda phone, message: sent.append((phone, message)) or True)
    return sent


@pytest.fixture()
def make_contact(db_session):
    """Directly create an emergency contact (verified and past its
    activation delay unless told otherwise), bypassing the OTP flow.
    """
    from datetime import timedelta

    from app.core.time_utils import utc_now
    from app.models.emergency_contact import EmergencyContact

    def _make(user, *, phone: str = "+15551230000", verified: bool = True, active: bool = True):
        contact = EmergencyContact(
            user_id=user.id,
            contact_name="Mom",
            relationship_label="Parent",
            phone_number=phone,
            is_verified=verified,
            verified_at=utc_now() if verified else None,
            # An established contact: usable for weeks, so no new-contact review applies.
            activates_at=utc_now() - timedelta(days=30) if active else utc_now() + timedelta(hours=24),
        )
        db_session.add(contact)
        db_session.commit()
        db_session.refresh(contact)
        return contact

    return _make
