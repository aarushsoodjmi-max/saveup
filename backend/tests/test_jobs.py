"""Background jobs: the runner (locking, due-ness, failure recording, health)
and each job's behaviour."""

import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from app.core.time_utils import utc_now
from app.jobs import definitions
from app.jobs.definitions import JOBS
from app.jobs.runner import JobContext, JobSpec, is_due, job_health, run_job
from app.models.goal import Goal
from app.models.job_run import JobRun
from app.models.notification import Notification
from app.models.payment import PaymentOrder
from app.models.refresh_token import RefreshToken
from app.models.streak import Streak
from app.models.user_settings import UserSettings
from app.models.withdrawal_request import WithdrawalRequest
from app.services.ledger_service import LedgerService


def _spec(func, interval=60, name="test_job"):
    return JobSpec(name, func, interval)


def _run(spec, session_factory, redis_client, **kwargs):
    return run_job(spec, session_factory=session_factory, redis_client=redis_client, **kwargs)


# --- runner -------------------------------------------------------------------------


def test_a_run_is_recorded(session_factory, redis_client, db_session):
    run = _run(_spec(lambda ctx: 7), session_factory, redis_client)
    assert (run.status, run.items_processed) == ("OK", 7)
    assert db_session.query(JobRun).one().finished_at is not None


def test_a_failing_job_is_recorded_with_its_error_and_releases_the_lock(session_factory, redis_client, db_session):
    def boom(ctx):
        raise RuntimeError("kaput")

    spec = _spec(boom)
    run = _run(spec, session_factory, redis_client)
    assert run.status == "FAILED" and "kaput" in run.error
    assert redis_client.exists("lock:job:test_job") == 0
    assert _run(spec, session_factory, redis_client).status == "FAILED"  # can run again


def test_only_one_replica_runs_a_job_at_a_time(session_factory, redis_client, db_session):
    started, release, executions = threading.Event(), threading.Event(), []

    def slow(ctx):
        executions.append(1)
        started.set()
        release.wait(5)
        return 1

    spec = _spec(slow)
    worker = threading.Thread(target=lambda: _run(spec, session_factory, redis_client))
    worker.start()
    assert started.wait(5)
    assert _run(spec, session_factory, redis_client) is None  # lock held: skipped, not queued
    release.set()
    worker.join()
    assert executions == [1] and db_session.query(JobRun).count() == 1


def test_due_check_is_repeated_after_taking_the_lock(session_factory, redis_client, db_session):
    spec = _spec(lambda ctx: 1, interval=3600)
    assert _run(spec, session_factory, redis_client, only_if_due=True) is not None
    assert _run(spec, session_factory, redis_client, only_if_due=True) is None  # just ran: not due
    later = utc_now() + timedelta(hours=2)
    assert _run(spec, session_factory, redis_client, only_if_due=True, now=later) is not None


def test_job_health_flags_jobs_that_have_not_succeeded_recently(session_factory, redis_client, db_session):
    spec = _spec(lambda ctx: 1, interval=60)
    specs = {spec.name: spec}
    assert job_health(db_session, specs)[0]["is_late"] is True  # never ran
    _run(spec, session_factory, redis_client)
    db_session.rollback()  # end the read snapshot taken by the first call (MySQL REPEATABLE READ)
    assert job_health(db_session, specs)[0]["is_late"] is False
    assert job_health(db_session, specs, now=utc_now() + timedelta(minutes=10))[0]["is_late"] is True
    assert is_due(db_session, spec, utc_now() + timedelta(minutes=2))


def test_every_registered_job_runs_cleanly_on_an_empty_database(session_factory, redis_client, db_session):
    for spec in JOBS.values():
        run = _run(spec, session_factory, redis_client)
        assert run.status == "OK", (spec.name, run.error)


def test_admin_can_read_job_health_and_users_cannot(client, make_user, auth_headers, session_factory, redis_client):
    _run(JOBS["expire_payment_orders"], session_factory, redis_client)
    body = client.get("/api/v1/admin/jobs", headers=auth_headers(make_user(role="ADMIN"))).json()
    assert {item["job"] for item in body} == set(JOBS)
    assert client.get("/api/v1/admin/jobs", headers=auth_headers(make_user())).status_code == 403


# --- helpers ------------------------------------------------------------------------


def _goal(client, user, auth_headers, lock="EASY", target="1000.00", **extra):
    return UUID(
        client.post(
            "/api/v1/goals", headers=auth_headers(user),
            json={"title": "G", "category": "C", "target_amount": target, "lock_type": lock, **extra},
        ).json()["id"]
    )


def _ctx(db_session, redis_client, now=None):
    return JobContext(db=db_session, redis=redis_client, now=now or utc_now())


def _titles(db_session, user):
    db_session.expire_all()
    return [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]


# --- complete_due_withdrawals -------------------------------------------------------


def test_withdrawals_complete_automatically_when_the_cooldown_ends(client, make_user, auth_headers, make_contact, db_session, redis_client):
    user = make_user()
    gid = _goal(client, user, auth_headers, lock="MEDIUM")
    LedgerService(db_session).deposit(user=user, goal_id=gid, amount=Decimal("500.00"))
    contact = make_contact(user)
    pending = WithdrawalRequest(user_id=user.id, goal_id=gid, emergency_contact_id=contact.id, amount=Decimal("100.00"),
                                reason="MEDICAL", status="COOLDOWN", cooldown_ends_at=utc_now() + timedelta(hours=5))
    done = WithdrawalRequest(user_id=user.id, goal_id=gid, emergency_contact_id=contact.id, amount=Decimal("50.00"),
                             reason="OTHER", status="COOLDOWN", cooldown_ends_at=utc_now() - timedelta(minutes=1))
    db_session.add_all([pending, done])
    db_session.commit()

    assert definitions.complete_due_withdrawals(_ctx(db_session, redis_client)) == 1
    assert definitions.complete_due_withdrawals(_ctx(db_session, redis_client)) == 0  # idempotent
    db_session.expire_all()
    assert db_session.get(WithdrawalRequest, done.id).status == "COMPLETED"
    assert db_session.get(WithdrawalRequest, pending.id).status == "COOLDOWN"
    assert db_session.get(Goal, gid).saved_amount == Decimal("450.00")


# --- payment orders, auth data, invariants ------------------------------------------


def test_stale_payment_orders_expire(client, make_user, auth_headers, db_session, redis_client):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    old = PaymentOrder(user_id=user.id, goal_id=gid, amount=Decimal("10.00"), currency="INR", status="CREATED",
                       provider="mock", provider_order_id=f"o_{uuid4().hex}", idempotency_key=f"k-{uuid4().hex}")
    fresh = PaymentOrder(user_id=user.id, goal_id=gid, amount=Decimal("10.00"), currency="INR", status="CREATED",
                         provider="mock", provider_order_id=f"o_{uuid4().hex}", idempotency_key=f"k-{uuid4().hex}")
    db_session.add_all([old, fresh])
    db_session.commit()
    old.created_at = utc_now() - timedelta(hours=2)
    db_session.commit()
    assert definitions.expire_payment_orders(_ctx(db_session, redis_client)) == 1
    db_session.expire_all()
    assert (db_session.get(PaymentOrder, old.id).status, db_session.get(PaymentOrder, fresh.id).status) == ("EXPIRED", "CREATED")


def test_ledger_invariant_job_catches_a_tampered_balance(client, make_user, auth_headers, db_session, redis_client, caplog):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    ledger = LedgerService(db_session)
    ledger.deposit(user=user, goal_id=gid, amount=Decimal("100.00"))
    ledger.withdraw(user=user, goal_id=gid, amount=Decimal("30.00"))
    assert definitions.check_ledger_invariants(_ctx(db_session, redis_client)) == 0

    db_session.get(Goal, gid).saved_amount = Decimal("999.00")
    db_session.commit()
    with caplog.at_level("ERROR"):
        assert definitions.check_ledger_invariants(_ctx(db_session, redis_client)) == 1
    assert "LEDGER INVARIANT VIOLATED" in caplog.text and str(gid) in caplog.text


def test_stale_refresh_tokens_are_purged(make_user, db_session, redis_client):
    user = make_user()
    now = utc_now()
    for expires, revoked in ((now - timedelta(days=30), None), (now + timedelta(days=30), now - timedelta(days=60)),
                             (now + timedelta(days=30), None)):
        db_session.add(RefreshToken(user_id=user.id, token_hash=uuid4().hex + uuid4().hex, expires_at=expires, revoked_at=revoked))
    db_session.commit()
    assert definitions.purge_stale_auth_data(_ctx(db_session, redis_client)) == 2
    assert db_session.query(RefreshToken).count() == 1


# --- reminders ----------------------------------------------------------------------


def _local(db_session, user, tz="UTC", **kw):
    db_session.add(UserSettings(user_id=user.id, timezone=tz, language="en", theme="dark", notify_reminders=kw.get("reminders", True),
                                notify_goals=True, notify_payments=True, notify_achievements=True))
    db_session.commit()


def test_deposit_reminders_go_out_once_a_week_to_people_who_stopped_saving(client, make_user, auth_headers, db_session, redis_client):
    user = make_user()
    _local(db_session, user)
    _goal(client, user, auth_headers)
    noon = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    assert definitions.send_deposit_reminders(_ctx(db_session, redis_client, noon)) == 1
    assert definitions.send_deposit_reminders(_ctx(db_session, redis_client, noon)) == 0  # deduped
    assert "Time to save" in _titles(db_session, user)
    night = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
    redis_client.flushdb()
    assert definitions.send_deposit_reminders(_ctx(db_session, redis_client, night)) == 0  # not at 2am


def test_no_reminder_when_switched_off_or_recently_active(client, make_user, auth_headers, db_session, redis_client):
    quiet, active = make_user(), make_user()
    _local(db_session, quiet, reminders=False)
    _local(db_session, active)
    _goal(client, quiet, auth_headers)
    gid = _goal(client, active, auth_headers)
    LedgerService(db_session).deposit(user=active, goal_id=gid, amount=Decimal("10.00"))
    assert definitions.send_deposit_reminders(_ctx(db_session, redis_client, datetime.now(UTC).replace(hour=12))) == 0


def test_deadline_reminders_fire_at_7_3_and_1_days_once_each(client, make_user, auth_headers, db_session, redis_client):
    user = make_user()
    _local(db_session, user)
    noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    today = noon.date()
    for days in (7, 3, 1, 5):
        _goal(client, user, auth_headers, deadline=(today + timedelta(days=days)).isoformat())
    assert definitions.send_goal_deadline_reminders(_ctx(db_session, redis_client, noon)) == 3
    assert definitions.send_goal_deadline_reminders(_ctx(db_session, redis_client, noon)) == 0


def test_streak_warning_only_for_an_at_risk_streak_in_the_evening(make_user, db_session, redis_client):
    user = make_user()
    _local(db_session, user)
    db_session.add(Streak(user_id=user.id, current_streak=5, best_streak=5, last_saved_date=date(2026, 12, 22)))
    db_session.commit()
    morning = datetime(2026, 12, 23, 9, tzinfo=UTC)
    evening = datetime(2026, 12, 23, 19, tzinfo=UTC)
    import app.services.streak_service as streak_module

    original = streak_module.utc_now
    streak_module.utc_now = lambda: evening
    try:
        assert definitions.send_streak_warnings(_ctx(db_session, redis_client, morning)) == 0
        assert definitions.send_streak_warnings(_ctx(db_session, redis_client, evening)) == 1
        assert definitions.send_streak_warnings(_ctx(db_session, redis_client, evening)) == 0
    finally:
        streak_module.utc_now = original
    assert "Keep your streak alive" in _titles(db_session, user)
