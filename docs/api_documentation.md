# SaveUp API Documentation

**Version:** 1.0 (as built) · **Source of truth:** the code in `backend/app/api/v1/` and
`backend/app/schemas/`. The live, always-current reference is the generated OpenAPI document at
`GET /openapi.json` (Swagger UI at `/docs`, ReDoc at `/redoc`). This file explains conventions and
the shape of each endpoint; if it ever disagrees with `/openapi.json`, the OpenAPI document wins —
please fix this file.

> This document replaces the original pre-implementation draft. Several things in that draft never
> matched the code (response shapes, `order_id`/`payment_id` field names, `active_goals`, an
> `/admin/kyc` route, etc.). Status of items that are mocked or incomplete is called out under
> **Status notes** at the end and tracked in `Dev_Map.md`.

---

## 1. Conventions

| | |
|---|---|
| Base URL | `/api/v1` (configurable via `API_V1_PREFIX`). `/health` and `/` are unprefixed. |
| Auth | `Authorization: Bearer <access_token>` (JWT, HS256, default lifetime 15 min). |
| Content type | `application/json` |
| IDs | UUID strings |
| Money | Decimal **strings or numbers with 2 decimal places** (`Numeric(12,2)` in DB). Currency is INR. Never parse as binary floating point. |
| Timestamps | ISO-8601. Stored as UTC; MySQL has no timezone type so values round-trip as naive UTC (see `app/core/time_utils.py`). |
| Request tracing | Every response carries `X-Request-ID`; send your own to propagate it. |
| Idempotency | Optional `Idempotency-Key` header (≤ 128 chars) on `POST /payments/create-order` and `POST /goals/{id}/withdraw`. Replays return the original result. |

### 1.1 Success envelope

There is **no** `{"success": true}` wrapper. Endpoints return the resource directly, e.g. a `Goal`
object, or a list envelope:

```json
{ "items": [ ... ], "meta": { "page": 1, "limit": 20, "total": 42, "total_pages": 3 } }
```

Paginated endpoints accept `?page=` (≥ 1, default 1) and `?limit=` (1–100, default 20).
Simple acknowledgements return `{ "message": "..." }`.

### 1.2 Error envelope

Every error (domain errors, validation errors, HTTP errors, unhandled exceptions) uses one shape:

```json
{
  "success": false,
  "error": { "code": "INSUFFICIENT_BALANCE", "message": "Withdrawal amount exceeds the goal's saved balance", "details": { "saved_amount": "500.00", "requested_amount": "900.00" } },
  "request_id": "6f1c…"
}
```

> Clients must read `error.message` / `error.code`. FastAPI's default `{"detail": …}` is **not** used.
> (The current Flutter client still reads `detail` — see `Dev_Map.md`, DEF-07.)

| HTTP | `error.code` | Meaning |
|---|---|---|
| 400 | `INVALID_OTP`, `OTP_EXPIRED` | OTP wrong / expired / too many attempts |
| 401 | `UNAUTHORIZED` | Missing, malformed, expired or wrong-type token; bad webhook signature |
| 403 | `FORBIDDEN` | Role not allowed, or account deactivated |
| 404 | `NOT_FOUND` | Resource missing **or not owned by the caller** |
| 409 | `CONFLICT`, `INSUFFICIENT_BALANCE` | State conflict (wrong goal/withdrawal status, lock rules, duplicate) |
| 422 | `VALIDATION_ERROR` | Body/query validation failed; `details.errors` holds Pydantic's list |
| 429 | `RATE_LIMITED` | Rate limit or OTP resend cooldown; see `details.retry_after_seconds` |
| 500 | `INTERNAL_ERROR` | Unexpected error (details withheld) |
| any | `HTTP_ERROR` | Framework-level HTTP errors (e.g. 405) |

---

## 2. Authentication

### `POST /auth/send-otp`
Rate-limited (`RATE_LIMIT_OTP_PER_HOUR` per phone) plus a per-number resend cooldown.

Request
```json
{ "phone_number": "+919876543210" }
```
`phone_number` must match `^\+?[1-9]\d{7,14}$` (E.164-style).

Response `200`
```json
{
  "message": "OTP sent successfully",
  "otp_expires_in_seconds": 300,
  "resend_available_in_seconds": 60,
  "debug_otp": "123456"
}
```
`debug_otp` is **only** present when `OTP_DEBUG_EXPOSE=true` **and** `ENVIRONMENT != production`; it is `null` otherwise.

### `POST /auth/verify-otp`
Rate-limited (`RATE_LIMIT_LOGIN_PER_HOUR` per phone). Creates the user on first successful verification.

Request
```json
{ "phone_number": "+919876543210", "otp": "123456", "name": "Asha" }
```
`name` is **required for a new phone number** (422 otherwise) and ignored for existing users. `otp` must be numeric.

Response `200`
```json
{
  "access_token": "…", "refresh_token": "…", "token_type": "bearer",
  "expires_in": 900, "is_new_user": true
}
```

### `POST /auth/refresh`
No access token required; the refresh token is the credential. Tokens are **rotated**: each call returns a new pair and invalidates the presented token. Presenting an already-rotated or revoked token revokes the user's whole chain (theft signal).

Request `{ "refresh_token": "…" }` → Response: `TokenPair` (`access_token`, `refresh_token`, `token_type`, `expires_in`).

### `POST /auth/logout` 🔒
Request `{ "refresh_token": "…" }` → `{ "message": "Logged out successfully" }`.

---

## 3. Users 🔒

### `GET /users/me`
```json
{
  "id": "uuid", "phone_number": "+91…", "name": "Asha", "email": null,
  "profile_picture": null, "date_of_birth": null,
  "kyc_status": "PENDING", "role": "USER", "is_active": true,
  "created_at": "…", "updated_at": "…"
}
```

### `PUT /users/me` · `PATCH /users/me`
Both methods are accepted and behave identically (partial update; only sent fields change).
Body fields (all optional): `name` (1–100 chars), `email` (valid; unique in the DB — a duplicate is not translated to a 409 today and likely surfaces as a 500), `profile_picture` (URL string — there is no upload endpoint), `date_of_birth` (past date, user must be ≥ 18). Returns the updated `UserProfile`.

---

## 4. Goals 🔒

`Goal` object:

| Field | Type | Notes |
|---|---|---|
| `id`, `user_id` | UUID | |
| `title` | string ≤ 150 | |
| `description` | string ≤ 2000 \| null | |
| `category` | string ≤ 50 | free text (no enum) |
| `goal_image` | string ≤ 500 \| null | URL string; no upload endpoint |
| `target_amount` | decimal > 0 | |
| `saved_amount` | decimal ≥ 0 | maintained only by the ledger |
| `monthly_target` | decimal > 0 \| null | informational |
| `deadline` | date \| null | must be in the future |
| `lock_type` | `EASY` \| `MEDIUM` \| `HARD` | fixed at creation |
| `status` | `ACTIVE` \| `PAUSED` \| `COMPLETED` \| `ARCHIVED` | |
| `completed_at` | datetime \| null | |
| `remaining_amount` | decimal | computed, ≥ 0 |
| `progress_percentage` | float | computed, capped at 100 |
| `created_at`, `updated_at` | datetime | |

| Method & path | Description |
|---|---|
| `POST /goals` | Create. Body: `title`, `category`, `target_amount` (required); `description`, `goal_image`, `monthly_target`, `deadline`, `lock_type` (default `EASY`). → `201` **full `Goal`** (not `{goal_id}`). |
| `GET /goals?status=&page=&limit=` | Paginated list of the caller's goals; optional `status` filter. |
| `GET /goals/{goal_id}` | One goal (404 if not yours). |
| `PUT` / `PATCH /goals/{goal_id}` | Partial update of `title`, `description`, `category`, `goal_image`, `target_amount`, `monthly_target`, `deadline`. `lock_type` cannot change. `target_amount` cannot go below `saved_amount`. |
| `DELETE /goals/{goal_id}` | `204`. Only allowed when `saved_amount == 0` (else 409). |
| `PATCH /goals/{goal_id}/pause` | `ACTIVE → PAUSED` |
| `PATCH /goals/{goal_id}/resume` | `PAUSED/ARCHIVED → ACTIVE` |
| `PATCH /goals/{goal_id}/archive` | `ACTIVE/PAUSED → ARCHIVED` |
| `PATCH /goals/{goal_id}/status` | Body `{ "status": "ACTIVE" \| "PAUSED" \| "ARCHIVED" }`. `COMPLETED` goals can't be changed manually. Allowed transitions: ACTIVE→{PAUSED,ARCHIVED}, PAUSED→{ACTIVE,ARCHIVED}, ARCHIVED→{ACTIVE}. |
| `POST /goals/{goal_id}/withdraw` | **EASY-lock goals only.** Body `{ "amount": 500.00 }`; header `Idempotency-Key` optional. Immediately debits the ledger and returns a `Transaction`. MEDIUM/HARD goals return 409 and must use `/withdrawals`. |

A goal flips to `COMPLETED` automatically when a deposit brings `saved_amount ≥ target_amount`, and back to `ACTIVE` if a later withdrawal drops it below target.

---

## 5. Deposits (payments) 🔒

Money enters a goal only through a payment order; there is no "manual add money" endpoint.

### `POST /payments/create-order`
Header `Idempotency-Key` (optional, recommended). Body `{ "goal_id": "uuid", "amount": 5000.00 }` (amount > 0, ≤ 2 dp). Goal must be `ACTIVE`.

Response `201` — `PaymentOrder`
```json
{
  "id": "uuid", "goal_id": "uuid", "amount": "5000.00", "currency": "INR",
  "provider": "mock", "provider_order_id": "mock_order_ab12…", "status": "CREATED",
  "created_at": "…"
}
```
`status` ∈ `CREATED`, `ATTEMPTED`, `PAID`, `FAILED`, `EXPIRED`.

### `POST /payments/verify`
Client "checkout finished" callback. Body:
```json
{ "payment_order_id": "uuid", "provider_payment_id": "pay_…", "signature": "…" }
```
Internally it builds a webhook-style payload with `status="SUCCESS"` and runs the same signature-verified, idempotent path as the webhook. Returns `{ "status": "SUCCESS", "payment_order_id": "uuid" }`. Invalid signature → 401.

> ⚠️ The signature must be `HMAC-SHA256(PAYMENT_WEBHOOK_SECRET, canonical_json)` where `canonical_json = json.dumps({event, provider_order_id, provider_payment_id, status}, sort_keys=True)`. A client cannot compute this, so this endpoint is **not usable by the mobile app as designed** and must be redesigned before real payments (`Dev_Map.md` DEF-01/02).

### `POST /payments/webhook` (unauthenticated; trust = signature)
Called by the payment provider. Body:
```json
{ "event": "payment.captured", "provider_order_id": "…", "provider_payment_id": "…",
  "signature": "hex-hmac", "status": "SUCCESS" }
```
`status` other than `SUCCESS` marks the order `FAILED`. Redelivery after a terminal state is logged as an attempt and returns the prior outcome without moving money again. On success, in **one DB transaction**: goal row-locked → balance credited → ledger `DEPOSIT` row written → order set `PAID`. After commit (best-effort): notification, streak update, achievement evaluation. Response `{ "status": "SUCCESS" | "FAILED" }`.

### `GET /payments/orders/{order_id}`
Returns the caller's `PaymentOrder` (404 otherwise).

---

## 6. Transactions 🔒

`Transaction` object: `id`, `user_id`, `goal_id`, `transaction_type` (`DEPOSIT` | `WITHDRAWAL` | `REFUND`), `amount` (always positive; direction implied by type), `status` (`PENDING` | `SUCCESS` | `FAILED` | `REVERSED`), `balance_after`, `reference_type`, `reference_id`, `idempotency_key`, `created_at`, `updated_at`.

| Endpoint | Notes |
|---|---|
| `GET /transactions?goal_id=&transaction_type=&page=&limit=` | Paginated, caller's rows only. **No date filter yet.** `transaction_type` is the upper-case enum (`DEPOSIT`, …), not `deposit`. |
| `GET /transactions/{transaction_id}` | One transaction (404 if not yours). |

---

## 7. Emergency contacts 🔒

| Endpoint | Notes |
|---|---|
| `POST /emergency-contacts` | Body `{ "contact_name", "relationship_label", "phone_number" }` → `201` `{ id, contact_name, relationship_label, phone_number, is_verified, created_at }`. `is_verified` is **always `false`** today — there is no verification flow. |
| `GET /emergency-contacts` | Plain JSON **array** (not the paginated envelope). |
| `DELETE /emergency-contacts/{contact_id}` | `204`; 409 if linked to an open withdrawal. |

---

## 8. Emergency withdrawals (MEDIUM / HARD goals) 🔒/🌐

Flow: **request → contact OTP approval → (cooldown) → complete.** Cooldown: MEDIUM 24 h, HARD 72 h, EASY n/a (EASY goals use `/goals/{id}/withdraw`). A user can have one open request per goal.

States: `PENDING` → `APPROVED` → (`COOLDOWN`) → `COMPLETED`; `REJECTED`; `CANCELLED` (from PENDING, or from APPROVED/COOLDOWN on EASY/MEDIUM only — **HARD is irrevocable once approved**); `FAILED` (balance insufficient at release).

`Withdrawal` object: `id`, `user_id`, `goal_id`, `emergency_contact_id`, `amount`, `reason`, `reason_notes`, `status`, `cooldown_ends_at`, `rejection_reason`, `requested_at`, `approved_at`, `completed_at`, `debug_otp` (non-production only, on create).

| Endpoint | Auth | Description |
|---|---|---|
| `POST /withdrawals` | 🔒 | Body `{ goal_id, emergency_contact_id, amount, reason, reason_notes? }`. `reason` ∈ `MEDICAL`, `FAMILY`, `JOB_LOSS`, `EDUCATION`, `OTHER`. Sends an OTP by SMS to the contact. → `201` `Withdrawal` (status `PENDING`). Note: the original draft's field `reason: "Medical"` and response `request_id` do not exist; `emergency_contact_id` is required and the id field is `id`. |
| `GET /withdrawals` | 🔒 | Paginated list of the caller's requests. |
| `GET /withdrawals/{id}` | 🔒 | One request. |
| `POST /withdrawals/{id}/resend-otp` | 🔒 | Re-issues the contact's OTP (PENDING only). Returns `{ message, debug_otp }`. ⚠️ currently has no resend limit and resets the attempt counter (`Dev_Map.md` DEF-03). |
| `POST /withdrawals/{id}/approve` | 🌐 none | Called by the **emergency contact** (no SaveUp account). Body `{ "otp": "123456" }`. Credential = unguessable request UUID + OTP. Moves to `APPROVED`, then `COOLDOWN` (MEDIUM/HARD) with `cooldown_ends_at`. |
| `POST /withdrawals/{id}/reject` | 🌐 none | Body `{ "otp", "rejection_reason" }`. → `REJECTED`. |
| `POST /withdrawals/{id}/cancel` | 🔒 | Owner cancels (rules above). |
| `POST /withdrawals/{id}/complete` | 🔒 | Releases funds once cooldown elapsed (409 before then). Idempotent. **Not scheduler-driven** — the client or a cron must call it. Debits the ledger only; no payout to a bank account occurs (`Dev_Map.md` DEF-06). |

OTP rules: numeric, hashed at rest, expires after `OTP_EXPIRE_SECONDS` (300), max `OTP_MAX_ATTEMPTS` (5) wrong tries per issue, single use.

---

## 9. Notifications 🔒

`Notification`: `id`, `title`, `message`, `type` (`REMINDER` | `GOAL` | `PAYMENT` | `SYSTEM` | `ACHIEVEMENT` | `WITHDRAWAL`), `is_read`, `created_at`.

| Endpoint | Description |
|---|---|
| `GET /notifications?unread_only=false&page=&limit=` | Paginated list |
| `GET /notifications/unread-count` | `{ "unread_count": 3 }` |
| `PATCH /notifications/{id}/read` | Returns the updated notification |
| `POST /notifications/read-all` | `{ "message": "All notifications marked as read" }` |

Notifications are in-app records only; push delivery is a mock (logs).

---

## 10. Streak & achievements

| Endpoint | Auth | Description |
|---|---|---|
| `GET /streak` | 🔒 | `{ current_streak, best_streak, last_saved_date }` (zeros if none). Counts consecutive **UTC days with a deposit**; the stored value is only recomputed on the next deposit, so it can be stale (`Dev_Map.md` DEF-11). |
| `GET /achievements` | none | Full catalogue: `{ id, code, title, description, badge_image, metric, required_value }` (`metric` ∈ `TOTAL_SAVED`, `STREAK_DAYS`, `GOALS_COMPLETED`). Catalogue is empty until seeded. |
| `GET /achievements/unlocked` | 🔒 | `[{ achievement: {…}, unlocked_at }]` |

---

## 11. Challenges — placeholder

`GET /challenges` → empty paginated list. `POST /challenges/{id}/join` → 404 "Challenges are not available in this release". No model or table exists.

---

## 12. Dashboard 🔒

`GET /dashboard`

```json
{
  "total_saved": "25000.00",
  "active_goals_count": 4,
  "completed_goals_count": 2,
  "current_streak": 18,
  "best_streak": 21,
  "unread_notifications": 3,
  "unlocked_achievements_count": 5
}
```
Fields from the original draft that are **not** returned: `active_goals`, `completed_goals`, `monthly_saved`. No upcoming-deadlines or recent-transactions data is included (the app calls `/transactions` separately).

---

## 13. Admin 🔒 (role `ADMIN` required — otherwise 403)

| Endpoint | Description |
|---|---|
| `GET /admin/users?search=&page=&limit=` | Users with `total_saved` per user |
| `PATCH /admin/users/{user_id}/kyc` | Body `{ "kyc_status": "PENDING" \| "VERIFIED" \| "REJECTED" }` |
| `PATCH /admin/users/{user_id}/active?is_active=true` | Activate/deactivate (query parameter, not body) |
| `GET /admin/dashboard` | `total_users`, `active_users`, `total_goals`, `active_goals`, `completed_goals`, `total_saved_amount`, `total_withdrawn_amount`, `pending_kyc_count`, `pending_withdrawal_count` |
| `GET /admin/transactions?user_id=&goal_id=&transaction_type=&status=` | Search all transactions |
| `GET /admin/withdrawals` | Pending withdrawal requests |
| `POST /admin/withdrawals/{id}/approve` | Override approval (skips contact OTP) |
| `POST /admin/withdrawals/{id}/reject` | Body `{ "rejection_reason" }` |

Not implemented from the original list: `/admin/goals`, `/admin/reports`, `/admin/kyc` (KYC is `PATCH /admin/users/{id}/kyc`). There is no endpoint or script to create the first admin; set `users.role='ADMIN'` directly in the database.

---

## 14. Health

| Endpoint | Description |
|---|---|
| `GET /` | `{ "message": "SaveUp API is running 🚀", "version": "…" }` |
| `GET /health` | Checks MySQL and Redis: `{ status: "ok" \| "degraded", database, redis, version, environment }`. Always HTTP 200 — alert on the body, or add a stricter readiness probe (`Dev_Map.md` Phase 2). |

---

## 15. Not implemented

`PUT /settings` (no settings model), device/session endpoints, auto-save (create/list/cancel plans), payment-method/bank endpoints, KYC document upload, file/image upload, refund endpoint (the ledger service supports refunds; no route exposes it), calendar, levels/XP, sharing, referrals, admin goal management/reports/support tickets.

## 16. Status notes

1. Payments, SMS and push are **mock providers** (`app/services/payment_provider.py`, `sms_provider.py`, `push_provider.py`). With the mock SMS provider the OTP is only written to the server log.
2. The mock payment flow and the Flutter app currently disagree on the signature contract (see §5).
3. Withdrawals and direct withdrawals change the ledger only; no money leaves any account.
4. The code was written without being executed; verify endpoints against a running stack before relying on this document for integration work.
