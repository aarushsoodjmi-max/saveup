# Before SaveUp holds real money

SaveUp runs in **practice mode** (`MONEY_MODE=simulated`): balances are numbers in a database, nothing is held,
locked or paid out, and every screen says so. `MONEY_MODE=real` is deliberately refused at startup because the
things below do not exist yet. This list is an engineering view, **not legal advice**: have a lawyer who knows Indian
payments regulation confirm every legal item before launch.

## 1. Legal and regulatory (decide first; these determine the architecture)
- [ ] Whether holding users' savings, and releasing them under conditions, is a regulated activity for you (payment
      aggregation, prepaid instruments, deposit-taking and similar rules), and which licensed partner structure
      (escrow/nodal account with a bank or licensed entity) makes it lawful.
- [ ] KYC/AML obligations and which verification levels are required before which limits.
- [ ] Data protection (DPDP Act): consent, purpose limitation, retention, breach notification, a grievance officer.
- [ ] Terms of service, privacy policy, lock-in and early-withdrawal terms, refund policy, grievance redressal. The
      lock-rule wording served by `GET /meta/lock-rules` is a draft awaiting this review.
- [ ] Tax treatment of anything we charge (GST on fees) and any interest or returns (none are offered today).

## 2. Partners and credentials (none exist in this repo)
- [ ] Payment gateway account (test and live), webhook secret, settlement reports.
- [ ] Payout rail and beneficiary verification (penny-drop / UPI name match).
- [ ] KYC provider.
- [ ] Bank / escrow partner.

## 3. Engineering: what exists, what does not

| Capability | State |
|---|---|
| Server-authoritative payment completion (the client never asserts success) | Done (sandbox provider; the legacy client callback is off) |
| Idempotent money endpoints, replay protection on provider event ids | Done |
| Amount / currency cross-check against the order | Done |
| Captured-but-uncreditable payments parked and refunded (`NEEDS_REFUND` → `REFUNDED`) | Done, against the mock provider |
| Append-only double-entry journal; integrity job (books balance, match goal balances) | Done |
| Daily reconciliation framework with an exception queue and resolve-with-note | Done, tested against fake provider reports |
| Deposit limits by KYC tier | Done (numbers are placeholders) |
| Withdrawal velocity limit and review queue (new-contact rule) | Done |
| **A real gateway adapter** (create order, verify checkout + webhook signatures, refunds, settlement API) | **Not built.** Must be exercised against the gateway's test mode before any live use |
| **Payouts** (beneficiaries, payout state machine, failure and retry handling) | **Not built.** Withdrawals today only move numbers |
| **Auto-save mandates** (e-mandate / UPI AutoPay) | **Not built.** Auto-save deposits straight into the ledger |
| **KYC integration** and the age gate | **Not built.** `kyc_status` is set by an admin |
| Fees and GST, statements, chargeback/dispute workflow | Not built |
| Period close, immutable audit log of admin actions, secrets rotation, penetration test | Not built |

## 4. To switch on
1. Complete sections 1 and 2.
2. Build the missing items in section 3 behind `MONEY_MODE=real`, with tests against the gateway's test mode.
3. Run reconciliation daily in staging with real test payments for at least a few weeks; zero open exceptions.
4. Only then remove the startup refusal in `app/core/config.py` and the "practice mode" labelling.
