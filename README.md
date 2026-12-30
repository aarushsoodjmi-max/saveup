# SaveUp

SaveUp is a goal-based savings platform. Users create savings goals, deposit money into them,
track progress, and — for MEDIUM/HARD lock goals — can only withdraw early through an
emergency-contact approval flow with a cooling-off period.

> **Status: pre-launch prototype.** Payments, SMS and push are mocked; nothing here moves real
> money; there is no deployment or scheduler. The backend test suite, migrations and a local Docker stack
> exist (Phase 1); the Flutter app has never been built or run in a verified environment.
> The full gap list and the roadmap to a production launch are in **[`Dev_Map.md`](Dev_Map.md)**.

## Repository layout

| Path | What it is | Status |
|---|---|---|
| `backend/` | FastAPI + MySQL + Redis API (this README documents it) | Feature-rich, untested in a real environment |
| `app/` | Flutter Android client — see [`app/README.md`](app/README.md) | Core screens built; several dead/placeholder UI elements |
| `web/` | Next.js 16 marketing site — see [`web/README.md`](web/README.md) | One landing page only |
| `docs/` | Requirements (with status table), API, DB schema, system design | Updated to match the code |
| `Dev_Map.md` | Roadmap, decisions needed, defect register, go/no-go checklist | Living document |

## Stack

- **FastAPI** (sync route handlers) + **Pydantic v2** for request/response schemas
- **SQLAlchemy 2.0** (typed `Mapped[...]` models) + **Alembic** for migrations
- **MySQL** — source of truth for all data, including money
- **Redis** — OTP storage, resend cooldowns and `/auth/*` rate limiting only; **never balances**
- **PyJWT** — short-lived access tokens + rotated opaque refresh tokens

## Architecture

Modular monolith with a strict layering convention (paths relative to `backend/`):

```
app/api/v1/        Route handlers — thin, no business logic
app/schemas/        Pydantic request/response models
app/services/       Business logic, transaction boundaries
app/repositories/   Data access (SQLAlchemy queries), one per model
app/models/         SQLAlchemy ORM models
app/core/           Config, DB/Redis clients, security, dependencies, errors
```

The ledger (`app/services/ledger_service.py`) is the safety-critical core:
every deposit, withdrawal, and refund flows through it, and it enforces —
- `Decimal` everywhere money is touched (never float)
- `SELECT ... FOR UPDATE` row locking on the target goal before any balance change
- One atomic DB transaction per operation (balance change + ledger row insert commit together)
- Idempotency via a `UNIQUE` DB constraint on `transactions.idempotency_key` so retried/duplicated requests can never double-apply
- No negative balances

---

## Quick start (Docker)

```bash
docker compose up --build        # or: make dev
```

Starts MySQL 8, Redis, applies migrations (one-shot `migrate` service) and serves the API on
`http://localhost:8000` (`/docs` for Swagger). `docker compose --profile tools up` adds Adminer on
`:8081`. The compose credentials are local-only placeholders.

## Practice mode (money is simulated)

SaveUp currently does **not** hold real money: balances are numbers in a database and every client says "Practice mode:
not real money". `MONEY_MODE=real` is refused at startup. What would have to exist first is in
`docs/real_money_checklist.md`. Money safety nonetheless matters, so the ledger is double-entry and append-only, captured
payments that cannot be credited are refunded, a daily job reconciles against the provider's report, deposit limits depend
on KYC tier, and risky withdrawals are held for review.

## Background jobs

Auto-save, automatic withdrawal completion, reminders and clean-up run in a separate worker:

```bash
python -m app.jobs worker          # runs forever (the `worker` service in docker-compose.yml)
python -m app.jobs run run_auto_saves   # run one job once, now
python -m app.jobs list | health   # registered jobs / lateness (exit 1 if any job is late)
```

Run as many workers as you like: each job takes a Redis lock, so only one replica executes it at a time. Every run is
recorded in `job_runs`; `GET /admin/jobs` shows the last success and failure per job. Stop the API and worker before
running `alembic downgrade` (open connections hold table locks). The test suite only ever uses `TEST_DATABASE_URL`
(default `saveup_test`) and refuses a database whose name does not end in `_test`.

## Setup without Docker

Prerequisites: Python 3.11+, MySQL 8.x, Redis 6+.

```bash
cd backend
python3 -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install --require-hashes -r requirements-dev.txt   # runtime only: requirements.txt
cp .env.example .env              # defaults match the compose credentials below
mysql -u root -p -e "CREATE DATABASE saveup CHARACTER SET utf8mb4; CREATE DATABASE saveup_test CHARACTER SET utf8mb4;
  CREATE USER 'saveup'@'%' IDENTIFIED BY 'saveup_dev_password'; GRANT ALL ON saveup.* TO 'saveup'@'%'; GRANT ALL ON saveup_test.* TO 'saveup'@'%';"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

- Interactive docs (Swagger UI): `http://localhost:8000/docs`
- Health: `/health/live` (process is up, never checks dependencies) and `/health/ready` (alias `/health`): MySQL + Redis reachable, **503 when either is down**.

`make help` lists the shortcuts (`make test`, `make check`, `make migrate`, `make lock`, `make openapi`).

Dependencies: edit `requirements.in` / `requirements-dev.in`, then `make lock` (uses `uv`) to regenerate the hashed lockfiles.

### Quick manual sanity checks

```bash
python scripts/check_config.py   # prints the resolved DATABASE_URL / REDIS_URL
python scripts/check_db.py       # opens a real connection and runs SELECT 1
```

---

## Running the tests

The test suite runs against a **real** MySQL database and a **real** Redis
instance (a disposable one) — not SQLite or an in-memory fake — because the
concurrency tests exercise actual `SELECT ... FOR UPDATE` row locks, which
SQLite silently ignores.

```bash
# 1. Create a disposable test database
mysql -u root -p -e "CREATE DATABASE saveup_test CHARACTER SET utf8mb4;"

# 2. Point the test run at it (defaults shown; override if needed)
export TEST_DATABASE_URL="mysql+pymysql://saveup:saveup_dev_password@localhost:3306/saveup_test"
export TEST_REDIS_URL="redis://localhost:6379/15"   # a spare, disposable Redis DB index

# 3. Run the suite
pytest

# With coverage:
pytest --cov=app --cov-report=term-missing
```

`tests/conftest.py` creates all tables via `Base.metadata.create_all()` once
per test session and truncates every table after each test — it does not
touch your dev database as long as `TEST_DATABASE_URL` points somewhere
different, which the defaults above do (`saveup_test` vs `saveup`, Redis DB
`15` vs `0`).

> **Last verified run: 229 tests passing, 91 % line coverage** (MySQL 8.0 + Redis 7, repeated runs stable). Executing it
> for the first time found and fixed two ledger bugs (see `CHANGELOG.md`). CI runs it on every PR.

What the suite is written to cover: OTP send/verify + expiry + rate limiting, JWT refresh
rotation and reuse-detection, goal CRUD and validation, ledger deposits/
withdrawals/refunds, **concurrent deposits and withdrawals** (real threads +
real DB connections proving no lost updates and no overdraws), idempotency
under both sequential replay and a genuine concurrent race, the payment
webhook (signature verification + idempotent redelivery), the full
emergency-withdrawal state machine (request → OTP approval → cooldown →
completion, plus rejection/cancellation edge cases), RBAC, notifications,
achievements, and streaks.

---

## Database migrations

Migrations live in `backend/alembic/versions/`, applied in this order:

| Revision | Adds |
|---|---|
| `90efce4a924b` | `users` |
| `a1b2c3d4e5f6` | `users.role` (RBAC) |
| `b2c3d4e5f6a7` | `refresh_tokens` |
| `c3d4e5f6a7b8` | `emergency_contacts` |
| `d4e5f6a7b8c9` | `goals` |
| `e5f6a7b8c9d0` | `transactions` (the ledger) |
| `f6a7b8c9d0e1` | `payment_orders` |
| `a7b8c9d0e1f2` | `payment_attempts` |
| `b8c9d0e1f2a3` | `withdrawal_requests` |
| `c9d0e1f2a3b4` | `notifications` |
| `d0e1f2a3b4c5` | `achievements` |
| `e1f2a3b4c5d6` | `user_achievements` |
| `f2a3b4c5d6e7` | `streaks` |

```bash
alembic upgrade head        # apply all
alembic downgrade -1        # roll back one
alembic history              # list the chain
```

---

## Seeding achievements

Achievements are admin-curated data, not code — there's no seed script yet
(see Known limitations). To try the achievement-unlock flow locally, insert
a row directly, e.g.:

```sql
INSERT INTO achievements (id, code, title, metric, required_value, created_at)
VALUES (UNHEX(REPLACE(UUID(), '-', '')), 'FIRST_HUNDRED', 'First ₹100 Saved', 'TOTAL_SAVED', 100.00, NOW());
```

---

## API overview

Full reference: [`docs/api_documentation.md`](docs/api_documentation.md) (or `/openapi.json` on a running server). operations: see `make openapi`; highlights:

- `POST /api/v1/auth/send-otp`, `/auth/verify-otp`, `/auth/refresh`, `/auth/logout`
- `GET`/`PUT`/`PATCH /api/v1/users/me`
- `POST`/`GET /goals`; `GET`/`PUT`/`PATCH`/`DELETE /goals/{id}`; `PATCH /goals/{id}/pause|resume|archive|status`; `POST /goals/{id}/withdraw` (EASY lock only)
- `/auto-save` (POST/GET/PATCH/DELETE): weekly or monthly standing deposits; `POST /goals/{id}/release` (COMPLETED goals); `GET /goals/counts`; `GET /meta/lock-rules` (public)
- `GET /streak` (computed on read, weekly/monthly variants), `GET /calendar?from=&to=`, `GET /transactions` (status and date filters), `GET /transactions/export.csv`
- `GET/PUT /settings`; `/devices`; `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/logout-all`; `POST /users/me/phone/request|confirm`; `POST/GET/DELETE /account/deletion`
- `GET /admin/jobs`, `/admin/achievements`, `/admin/reconciliation/runs|exceptions`, `/admin/review-flags` (clear / block)
- `GET /meta/app-config` (public): whether money is real (`practice_mode`)
- `POST`/`GET`/`DELETE /emergency-contacts`; `POST /emergency-contacts/{id}/send-verification|verify` (a contact must be OTP-verified **and** past its activation delay to be usable)
- `POST /payments/create-order`, `POST /payments/orders/{id}/sandbox-complete` (sandbox only), `POST /payments/webhook`, `GET /payments/orders/{id}` (`/payments/verify` is deprecated, see DEF-02)
- `GET /transactions`, `GET /transactions/{id}`
- `POST`/`GET /withdrawals`, `GET /withdrawals/{id}`, `POST /withdrawals/{id}/resend-otp|cancel|complete`
- `GET /public/approvals/{token}`, `POST /public/approvals/{token}/approve|reject|resend-code` — no login; used by the hosted page `web/app/approve/[token]` (the emergency contact's signed link + the code texted to them)
- `GET /notifications`, `/notifications/unread-count`, `PATCH /notifications/{id}/read`, `POST /notifications/read-all`
- `GET /achievements`, `/achievements/unlocked`, `/streak`
- `GET /dashboard`
- `GET /challenges` (placeholder), `POST /challenges/{id}/join` (always 404)
- `/api/v1/admin/*` — RBAC-protected: users, KYC, activate/deactivate, dashboard summary, transaction search, pending withdrawals + override approve/reject

**Money-moving POSTs require an `Idempotency-Key` header** (16–128 chars of `A-Za-z0-9_-:.`): `create-order`, `goals/{id}/withdraw`, `POST /withdrawals`, `withdrawals/{id}/complete`. Reuse the same key to retry the same action. Request bodies over `MAX_REQUEST_BODY_BYTES` (64 KB) get `413`.

Every response error uses one JSON shape:

```json
{
  "success": false,
  "error": { "code": "INSUFFICIENT_BALANCE", "message": "...", "details": {} },
  "request_id": "..."
}
```

### Trying the flows without real SMS or a payment gateway

For local use `.env.example` turns on two dev conveniences; **both are refused when `ENVIRONMENT=production`** (the API will not start):

- `OTP_DEBUG_EXPOSE=true` echoes generated codes back as `debug_otp` (login, contact verification, `POST /withdrawals`, resend).
- `PAYMENT_SANDBOX_ENABLED=true` lets the signed-in app ask the *server* to complete a mock payment
  (`POST /payments/orders/{id}/sandbox-complete`). The client never computes a signature.

The emergency-withdrawal journey: add a contact, verify it with the code texted to them, wait out the activation
delay (`EMERGENCY_CONTACT_ACTIVATION_HOURS`, default 24), request a withdrawal, the contact opens the link in their SMS
(`{PUBLIC_WEB_URL}/approve/<token>`) and approves with the code, the cooling-off period passes, then `complete`.
`make smoke` runs that whole journey against a running API with the waiting periods shortened (`scripts/e2e_smoke.py`).

**Production configuration is fail-closed:** with `ENVIRONMENT=production` the API refuses to start if any secret is
a placeholder, shorter than 32 characters or reused, if `DEBUG`/`OTP_DEBUG_EXPOSE`/`PAYMENT_SANDBOX_ENABLED` are on,
if CORS lists localhost, `PUBLIC_WEB_URL` is not https, the DB password is weak, or the cooling-off / activation
periods are shortened.

---

## Design decisions worth knowing

- **EASY-lock goals bypass the emergency workflow entirely.** They carry no
  lock guarantee, so `POST /goals/{id}/withdraw` withdraws immediately
  through the ledger. `POST /withdrawals` (the emergency-contact/OTP/
  cooldown flow) only accepts MEDIUM and HARD lock goals, per the product
  requirements.
- **Withdrawal approval/rejection endpoints are intentionally
  unauthenticated.** The emergency contact has no SaveUp account — the
  unguessable request UUID plus the one-time OTP sent to their phone is the
  credential, the same trust model as an email verification link. **Caveat:** as implemented this
  can be brute-forced by the requester (DEF-03 in `Dev_Map.md`); treat it as unsafe until fixed.
- **Refresh token rotation** revokes the entire token chain for a user the
  moment an already-rotated-out (or otherwise revoked) refresh token is
  presented again — treated as a compromise signal, not just an error.
- **Deposits only happen through the payment order + webhook/verify flow**
  in the public API (there's no "manually add money" endpoint) — this
  matches the documented API surface. `LedgerService.deposit()` itself is
  general-purpose and is what both the webhook handler and any future admin
  tooling would call.
- **MySQL has no `TIMESTAMP WITH TIME ZONE`.** `app/core/time_utils.py`
  documents and centralizes the resulting naive/aware datetime handling —
  see that file before touching any code that compares a DB-sourced
  datetime against `datetime.now()`.

## Known limitations / not yet built

This list is deliberately blunt. Each item maps to a phase in [`Dev_Map.md`](Dev_Map.md);
defect IDs (`DEF-xx`) are defined there.

**Not production-safe as it stands**
- **Only the backend has been executed.** Backend tests, migrations (up, down, up) and a live signup were run against real
  MySQL/Redis. The Flutter app has not been compiled, analysed or run by anyone verifying it, and the Docker
  image / compose stack and the CI workflow were written but not yet run (no Docker or GitHub in the build sandbox).
- **All external providers are mocks** — payments, SMS, push (`app/services/*_provider.py`). With
  the mock SMS provider the OTP appears only in the server log (and in API responses when `OTP_DEBUG_EXPOSE=true`, which production refuses).
- **Deposits work only against the sandbox.** The app now has the server complete mock payments; there is still no real gateway (Phase 4, DEF-02/05: `/payments/verify` is deprecated, and a captured payment for a goal that is no longer `ACTIVE` is not refunded).
- **Withdrawals move no money.** Completion only debits the ledger; there is no bank/UPI payout (DEF-06).
- **The Medium/Hard withdrawal flow is wired end to end** (verified contacts, signed approval link, hosted page, capped codes) and covered by `make smoke` on the backend; the Flutter changes and the hosted page have not been exercised against a device/browser yet. Still open: the contact has no SaveUp account, so a stolen phone *and* stolen session could still add and verify a contact the attacker controls, held back only by the activation delay and the owner alerts.
- **Jobs need a running worker** (`python -m app.jobs worker`; in compose it is the `worker` service). Without it nothing auto-completes, auto-saves or reminds. Push delivery is still the mock provider: device tokens are stored and routed, but no FCM transport exists yet.
- **Several Phase 3 app screens are missing** (calendar, achievements gallery, history filters, goal tabs, profile editing) and a web page for account deletion; see `Dev_Map.md`.
- **Rate limiting covers `/auth/*`, contact verification and the public approval endpoints** (per IP behind no proxy: forwarded-address handling is Phase 6); the remaining authenticated endpoints are not limited yet (DEF-10).
- **No production deployment artefacts:** a Dockerfile, compose file and CI exist; no IaC, staging, monitoring or backups.
- **Admin bootstrap:** there is no way to create the first admin besides editing `users.role` in the database.

**Feature gaps (see `docs/requirements.md` status table)**
- **Auto-save** (weekly/monthly) — not built at all.
- **Challenges, XP/levels, referrals, friends, sharing** — not built (`/challenges` is a stub; the app's
  "Refer & Earn ₹250" card is a placeholder with no backend).
- **`PUT /settings`** and any user-settings model; PIN/biometric lock; change phone number.
- **Device/session management** beyond refresh-token rotation.
- **Milestone (25/50/75/100 %) notifications** — `notify_goal_milestone` exists but is never called.
- **Streak** is recomputed only on deposit, so it can show a stale value (DEF-11); weekly/monthly streaks and the savings calendar don't exist.
- **Funds are not released when a MEDIUM/HARD goal completes** — the emergency workflow is still required (DEF-12).
- **No achievement seed data or admin CRUD** for achievements — insert rows by hand (see above).
- **KYC is admin-manual only** — no documents, provider, PAN or bank-account capture; the 18+ age check only runs if a date of birth is supplied.
- **Notifications are in-app rows only**; push is a mock and there is no device-token storage.

**Docs history:** earlier versions of these docs described PostgreSQL, Firebase OTP, Razorpay, FCM
and S3 as if they existed; they do not. `docs/` now describes what is actually built and labels
target architecture separately.
