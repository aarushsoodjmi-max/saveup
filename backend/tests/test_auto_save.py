"""Auto-save plans: scheduling, idempotent execution, missed/skipped runs,
retry-then-pause, and the API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.time_utils import ensure_aware
from app.models.auto_save import AutoSavePlan, AutoSaveRun
from app.models.goal import Goal
from app.models.goal_milestone import GoalMilestone
from app.models.notification import Notification
from app.models.transaction import Transaction
from app.services.auto_save_service import AutoSaveService, next_occurrence
from app.services.ledger_service import LedgerService

IST = "Asia/Kolkata"


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


# --- scheduling ---------------------------------------------------------------------


def test_weekly_occurrence_uses_the_users_calendar_and_hour():
    # Mon 21 Dec 2026, 15:30 IST: this Monday's 09:00 IST has passed, so next Monday.
    assert next_occurrence("WEEKLY", 0, None, _utc(2026, 12, 21, 10, 0), IST) == _utc(2026, 12, 28, 3, 30)
    # Same day, before 09:00 IST: today.
    assert next_occurrence("WEEKLY", 0, None, _utc(2026, 12, 21, 2, 0), IST) == _utc(2026, 12, 21, 3, 30)


def test_monthly_occurrence_rolls_into_next_month_and_year():
    assert next_occurrence("MONTHLY", None, 5, _utc(2026, 12, 21, 10, 0), IST) == _utc(2027, 1, 5, 3, 30)
    assert next_occurrence("MONTHLY", None, 28, _utc(2026, 12, 21, 10, 0), IST) == _utc(2026, 12, 28, 3, 30)


def test_the_run_is_strictly_after_the_reference_moment():
    exactly = _utc(2026, 12, 28, 3, 30)
    assert next_occurrence("WEEKLY", 0, None, exactly, IST) == _utc(2027, 1, 4, 3, 30)


# --- helpers ------------------------------------------------------------------------


@pytest.fixture()
def goal_and_headers(client, make_user, auth_headers):
    user = make_user()
    headers = auth_headers(user)
    goal = client.post(
        "/api/v1/goals",
        headers=headers,
        json={"title": "Bike", "category": "Gear", "target_amount": "1000.00", "lock_type": "EASY"},
    ).json()
    return user, goal, headers


def _create_plan(client, headers, goal, **overrides):
    body = {"goal_id": goal["id"], "amount": "100.00", "frequency": "WEEKLY", "day_of_week": 2, **overrides}
    return client.post("/api/v1/auto-save", headers=headers, json=body)


def _make_due(db_session, plan_id: str, *, hours_late: float = 1.0) -> datetime:
    plan = db_session.get(AutoSavePlan, UUID(plan_id))
    plan.next_run_at = (datetime.now(UTC) - timedelta(hours=hours_late)).replace(microsecond=0)
    plan.retry_at = None
    db_session.commit()
    return plan.next_run_at


def _titles(db_session, user):
    db_session.expire_all()
    return [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]


# --- API ----------------------------------------------------------------------------


def test_create_list_update_pause_resume_and_cancel(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    created = _create_plan(client, headers, goal)
    assert created.status_code == 201
    plan = created.json()
    assert plan["status"] == "ACTIVE" and len(plan["upcoming"]) == 3
    assert plan["upcoming"][0] == plan["next_run_at"]

    assert [p["id"] for p in client.get("/api/v1/auto-save", headers=headers).json()] == [plan["id"]]

    patched = client.patch(f"/api/v1/auto-save/{plan['id']}", headers=headers, json={"amount": "250.00"})
    assert patched.json()["amount"] == "250.00"

    paused = client.patch(f"/api/v1/auto-save/{plan['id']}", headers=headers, json={"status": "PAUSED"}).json()
    assert paused["status"] == "PAUSED" and paused["upcoming"] == []
    resumed = client.patch(f"/api/v1/auto-save/{plan['id']}", headers=headers, json={"status": "ACTIVE"}).json()
    assert resumed["status"] == "ACTIVE"

    assert client.delete(f"/api/v1/auto-save/{plan['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/auto-save/{plan['id']}", headers=headers).status_code == 404
    assert client.get("/api/v1/auto-save", headers=headers).json() == []


def test_schedule_validation(client, goal_and_headers):
    _, goal, headers = goal_and_headers
    for bad in (
        {"frequency": "WEEKLY", "day_of_week": None},
        {"frequency": "WEEKLY", "day_of_week": 7},
        {"frequency": "MONTHLY", "day_of_week": None, "day_of_month": 31},
        {"frequency": "MONTHLY", "day_of_week": 1, "day_of_month": 5},
        {"frequency": "DAILY"},
        {"amount": "0"},
        {"amount": "-5.00"},
    ):
        assert _create_plan(client, headers, goal, **bad).status_code == 422, bad


def test_one_plan_per_goal_and_only_your_own_active_goals(client, make_user, auth_headers, goal_and_headers):
    _, goal, headers = goal_and_headers
    assert _create_plan(client, headers, goal).status_code == 201
    duplicate = _create_plan(client, headers, goal)
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "AUTOSAVE_EXISTS")

    stranger = auth_headers(make_user())
    assert _create_plan(client, stranger, goal).status_code == 404

    client.patch(f"/api/v1/goals/{goal['id']}/status", headers=headers, json={"status": "PAUSED"})
    other = client.post(
        "/api/v1/goals", headers=headers, json={"title": "X", "category": "Y", "target_amount": "10.00", "lock_type": "EASY"}
    ).json()
    client.patch(f"/api/v1/goals/{other['id']}/status", headers=headers, json={"status": "PAUSED"})
    assert _create_plan(client, headers, other).status_code == 409


def test_another_users_plan_is_invisible(client, make_user, auth_headers, goal_and_headers):
    _, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal).json()
    stranger = auth_headers(make_user())
    assert client.get(f"/api/v1/auto-save/{plan['id']}", headers=stranger).status_code == 404
    assert client.patch(f"/api/v1/auto-save/{plan['id']}", headers=stranger, json={"amount": "1.00"}).status_code == 404
    assert client.delete(f"/api/v1/auto-save/{plan['id']}", headers=stranger).status_code == 404


# --- execution ----------------------------------------------------------------------


def test_a_due_plan_deposits_once_advances_and_triggers_the_follow_ups(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal, amount="300.00").json()
    scheduled = _make_due(db_session, plan["id"])

    now = datetime.now(UTC)
    assert AutoSaveService(db_session).run_due(now) == 1
    assert AutoSaveService(db_session).run_due(now) == 0  # nothing left to do

    db_session.expire_all()
    assert db_session.get(Goal, UUID(goal["id"])).saved_amount == Decimal("300.00")
    refreshed = db_session.get(AutoSavePlan, UUID(plan["id"]))
    assert ensure_aware(refreshed.next_run_at) > now and refreshed.failure_count == 0
    run = db_session.query(AutoSaveRun).one()
    assert run.status == "SUCCESS" and run.transaction_id is not None
    txn = db_session.get(Transaction, run.transaction_id)
    assert txn.idempotency_key == f"autosave:{plan['id']}:{ensure_aware(scheduled).isoformat()}"

    assert "Deposit successful" in _titles(db_session, user)
    assert db_session.query(GoalMilestone).filter_by(goal_id=UUID(goal["id"])).count() == 1  # 25 %
    assert client.get("/api/v1/streak", headers=headers).json()["current_streak"] == 1


def test_a_crash_between_deposit_and_bookkeeping_never_double_deposits(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal, amount="100.00").json()
    scheduled = _make_due(db_session, plan["id"])
    now = datetime.now(UTC)
    AutoSaveService(db_session).run_due(now)

    # Pretend the worker died after the deposit committed but before the plan advanced.
    db_session.expire_all()
    db_session.query(AutoSaveRun).delete()
    rewound = db_session.get(AutoSavePlan, UUID(plan["id"]))
    rewound.next_run_at = scheduled
    db_session.commit()

    AutoSaveService(db_session).run_due(now)
    db_session.expire_all()
    assert db_session.get(Goal, UUID(goal["id"])).saved_amount == Decimal("100.00")
    assert db_session.query(Transaction).filter_by(goal_id=UUID(goal["id"]), transaction_type="DEPOSIT").count() == 1


def test_a_run_that_is_too_late_is_recorded_as_missed_and_not_deposited(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal).json()
    _make_due(db_session, plan["id"], hours_late=72)

    AutoSaveService(db_session).run_due(datetime.now(UTC))
    db_session.expire_all()
    assert db_session.get(Goal, UUID(goal["id"])).saved_amount == Decimal("0.00")
    assert db_session.query(AutoSaveRun).one().status == "MISSED"
    assert ensure_aware(db_session.get(AutoSavePlan, UUID(plan["id"])).next_run_at) > datetime.now(UTC)


def test_a_paused_goal_skips_the_run_but_keeps_the_plan(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal).json()
    client.patch(f"/api/v1/goals/{goal['id']}/status", headers=headers, json={"status": "PAUSED"})
    _make_due(db_session, plan["id"])

    AutoSaveService(db_session).run_due(datetime.now(UTC))
    db_session.expire_all()
    assert db_session.query(AutoSaveRun).one().status == "SKIPPED"
    assert db_session.get(AutoSavePlan, UUID(plan["id"])).status == "ACTIVE"
    assert db_session.get(Goal, UUID(goal["id"])).saved_amount == Decimal("0.00")


def test_a_completed_goal_cancels_the_plan_and_tells_the_user(client, db_session, goal_and_headers):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal).json()
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("1000.00"))
    _make_due(db_session, plan["id"])

    AutoSaveService(db_session).run_due(datetime.now(UTC))
    db_session.expire_all()
    assert db_session.get(AutoSavePlan, UUID(plan["id"])).status == "CANCELLED"
    assert "Auto-save ended" in _titles(db_session, user)


def test_failures_back_off_then_pause_the_plan_and_notify(client, db_session, goal_and_headers, monkeypatch):
    user, goal, headers = goal_and_headers
    plan = _create_plan(client, headers, goal).json()
    _make_due(db_session, plan["id"])

    def boom(self, **kwargs):
        raise RuntimeError("payment source unavailable")

    monkeypatch.setattr(LedgerService, "deposit", boom)
    now = datetime.now(UTC)
    service = AutoSaveService(db_session)

    service.run_due(now)
    db_session.expire_all()
    first = db_session.get(AutoSavePlan, UUID(plan["id"]))
    assert (first.status, first.failure_count) == ("ACTIVE", 1)
    assert first.retry_at is not None and ensure_aware(first.retry_at) > now  # backing off
    assert service.run_due(now) == 0  # not retried until the backoff passes

    for attempt, expected_failures in ((now + timedelta(hours=1), 2), (now + timedelta(hours=5), 3)):
        service.run_due(attempt)
        db_session.expire_all()
        assert db_session.get(AutoSavePlan, UUID(plan["id"])).failure_count == expected_failures

    paused = db_session.get(AutoSavePlan, UUID(plan["id"]))
    assert paused.status == "PAUSED" and "payment source unavailable" in paused.pause_reason
    assert "Auto-save paused" in _titles(db_session, user)
    assert db_session.query(AutoSaveRun).one().attempts == 3

    monkeypatch.undo()
    resumed = client.patch(f"/api/v1/auto-save/{plan['id']}", headers=headers, json={"status": "ACTIVE"}).json()
    assert resumed["status"] == "ACTIVE" and resumed["failure_count"] == 0 and resumed["pause_reason"] is None
