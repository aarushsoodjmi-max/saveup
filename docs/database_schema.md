# SaveUp Database Schema

**Version:** 1.0 (as built) · **Source of truth:** `backend/app/models/` and `backend/alembic/versions/`.
This document describes the schema that `alembic upgrade head` actually creates. The original
pre-implementation draft (PostgreSQL, 15 tables incl. `deposits`, `devices`, `goal_milestones`,
`challenges`, `user_challenges`, `payment_methods`, `pan_number`) was never implemented as written;
see §4 for what was dropped, merged, or added.

## 1. Engine and conventions

| | |
|---|---|
| Database | **MySQL 8.x** (InnoDB, `utf8mb4`) via PyMySQL. *Not PostgreSQL.* |
| ORM / migrations | SQLAlchemy 2.0 typed models, Alembic (13 revisions, linear chain) |
| Primary keys | UUID (v4) stored as **`BINARY(16)`** via `app.core.uuid_type.UUIDType` (use `HEX()`/`UNHEX()` when querying by hand) |
| Money | `DECIMAL(12,2)` everywhere (max 9,999,999,999.99), INR. Application code uses Python `Decimal` only. |
| Timestamps | `DATETIME` storing **UTC** (MySQL has no timezone-aware type; values come back naive — see `app/core/time_utils.py`). `created_at` / `updated_at` set in application code, not by DB defaults. |
| Enums | Native MySQL `ENUM` columns (values below). Adding a value needs a migration. |
| Naming | snake_case; indexes `ix_<table>_<col>`; checks `ck_<table>_<rule>`; uniques `uq_…` |
| Redis | **Not a system of record.** Holds login OTP hashes (`otp:{phone}`), resend cooldown keys, and `/auth/*` rate-limit counters only. Balances never live in Redis. |

## 2. Tables

### 2.1 `users`
| Column | Type | Notes |
|---|---|---|
| `id` | BINARY(16) PK | |
| `phone_number` | VARCHAR(16) | **UNIQUE**, NOT NULL, E.164-style |
| `name` | VARCHAR(100) | NOT NULL |
| `email` | VARCHAR(254) | UNIQUE, nullable |
| `profile_picture` | VARCHAR(500) | URL string, nullable |
| `date_of_birth` | DATE | nullable (18+ enforced only when supplied) |
| `kyc_status` | ENUM(`PENDING`,`VERIFIED`,`REJECTED`) | default `PENDING`; changed by admin only |
| `is_active` | BOOL | default true; false ⇒ 403 on every authenticated call |
| `role` | ENUM(`USER`,`ADMIN`) `user_role` | default `USER` (server default too) |
| `created_at`, `updated_at` | DATETIME | |

No `pan_number`, bank details, device info, or settings columns exist.

### 2.2 `refresh_tokens`
Opaque refresh tokens with rotation + reuse detection. Only the SHA-256 hash is stored.
`id` PK · `user_id` FK→users (CASCADE, indexed) · `token_hash` VARCHAR(64) UNIQUE · `replaced_by_id` FK→refresh_tokens (SET NULL) · `revoked_at` · `expires_at` · `is_active` · `created_at`.

### 2.3 `emergency_contacts`
`id` PK · `user_id` FK→users (CASCADE, indexed) · `contact_name` VARCHAR(100) · `relationship_label` VARCHAR(50) · `phone_number` VARCHAR(16) · `is_verified` BOOL default false (**never set to true by any code path today**) · `created_at`.
No uniqueness on `(user_id, phone_number)` and no constraint preventing a contact from having the user's own number.

(The draft's `relationship` column is named `relationship_label` in the real schema.)

### 2.4 `goals`
| Column | Type | Notes |
|---|---|---|
| `id` | PK | |
| `user_id` | FK→users (CASCADE, indexed) | |
| `title` | VARCHAR(150) | |
| `description` | TEXT | nullable |
| `category` | VARCHAR(50) | free text |
| `goal_image` | VARCHAR(500) | nullable |
| `target_amount` | DECIMAL(12,2) | **CHECK > 0** |
| `saved_amount` | DECIMAL(12,2) | **CHECK ≥ 0**, default 0; mutated only by the ledger under a row lock |
| `monthly_target` | DECIMAL(12,2) | nullable |
| `deadline` | DATE | nullable |
| `lock_type` | ENUM(`EASY`,`MEDIUM`,`HARD`) `goal_lock_type` | default `EASY` |
| `status` | ENUM(`ACTIVE`,`PAUSED`,`COMPLETED`,`ARCHIVED`) `goal_status` | default `ACTIVE` |
| `completed_at` | DATETIME | nullable |
| `created_at`, `updated_at` | DATETIME | |

`remaining_amount` and `progress_percentage` are computed properties, not columns.

### 2.5 `transactions` — the unified money ledger
Every deposit, withdrawal and refund is one row. `amount` is always positive; direction comes from `transaction_type`.
| Column | Type | Notes |
|---|---|---|
| `id` | PK | |
| `user_id` | FK→users (CASCADE, indexed) | |
| `goal_id` | FK→goals (CASCADE, indexed) | |
| `transaction_type` | ENUM(`DEPOSIT`,`WITHDRAWAL`,`REFUND`) | |
| `amount` | DECIMAL(12,2) | **CHECK > 0** |
| `status` | ENUM(`PENDING`,`SUCCESS`,`FAILED`,`REVERSED`) | default `PENDING` (ledger writes `SUCCESS`) |
| `balance_after` | DECIMAL(12,2) | goal balance after this row |
| `reference_type` | VARCHAR(30) | e.g. `payment_order`, `withdrawal_request`, `direct_withdrawal` |
| `reference_id` | BINARY(16) | id of the referenced row (no FK) |
| `idempotency_key` | VARCHAR(128) | **UNIQUE** — the DB-level double-apply guard |
| `extra_metadata` | JSON | e.g. `{ "provider_payment_id": … }` |
| `created_at` (indexed), `updated_at` | DATETIME | |

> **Retention warning:** `transactions.user_id` and `.goal_id` are `ON DELETE CASCADE`. Hard-deleting a user (or goal) silently deletes their financial history. Account deletion must be implemented as anonymisation + soft delete, and the cascades should be changed to `RESTRICT` before launch (`Dev_Map.md`, Phase 3E/Phase 5).

### 2.6 `payment_orders`
A deposit intent created before money moves.
`id` PK · `user_id` FK (CASCADE, indexed) · `goal_id` FK (CASCADE, indexed) · `amount` DECIMAL(12,2) **CHECK > 0** · `currency` VARCHAR(3) default `INR` · `provider` VARCHAR(30) default `mock` · `provider_order_id` VARCHAR(100) **UNIQUE** · `status` ENUM(`CREATED`,`ATTEMPTED`,`PAID`,`FAILED`,`EXPIRED`) default `CREATED` · `idempotency_key` VARCHAR(128) UNIQUE · `transaction_id` FK→transactions (SET NULL) · `created_at`, `updated_at`.

### 2.7 `payment_attempts`
One row per webhook/verify delivery against an order (makes duplicate delivery harmless and auditable).
`id` PK · `payment_order_id` FK→payment_orders (CASCADE, indexed, NOT NULL) · `provider_payment_id` VARCHAR(100) · `status` ENUM(`INITIATED`,`SUCCESS`,`FAILED`) · `signature` VARCHAR(255) · `signature_valid` BOOL · `failure_reason` VARCHAR(255) · `raw_payload` TEXT · `created_at`.

### 2.8 `withdrawal_requests` — emergency withdrawal state machine
`id` PK · `user_id` FK (CASCADE, indexed) · `goal_id` FK (CASCADE, indexed) · `emergency_contact_id` FK→emergency_contacts (**RESTRICT**) · `amount` DECIMAL(12,2) **CHECK > 0** · `reason` ENUM(`MEDICAL`,`FAMILY`,`JOB_LOSS`,`EDUCATION`,`OTHER`) · `reason_notes` VARCHAR(500) · `status` ENUM(`PENDING`,`APPROVED`,`REJECTED`,`COOLDOWN`,`COMPLETED`,`FAILED`,`CANCELLED`) default `PENDING` · `otp_hash` VARCHAR(64) · `otp_expires_at` · `otp_attempts` INT default 0 · `cooldown_ends_at` · `rejection_reason` VARCHAR(255) · `transaction_id` FK→transactions (SET NULL) · `requested_at` · `approved_at` · `completed_at` · `created_at` · `updated_at`.

```
PENDING ─approve─► COOLDOWN (MEDIUM 24h / HARD 72h) ─complete─► COMPLETED
   │                  │ cancel (EASY/MEDIUM only)
   ├─reject─► REJECTED └──────────────► CANCELLED         COOLDOWN/APPROVED ─insufficient balance─► FAILED
   └─cancel─► CANCELLED
```
(`APPROVED` without cooldown only occurs for lock types with 0 h cooldown; EASY goals don't use this table in practice.)

### 2.9 `notifications`
`id` PK · `user_id` FK (CASCADE, indexed) · `title` VARCHAR(150) · `message` TEXT · `type` ENUM(`REMINDER`,`GOAL`,`PAYMENT`,`SYSTEM`,`ACHIEVEMENT`,`WITHDRAWAL`) · `is_read` BOOL default false · `created_at` (indexed).

### 2.10 `achievements` / `user_achievements`
`achievements`: `id` PK · `code` VARCHAR(50) **UNIQUE** · `title` VARCHAR(100) · `description` TEXT · `badge_image` VARCHAR(500) · `metric` ENUM(`TOTAL_SAVED`,`STREAK_DAYS`,`GOALS_COMPLETED`) · `required_value` DECIMAL(12,2) · `created_at`. **Empty after migration — no seed data.**
`user_achievements`: `id` PK · `user_id` FK (CASCADE, indexed) · `achievement_id` FK (CASCADE, indexed) · `unlocked_at` · **UNIQUE(`user_id`,`achievement_id`)**.

### 2.11 `streaks`
`id` PK · `user_id` FK→users (CASCADE) **UNIQUE** · `current_streak` INT · `best_streak` INT · `last_saved_date` DATE · `updated_at`. Updated only on a successful deposit.

## 3. Relationships

```
users 1─* goals 1─* transactions            users 1─* payment_orders 1─* payment_attempts
users 1─* emergency_contacts 1─* withdrawal_requests *─1 goals
users 1─* notifications          users 1─* refresh_tokens
users 1─1 streaks                users *─* achievements (via user_achievements)
payment_orders.transaction_id → transactions     withdrawal_requests.transaction_id → transactions
```

## 4. Differences from the original draft

| Draft | Reality |
|---|---|
| PostgreSQL | **MySQL 8** |
| `deposits` table | **Merged into `transactions`** (single ledger; single place enforcing idempotency, row locking, no-negative-balance). Payment details live in `payment_orders` / `payment_attempts`. |
| `users.pan_number` | Not implemented |
| `devices` | Not implemented (no device/session management beyond refresh-token rotation) |
| `goal_milestones` | Not implemented; milestone notifications exist as a method but are never triggered |
| `challenges`, `user_challenges` | Not implemented |
| `payment_methods` | Not implemented (no saved cards/banks/UPI) |
| `emergency_contacts.relationship` | `relationship_label` |
| `goals.description` | Added |
| `withdrawal_requests.cooldown_end` | `cooldown_ends_at`; added `emergency_contact_id`, OTP columns, `reason_notes`, `rejection_reason`, `transaction_id`, status `FAILED` |
| `transactions.reference_id` only | Added `reference_type`, `balance_after`, `idempotency_key`, `extra_metadata`, `updated_at`, status `REVERSED` |
| `notifications.type` (5 values) | Added `WITHDRAWAL` |
| `achievements` (`title`, `required_value`) | Added `code`, `metric`; **no seed rows** |
| — | **Added:** `refresh_tokens`, `payment_orders`, `payment_attempts`, `user_achievements` unique constraint, `users.role` |

## 5. Indexes

Defined: every FK `user_id`/`goal_id` column listed above; `transactions.created_at`; `notifications.created_at`; unique indexes on `users.phone_number`, `users.email`, `refresh_tokens.token_hash`, `transactions.idempotency_key`, `payment_orders.provider_order_id` and `.idempotency_key`, `achievements.code`, `streaks.user_id`, `user_achievements(user_id, achievement_id)`.

Likely needed before scale (not present): `transactions(user_id, created_at)`, `transactions(goal_id, created_at)`, `notifications(user_id, is_read)`, `withdrawal_requests(status, cooldown_ends_at)` for the completion worker, `payment_orders(status, created_at)` for expiry/reconciliation.

## 6. Cascade rules (as built)

Deleting a **user** cascades to: goals, transactions, payment_orders (→ payment_attempts), withdrawal_requests, emergency_contacts, notifications, refresh_tokens, streaks, user_achievements.
Deleting a **goal** cascades to its transactions, payment_orders and withdrawal_requests.
`withdrawal_requests.emergency_contact_id` is `RESTRICT` (a contact in use cannot be deleted).
`transactions` referenced from `payment_orders`/`withdrawal_requests` use `SET NULL`.

## 7. Integrity guarantees enforced by the database

- No non-positive amounts (`ck_*_amount_positive`), no negative saved balance, no non-positive target.
- No duplicated money movement for the same `idempotency_key`.
- One streak row and one unlock row per user/achievement.
- One payment order per `provider_order_id`.

What the DB does **not** enforce (enforced in `ledger_service.py` under `SELECT … FOR UPDATE`): `goals.saved_amount == Σ(transactions)` — recommended as a scheduled invariant check (`Dev_Map.md` Phase 3B/9).
