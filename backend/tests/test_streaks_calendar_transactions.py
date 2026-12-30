"""Streaks computed on read, per-user timezones, the savings calendar,
transaction filters and the CSV statement."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.models.streak import Streak
from app.models.transaction import Transaction
from app.models.user_settings import UserSettings
from app.services.ledger_service import LedgerService
from app.services.streak_service import StreakService


@pytest.fixture()
def goal_id(client, make_user, auth_headers, db_session):
    user = make_user()
    headers = auth_headers(user)
    goal = client.post(
        "/api/v1/goals", headers=headers,
        json={"title": "G", "category": "C", "target_amount": "100000.00", "lock_type": "EASY"},
    ).json()
    return user, headers, UUID(goal["id"])


def _set_tz(db_session, user, tz):
    db_session.add(UserSettings(user_id=user.id, timezone=tz, language="en", theme="dark",
                                notify_reminders=True, notify_goals=True, notify_payments=True, notify_achievements=True))
    db_session.commit()


def _backdate(db_session, goal_id, when: datetime, amount="10.00", user=None):
    txn = db_session.query(Transaction).filter_by(goal_id=goal_id).order_by(Transaction.created_at.desc()).first()
    txn.created_at = when
    db_session.commit()
    return txn


# --- streaks ------------------------------------------------------------------------


def test_a_lapsed_streak_shows_zero_immediately_but_keeps_the_best(client, db_session, goal_id):
    user, headers, gid = goal_id
    today = datetime.now(UTC).date()
    db_session.add(Streak(user_id=user.id, current_streak=9, best_streak=12, last_saved_date=today - timedelta(days=3)))
    db_session.commit()
    body = client.get("/api/v1/streak", headers=headers).json()
    assert (body["current_streak"], body["best_streak"], body["at_risk"]) == (0, 12, False)


def test_a_streak_that_was_alive_yesterday_is_at_risk_today(client, db_session, goal_id):
    user, headers, gid = goal_id
    db_session.add(Streak(user_id=user.id, current_streak=4, best_streak=4, last_saved_date=datetime.now(UTC).date() - timedelta(days=1)))
    db_session.commit()
    body = client.get("/api/v1/streak", headers=headers).json()
    assert (body["current_streak"], body["at_risk"]) == (4, True)


def test_consecutive_days_extend_and_a_gap_resets(db_session, goal_id, monkeypatch):
    user, _, _ = goal_id
    import app.services.streak_service as module

    service = StreakService(db_session)
    days = [datetime(2026, 12, 20, 10, tzinfo=UTC), datetime(2026, 12, 20, 15, tzinfo=UTC),
            datetime(2026, 12, 21, 10, tzinfo=UTC), datetime(2026, 12, 25, 10, tzinfo=UTC)]
    results = []
    for moment in days:
        monkeypatch.setattr(module, "utc_now", lambda moment=moment: moment)
        results.append(service.record_deposit(user.id).current_streak)
    assert results == [1, 1, 2, 1]  # same day counts once; the gap restarts at 1
    assert service.get_for_user(user.id).best_streak == 2


def test_the_streak_day_is_the_users_local_day(db_session, goal_id, monkeypatch):
    """23:00 UTC on the 20th is already the 21st in Auckland."""
    user, _, _ = goal_id
    _set_tz(db_session, user, "Pacific/Auckland")
    import app.services.streak_service as module

    monkeypatch.setattr(module, "utc_now", lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC))
    streak = StreakService(db_session).record_deposit(user.id)
    assert streak.last_saved_date == date(2026, 12, 21)


def test_weekly_and_monthly_streaks_count_consecutive_periods(client, db_session, goal_id):
    user, headers, gid = goal_id
    ledger = LedgerService(db_session)
    now = datetime.now(UTC)
    for weeks_ago in (0, 1, 2, 4):  # a gap before week 4: run is 3
        ledger.deposit(user=user, goal_id=gid, amount=Decimal("10.00"))
        _backdate(db_session, gid, now - timedelta(weeks=weeks_ago))
    body = client.get("/api/v1/streak", headers=headers).json()
    assert body["weekly_streak"] == 3
    assert body["monthly_streak"] >= 1


# --- calendar -----------------------------------------------------------------------


def test_calendar_groups_deposits_by_local_day(client, db_session, goal_id):
    user, headers, gid = goal_id
    _set_tz(db_session, user, "Asia/Kolkata")
    ledger = LedgerService(db_session)
    # 20:00 UTC on the 20th is 01:30 IST on the 21st.
    for amount, when in (("100.00", datetime(2026, 12, 20, 20, 0, tzinfo=UTC)),
                         ("50.00", datetime(2026, 12, 21, 4, 0, tzinfo=UTC)),
                         ("25.00", datetime(2026, 12, 23, 4, 0, tzinfo=UTC))):
        ledger.deposit(user=user, goal_id=gid, amount=Decimal(amount))
        _backdate(db_session, gid, when)
    body = client.get("/api/v1/calendar", headers=headers, params={"from": "2026-12-19", "to": "2026-12-24"}).json()
    assert body["timezone"] == "Asia/Kolkata"
    assert {d["date"]: (d["deposit_total"], d["deposit_count"]) for d in body["days"]} == {
        "2026-12-21": ("150.00", 2), "2026-12-23": ("25.00", 1)}


def test_calendar_validates_the_range(client, goal_id):
    _, headers, _ = goal_id
    assert client.get("/api/v1/calendar", headers=headers, params={"from": "2026-12-24", "to": "2026-12-01"}).status_code == 422
    assert client.get("/api/v1/calendar", headers=headers, params={"from": "2020-01-01", "to": "2026-12-01"}).status_code == 422


# --- transactions -------------------------------------------------------------------


def test_transaction_filters_by_status_and_local_date(client, db_session, goal_id):
    user, headers, gid = goal_id
    ledger = LedgerService(db_session)
    for when in (datetime(2026, 12, 1, 8, tzinfo=UTC), datetime(2026, 12, 10, 8, tzinfo=UTC)):
        ledger.deposit(user=user, goal_id=gid, amount=Decimal("10.00"))
        _backdate(db_session, gid, when)
    ledger.withdraw(user=user, goal_id=gid, amount=Decimal("5.00"))

    def count(**params):
        return client.get("/api/v1/transactions", headers=headers, params=params).json()["meta"]["total"]

    assert count() == 3
    assert count(transaction_type="DEPOSIT") == 2
    assert count(status="SUCCESS") == 3 and count(status="FAILED") == 0
    assert count(date_from="2026-12-05", date_to="2026-12-31") == 2  # the 10 Dec deposit + today's withdrawal
    assert count(date_from="2026-12-01", date_to="2026-12-01") == 1
    assert client.get("/api/v1/transactions", headers=headers, params={"date_from": "2026-12-09", "date_to": "2026-12-01"}).status_code == 422
    assert client.get("/api/v1/transactions", headers=headers, params={"status": "NOPE"}).status_code == 422


def test_csv_statement_is_scoped_localised_and_formula_safe(client, make_user, auth_headers, db_session, goal_id):
    user, headers, gid = goal_id
    ledger = LedgerService(db_session)
    ledger.deposit(user=user, goal_id=gid, amount=Decimal("10.00"), reference_type="=HYPERLINK(\"http://evil\")")
    other = make_user()
    stranger_goal = client.post("/api/v1/goals", headers=auth_headers(other),
                                json={"title": "X", "category": "Y", "target_amount": "10.00", "lock_type": "EASY"}).json()
    ledger.deposit(user=other, goal_id=UUID(stranger_goal["id"]), amount=Decimal("7.00"))

    response = client.get("/api/v1/transactions/export.csv", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("date_time,type,status,amount_inr")
    assert len(lines) == 2 and "10.00" in lines[1] and "7.00" not in response.text
    assert "'=HYPERLINK" in lines[1]  # neutralised, not executable in a spreadsheet
    assert client.get("/api/v1/transactions/export.csv").status_code == 401
