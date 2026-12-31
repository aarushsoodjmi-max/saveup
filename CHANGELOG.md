# Changelog — SaveUp

## Phase 5 (2026-12-30)

- Added rate limiting, SMS abuse controls, security headers, JWT key rotation, admin TOTP / audit / four-eyes, data export.
- **Breaking for production:** `ADMIN_MFA_KEY` is required; admins need TOTP; KYC changes and withdrawal overrides need a second admin.
- Fixed CI: npm audit advisory; Android config pointed at local machine paths.

## Unreleased — Phase 4: money safety (2026-12-27)

D1 (real vs simulated money) was not stated, so this took the **simulated-money branch** and built the money-safety
infrastructure that is needed either way. **Nothing here lets SaveUp hold real money**: `MONEY_MODE=real` is refused at
startup, and `docs/real_money_checklist.md` lists the legal, partner and engineering work that stands between here and
that. Backend verified: **229 tests (91 % coverage), 12 consecutive clean runs**, migrations round-trip, live smoke test
extended (practice mode, legacy callback gone, limits) passes with the journal check and reconciliation clean afterwards.

### Added
- **Practice mode:** `MONEY_MODE=simulated` (default), `GET /meta/app-config` (public), a "Practice mode: not real money"
  banner in the app (dashboard and every screen with the shared header) and a notice on the website landing page and
  the contact approval page.
- **Double-entry journal:** accounts (`PSP_RECEIVABLE`, `SUSPENSE`, `USER:<id>`), balanced append-only entries posted in the
  same transaction as every deposit, withdrawal, release and refund; an integrity job (books balance and equal goal
  balances); an idempotent backfill for older rows.
- **Refund safety net (DEF-05):** a payment captured but not creditable (goal paused/archived, amount mismatch) becomes
  `NEEDS_REFUND`, is parked in suspense, the user is told, and a job refunds it (retried if the provider fails). A late
  capture on an expired order is credited.
- **Webhook hardening:** provider `event_id` replay protection, optional `amount`/`currency` cross-check, and the
  client-asserted `/payments/verify` callback is off (`PAYMENT_LEGACY_VERIFY_ENABLED`).
- **Reconciliation:** daily comparison of the provider's settlement report with `payment_orders` and the ledger
  (missing, amount, status and missing-credit mismatches), an exception queue, `GET /admin/reconciliation/*` and
  resolve-with-note.
- **Deposit limits by KYC tier** (single and monthly), never applied to money a provider already captured.
- **Fraud controls:** a daily cap on withdrawal requests, and a review flag that *holds* a withdrawal made soon after
  its contact became usable; admin queue to clear or block (`/admin/review-flags`).
- Jobs: `refund_uncredited_payments`, `reconcile_payments`, `check_journal_integrity`, `backfill_journal_entries`.
- Migration `d5e6f7a8b9c0`; `docs/real_money_checklist.md`.

### Fixed
- **The test suite wiped whatever database `DATABASE_URL` pointed at (DEF-33).** It now uses its own URLs and refuses a
  database not named `*_test` or Redis db 0.
- A race creating a journal account concurrently (found by the existing concurrent-deposit test).

### Changed
- `PAYMENT_SANDBOX_ENABLED` is now allowed in production *only* with `MONEY_MODE=simulated` (a public practice-mode launch needs it).

### Not done
Everything real-money: licensing, a gateway adapter, payouts, KYC and age gate, mandates, fees/GST, chargebacks, period
close, device binding. See `docs/real_money_checklist.md`. The Flutter banner is unverified (no SDK here).

---

## Unreleased — Phase 3: finish the product (2026-12-23)

Backend verified on MySQL 8.0 / Redis 7: **204 tests (90 % coverage), stable over 6 consecutive runs**; migrations
apply, `alembic check` is clean and downgrade/upgrade round-trips; the live smoke test now covers auto-save, release,
settings, lock rules, streak and sessions. The Flutter additions are **written but not yet compiled or run**.

### Added
- **Auto-save** (`/auto-save`): weekly or monthly plans in the user's timezone. Each occurrence deposits under the key
  `autosave:{plan}:{scheduled_for}`, so crashes and duplicate workers cannot double-deposit; runs more than 24 h late are
  recorded MISSED; failures back off (5/30/120 min) and pause the plan after 3 with a notification.
- **Background jobs** (`python -m app.jobs worker|run|list|health`, `worker` in compose): Redis-locked, due-check repeated
  after locking, every run recorded in `job_runs`, `GET /admin/jobs` with a lateness flag. Jobs: withdrawal completion,
  auto-save, payment-order expiry, ledger invariant check, token purge, account purge, deposit / deadline / streak reminders.
- **Goal release** (`POST /goals/{id}/release`): take the whole balance out of a COMPLETED goal, any lock type; goal becomes
  `RELEASED`. **Milestones** (25/50/75/100) fire once each. `days_left` and `off_track` on every goal, computed in the
  user's timezone. `GET /goals/counts`. `GET /meta/lock-rules` serves the lock copy from the enforced settings.
- **Streaks and calendar:** the streak shown is computed on read (a lapsed streak is 0 immediately), plus weekly/monthly
  streaks and `at_risk`; `GET /calendar`; transaction filters (status, date range) and a CSV statement.
- **Achievements:** seeded catalogue of 8, new metrics (`DEPOSIT_COUNT`, `ACCOUNT_AGE_DAYS`), admin CRUD.
- **Settings, devices, sessions:** `GET/PUT /settings` (timezone, language, theme, per-type toggles, quiet hours),
  notification preferences honoured (withdrawal/security alerts cannot be switched off), device registration with push
  tokens, `/auth/sessions`, revoke, `logout-all`, new-device alert (notification + SMS), change phone number
  (code to *both* numbers).
- **Account deletion:** OTP-confirmed, blocked while money or an open withdrawal exists, 7-day cool-off, then personal data
  is anonymised and the ledger is kept.
- Flutter: notifications inbox (dashboard bell), settings & security screen, auto-save card and release banner on goal detail,
  models and repositories for all of the above, contract tests extended to the new models.
- Migration `c4d5e6f7a8b9`; new settings listed in `backend/.env.example`.

### Fixed
- **Ending one session logged the person out everywhere (DEF-32):** presenting a token that was revoked on purpose
  (logout / "sign out this device") triggered the theft response and revoked every session. Only a reused *rotated* token does now.
- Streak day boundaries use the user's timezone, not UTC.
- Deposits made by auto-save now get the same follow-ups (notification, milestones, streak, achievements) as paid deposits.

### Not done in Phase 3 (see Dev_Map)
FCM transport (needs Firebase credentials); web-accessible account-deletion page; app screens for calendar, achievements,
history filters, goal tabs, profile editing, theme/language, PIN/biometric lock; profile pictures and goal images;
a confirmation delay on release (decision D2); legal review of the lock-rule copy. Datetimes in older responses still
carry no timezone marker (DEF-31).

---

## Unreleased — Phase 2: close the correctness and trust holes (2026-12-22)

Backend verified on MySQL 8.0 / Redis 7: **131 tests pass (87 % coverage), stable over 15 consecutive runs**; migrations
apply, `alembic check` is clean, downgrade to base and back works; a live end-to-end smoke test
(`scripts/e2e_smoke.py`) passes. The Flutter changes and the hosted approval page are **written but not yet run**
(no Flutter SDK or browser in the build sandbox); `flutter analyze/test` is the first thing to run.

### Security
- **Production fails closed (DEF-09).** `ENVIRONMENT=production` refuses to start on placeholder or short or reused
  secrets, `DEBUG`/`OTP_DEBUG_EXPOSE`/`PAYMENT_SANDBOX_ENABLED` on, localhost CORS, non-https `PUBLIC_WEB_URL`, weak DB
  password, or shortened cooling-off/activation periods. `DEBUG` and `OTP_DEBUG_EXPOSE` now default to off.
- **Approval codes can no longer be brute-forced (DEF-03).** Resends are capped (3) with a cooldown, wrong guesses are
  never reset by a resend, the request locks after 5 wrong codes (owner is notified), the public endpoints are throttled
  per request and per IP, and every kind of bad link returns the same error.
- **Emergency contacts are verified (DEF-04).** OTP verification, no own number, no duplicates, max 5, a 24 h activation
  delay, and the owner is alerted in-app **and by SMS** whenever contacts change.
- **Contacts approve through a signed link (DEF-27).** The old id-addressed approve/reject endpoints are removed. The SMS
  carries an HMAC-signed link (48 h) plus the code; new `GET/POST /public/approvals/{token}/...` endpoints and a hosted
  page at `web/app/approve/[token]`.
- **Money-moving POSTs require a valid `Idempotency-Key`** (`create-order`, `goals/{id}/withdraw`, `POST /withdrawals`
  with real replay, `withdrawals/{id}/complete`). Request bodies over 64 KB get 413.
- Non-ASCII payment signature is a 401, not a 500 (DEF-22); duplicate e-mail is a 409 (DEF-24).

### Fixed
- **Refresh-token race (DEF-08):** a token rotated in the last 10 s that is presented again is treated as a retry, not
  theft (never after logout); later reuse still revokes the whole chain.
- **Deposits (DEF-01):** `POST /payments/orders/{id}/sandbox-complete` lets the signed-in app ask the *server* to
  complete a mock payment (own orders only, off unless `PAYMENT_SANDBOX_ENABLED`). `/payments/verify` is deprecated.
- **Reason codes (DEF-26):** the app used three codes the API rejects; it now sends the backend's codes.
- Health: `/health/live` and `/health/ready` (503 when MySQL or Redis is down); `/health` is the readiness alias (DEF-25).
- MySQL stores whole seconds, which made two time comparisons (resend cooldown, refresh grace of 0) off by up to a
  second; both now handle it.

### Added
- `tests/test_contract.py`: fails CI when the Flutter source drifts from the backend (enum values, endpoint paths, JSON
  keys each Dart model reads). Mutation-checked against four injected regressions.
- `scripts/e2e_smoke.py` + `make smoke` + a CI step: signup, goals, sandbox deposit, contact verification, link approval,
  cooldown, completion and idempotent retries over real HTTP.
- Flutter: error-envelope parsing with a code→message map, single-flight token refresh, idempotency keys per user
  action, contact verification UI in Profile, usable/unusable contacts in the withdrawal picker, unit tests.
- New settings (see `backend/.env.example`): `APPROVAL_LINK_SECRET`, `PUBLIC_WEB_URL`, `APPROVAL_LINK_TTL_HOURS`,
  `EMERGENCY_CONTACT_ACTIVATION_HOURS`, `MEDIUM/HARD_LOCK_COOLDOWN_HOURS`, resend/lockout/throttle limits,
  `PAYMENT_SANDBOX_ENABLED`, `MAX_REQUEST_BODY_BYTES`, `REFRESH_REUSE_GRACE_SECONDS`. Web: `NEXT_PUBLIC_API_URL`.
- Migration `9f3c1a7e5b20`.

### Upgrade notes
- **Existing emergency contacts become unusable until verified** (they were never verified). Users re-verify them from Profile.
- Set `APPROVAL_LINK_SECRET` (and `PUBLIC_WEB_URL`) before enabling the emergency flow; it must differ from the other secrets.
- Older app builds will get 422 on money-moving calls (no `Idempotency-Key`) and cannot complete deposits.

---

## Unreleased — Phase 1: make it run, and keep it running (2026-12-22)

First execution of the backend against real MySQL 8.0 / Redis 7: migrations apply, `alembic check` is clean,
**57 tests pass (83 % coverage), stable over repeated runs**, and a live OTP signup works.

### Fixed (found by running it)
- **Ledger idempotency race:** two concurrent requests with the same `Idempotency-Key` made the loser fail with a raw
  `IntegrityError` (a 500). The old test hid it because it swallowed thread exceptions. The loser now gets the winner's
  transaction, including when the winner's commit makes the retry look invalid (goal completed / balance drained).
- **Idempotency keys leaked across users:** a second user sending the same key received the first user's transaction and
  their own withdrawal was silently not performed. Keys are now bound to user, goal, type and amount (ledger) and to
  user, goal and amount (payment orders); a mismatch is a 409. *(Not in the original defect register: logged as DEF-30.)*
- **Alembic downgrades failed on MySQL** (`DROP INDEX` on an index backing a foreign key). `alembic downgrade base` now works.
- mypy errors (Decimal vs float return types, unchecked `None`s).

### Added
- `backend/Dockerfile` (multi-stage, non-root, pinned Python, hash-verified install), `docker-compose.yml`
  (MySQL, Redis, one-shot migrations, API, optional Adminer), `Makefile`.
- GitHub Actions CI: ruff, mypy, migration up/check/down/up, pytest + coverage, OpenAPI artefact, pip-audit,
  compose boot check, Flutter analyze/test/build apk, web lint/build/audit.
- Pre-commit (ruff, Conventional Commits), PR template, CODEOWNERS template, `docs/branch_protection.md`.
- `requirements.in` / `requirements-dev.in` with hashed, universal lockfiles; ruff + mypy config (`pyproject.toml`).
- Tests: concurrent idempotency (4 scenarios), key reuse across user/goal/amount/operation, OpenAPI operation-id
  uniqueness, payment-order key scoping. Thread exceptions now fail tests. First Flutter unit tests (`app/test`).

### Changed
- `env.example` → `.env.example` (DB credentials now match compose and the test defaults).
- `PUT`/`PATCH` on `/users/me` and `/goals/{id}` are separate routes with unique operation IDs (DEF-19).
- Dependencies pruned to what the code imports (DEF-18); upgraded PyJWT 2.15.0, cryptography 50.0.0, pytest 9.0.3,
  Next.js 16.5.3 to clear `pip-audit` / `npm audit` findings (both now report none).
- Removed `dio` and dead commented lines from `pubspec.yaml`.

### Removed
- Dead code: `idempotency_service.py`, empty `app/utils`, unused `DepositRequest`, `WithdrawalPreviewRequest`,
  `TransactionSearchParams`, `IDEMPOTENCY_KEY_TTL_SECONDS`.

### Not verified in the build sandbox
Docker image/compose, the GitHub Actions workflow, pre-commit's commit-msg hook, and everything Flutter
(`pub.dev` was unreachable): run `flutter pub get` (refreshes `pubspec.lock` after the `dio` removal),
`flutter analyze` and `flutter test` first.

---

## Unreleased — documentation audit and roadmap (2026-12-21)

Documentation-only change; no application code was modified.

### Added
- `Dev_Map.md` — the end-to-end roadmap to a production launch: decisions required, an audited
  defect register (`DEF-01`…`DEF-29`), ten phases with exit criteria, a go/no-go checklist and a
  critical path.
- Feature-by-feature **status table** at the top of `docs/requirements.md`.
- Real READMEs for `app/` (Flutter) and `web/` (Next.js), replacing the framework boilerplate.

### Changed (docs corrected against the code)
- `docs/api_documentation.md` rewritten from the actual routes/schemas: real request/response
  shapes (no `{"success": true}` wrapper, full `Goal` returned on create, `/payments/verify` field
  names, dashboard fields), the real error envelope, pagination, idempotency, admin routes, and
  what is *not* implemented.
- `docs/database_schema.md` rewritten from the models/migrations: **MySQL 8** (not PostgreSQL),
  `BINARY(16)` UUIDs, real columns/enums/constraints/indexes/cascades, and a table of differences
  from the original draft.
- `docs/system_design.md` rewritten to describe the system as built (custom OTP, mock providers, no
  worker, no deployment config) with the original Firebase/Razorpay/FCM/S3 design moved to a
  clearly-labelled *target architecture* section.
- Root `README.md`: repository layout and status banner; setup now says `cp env.example .env`
  (the file has no leading dot); accurate API overview; Redis described correctly (the Redis
  idempotency service is never called); expanded, blunt "Known limitations".

### Findings recorded (not fixed here — see `Dev_Map.md` §2.3)
Mobile deposit flow incompatible with the server's signature check; the app's withdrawal-reason codes are rejected by the API; the emergency contact has no page to approve on; `/payments/verify` trusts a
client-supplied signature; withdrawal-OTP brute-force via unlimited `resend-otp`; unverified
emergency contacts; no payout rail; Flutter ignores the backend error envelope and races on token
refresh; stale streaks; dead milestone notifications; Android release configuration is the
template.

---

# Changelog — SaveUp Backend MVP

This session took the project from an infrastructure skeleton (FastAPI
bootstrap, config, DB connection, one `users` migration, and empty stub
files for everything else) to a functionally complete backend MVP. Nothing
described below existed before this pass except where explicitly noted as
"fixed" or "extended."

## Fixed (bugs in the pre-existing code)

- `alembic/versions/90efce4a924b_create_users_table.py` referenced
  `app.core.uuid_type.UUIDType` without importing the `app` module —
  `alembic upgrade head` would have crashed immediately on a fresh clone.
  Fixed the import and removed an invalid `length=16` kwarg the custom
  `UUIDType` doesn't accept.
- `requirements.txt` was missing `PyMySQL`, the driver the configured
  `mysql+pymysql://` `DATABASE_URL` actually requires — the app could not
  have connected to MySQL at all. Also added `email-validator` (required
  by Pydantic's `EmailStr`, used in profile updates) and `pytest`/
  `pytest-cov` for the new test suite.
- `test_config.py` / `test_db.py` lived at the backend root with `test_`
  filenames but no test functions — `pytest`'s default discovery would
  have collected them and `test_db.py` would open a real DB connection at
  *collection* time, breaking any test run without one available. Moved
  both to `scripts/check_config.py` / `scripts/check_db.py` and added
  `pytest.ini` scoping discovery to `tests/`.
- No `__init__.py` in any package directory (worked only via Python's
  implicit namespace packages). Added them throughout for reliability.
- `.gitignore` was empty — added standard Python/env/test-artifact
  exclusions.

## Added — Infrastructure

- Expanded `Settings` (JWT, OTP, rate limiting, idempotency, CORS,
  pagination, mock-provider secrets) with a cached singleton.
- Redis client + `get_redis` dependency.
- JWT access-token issuance/verification, OTP hashing (HMAC-SHA256 with a
  server pepper), and opaque-refresh-token hashing (`app/core/security.py`).
- Structured `AppError` hierarchy + global exception handlers producing one
  consistent JSON error envelope.
- Request-ID middleware + structured logging setup.
- `get_current_user` / `require_roles` / `require_admin` dependencies,
  pagination and idempotency-key dependencies.
- `app/core/time_utils.py` centralizing the MySQL naive/aware datetime
  handling (`DateTime(timezone=True)` round-trips as naive UTC via PyMySQL).
- FastAPI app factory (`main.py`): CORS, middleware, exception handlers,
  all routers, `lifespan` startup/shutdown DB+Redis connectivity checks,
  `/health` endpoint.

## Added — Data model (10 new SQLAlchemy models, 12 new Alembic migrations)

`User.role` (RBAC), `RefreshToken`, `EmergencyContact`, `Goal`,
`Transaction` (the unified ledger), `PaymentOrder`, `PaymentAttempt`,
`WithdrawalRequest`, `Notification`, `Achievement` + `UserAchievement`,
`Streak`. See root `README.md` → "Database migrations" for the full,
ordered revision list.

## Added — Business logic (`app/services/`)

- **`ledger_service.py`** — the core: `Decimal`-only, row-locked
  (`SELECT ... FOR UPDATE`), atomic deposit/withdraw/refund with
  DB-unique-constraint-backed idempotency. Everything else that moves
  money calls into this.
- **`otp_service.py`** — Redis-backed OTP issuance/verification with
  expiry and attempt limits.
- **`token_service.py`** — refresh-token issuance and rotation with
  reuse-detection (a replayed, already-rotated token revokes the whole
  chain).
- **`auth_service.py`, `user_service.py`, `goal_service.py`** — auth
  orchestration, profile updates, goal CRUD/state transitions.
- **`payment_service.py`** — order creation + a signature-verified,
  idempotent webhook handler that shares one atomic commit with the
  ledger deposit it triggers.
- **`withdrawal_service.py`** — the full emergency-withdrawal state
  machine (request → contact OTP approval/rejection → lock-type cooldown
  → completion; cancellation rules differ by lock type) plus an admin
  override path.
- **`notification_service.py`, `streak_service.py`,
  `achievement_service.py`** — best-effort follow-ups after a deposit
  commits (failures here are logged, never roll back money).
- **`admin_service.py`** — user list w/ per-user totals, KYC/active-status
  updates, dashboard aggregates, transaction search.
- **`sms_provider.py`, `push_provider.py`, `payment_provider.py`** — mock
  providers behind small interfaces so a real SMS/push/gateway integration
  is a drop-in swap, not a rewrite.
- **`rate_limit_service.py`, `idempotency_service.py`** — Redis-backed
  fixed-window rate limiting and a fast-path idempotency pre-check (the DB
  constraint remains the actual guarantee).

## Added — API surface (`app/api/v1/`, all previously empty stubs)

Auth, Users, Goals (+ pause/resume/archive/direct-withdraw for EASY-lock
goals), Emergency Contacts (new), Payments, Transactions (new), Withdrawals,
Notifications, Achievements/Streak, Challenges (placeholder — see
limitations), Dashboard, Admin (new, RBAC-protected). Full route list in
root `README.md` → "API overview".

## Added — Tests (`backend/tests/`, previously empty)

Real-MySQL/real-Redis pytest suite: `conftest.py` fixtures, then auth
(OTP/JWT/refresh rotation/rate limits), goals (CRUD/validation), the
ledger (deposit/withdraw/refund, **concurrent-thread tests for lost-update
and overdraw prevention**, sequential and **concurrent** idempotency),
payment webhook (signature verification, idempotent redelivery), the full
emergency-withdrawal flow, RBAC, notifications/achievements/streaks.

## Added — Documentation

- Root `README.md` (was empty) — setup, run, test, migrations, API
  overview, explicit design decisions, and known limitations.
- `env.example` (new; note: no leading dot) documenting every setting.
- Short "implementation status" notes added to `docs/system_design.md`,
  `docs/api_documentation.md`, and `docs/database_schema.md` pointing out
  where the shipped code follows vs. deviates from those design docs
  (originals otherwise left intact).

## Commands to run

See root `README.md` for the full walkthrough. Short version:

```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp env.example .env
mysql -u root -p -e "CREATE DATABASE saveup CHARACTER SET utf8mb4;"
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# tests (separate disposable DB):
mysql -u root -p -e "CREATE DATABASE saveup_test CHARACTER SET utf8mb4;"
export TEST_DATABASE_URL="mysql+pymysql://root:sample_password@localhost:3306/saveup_test"
export TEST_REDIS_URL="redis://localhost:6379/15"
pytest
```

## Remaining production limitations

See root `README.md` → "Known limitations / not yet built" for the full,
current list (challenges, settings endpoint, achievement seeding/admin
CRUD, device/session management, scheduler-driven withdrawal completion,
KYC automation). The single most important caveat: **this code was written
and hand-reviewed without the ability to execute it** — no network access
to install FastAPI/SQLAlchemy/etc. and no running MySQL/Redis were
available in the environment this was built in. Every file was syntax-
checked and cross-checked for import correctness, but a first-run
debugging pass against real MySQL/Redis should be expected before this
is treated as verified-working.
