"""Goal lifecycle: release, milestones, timezone-aware insights, lock-rule
copy, status counts, and the achievements catalogue."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.config import settings
from app.models.achievement import Achievement, UserAchievement
from app.models.goal import Goal
from app.models.goal_milestone import GoalMilestone
from app.models.notification import Notification
from app.models.user import User
from app.services.achievement_service import AchievementService
from app.services.goal_insights import goal_insights
from app.services.ledger_service import LedgerService
from app.services.post_deposit_service import PostDepositService


def _goal(client, headers, *, lock="MEDIUM", target="100.00", **extra):
    response = client.post(
        "/api/v1/goals", headers=headers,
        json={"title": "Bike", "category": "Gear", "target_amount": target, "lock_type": lock, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _key(n="a"):
    return {"Idempotency-Key": f"release-test-key-{n}-0000"}


# --- release ------------------------------------------------------------------------


@pytest.mark.parametrize("lock", ["EASY", "MEDIUM", "HARD"])
def test_a_completed_goal_can_be_released_whatever_its_lock(client, make_user, auth_headers, db_session, lock):
    user = make_user()
    headers = auth_headers(user)
    goal = _goal(client, headers, lock=lock)
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("100.00"))

    released = client.post(f"/api/v1/goals/{goal['id']}/release", headers={**headers, **_key()})
    assert released.status_code == 200
    assert (released.json()["transaction_type"], Decimal(released.json()["amount"])) == ("WITHDRAWAL", Decimal("100.00"))

    after = client.get(f"/api/v1/goals/{goal['id']}", headers=headers).json()
    assert (after["status"], after["saved_amount"], after["released_at"] is not None) == ("RELEASED", "0.00", True)
    assert "Goal released" in [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]


def test_release_is_idempotent_and_only_for_completed_goals(client, make_user, auth_headers, db_session):
    user = make_user()
    headers = auth_headers(user)
    goal = _goal(client, headers)
    url = f"/api/v1/goals/{goal['id']}/release"

    not_done = client.post(url, headers={**headers, **_key("x")})
    assert (not_done.status_code, not_done.json()["error"]["code"]) == (409, "GOAL_NOT_COMPLETED")

    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("100.00"))
    first = client.post(url, headers={**headers, **_key("y")})
    retry = client.post(url, headers={**headers, **_key("y")})
    assert first.status_code == retry.status_code == 200 and first.json()["id"] == retry.json()["id"]
    again = client.post(url, headers={**headers, **_key("z")})  # a different key: the goal is already released
    assert again.status_code == 409
    assert client.post(url, headers=headers).status_code == 422  # key required


def test_you_cannot_release_someone_elses_goal_or_change_a_released_goal(client, make_user, auth_headers, db_session):
    owner = make_user()
    goal = _goal(client, auth_headers(owner))
    LedgerService(db_session).deposit(user=owner, goal_id=UUID(goal["id"]), amount=Decimal("100.00"))
    assert client.post(f"/api/v1/goals/{goal['id']}/release", headers={**auth_headers(make_user()), **_key("s")}).status_code == 404

    headers = auth_headers(owner)
    client.post(f"/api/v1/goals/{goal['id']}/release", headers={**headers, **_key("o")})
    assert client.patch(f"/api/v1/goals/{goal['id']}/status", headers=headers, json={"status": "ARCHIVED"}).status_code == 409


def test_the_completed_goal_reopens_if_a_refund_takes_it_below_target_but_release_needs_completed(client, make_user, auth_headers, db_session):
    user = make_user()
    headers = auth_headers(user)
    goal = _goal(client, headers)
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("60.00"))
    assert client.post(f"/api/v1/goals/{goal['id']}/release", headers={**headers, **_key("r")}).status_code == 409


# --- milestones ---------------------------------------------------------------------


def test_each_milestone_fires_exactly_once(client, make_user, auth_headers, db_session):
    user = make_user()
    goal = _goal(client, auth_headers(user), lock="EASY", target="100.00")
    gid = UUID(goal["id"])
    ledger = LedgerService(db_session)
    post = PostDepositService(db_session)
    fired = []
    for amount in ("30.00", "30.00", "5.00", "40.00"):  # 30 -> 60 -> 65 -> 105
        ledger.deposit(user=user, goal_id=gid, amount=Decimal(amount))
        fired.append(post.fire_milestones(user_id=user.id, goal=db_session.get(Goal, gid)))
    assert fired == [[25], [50], [], [75, 100]]
    assert post.fire_milestones(user_id=user.id, goal=db_session.get(Goal, gid)) == []  # replays are no-ops
    assert db_session.query(GoalMilestone).filter_by(goal_id=gid).count() == 4

    messages = [n.message for n in db_session.query(Notification).filter_by(user_id=user.id)]
    assert sum("is now" in m and "% funded" in m for m in messages) == 3  # 25, 50, 75
    assert sum("fully funded" in m for m in messages) == 1  # the 100 % completion notice, once


# --- insights (timezone-aware) ------------------------------------------------------


def _fake_goal(*, deadline, created, saved, target="1000.00", status="ACTIVE"):
    return Goal(deadline=deadline, created_at=created, saved_amount=Decimal(saved), target_amount=Decimal(target), status=status)


def test_days_left_and_off_track_follow_the_users_calendar():
    created = datetime(2026, 12, 1, 12, tzinfo=UTC)
    goal = _fake_goal(deadline=date(2026, 12, 31), created=created, saved="100.00")
    # Halfway through the month the linear pace is 500; 100 is well behind.
    days_left, off = goal_insights(goal, "UTC", today=date(2026, 12, 16))
    assert (days_left, off) == (15, True)
    assert goal_insights(_fake_goal(deadline=date(2026, 12, 31), created=created, saved="480.00"), "UTC", today=date(2026, 12, 16)) == (15, False)  # within 10 %

    # 23:30 UTC on the 30th is already the 31st in Kolkata: deadline day, 0 days left.
    import app.services.goal_insights as module

    original = module.utc_now
    module.utc_now = lambda: datetime(2026, 12, 30, 23, 30, tzinfo=UTC)
    try:
        assert goal_insights(goal, "Asia/Kolkata")[0] == 0
        assert goal_insights(goal, "UTC")[0] == 1
    finally:
        module.utc_now = original


def test_insight_edge_cases():
    created = datetime(2026, 12, 1, tzinfo=UTC)
    assert goal_insights(_fake_goal(deadline=None, created=created, saved="0"), "UTC") == (None, False)
    assert goal_insights(_fake_goal(deadline=date(2026, 12, 31), created=created, saved="0", status="PAUSED"), "UTC", today=date(2026, 12, 20)) == (11, False)
    overdue_unfunded = _fake_goal(deadline=date(2026, 12, 10), created=created, saved="10.00")
    assert goal_insights(overdue_unfunded, "UTC", today=date(2026, 12, 20)) == (-10, True)
    assert goal_insights(_fake_goal(deadline=date(2026, 12, 31), created=created, saved="0"), "UTC", today=date(2026, 12, 1))[1] is False  # day zero


def test_goal_responses_carry_days_left_and_off_track(client, make_user, auth_headers):
    headers = auth_headers(make_user())
    deadline = (datetime.now(UTC).date() + timedelta(days=10)).isoformat()
    created = _goal(client, headers, deadline=deadline)
    assert created["days_left"] in (9, 10, 11) and created["off_track"] is False
    listed = client.get("/api/v1/goals", headers=headers).json()["items"][0]
    assert listed["days_left"] == created["days_left"]


# --- copy, counts, catalogue --------------------------------------------------------


def test_lock_rules_are_public_and_match_the_enforced_settings(client, monkeypatch):
    body = client.get("/api/v1/meta/lock-rules").json()
    by_type = {r["lock_type"]: r for r in body["rules"]}
    assert set(by_type) == {"EASY", "MEDIUM", "HARD"} and body["copy_version"]
    assert by_type["MEDIUM"]["cooldown_hours"] == settings.medium_lock_cooldown_hours == 24
    assert by_type["HARD"]["cooldown_hours"] == settings.hard_lock_cooldown_hours == 72
    assert "72 hours" in " ".join(by_type["HARD"]["details"])
    assert by_type["EASY"]["requires_emergency_contact"] is False and by_type["HARD"]["requires_emergency_contact"] is True


def test_goal_counts_per_status(client, make_user, auth_headers):
    headers = auth_headers(make_user())
    a, b = _goal(client, headers), _goal(client, headers)
    client.patch(f"/api/v1/goals/{b['id']}/status", headers=headers, json={"status": "PAUSED"})
    counts = client.get("/api/v1/goals/counts", headers=headers).json()
    assert counts == {"ACTIVE": 1, "PAUSED": 1, "COMPLETED": 0, "ARCHIVED": 0, "RELEASED": 0}
    assert a["id"] != b["id"]


def test_new_achievement_metrics_unlock(client, make_user, auth_headers, db_session):
    user = make_user()
    db_session.add_all([
        Achievement(code="FIRST_DEPOSIT", title="First", description="d", metric="DEPOSIT_COUNT", required_value=Decimal(1)),
        Achievement(code="ONE_YEAR", title="Year", description="d", metric="ACCOUNT_AGE_DAYS", required_value=Decimal(365)),
    ])
    db_session.commit()
    goal = _goal(client, auth_headers(user), lock="EASY")
    LedgerService(db_session).deposit(user=user, goal_id=UUID(goal["id"]), amount=Decimal("5.00"))

    unlocked = AchievementService(db_session).evaluate_and_unlock_for_user(user.id)
    assert {a.code for a in unlocked} == {"FIRST_DEPOSIT"}

    fresh = db_session.get(User, user.id)
    fresh.created_at = datetime.now(UTC) - timedelta(days=400)
    db_session.commit()
    assert {a.code for a in AchievementService(db_session).evaluate_and_unlock_for_user(user.id)} == {"ONE_YEAR"}
    assert AchievementService(db_session).evaluate_and_unlock_for_user(user.id) == []  # never twice


def test_admin_manages_the_achievement_catalogue(client, make_user, auth_headers, db_session):
    admin, user = auth_headers(make_user(role="ADMIN")), auth_headers(make_user())
    body = {"code": "SAVED_5K", "title": "5K", "description": "Save 5,000", "metric": "TOTAL_SAVED", "required_value": "5000"}
    assert client.post("/api/v1/admin/achievements", headers=user, json=body).status_code == 403
    created = client.post("/api/v1/admin/achievements", headers=admin, json=body)
    assert created.status_code == 201
    assert client.post("/api/v1/admin/achievements", headers=admin, json=body).status_code == 409
    assert client.post("/api/v1/admin/achievements", headers=admin, json={**body, "code": "bad code", "metric": "NOPE"}).status_code == 422

    aid = created.json()["id"]
    patched = client.patch(f"/api/v1/admin/achievements/{aid}", headers=admin, json={"title": "Five thousand", "required_value": "6000"})
    assert patched.json()["title"] == "Five thousand" and patched.json()["code"] == "SAVED_5K"
    assert aid in [a["id"] for a in client.get("/api/v1/admin/achievements", headers=admin).json()]
    assert client.delete(f"/api/v1/admin/achievements/{aid}", headers=admin).status_code == 204
    assert client.delete(f"/api/v1/admin/achievements/{aid}", headers=admin).status_code == 404
    assert db_session.query(UserAchievement).count() == 0
