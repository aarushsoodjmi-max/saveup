# SaveUp System Design

**Version:** 1.0 (as built) · This document describes the system **as it exists in the repository**
and, separately (§12), the **target production architecture**. The original draft described the
target as if it already existed (Firebase OTP, Razorpay, FCM, S3, PostgreSQL); none of those are
wired up. Where the two differ, §11 says so explicitly. Roadmap: `Dev_Map.md`.

---

## 1. Overview

SaveUp is a goal-based savings platform: users create goals, deposit money into them, track
progress, and (for MEDIUM/HARD lock goals) can only withdraw early through an emergency-contact
approval workflow with a cooling-off period.

Client–server architecture over HTTPS/REST:

```
 Flutter app (Android)  ──HTTP/JSON──►  FastAPI (single process, sync handlers)
 Next.js site (landing only)                 │
                                             ├──► MySQL 8   (all durable data, incl. money)
                                             ├──► Redis     (OTP hashes, resend cooldowns, auth rate limits)
                                             ├──► SMSProvider   (Mock: logs the message)
                                             ├──► PushProvider  (Mock: logs the message)
                                             └──► PaymentProvider (Mock: fake order ids + HMAC verification)
```

There is **no** background worker, no object storage, no queue, and no external identity provider.

## 2. Repository layout

```
backend/   FastAPI service (app/, alembic/, tests/, scripts/)
app/       Flutter mobile client (Android first; ios/ folder is the Flutter template with only the bundle id set)
web/       Next.js 16 / React 19 site — currently a single landing page
docs/      requirements, API, schema, system design
Dev_Map.md development roadmap and defect register
```

## 3. Backend

**Stack:** Python 3.11+, FastAPI (sync route handlers), Pydantic v2, SQLAlchemy 2.0, Alembic,
PyMySQL, redis-py, PyJWT.

**Layering (strict, enforced by convention):**

```
api/v1/        thin route handlers (no business logic)
schemas/       Pydantic request/response models
services/      business logic + transaction boundaries
repositories/  data access, one per model
models/        SQLAlchemy ORM models
core/          config, db/redis clients, security, dependencies, errors, middleware
```

**Cross-cutting:** request-ID middleware (`X-Request-ID`, timing log line per request); one error
envelope for every failure (`core/error_handlers.py`); CORS from `CORS_ORIGINS`; pagination and
`Idempotency-Key` dependencies; RBAC via `require_roles` / `require_admin`.

### 3.1 The ledger (safety-critical core) — `services/ledger_service.py`
All money movement (deposit, withdrawal, refund) goes through it:
- `Decimal` only; DB `DECIMAL(12,2)` with CHECK constraints.
- `SELECT … FOR UPDATE` on the goal row before any balance change.
- One DB transaction per operation: balance update + `transactions` row commit together.
- Idempotency via `UNIQUE(transactions.idempotency_key)` plus a DB lookup before applying. (`services/idempotency_service.py`, a Redis pre-check, exists but is **not called anywhere** — dead code.)
- No negative balances; transient MySQL errors (1020, 1213, 1205) retried as a whole locked operation.
- `PaymentService` and `WithdrawalService` call the non-committing `apply_*_locked` variants so that the order/request status and the ledger row share a single commit.

### 3.2 Authentication & sessions
Phone-number OTP (own implementation): 6-digit OTP, HMAC-SHA256 hashed with a server pepper, stored
in Redis with a 5-minute TTL, 5 attempts, 60-second resend cooldown, per-phone hourly rate limits.
On success the user is created (first login) and a JWT access token (HS256, 15 min) plus an
**opaque** refresh token (30 days, SHA-256 hashed in MySQL) are issued. Refresh **rotates** the
token; presenting a rotated/revoked token revokes the user's whole chain. `is_active=false` blocks
all authenticated calls. Roles: `USER`, `ADMIN`.

### 3.3 Deposit flow (as built)
```
App ─ POST /payments/create-order (goal_id, amount, Idempotency-Key) ─► PaymentOrder(CREATED, provider=mock)
App ─ POST /payments/verify  (client "checkout done")  ┐
Provider ─ POST /payments/webhook (HMAC-signed)         ┴─► PaymentService.process_webhook
      verify HMAC ─► lock order ─► (already terminal? log attempt, return)
      ─► lock goal ─► ledger DEPOSIT ─► order=PAID ─► single commit
      ─► best-effort: notification, streak, achievements
```
Known issues (DEF-01, DEF-02, DEF-05 in `Dev_Map.md`): the app and server disagree on the signature
contract; `/verify` hard-codes `SUCCESS`; a captured payment for a no-longer-ACTIVE goal is not
refunded.

### 3.4 Withdrawal flows (as built)
- **EASY lock:** `POST /goals/{id}/withdraw` — immediate ledger debit (no approval).
- **MEDIUM / HARD lock:** `POST /withdrawals` → SMS OTP to the user's emergency contact →
  contact calls unauthenticated `/approve` or `/reject` → cooldown (24 h / 72 h) →
  `POST /withdrawals/{id}/complete` (user- or cron-triggered; nothing triggers it automatically)
  → ledger debit. Admin override endpoints exist.
- **No payout:** completion only changes the ledger; no bank/UPI transfer exists.

### 3.5 Post-deposit side effects (best-effort, never roll back money)
Notification rows, streak update (UTC day granularity, recomputed only on deposit), achievement
evaluation against admin-seeded rows (`TOTAL_SAVED`, `STREAK_DAYS`, `GOALS_COMPLETED`).

### 3.6 Provider abstraction
`SMSProvider`, `PushProvider`, `PaymentProvider` are small interfaces with `Mock*` implementations
instantiated at import time (`sms_provider`, `push_provider`, `payment_provider` module globals).
Swapping a real vendor means a new class + changing that global (ideally via config).

## 4. Data
MySQL 8 is the single source of truth. See `docs/database_schema.md`. Redis keys:
`otp:{phone}`, `otp:cooldown:{phone}` and rate-limit counters for the `/auth/*` endpoints.
If Redis is flushed, in-flight OTPs and rate-limit windows are lost; balances are unaffected.

## 5. Flutter app (`app/`)

- **Stack:** Flutter (Dart SDK ^3.9), `flutter_riverpod` (state/providers), `go_router` (navigation), `http` (networking), `flutter_secure_storage` (tokens), `intl`. `dio` is declared but unused. Dark theme only.
- **Layers:** `services/` (`ApiClient` singleton + one repository per API area + Riverpod `providers.dart`), `models/` (hand-written JSON models), `features/` (screens), `widgets/`, `core/` (theme, constants, utils), `routes/app_router.dart`.
- **Screens:** splash (token presence check) → login (phone) → OTP → dashboard; goal create / detail; deposit; withdrawal (emergency flow + contacts); profile.
- **Config:** API base URL is a compile-time constant in `core/constants/api_constants.dart` (`http://10.0.2.2:8000` — Android-emulator loopback). No flavors/environments.
- **Token handling:** `ApiClient` adds the bearer token, retries once on 401 after a refresh. Refresh is **not** single-flight (DEF-08).
- **Not in the app:** notifications inbox/push, achievements, streak calendar, settings, auto-save, profile editing, KYC.

## 6. Web (`web/`)
Next.js 16 / React 19 / Tailwind 4 / shadcn-style UI components. Only `app/page.tsx` (marketing landing) exists; its "Start Saving" button links to `/login`, which does not exist. Dependencies for forms, React Query and charts are installed but unused. No admin or user web app yet.

## 7. Security (as built)
OTP login; hashed OTPs; short-lived JWTs; hashed rotating refresh tokens with reuse detection;
ownership checks on every `{id}` route (non-owned ⇒ 404); RBAC on `/admin`; DB-level amount/balance
constraints; signature verification on the payment webhook; request IDs for tracing.
**Not yet in place:** HTTPS termination config, rate limits beyond `/auth/*`, secrets validation
for production, contact verification, admin 2FA/audit log, field encryption, device binding,
certificate pinning. See `Dev_Map.md` §2.3 and Phase 5.

## 8. Error handling
One envelope for all errors: `{ "success": false, "error": { "code", "message", "details" }, "request_id" }`
(see `docs/api_documentation.md` §1.2). Services raise domain `AppError` subclasses (`NotFoundError`,
`ConflictError`, `InsufficientBalanceError`, `InvalidOTPError`, …); handlers translate them. Unhandled
exceptions become a 500 `INTERNAL_ERROR` with details withheld and the stack trace logged.

## 9. Testing
`backend/tests/` — pytest against **real MySQL and Redis** (no SQLite) so row-lock concurrency tests
are meaningful: auth/OTP/refresh rotation, goals, ledger (incl. concurrent deposits/withdrawals and
idempotency races), payment webhook, emergency-withdrawal state machine, RBAC, notifications/
achievements/streaks. The suite has not yet been run in CI. There are no Flutter or web tests.

## 10. Scalability posture
Stateless API process (sessions are JWT + DB refresh tokens), so it can run as multiple replicas
behind a load balancer once a shared MySQL/Redis exist. Per-goal row locks serialize writes to a
single goal only. Sync handlers + SQLAlchemy pool (`DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=20`) —
size per replica against MySQL `max_connections`. Missing for scale: background workers (so
scheduled work isn't done by requests), composite indexes (schema doc §5), caching, read replicas.

## 11. What the original design said vs. reality

| Original draft | Reality |
|---|---|
| PostgreSQL | MySQL 8 |
| Firebase Authentication for OTP | Custom OTP in Redis + `MockSMSProvider` (logs only) |
| Razorpay for deposits | `MockPaymentProvider`; no gateway SDK is used (the `razorpay` package in `requirements.txt` is unused) |
| FCM push notifications | `MockPushProvider` (logs only); no device-token storage |
| AWS S3 for images | None; `profile_picture` / `goal_image` are plain URL strings |
| Notification scheduling in FastAPI | No scheduler exists |
| Docker + Nginx on a Linux VPS | No Dockerfile, compose file, CI, or deployment config in the repo |
| `frontend/`, `database/`, `assets/` folders | `app/` (Flutter), `web/` (Next.js), `backend/alembic/` |
| Session cache in Redis | Sessions are JWT + MySQL refresh tokens; Redis holds OTP/rate-limit data only |

## 12. Target production architecture (planned — not built)

```
Android app ──HTTPS──► CDN/WAF ──► Load balancer ──► API replicas (containers, non-root)
                                                        │          │
                                  ┌─────────────────────┤          └──► Worker pool (scheduler, auto-save,
                                  ▼                     ▼               reminders, reconciliation, payouts)
                          Managed MySQL 8        Managed Redis ◄────────────────┘
                     (multi-AZ, PITR backups)   (HA, persistence)
                                  │
              ┌───────────────────┼─────────────────────┬──────────────────┐
              ▼                   ▼                     ▼                  ▼
       Payment gateway      Payout / bank API      SMS provider (+fallback)   FCM
        (+ webhooks)         + KYC provider         DLT-registered           push
                                  │
                         Object storage + CDN (images, KYC docs, encrypted)

 Cross-cutting: secret manager · structured logs + metrics + tracing · Sentry · alerting/on-call ·
 CI/CD with staging and migration gating · IaC · daily reconciliation + ledger-invariant jobs.
```

Principles carried over from the original draft and still valid: modular monolith, REST, stateless
backend, mobile-first, clean separation of concerns. Phase-by-phase work to get there is in `Dev_Map.md`.

## 13. Future improvements (product)
Family/group goals, smart analytics, international payments, full web dashboard, challenges & levels,
friends, premium tier (see `docs/requirements.md` §14–§19, §24).
