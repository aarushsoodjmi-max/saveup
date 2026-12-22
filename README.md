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
- Health check: `http://localhost:8000/health` — reports DB/Redis state in the body but **always returns HTTP 200**, even when degraded (DEF-25).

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

> **Last verified run: 57 tests passing, 83 % line coverage** (MySQL 8.0 + Redis 7, repeated runs stable). Executing it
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

Full reference: [`docs/api_documentation.md`](docs/api_documentation.md) (or `/openapi.json` on a running server). 55 operations (`make openapi` exports the schema); highlights:

- `POST /api/v1/auth/send-otp`, `/auth/verify-otp`, `/auth/refresh`, `/auth/logout`
- `GET`/`PUT`/`PATCH /api/v1/users/me`
- `POST`/`GET /goals`; `GET`/`PUT`/`PATCH`/`DELETE /goals/{id}`; `PATCH /goals/{id}/pause|resume|archive|status`; `POST /goals/{id}/withdraw` (EASY lock only)
- `POST`/`GET`/`DELETE /emergency-contacts`
- `POST /payments/create-order`, `POST /payments/verify`, `POST /payments/webhook`, `GET /payments/orders/{id}`
- `GET /transactions`, `GET /transactions/{id}`
- `POST`/`GET /withdrawals`, `GET /withdrawals/{id}`, `POST /withdrawals/{id}/resend-otp|approve|reject|cancel|complete`
- `GET /notifications`, `/notifications/unread-count`, `PATCH /notifications/{id}/read`, `POST /notifications/read-all`
- `GET /achievements`, `/achievements/unlocked`, `/streak`
- `GET /dashboard`
- `GET /challenges` (placeholder), `POST /challenges/{id}/join` (always 404)
- `/api/v1/admin/*` — RBAC-protected: users, KYC, activate/deactivate, dashboard summary, transaction search, pending withdrawals + override approve/reject

Every response error uses one JSON shape:

```json
{
  "success": false,
  "error": { "code": "INSUFFICIENT_BALANCE", "message": "...", "details": {} },
  "request_id": "..."
}
```

### Trying the emergency-withdrawal flow without a real SMS provider

`OTP_DEBUG_EXPOSE=true` (the `.env.example` default; suppressed only when
`ENVIRONMENT=production` is set — nothing else guards it yet) echoes generated OTPs back in API responses —
`debug_otp` on `/auth/send-otp` and on `POST /withdrawals` — so the full
OTP-gated flows can be exercised end to end without wiring up Twilio/MSG91.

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
  the mock SMS provider the OTP appears only in the server log, and `OTP_DEBUG_EXPOSE=true`
  (the default) echoes it in API responses. Fail-closed production validation does not exist yet (DEF-09).
- **Deposits via the mobile app cannot work as written:** the app sends `signature = provider_order_id`,
  the server requires an HMAC with the server secret (DEF-01); `/payments/verify` also hard-codes
  `status=SUCCESS` (DEF-02). A captured payment for a goal that is no longer `ACTIVE` is not refunded (DEF-05).
- **Withdrawals move no money.** Completion only debits the ledger; there is no bank/UPI payout (DEF-06).
- **The Medium/Hard withdrawal flow cannot complete end to end:** the app sends reason codes the API rejects (3 of 5 — DEF-26) and the emergency contact has no page or app in which to enter the SMS code (DEF-27).
- **Emergency-contact security gaps:** contacts are never verified (`is_verified` is never set), may be
  the user's own number, and the approval OTP can be brute-forced because `resend-otp` resets the
  attempt counter with no limit (DEF-03, DEF-04).
- **No scheduler/worker.** `POST /withdrawals/{id}/complete` must be triggered by a user or an external
  cron; there is no auto-save, reminder or streak-warning job.
- **Rate limiting only protects `/auth/*`** and is keyed by phone number (DEF-10).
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
