"""Phase 4: the double-entry journal, the refund safety net, replay and
amount protection, reconciliation, deposit limits and fraud review."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.jobs import definitions
from app.jobs.runner import JobContext
from app.models.journal import JournalEntry, JournalLine
from app.models.notification import Notification
from app.models.payment import PaymentOrder
from app.models.reconciliation import ReconciliationException
from app.models.review_flag import ReviewFlag
from app.models.user import User
from app.models.withdrawal_request import WithdrawalRequest
from app.schemas.payment import PaymentWebhookPayload
from app.services.journal_checks import backfill_journal, check_journal
from app.services.journal_service import JournalImmutableError, JournalService, Line
from app.services.ledger_service import LedgerService
from app.services.payment_provider import MockPaymentProvider, SettlementItem, payment_provider
from app.services.payment_service import PaymentService, _canonical_payload
from app.services.reconciliation_service import ReconciliationService


def _goal(client, user, auth_headers, *, lock="EASY", target="1000.00"):
    return UUID(
        client.post(
            "/api/v1/goals", headers=auth_headers(user),
            json={"title": "G", "category": "C", "target_amount": target, "lock_type": lock},
        ).json()["id"]
    )


def _order(db_session, user, goal_id, amount="100.00"):
    return PaymentService(db_session).create_order(user=user, goal_id=goal_id, amount=Decimal(amount), idempotency_key=f"k-{uuid4().hex}")


def _capture(db_session, order, **extra):
    payload = PaymentWebhookPayload(
        event="payment.captured", provider_order_id=order.provider_order_id,
        provider_payment_id=extra.pop("payment_id", f"pay_{uuid4().hex[:12]}"), signature="", status="SUCCESS", **extra,
    )
    payload.signature = payment_provider.sign(_canonical_payload(payload))
    return PaymentService(db_session).process_webhook(payload)


def _ctx(db_session, redis_client):
    return JobContext(db=db_session, redis=redis_client, now=datetime.now(UTC))


# --- the journal ---------------------------------------------------------------------


def test_every_money_movement_posts_a_balanced_entry_and_the_books_agree(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers, target="100.00")
    ledger = LedgerService(db_session)
    deposit = ledger.deposit(user=user, goal_id=gid, amount=Decimal("100.00"))
    ledger.refund_deposit(transaction_id=deposit.id)
    ledger.deposit(user=user, goal_id=gid, amount=Decimal("100.00"))
    ledger.release_goal(user=user, goal_id=gid)

    journal = JournalService(db_session)
    assert journal.unbalanced_entries() == []
    kinds = sorted(e.kind for e in db_session.query(JournalEntry))
    assert kinds == ["DEPOSIT", "DEPOSIT", "REFUND", "WITHDRAWAL"]
    assert journal.balance(journal.user_account(user.id)) == Decimal("0.00")
    assert journal.balance(journal.psp()) == Decimal("0.00")
    assert check_journal(db_session) == []


def test_the_journal_tracks_what_we_owe_each_user(client, make_user, auth_headers, db_session):
    alice, bob = make_user(), make_user()
    ledger = LedgerService(db_session)
    ledger.deposit(user=alice, goal_id=_goal(client, alice, auth_headers), amount=Decimal("70.00"))
    ledger.deposit(user=bob, goal_id=_goal(client, bob, auth_headers), amount=Decimal("30.00"))
    journal = JournalService(db_session)
    assert journal.balance(journal.user_account(alice.id)) == Decimal("70.00")
    assert journal.balance(journal.user_account(bob.id)) == Decimal("30.00")
    assert journal.balance(journal.psp()) == Decimal("100.00")  # assets = liabilities


def test_unbalanced_entries_are_refused_and_posting_is_idempotent(db_session, make_user):
    journal = JournalService(db_session)
    user = make_user()
    psp, owed = journal.psp(), journal.user_account(user.id)
    with pytest.raises(ValueError):
        journal.post(kind="X", description="d", idempotency_key="k1", lines=[Line(psp, debit=Decimal("5")), Line(owed, credit=Decimal("4"))])
    first = journal.post(kind="X", description="d", idempotency_key="k2", lines=[Line(psp, debit=Decimal("5")), Line(owed, credit=Decimal("5"))])
    again = journal.post(kind="X", description="d", idempotency_key="k2", lines=[Line(psp, debit=Decimal("9")), Line(owed, credit=Decimal("9"))])
    assert first.id == again.id and db_session.query(JournalLine).count() == 2


def test_journal_rows_cannot_be_edited_or_deleted(db_session, make_user):
    journal = JournalService(db_session)
    user = make_user()
    entry = journal.post(kind="X", description="d", idempotency_key="immutable",
                         lines=[Line(journal.psp(), debit=Decimal("5")), Line(journal.user_account(user.id), credit=Decimal("5"))])
    db_session.commit()
    line = db_session.query(JournalLine).filter_by(entry_id=entry.id).first()
    line.credit = Decimal("1.00")
    with pytest.raises(JournalImmutableError):
        db_session.flush()
    db_session.rollback()
    db_session.delete(db_session.get(JournalEntry, entry.id))
    with pytest.raises(JournalImmutableError):
        db_session.flush()
    db_session.rollback()


def test_the_check_catches_a_balance_that_the_journal_does_not_explain(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    LedgerService(db_session).deposit(user=user, goal_id=gid, amount=Decimal("10.00"))
    assert check_journal(db_session) == []
    from app.models.goal import Goal

    db_session.get(Goal, gid).saved_amount = Decimal("999.00")
    db_session.commit()
    problems = check_journal(db_session)
    assert any("journal owes 10.00 but goals hold 999.00" in p for p in problems)


def test_backfill_posts_ledger_rows_that_predate_the_journal_exactly_once(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    ledger = LedgerService(db_session)
    ledger.deposit(user=user, goal_id=gid, amount=Decimal("40.00"))
    ledger.withdraw(user=user, goal_id=gid, amount=Decimal("15.00"))
    db_session.execute(text("DELETE FROM journal_lines"))
    db_session.execute(text("DELETE FROM journal_entries"))
    db_session.commit()
    db_session.expire_all()
    assert check_journal(db_session) != []

    assert backfill_journal(db_session) == 2
    assert backfill_journal(db_session) == 0
    assert check_journal(db_session) == []


# --- refund safety net (DEF-05) --------------------------------------------------------


def _paused_goal_order(client, db_session, make_user, auth_headers):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = _order(db_session, user, gid)
    client.patch(f"/api/v1/goals/{gid}/status", headers=auth_headers(user), json={"status": "PAUSED"})
    return user, gid, order


def test_a_capture_that_cannot_be_credited_is_parked_then_refunded(client, make_user, auth_headers, db_session, redis_client):
    user, gid, order = _paused_goal_order(client, db_session, make_user, auth_headers)
    attempt = _capture(db_session, order)
    assert attempt.status == "SUCCESS"

    db_session.expire_all()
    order = db_session.get(PaymentOrder, order.id)
    assert order.status == "NEEDS_REFUND" and order.captured_payment_id
    from app.models.goal import Goal

    assert db_session.get(Goal, gid).saved_amount == Decimal("0.00")  # not credited
    journal = JournalService(db_session)
    assert journal.balance(journal.suspense()) == Decimal("100.00")  # parked, not lost
    exception = db_session.query(ReconciliationException).one()
    assert (exception.kind, exception.status) == ("UNCREDITED_CAPTURE", "OPEN")
    assert "Payment will be refunded" in [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]

    assert definitions.refund_uncredited_payments(_ctx(db_session, redis_client)) == 1
    assert definitions.refund_uncredited_payments(_ctx(db_session, redis_client)) == 0  # done once
    db_session.expire_all()
    order = db_session.get(PaymentOrder, order.id)
    assert order.status == "REFUNDED" and order.refund_id.startswith("mock_refund_")
    assert journal.balance(journal.suspense()) == Decimal("0.00")
    assert db_session.query(ReconciliationException).one().status == "RESOLVED"
    assert check_journal(db_session) == []


def test_a_failed_refund_stays_queued_and_is_retried(client, make_user, auth_headers, db_session, redis_client, monkeypatch):
    user, gid, order = _paused_goal_order(client, db_session, make_user, auth_headers)
    _capture(db_session, order)

    def broken(self, **kwargs):
        raise RuntimeError("provider is down")

    monkeypatch.setattr(MockPaymentProvider, "refund", broken)
    assert definitions.refund_uncredited_payments(_ctx(db_session, redis_client)) == 0
    db_session.expire_all()
    assert db_session.get(PaymentOrder, order.id).status == "NEEDS_REFUND"

    monkeypatch.undo()
    assert definitions.refund_uncredited_payments(_ctx(db_session, redis_client)) == 1


def test_an_amount_mismatch_is_parked_not_credited(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = _order(db_session, user, gid, "100.00")
    _capture(db_session, order, amount=Decimal("250.00"), currency="INR")
    db_session.expire_all()
    assert db_session.get(PaymentOrder, order.id).status == "NEEDS_REFUND"
    exception = db_session.query(ReconciliationException).one()
    assert exception.actual_amount == Decimal("250.00") and "Captured 250.00" in exception.detail
    from app.models.goal import Goal

    assert db_session.get(Goal, gid).saved_amount == Decimal("0.00")


def test_a_late_capture_on_an_expired_order_is_still_credited(client, make_user, auth_headers, db_session, redis_client):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = _order(db_session, user, gid)
    order.created_at = datetime.now(UTC) - timedelta(hours=3)
    db_session.commit()
    assert definitions.expire_payment_orders(_ctx(db_session, redis_client)) == 1
    _capture(db_session, order)
    db_session.expire_all()
    assert db_session.get(PaymentOrder, order.id).status == "PAID"
    from app.models.goal import Goal

    assert db_session.get(Goal, gid).saved_amount == Decimal("100.00")


def test_a_replayed_event_id_is_acknowledged_but_never_applied_twice(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = _order(db_session, user, gid)
    _capture(db_session, order, event_id="evt_1", payment_id="pay_same")
    _capture(db_session, order, event_id="evt_1", payment_id="pay_same")
    _capture(db_session, order, event_id="evt_2", payment_id="pay_same")  # new event, order already PAID
    from app.models.goal import Goal
    from app.models.transaction import Transaction

    db_session.expire_all()
    assert db_session.get(Goal, gid).saved_amount == Decimal("100.00")
    assert db_session.query(Transaction).filter_by(goal_id=gid, transaction_type="DEPOSIT").count() == 1


def test_the_client_asserted_verify_callback_is_gone(client, make_user, auth_headers, db_session):
    user = make_user()
    order = _order(db_session, user, _goal(client, user, auth_headers))
    response = client.post(
        "/api/v1/payments/verify", headers=auth_headers(user),
        json={"payment_order_id": str(order.id), "provider_payment_id": "pay_x", "signature": "whatever"},
    )
    assert response.status_code == 404


# --- reconciliation -----------------------------------------------------------------------


class FakePSP(MockPaymentProvider):
    def __init__(self, items):
        super().__init__(settings.payment_webhook_secret)
        self.items = items

    def settlement_report(self, day, *, db=None):
        return self.items


def _item(order, **overrides):
    values = dict(provider_order_id=order.provider_order_id, provider_payment_id=f"pay_{uuid4().hex[:10]}",
                  amount=order.amount, currency="INR", status="CAPTURED", occurred_at=datetime.now(UTC))
    values.update(overrides)
    return SettlementItem(**values)


def test_matching_records_reconcile_cleanly_with_the_real_mock_flow(client, make_user, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "payment_sandbox_enabled", True)
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = client.post("/api/v1/payments/create-order", headers={**auth_headers(user), "Idempotency-Key": "recon-order-key-0001"},
                        json={"goal_id": str(gid), "amount": "60.00"}).json()
    client.post(f"/api/v1/payments/orders/{order['id']}/sandbox-complete", headers=auth_headers(user))
    run = ReconciliationService(db_session).reconcile_day(datetime.now(UTC).date())
    assert (run.status, run.psp_items, run.matched, run.exceptions_found) == ("OK", 1, 1, 0)


def test_every_kind_of_discrepancy_becomes_an_exception_once(client, make_user, auth_headers, db_session):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    paid = _order(db_session, user, gid, "10.00")
    _capture(db_session, paid)
    unpaid = _order(db_session, user, gid, "20.00")  # CREATED, never paid
    wrong_amount = _order(db_session, user, gid, "30.00")
    _capture(db_session, wrong_amount)
    no_credit = _order(db_session, user, gid, "40.00")
    _capture(db_session, no_credit)
    db_session.expire_all()
    db_session.get(PaymentOrder, no_credit.id).transaction_id = None
    db_session.commit()

    report = [
        _item(paid),  # fine
        _item(unpaid),  # captured at the PSP, our order is CREATED
        _item(wrong_amount, amount=Decimal("31.00")),
        _item(no_credit),
        SettlementItem("order_nobody_knows", "pay_ghost", Decimal("5.00"), "INR", "CAPTURED", datetime.now(UTC)),
    ]
    day = datetime.now(UTC).date()
    service = ReconciliationService(db_session, FakePSP(report))
    run = service.reconcile_day(day)
    kinds = sorted(e.kind for e in db_session.query(ReconciliationException))
    assert run.status == "EXCEPTIONS" and run.matched == 1
    assert kinds == ["AMOUNT_MISMATCH", "CREDIT_MISSING", "MISSING_LOCAL", "STATUS_MISMATCH"]

    service.reconcile_day(day)  # the same problems again: no duplicates
    assert db_session.query(ReconciliationException).count() == 4

    # We booked a payment the PSP never reported.
    run = ReconciliationService(db_session, FakePSP([])).reconcile_day(day)
    assert db_session.query(ReconciliationException).filter_by(kind="MISSING_AT_PSP").count() >= 1


def test_a_provider_outage_is_recorded_not_raised(db_session):
    class Down(MockPaymentProvider):
        def settlement_report(self, day, *, db=None):
            raise ConnectionError("gateway unreachable")

    run = ReconciliationService(db_session, Down(settings.payment_webhook_secret)).reconcile_day(date(2026, 12, 1))
    assert run.status == "FAILED" and "gateway unreachable" in run.error


def test_admin_resolves_exceptions_with_a_note(client, make_user, auth_headers, db_session):
    user = make_user()
    order = _order(db_session, user, _goal(client, user, auth_headers))
    ReconciliationService(db_session, FakePSP([_item(order, amount=Decimal("1.00"))])).reconcile_day(datetime.now(UTC).date())
    admin, stranger = auth_headers(make_user(role="ADMIN")), auth_headers(make_user())
    assert client.get("/api/v1/admin/reconciliation/exceptions", headers=stranger).status_code == 403
    items = client.get("/api/v1/admin/reconciliation/exceptions", headers=admin).json()
    assert len(items) == 1
    url = f"/api/v1/admin/reconciliation/exceptions/{items[0]['id']}/resolve"
    assert client.post(url, headers=admin, json={"note": "x"}).status_code == 422  # a real note is required
    assert client.post(url, headers=admin, json={"note": "Confirmed with the PSP: test payment"}).json()["status"] == "RESOLVED"
    assert client.post(url, headers=admin, json={"note": "again please"}).status_code == 409
    assert client.get("/api/v1/admin/reconciliation/exceptions", headers=admin).json() == []
    assert len(client.get("/api/v1/admin/reconciliation/runs", headers=admin).json()) == 1


# --- deposit limits -----------------------------------------------------------------------------


def test_deposit_limits_depend_on_kyc_tier(client, make_user, auth_headers, db_session, monkeypatch):
    monkeypatch.setattr(settings, "limit_single_deposit_pending", 500)
    monkeypatch.setattr(settings, "limit_monthly_deposit_pending", 800)
    monkeypatch.setattr(settings, "limit_single_deposit_verified", 5000)
    monkeypatch.setattr(settings, "limit_monthly_deposit_verified", 9000)
    user = make_user()
    user.kyc_status = "PENDING"
    db_session.commit()
    gid = _goal(client, user, auth_headers, target="100000.00")
    ledger = LedgerService(db_session)

    big = client.post("/api/v1/payments/create-order", headers={**auth_headers(user), "Idempotency-Key": "limit-order-key-0001"},
                      json={"goal_id": str(gid), "amount": "501.00"})
    assert big.status_code == 409 and big.json()["error"]["code"] == "LIMIT_EXCEEDED"
    assert big.json()["error"]["details"]["limit"] == "single_deposit"

    ledger.deposit(user=user, goal_id=gid, amount=Decimal("500.00"))
    over_month = client.post("/api/v1/payments/create-order", headers={**auth_headers(user), "Idempotency-Key": "limit-order-key-0002"},
                             json={"goal_id": str(gid), "amount": "400.00"})
    assert over_month.json()["error"]["details"]["limit"] == "monthly_deposit"

    verified = db_session.get(User, user.id)
    verified.kyc_status = "VERIFIED"
    db_session.commit()
    ledger.deposit(user=verified, goal_id=gid, amount=Decimal("4000.00"))  # now allowed


def test_a_payment_the_provider_already_captured_is_never_refused_by_a_limit(client, make_user, auth_headers, db_session, monkeypatch):
    user = make_user()
    gid = _goal(client, user, auth_headers)
    order = _order(db_session, user, gid, "400.00")
    monkeypatch.setattr(settings, "limit_single_deposit_pending", 100)
    monkeypatch.setattr(settings, "limit_monthly_deposit_pending", 100)
    _capture(db_session, order)
    db_session.expire_all()
    assert db_session.get(PaymentOrder, order.id).status == "PAID"


# --- fraud review ----------------------------------------------------------------------------------


def _request(client, user, goal_id, contact, auth_headers, amount="10.00"):
    return client.post(
        "/api/v1/withdrawals", headers={**auth_headers(user), "Idempotency-Key": f"fraud-test-{uuid4().hex}"},
        json={"goal_id": str(goal_id), "emergency_contact_id": str(contact.id), "amount": amount, "reason": "OTHER"},
    )


def test_a_withdrawal_with_a_just_activated_contact_is_held_for_review(client, make_user, auth_headers, db_session, make_contact):
    user = make_user()
    gid = _goal(client, user, auth_headers, lock="MEDIUM")
    LedgerService(db_session).deposit(user=user, goal_id=gid, amount=Decimal("500.00"))
    contact = make_contact(user)
    contact.activates_at = datetime.now(UTC) - timedelta(hours=2)  # became usable two hours ago
    db_session.commit()

    response = _request(client, user, gid, contact, auth_headers)
    assert response.status_code == 201
    flag = db_session.query(ReviewFlag).one()
    assert (flag.kind, flag.status) == ("NEW_CONTACT_WITHDRAWAL", "OPEN")
    assert "Withdrawal under review" in [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]

    request_id = UUID(response.json()["id"])
    request = db_session.get(WithdrawalRequest, request_id)
    request.status, request.cooldown_ends_at = "COOLDOWN", datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    held = client.post(f"/api/v1/withdrawals/{request_id}/complete", headers={**auth_headers(user), "Idempotency-Key": "held-complete-key-01"})
    assert (held.status_code, held.json()["error"]["code"]) == (409, "UNDER_REVIEW")

    from app.jobs.runner import JobContext as Ctx

    assert definitions.complete_due_withdrawals(Ctx(db=db_session, redis=None, now=datetime.now(UTC))) == 0  # the job leaves it alone

    admin = auth_headers(make_user(role="ADMIN"))
    assert client.get("/api/v1/admin/review-flags", headers=admin).json()[0]["kind"] == "NEW_CONTACT_WITHDRAWAL"
    assert client.post(f"/api/v1/admin/review-flags/{flag.id}/clear", headers=admin, json={"note": "Called the user, genuine"}).status_code == 200
    released = client.post(f"/api/v1/withdrawals/{request_id}/complete", headers={**auth_headers(user), "Idempotency-Key": "held-complete-key-02"})
    assert released.status_code == 200 and released.json()["status"] == "COMPLETED"


def test_blocking_a_flag_declines_the_request_and_keeps_the_money(client, make_user, auth_headers, db_session, make_contact):
    user = make_user()
    gid = _goal(client, user, auth_headers, lock="MEDIUM")
    LedgerService(db_session).deposit(user=user, goal_id=gid, amount=Decimal("500.00"))
    contact = make_contact(user)
    contact.activates_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()
    request_id = UUID(_request(client, user, gid, contact, auth_headers).json()["id"])
    flag = db_session.query(ReviewFlag).one()
    admin = auth_headers(make_user(role="ADMIN"))
    assert client.post(f"/api/v1/admin/review-flags/{flag.id}/block", headers=admin, json={"note": "Looks like takeover"}).status_code == 200
    db_session.expire_all()
    assert db_session.get(WithdrawalRequest, request_id).status == "REJECTED"
    assert "Withdrawal declined" in [n.title for n in db_session.query(Notification).filter_by(user_id=user.id)]
    from app.models.goal import Goal

    assert db_session.get(Goal, gid).saved_amount == Decimal("500.00")


def test_withdrawal_requests_are_limited_per_day(client, make_user, auth_headers, db_session, make_contact, monkeypatch):
    monkeypatch.setattr(settings, "withdrawal_requests_per_day", 2)
    user = make_user()
    contact = make_contact(user)
    statuses = []
    for _ in range(3):
        gid = _goal(client, user, auth_headers, lock="MEDIUM")
        LedgerService(db_session).deposit(user=user, goal_id=gid, amount=Decimal("100.00"))
        statuses.append(_request(client, user, gid, contact, auth_headers).status_code)
    assert statuses == [201, 201, 429]


# --- money mode / practice mode ---------------------------------------------------------------------


def test_app_config_tells_every_client_that_this_is_practice_money(client):
    body = client.get("/api/v1/meta/app-config").json()
    assert body["money_mode"] == "simulated" and body["practice_mode"] is True
    assert "not real money" in body["practice_label"].lower() and body["currency"] == "INR"


def test_real_money_mode_is_refused_until_the_rails_exist(monkeypatch):
    from pydantic import ValidationError

    from app.core.config import Settings

    monkeypatch.setenv("MONEY_MODE", "real")
    with pytest.raises(ValidationError, match="not supported yet"):
        Settings(_env_file=None)
    monkeypatch.setenv("MONEY_MODE", "bitcoin")
    with pytest.raises(ValidationError, match="simulated"):
        Settings(_env_file=None)
