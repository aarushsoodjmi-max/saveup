# SaveUp — Development Map

**Goal:** take SaveUp from its current state (a well-structured, never-executed prototype) to a
production-grade, publicly launched Android app serving real users.

**Phase 5 status (2026-12-30):** code-side hardening built and tested on the backend (247 tests, live smoke test). Not done: pen test, DPDP consent and legal review, device attestation, cloud secret manager, column encryption, app-side pinning/biometric work. Each box says what is left.

**Phase 4 status (2026-12-27):** D1 was not stated, so the simulated-money branch was taken plus the money-safety infrastructure needed either way (refund safety net, reconciliation, journal, limits, review queue). 229 tests, 91 % coverage. Real-money items (licensing, gateway, payouts, KYC, mandates, fees) are **not done** and are listed in `docs/real_money_checklist.md`.

**Phase 3 status (2026-12-23):** the backend for 3A-3E is built and verified (204 tests, 90 % coverage, live smoke test); app UI is partial and unverified (notifications inbox, auto-save card, release banner, settings screen); several UI items, the FCM transport and the web deletion page are not done. See each box.

**Phase 2 status (2026-12-22):** every backend item is done and verified against MySQL/Redis (131 tests, live smoke test); Flutter and hosted-page items are written but unverified (no Flutter SDK or browser in the build sandbox).

**Phase 1 status (2026-12-22):** backend items done and verified against real MySQL/Redis; Docker, CI and Flutter items are written but unrun — see the notes on each box.

**Audit basis:** a line-by-line read of `backend/`, `app/` (Flutter) and `web/` (Next.js) as of
2026-12-21. The existing docs were *not* trusted; every claim below was checked against code.
The sandbox used for the audit had no MySQL server and no Flutter SDK, so **nothing was executed
except an import smoke test of the backend** (it imports and exposes 55 operations on 47 paths). Items
marked *(verify on first run)* are conclusions from reading code, to be confirmed by running it.

Companion docs: `docs/requirements.md` (feature-by-feature status table),
`docs/api_documentation.md` (as-built API), `docs/database_schema.md` (as-built schema),
`docs/system_design.md` (as-built architecture + target architecture).

---

## 0. How to read this map

| Tag | Meaning |
|---|---|
| **P0** | Launch blocker. Do not ship to any real user without it. |
| **P1** | Required for a credible public launch. |
| **P2** | Should ship soon after launch; can be cut from v1.0 if needed. |
| **S / M / L / XL** | Rough effort: S ≤ 1 day, M ≈ 2–5 days, L ≈ 1–2 weeks, XL > 2 weeks (one engineer). |
| `[ ]` | Not started. Tick items as they are done and keep this file current. |

Phases are ordered by dependency. Phases 1–3 can overlap; Phase 4 cannot start until Decisions
D1–D3 are made; nothing ships before Phase 9 exit criteria are met.

---

## 1. Decisions you must make first (they change the scope)

| # | Decision | Why it matters | Recommendation |
|---|---|---|---|
| **D1** | **Does v1 hold real money?** (a) Simulated money, clearly labelled — a savings *tracker*; (b) real money through a regulated structure. | Changes everything in Phases 4–5: compliance, payments, payouts, KYC, insurance, legal entity. (b) is an order of magnitude more work and carries regulatory obligations. | Ship (a) first as a *public beta* labelled "practice mode / no real money", in parallel start the compliance work for (b). Do **not** let users believe simulated balances are real funds. |
| **D2** | **Product model: locked vaults vs. simple goals.** The code implements Easy/Medium/Hard locks with emergency-contact approval; `docs/requirements.md` §7–9 describes the same; the original vision doc describes plain goals with ordinary withdrawals. | Drives withdrawal UX, support load, and legal exposure (restricting access to a user's own money). | Decide explicitly; update the README/landing copy to match. See also D3. |
| **D3** | **Easy lock semantics.** Requirements say Easy = emergency-contact approval; code makes Easy an *instant, unapproved* withdrawal (`POST /goals/{id}/withdraw`). | The two definitions contradict. | Pick one; recommended: Easy = free withdrawal (as built), and say so in the requirements. |
| **D4** | **Who is the legal money-holder** (own licence, partner bank/PPI issuer, escrow, or regulated investment product)? Only if D1 = real money. | Gate for Razorpay/PSP onboarding, payouts and KYC. | Engage a fintech lawyer *now*; this has the longest lead time of anything in this document. Regulations change — verify current RBI/DPDP requirements with counsel rather than relying on this file. |
| **D5** | **Auth model.** Custom OTP (as built, Redis + SMS provider) vs. Firebase Phone Auth (what `docs/system_design.md` originally said). | SMS cost/abuse, DLT registration, Play review. | Keep custom OTP (already built and tested in code); fix gaps in Phase 2/5. Update design docs (done in this patch). |
| **D6** | **Gamification scope for v1.** Challenges, XP/levels, referral, friends, premium are in requirements but absent in code. | ~4–6 weeks of work for low launch-critical value. | Cut to v1.1+ unless marketing needs them. Remove the placeholder "Refer & Earn ₹250 bonus" card from the app until it is real (it currently promises money that does not exist). |
| **D7** | **Initial geography/languages/currency.** | INR + India assumed throughout (E.164 phone regex is global, copy is ₹). | India-only, English-only for v1. |
| **D8** | **iOS.** Folder exists, never configured. | Not needed for Android-first launch. | Defer; do not advertise. |

---

## 2. Ground truth: where the project actually stands

### 2.1 What exists and looks sound (by code reading)

- **Backend architecture** (FastAPI → services → repositories → SQLAlchemy 2.0 / Alembic) is clean
  and consistent; 13 migrations; 7 test modules (+ `conftest.py`) written against real MySQL/Redis.
- **Ledger core** (`ledger_service.py`): `Decimal` money, `SELECT … FOR UPDATE`, one atomic
  commit per operation, unique-key idempotency, no-negative-balance check, retry on MySQL
  1020/1213/1205. This is the right design.
- **Auth core:** hashed OTPs (HMAC + pepper), 15-min JWT access tokens, opaque hashed refresh
  tokens with rotation and reuse-detection, RBAC for `/admin/*`.
- **Flutter app:** all primary screens exist (splash, login, OTP, dashboard, goals, goal detail,
  deposit, withdrawal, profile) with Riverpod + go_router and a secure-storage token store.

### 2.2 What is *not* true of the project today

- It has **never been run end to end** — not the backend test suite, not the app against the API.
- **No real money rails.** Payments, SMS and push are all `Mock*` providers.
  There is **no payout path at all**: completing a withdrawal only decrements a ledger row.
- **No scheduler/worker**, so auto-save, reminders, streak warnings and withdrawal auto-completion
  cannot exist yet.
- **No deployment artefacts:** no Dockerfile, CI, IaC, staging, monitoring, backups.
- The Android project is still the Flutter template (debug signing, no `INTERNET` permission in the
  main manifest, app label `app`, `http://10.0.2.2:8000` base URL).
- The website is a single landing page whose "Start Saving" link (`/login`) 404s.

### 2.3 Defects found in the audit

Severity: **Crit** = breaks a core flow or allows loss of money/control; **High** = serious; **Med** = fix before launch.
All are open at the time of writing. Evidence is file/function level so each can be turned into a ticket directly.

| ID | Sev | Defect | Evidence | Fix (phase) |
|---|---|---|---|---|
| **DEF-01** | Crit | **In-app deposits cannot succeed.** The app sends `signature = provider_order_id` ("mock accepts anything"), but `/payments/verify` re-uses the webhook path, which requires an HMAC-SHA256 of the canonical payload keyed by `PAYMENT_WEBHOOK_SECRET`. The server rejects it with 401. *(verify on first run)* | `app/lib/services/payment_repository.dart`, `deposit_screen.dart::_confirm`, `payment_service.process_webhook`, `payment_provider.MockPaymentProvider.verify_signature` | **Server side done in Phase 2** (`sandbox-complete`); Flutter side written, not yet compiled or run |
| **DEF-02** | Crit | **`/verify` trusts a client-supplied signature and hard-codes `status="SUCCESS"`.** With a real gateway the signature scheme differs (e.g. HMAC of `order_id|payment_id`), and the server must independently confirm payment status with the PSP before crediting. As written, anyone who can produce a valid signature (or learns the secret) credits money. | `api/v1/payments.py::verify_payment` | **Fixed for simulated money in Phase 4**: the client-asserted callback is off; replayed provider events are ignored; amount/currency are cross-checked. A real gateway adapter is still to build |
| **DEF-03** | Crit | **Emergency-contact OTP can be brute-forced by the requester.** `POST /withdrawals/{id}/approve` is unauthenticated, accepts 5 attempts per issue, and `POST /withdrawals/{id}/resend-otp` re-issues the code and **resets `otp_attempts` to 0** with no cooldown or rate limit. The requester knows the request id, so they can iterate guesses (≈ 1-in-200k resend cycles) and self-approve. Also lets an attacker SMS-bomb a contact. | `withdrawal_service._issue_otp`, `api/v1/withdrawals.py` | **Fixed in Phase 2** (tests: `test_emergency_withdrawal.py`) |
| **DEF-04** | Crit | **Emergency contact is not verified and can be the user's own number.** `is_verified` is never set to `True` anywhere; nothing stops `contact.phone_number == user.phone_number`, or adding a contact seconds before requesting a withdrawal. The lock is only as strong as this check. | `emergency_contact_service.create`, `models/emergency_contact.py` | **Fixed in Phase 2** (tests: `test_emergency_contacts.py`) |
| **DEF-05** | Crit | **Payment captured but credit fails → money stuck.** If the goal is no longer `ACTIVE` (paused/archived/completed) when the webhook arrives, `apply_deposit_locked` raises `ConflictError`; the gateway has already captured funds, the order stays `CREATED`, and nothing refunds. | `ledger_service.apply_deposit_locked`, `payment_service.process_webhook` | **Fixed in Phase 4** (parked in suspense, auto-refunded, reconciled daily) against the mock provider; unproven against a real gateway |
| **DEF-06** | Crit | **Withdrawals move no money.** `complete_withdrawal` and `/goals/{id}/withdraw` only write a ledger row; there is no bank/UPI beneficiary model, no payout provider, no payout status/failure handling. | `withdrawal_service.complete_withdrawal`, `ledger_service.apply_withdrawal_locked` | Not started: no payouts exist; withdrawals only move numbers. Out of scope in practice mode |
| **DEF-07** | High | **API error messages never reach the user.** Backend returns `{"error": {"code", "message", …}}`; the Flutter client reads `err['detail']`, so every failure shows "Request failed". | `app/lib/services/api_client.dart::_decode` vs `core/error_handlers.py` | Flutter side written in Phase 2, not yet compiled or run |
| **DEF-08** | High | **Refresh-token race forces logouts.** Dashboard fires several requests in parallel; each 401 triggers `_tryRefresh()` with the *same* refresh token; the backend treats the second use as theft and revokes the entire chain. | `api_client.dart::_withRefresh/_tryRefresh`, `token_service.rotate` | Server grace window **done and tested**; Flutter single-flight written, not yet compiled or run |
| **DEF-09** | High | **Production safety is opt-in.** Defaults: `JWT_SECRET_KEY`, `OTP_HASH_SECRET`, `PAYMENT_WEBHOOK_SECRET` are guessable placeholders; `DEBUG=true`; `OTP_DEBUG_EXPOSE=true`. OTP echo is only suppressed if `ENVIRONMENT=production` is set; nothing fails startup on placeholder secrets. | `core/config.py`, `env.example` | **Fixed in Phase 2** (tests: `test_settings_and_health.py`) |
| **DEF-10** | High | **Rate limiting covers only `/auth/*`.** No limits on `/withdrawals/*`, `/payments/*`, `/goals`, or per-IP/device; keys are phone-number only (an attacker rotating numbers is unbounded, SMS-pumping risk). | `api/v1/auth.py` is the only user of `RateLimitService` | Global + per-route limits, IP/device keys, SMS budget alarms (Phase 5) |
| **DEF-11** | High | **Streak shows stale value.** `current_streak` is only recomputed on the next deposit; `GET /streak` and the dashboard return the stored number even if the user stopped saving weeks ago. | `streak_service.py`, `api/v1/achievements.py::get_streak`, `api/v1/dashboard.py` | **Fixed in Phase 3** (`StreakService.view_for_user`; evening warning job) |
| **DEF-12** | High | **Funds cannot be released on goal completion for Medium/Hard goals.** Requirements say funds unlock when the target is reached; code still forces the emergency workflow (`request_withdrawal` doesn't branch on `COMPLETED`). Users who *succeed* are treated like emergencies. | `withdrawal_service.request_withdrawal`, `ledger_service` | **Fixed in Phase 3** (`POST /goals/{id}/release`; no confirmation delay yet: depends on D2) |
| **DEF-13** | Med | **Milestone notifications are dead code.** `notify_goal_milestone` is never called; 25/50/75/100 % milestones do not fire. | `notification_service.py` (no callers) | **Fixed in Phase 3** (`goal_milestones`, fires once per threshold) |
| **DEF-14** | Med | **Goals list shows only `ACTIVE`, first page.** Completed/paused/archived goals are unreachable in the app, and pagination is ignored. | `providers.dart::goalsProvider` | Backend ready (`GET /goals/counts`, status filter); app tabs not built |
| **DEF-15** | Med | **Hard-coded fake data in the UI:** bank list in `deposit_screen.dart` ("HDFC ••••1234"), a "Refer & Earn ₹250" card, and four profile menu rows whose `onTap` is `() {}`; dashboard bell does nothing. | `deposit_screen.dart`, `profile_screen.dart`, `dashboard_screen.dart` | Dashboard bell and dead profile rows fixed in Phase 3 (app, unverified); fake bank list and referral card remain |
| **DEF-16** | Med | **Android release config is the Flutter template.** Debug signing for release, `INTERNET` permission only in `debug/` and `profile/` manifests (a release build cannot reach the network), cleartext `http://` URL, app label `app`, template `applicationId` TODO, default icons. | `app/android/**`, `api_constants.dart` | Phase 7 |
| **DEF-17** | Med | **Age/KYC gating is not enforced.** The 18+ check only runs *if* a date of birth is supplied, and signup never asks for it. | `schemas/user.py`, `auth_service.py` | Partly: deposit limits by KYC tier. No provider, no age gate, no AML (decision D1) |
| **DEF-18** | Med | **Dependency hygiene.** `requirements.txt` includes unused, mutually redundant packages (`firebase_admin`, `google-cloud-*`, `razorpay`, `psycopg2-binary`, `python-jose`, `passlib`, `ecdsa`, `cachecontrol`) — extra attack surface and image size. App `pubspec.yaml` lists unused `dio`; commented-out duplicate lines. | `backend/requirements.txt`, `app/pubspec.yaml` | Phase 1 — **fixed** |
| **DEF-19** | Med | **Duplicate OpenAPI operation IDs** for `PUT`+`PATCH` on `/users/me` and `/goals/{id}` (FastAPI warns at schema generation) — breaks client code generation. | `api_route(..., methods=["PUT","PATCH"])` | Phase 1 — **fixed** |
| **DEF-20** | Med | **Docs described a different system** (PostgreSQL, Firebase OTP, S3, deposits table, wrong response shapes, `.env.example` path). | `docs/*`, `README.md` | **Fixed by the accompanying patch** |
| **DEF-21** | Low | `docs/requirements.md` §8 says Easy lock requires emergency-contact approval; code bypasses approval for Easy. | `api/v1/goals.py::withdraw_from_easy_goal` | Decide D3 |
| **DEF-22** | Low | `compare_digest` is called with `str` arguments; a non-ASCII signature raises `TypeError` → 500 instead of 401. | `payment_provider.verify_signature` | **Fixed in Phase 2** |
| **DEF-23** | Low | Deadline validation uses the server's `date.today()`, not the user's timezone. | `schemas/goal.py` | **Fixed in Phase 3** server-side (`days_left`, `off_track`, timezone-aware reminders) |
| **DEF-24** | Low | Updating a profile with an e-mail already used by another account hits the DB unique constraint; `UserService.update_profile` doesn't catch `IntegrityError`, so it likely returns a 500 rather than a 409. *(verify on first run)* | `services/user_service.py` | **Fixed in Phase 2** |
| **DEF-25** | Low | `GET /health` always returns HTTP 200 even when MySQL/Redis are down (`status:"degraded"` in the body only), so load balancers/uptime checks that look at status codes will not notice. | `main.py::health_check` | **Fixed in Phase 2**: `/health/live`, `/health/ready`, `/health` = ready |
| **DEF-26** | Crit | **Emergency withdrawal requests fail for most reasons.** The app sends reason codes `MEDICAL_EMERGENCY`, `NATURAL_DISASTER`, `FAMILY_EMERGENCY` (and defaults to `MEDICAL_EMERGENCY`); the backend only accepts `MEDICAL`, `FAMILY`, `JOB_LOSS`, `EDUCATION`, `OTHER` → 422. Only "Job Loss" and "Other" work. | `withdrawal_screen.dart::_reasons`, `schemas/withdrawal.py` | **Fixed in Phase 2** (`test_contract.py` fails CI on drift) |
| **DEF-27** | Crit | **The emergency contact has nowhere to approve.** The contact is an SMS recipient with no SaveUp account; `/approve` and `/reject` are bare API endpoints. Neither the app nor the website provides a page/link to enter the code, and the SMS text contains no link. The Medium/Hard withdrawal flow therefore cannot complete for a real contact. | `withdrawal_service._issue_otp` (SMS body), `web/` (no page) | **Backend done in Phase 2**; hosted page `web/app/approve/[token]` builds and lints but has not been run in a browser against the API |
| **DEF-28** | High | **App copy contradicts the rules.** Create-goal screen says Medium = "48-hour cooling period" (backend: 24 h) and Hard = "Cannot withdraw until target is fully met" (backend: emergency withdrawal allowed after 72 h, irrevocable once approved). Misdescribing lock terms on a financial product is a legal/support risk. | `create_goal_screen.dart::_locks`, `core/enums.py` | Drive copy from server config; legal review (Phase 3/9) |
| **DEF-33** | High | **The test suite wiped whatever database `DATABASE_URL` pointed at.** `TEST_DATABASE_URL` defaulted to `DATABASE_URL` and the fixtures delete every row, so running pytest with a dev database configured destroyed that data. | `tests/conftest.py` | **Fixed in Phase 4**: the suite uses its own URLs and refuses any database not named `*_test` or Redis db 0 |
| **DEF-32** | High | **Ending one session logged the person out everywhere.** Presenting a refresh token that had been revoked on purpose (logout, "sign out this device") triggered the theft response and revoked *every* session. | `token_service.rotate` | **Fixed in Phase 3**: only a reused *rotated* token triggers it; an ended session is a plain 401 |
| **DEF-31** | Med | **Datetimes leave the API with no timezone marker.** MySQL returns naive values and most schemas serialise them as `2026-12-30T03:30:00`; a client may read that as local time. New Phase 3 schemas add the `Z`; the older ones still do not. | most `schemas/*.py` | **Fixed in Phase 5** (`schemas/types.py::UTCDateTime`) |
| **DEF-30** | Crit | **Idempotency keys were not bound to the request.** A second user sending an existing `Idempotency-Key` got the first user's transaction back (and their own money movement was silently skipped); same for payment orders. Also: concurrent duplicates crashed the losing request with a 500. | `ledger_service._check_idempotent_replay`, `payment_service.create_order` | **Fixed in Phase 1** (regression tests listed above) |
| **DEF-29** | Med | **No UI for goal management actions.** The app has no pause/resume/archive/delete/edit flows (`updateGoal` exists in the repository but is unused), although the API and requirements support them. | `features/goals/*`, `goal_repository.dart` | Phase 3C |

---

## 3. Roadmap

### Phase 1 — Make it run, and keep it running (foundations)
**Goal:** a green test suite and a one-command local environment, with CI guarding every change.
**Exit criteria:** `docker compose up` starts API + MySQL + Redis; `alembic upgrade head` succeeds on an empty DB; all backend tests pass in CI; `flutter analyze` + `flutter test` pass in CI.

- [x] **P0 · S** — Stand up MySQL 8 + Redis locally; run `alembic upgrade head`; run `pytest`. Fix whatever breaks (the code has never been executed). Record the real test count/coverage in the README. *(Done 2026-12-22: 57 tests, 83 % coverage. Found and fixed: concurrent-idempotency `IntegrityError`, cross-user idempotency-key leak (DEF-30), broken Alembic downgrades. Regression tests: `test_concurrent_duplicate_idempotency_key_only_applies_once`, `test_idempotency_key_reuse_for_a_different_request_is_rejected`, `test_order_idempotency_key_is_not_shared_between_users`.)*
- [ ] **P0 · M** — *(written, not yet run: no Docker in the build sandbox; the same steps were run natively)* Add `docker-compose.yml` (api, mysql, redis, optional adminer) and a backend `Dockerfile` (multi-stage, non-root, pinned Python).
- [ ] **P0 · M** — *(written as `.github/workflows/ci.yml`, not yet run on GitHub; every backend and web step was run locally and passes; Flutter steps unverified)* CI (GitHub Actions): backend lint (ruff) + type-check (mypy/pyright) + pytest with MySQL/Redis services; Flutter `analyze`/`test`/`build apk`; web `lint`/`build`; migration check (`alembic upgrade head` then `alembic check` for model/migration drift); dependency audit (`pip-audit`, `npm audit`, `dart pub outdated`).
- [x] **P1 · S** — *(Done: `requirements.in`/`-dev.in` + hashed lockfiles, `pip-audit` clean. `dio` removed from `pubspec.yaml`; run `flutter pub get` once to refresh `pubspec.lock`.)* Prune `requirements.txt` to what the code imports; split `requirements.txt` / `requirements-dev.txt`; pin with hashes (DEF-18). Remove `dio` and dead commented lines from `pubspec.yaml`.
- [x] **P1 · S** — Remove or wire in dead code: `services/idempotency_service.py` (Redis idempotency pre-check, never called), unused `utils/`, `schemas/ledger.py::DepositRequest/WithdrawalPreviewRequest` (no routes), `schemas/admin.py::TransactionSearchParams`.
- [x] **P1 · S** — Rename `backend/env.example` → `backend/.env.example` (the `.gitignore` already whitelists `.env.example`; README previously referenced it).
- [x] **P1 · S** — Split `PUT`/`PATCH` handlers so OpenAPI operation IDs are unique (DEF-19; test `test_openapi_operation_ids_are_unique`); publish `/openapi.json` as a CI artefact *(upload step is in the unrun workflow; `make openapi` verified)*.
- [ ] **P1 · M** — *(files added and hooks run; still to do by a repo admin: fill in `CODEOWNERS` handles and switch on branch protection per `docs/branch_protection.md`)* Pre-commit hooks, `CODEOWNERS`, PR template, branch protection, Conventional Commits.
- [x] **P1 · S** — Add a `Makefile`/`justfile` (`make dev`, `make test`, `make migrate`).

### Phase 2 — Close the correctness and trust holes in the core
**Goal:** the app and backend agree on contracts, and the lock mechanism can't be bypassed.
**Exit criteria:** a scripted end-to-end run (signup → goal → deposit → withdraw → emergency flow) passes against a real stack; DEF-01, 03, 04, 07, 08, 09, 22 closed with tests.

- [x] **P0 · M — DEF-09** Settings hardening: when `ENVIRONMENT=production`, refuse to start if any secret equals its placeholder, `DEBUG=true`, `OTP_DEBUG_EXPOSE=true`, CORS contains `localhost`, or `DATABASE_URL` uses default creds. Change defaults to fail-closed (`debug=False`, `otp_debug_expose=False`). Add a `/health/ready` vs `/health/live` split. *(Done: fail-closed defaults, production startup validation (12 rules), live/ready split.)*
- [x] **P0 · M — DEF-03** Withdrawal-OTP hardening: cap resends per request (e.g. 3) with cooldown; **never reset `otp_attempts` on resend**; lock the request after N total failures; throttle `/approve`/`/reject` per request-id and per IP; return identical errors for unknown/expired ids; log and alert on repeated failures. *(Done: resend cap 3 + 60 s cooldown (owner and contact share the budget), attempts never reset, request locks after 5 wrong codes and alerts the owner, per-request and per-IP throttles, one generic error for every bad link, old id-based approve/reject removed.)*
- [x] **P0 · M — DEF-04** Emergency-contact integrity: verify contact via OTP (`is_verified=True` required before use); reject contact phone == user phone; enforce an activation delay (e.g. 24–72 h) between adding/changing a contact and using it; notify the user on contact changes; limit number of contacts. *(Done: OTP-verified contacts, own number rejected, 24 h activation delay, max 5, duplicates rejected, owner alerted by in-app notification **and SMS** on add/remove.)*
- [x] **P0 · S — DEF-26** Fix the withdrawal-reason enum mismatch and add a contract test that fails CI when any app enum/constant diverges from the backend (reasons, lock types, statuses). *(Done: backend is canonical; the app now sends `MEDICAL/FAMILY/JOB_LOSS/EDUCATION/OTHER` (no natural-disaster code exists: it maps to Other). `tests/test_contract.py` also checks endpoint paths and the JSON keys each Dart model reads, and was mutation-checked.)*
- [ ] **P0 · M — DEF-27** Emergency-contact approval surface: signed, expiring short link in the SMS → hosted page (in `web/`) where the contact sees who/what/how much, enters the OTP, and approves or rejects; no login required; heavy rate limiting; mobile-friendly; works without installing the app. *(Backend done and tested: HMAC-signed link (`{PUBLIC_WEB_URL}/approve/<token>`), 48 h TTL, contact can request a new code themselves, minimal public summary. Hosted page `web/app/approve/[token]` builds and lints (no-store, no-referrer, noindex headers) but is **not yet exercised in a browser**. Still to do for Phase 3: a branded SMS sender / DLT template.)*
- [ ] **P0 · S — DEF-07** Flutter: parse `{"error":{"code","message","details"}}` (and 422 `details.errors`); central `code → user-facing message` map; show `request_id` on unexpected errors for support. *(Written (`api_client.dart`, `api_error_messages.dart`, Dart unit tests), **not yet compiled or run**.)*
- [ ] **P0 · S — DEF-08** Flutter: single-flight token refresh (one in-flight refresh shared by all waiters); on the server, treat a refresh token re-used within a short grace window (seconds) as benign retry, only revoke the chain on later reuse. *(Server grace window (10 s, only for *rotated* tokens, never after logout) done and tested; Flutter single-flight refresh written, **not yet compiled or run**.)*
- [ ] **P0 · M — DEF-01** Deposit contract: define one canonical flow (see Phase 4). Until a real PSP exists, add a clearly-gated `sandbox` provider whose *server-side* "complete payment" step is triggered by the app through an authenticated endpoint (never by a client-computed signature), and disable it in production. *(Server done and tested: `POST /payments/orders/{id}/sandbox-complete` (off unless `PAYMENT_SANDBOX_ENABLED`, refused in production, own orders only). The app's deposit flow now uses it with a reused idempotency key; **not yet compiled or run**.)*
- [x] **P1 · S — DEF-22/24/25** Make signature comparison byte-safe (401, not 500); map duplicate-email to 409; real readiness probe returning 503. *(Done.)*
- [ ] **P1 · M** Add request-body size limits, strict `Idempotency-Key` format validation, and require it on all money-moving POSTs (`create-order`, `/goals/{id}/withdraw`, `/withdrawals`, `/withdrawals/{id}/complete`). The app must generate and persist a key per user action and reuse it on retry. *(Backend done (64 KB limit, strict key format, key required on all four endpoints). The app generates a key per user action and reuses it across retries *within the screen*; it does not survive an app restart (not yet compiled or run).)*
- [x] **P1 · M** Contract tests: generate a Dart client (or hand-written models) from `/openapi.json` and fail CI on drift between `api_models.dart` and the schemas. *(Done as hand-written-model drift tests rather than a generated client.)*
- [x] **P1 · M** Write an end-to-end smoke script (`scripts/e2e_smoke.py`) that exercises the whole happy path against a running stack; run it post-deploy in every environment. *(Done: `scripts/e2e_smoke.py`, `make smoke`, run in CI (the CI run itself is not yet verified on GitHub).)*

### Phase 3 — Finish the product (features in the vision and requirements)
**Goal:** every feature promised to users in v1.0 works end to end — backend, app UI, tests.
**Exit criteria:** every v1.0 row in `docs/requirements.md` status table is ✅ in backend *and* app.

**3A. Savings automation (headline feature, currently 0 % built)** — *P0 · XL*
- [x] Data model: `auto_save_plans` (user, goal, amount, frequency WEEKLY/MONTHLY, day-of-week/month, next_run_at, status, payment_method/mandate ref, failure_count), `auto_save_runs` (plan, scheduled_for, status, transaction/payment ref, failure_reason). Migration + repository + service + API (`POST/GET/PATCH/DELETE /auto-save`). *(Done (no `payment_method` column: simulated money has no mandate; that arrives with Phase 4).)*
- [x] Execution: a worker that, on schedule, creates a deposit through the same idempotent ledger path (idempotency key `autosave:{plan}:{scheduled_for}`); handles missed runs, retries with backoff, pauses a plan after N failures and notifies the user, skips if goal not ACTIVE. *(Done: idempotent key per occurrence, MISSED after 24 h, backoff 5/30/120 min, pause after 3 failures with notification, skips non-ACTIVE goals; `test_auto_save.py`.)*
- [ ] Funding source: with real money this is a **mandate/standing instruction** (UPI AutoPay / e-mandate via PSP, RBI e-mandate rules apply — see Phase 4). In simulated mode, deposit from the simulated balance. *(Simulated mode done (deposits straight into the ledger); the real mandate is Phase 4.)*
- [ ] App: create/edit/pause plan on goal detail; upcoming-run preview; failure surfaces. *(`AutoSaveCard` on goal detail (create / pause / resume / cancel, schedule shown) written, **not yet compiled or run**; no amount editing in the app yet.)*

**3B. Background jobs platform** — *P0 · L*
- [x] Choose a runner (ARQ/Celery/RQ + Redis, or a cron-invoked CLI) with **leader lock/idempotent jobs** so multiple API replicas don't double-run. *(Done: `python -m app.jobs worker` (compose `worker` service), Redis `SET NX EX` lock per job with the due-check repeated after locking, so replicas cannot double-run.)*
- [x] Jobs: withdrawal auto-completion at `cooldown_ends_at`; auto-save runs; deposit/weekly/monthly reminders; goal-deadline reminders; streak-at-risk warning; expire stale `payment_orders`; reconciliation (Phase 4); purge expired OTP/refresh tokens; daily DB/ledger invariant check (Σ transactions = goal.saved_amount). *(Done: 9 jobs (withdrawal completion, auto-save, payment-order expiry, ledger invariant, token purge, account purge, weekly deposit reminder, 7/3/1-day deadline reminders, streak warning). Reconciliation is Phase 4; only a *weekly* deposit reminder exists (no monthly).)*
- [x] Job observability: metrics, dead-letter handling, alert on lag. *(Done: `job_runs` audit/dead-letter table, `GET /admin/jobs` with an `is_late` flag, `python -m app.jobs health` (non-zero exit when late). Metrics export is Phase 6.)*

**3C. Goal lifecycle**
- [x] **P0 · M — DEF-12** Goal completed → release flow: when `saved ≥ target`, user may withdraw the full balance without the emergency workflow (with a short confirmation delay if D2 = locked vaults), and the goal moves to a terminal `RELEASED`/`CLOSED` state. *(Done, tested for EASY/MEDIUM/HARD, idempotent. No confirmation delay (decision D2); app has a `ReleaseBanner` (unverified).)*
- [x] **P1 · M — DEF-13** Milestone engine: persist `goal_milestones` (25/50/75/100), fire once, create notification + app celebration state. *(Backend done and tested. No in-app celebration state yet.)*
- [ ] **P1 · M — DEF-28/29** Goal management UI (edit, pause/resume, archive, delete-when-empty) and lock-rule copy sourced from the server so UI text can never disagree with enforcement; legal review of the wording. *(`GET /meta/lock-rules` serves copy built from the enforced settings (draft wording, legal review pending). The app's own lock text has not been switched over.)*
- [ ] **P1 · S — DEF-14** App: goal list with Active/Completed/Paused/Archived tabs, infinite scroll, empty states. *(Backend: `GET /goals/counts`. App tabs and infinite scroll not built.)*
- [ ] **P1 · M** Goal images/icons: object-storage upload (pre-signed URLs), size/type validation, CDN; or ship a fixed icon set for v1 and drop `goal_image` URLs from the API. *(Not started; decision pending (fixed icon set vs uploads).)*
- [x] **P2 · S — DEF-23** Timezone-correct deadline logic; deadline reminders; "off-track" status when `monthly_target` is behind. *(Done server-side: `days_left` and `off_track` on every goal response (user's timezone, 10 % tolerance) and deadline reminders. The app reads `days_left`; there is no off-track badge yet.)*

**3D. Streaks, calendar, achievements, notifications**
- [x] **P1 · S — DEF-11** Effective streak computed on read (`last_saved_date` vs today); weekly/monthly streak variants per requirements §10. *(Done: effective streak on read, plus weekly and monthly streaks and an `at_risk` flag.)*
- [ ] **P1 · M** Savings calendar endpoint (`GET /calendar?from=&to=` → days with deposit totals) + app heat-map view. *(Endpoint `GET /calendar` done and tested; the app heat-map is not built.)*
- [ ] **P1 · M** Achievements: seed migration for the catalogue (`FIRST_DEPOSIT`, ₹1,000/₹10,000/₹1 lakh, 7/30-day streak, first goal completed); add missing metrics (`ONE_YEAR_ON_SAVEUP`, first-deposit); admin CRUD; app gallery screen with locked/unlocked states and unlock toast. *(Seed migration (8 achievements), `DEPOSIT_COUNT` and `ACCOUNT_AGE_DAYS` metrics and admin CRUD done and tested; the app gallery screen is not built.)*
- [ ] **P1 · L** Notifications UI: inbox screen (list, unread badge, mark read/all), wired to the dashboard bell. *(Inbox screen written and the dashboard bell wired, **not yet compiled or run**; the bell's unread dot is still static.)*
- [ ] **P1 · L** Push notifications: FCM (device token registration endpoint + table `devices`, topic/user targeting), replace `MockPushProvider`, per-type user preferences, quiet hours, deep links into screens. *(Done: `devices` table and registration endpoints, per-type preferences, quiet hours, deep links on notifications, pushes routed to device tokens. **Not done:** the FCM transport itself (needs a Firebase project and credentials); `MockPushProvider` remains.)*
- [x] **P2 · M** Transaction history: date-range and status filters (requirements §17), failed-payment and refund rows visible, export (CSV/PDF statement). *(Backend done: date-range and status filters, CSV statement (formula-injection safe, dates in the user's timezone). No PDF; failed payments are payment orders, not transactions, so they do not appear; no app UI yet.)*

**3E. Profile, settings, account**
- [ ] **P1 · M** Profile editing in-app (name, email, DOB with age gate), profile-picture upload. *(Not started in the app (the API already supports it); no profile pictures.)*
- [ ] **P1 · M** Settings screen: notification preferences (needs `user_settings` table + `PUT /settings`), theme (the app is dark-only today), language, **PIN lock / biometric lock** (local, `local_auth` + secure storage; re-lock on background), change phone number (re-verify both numbers), logout-all-devices. *(Settings API (timezone, language, theme, notification toggles, quiet hours), change-phone (both numbers verified) and logout-all done and tested. App screen covers timezone, toggles, devices and deletion (unverified); theme, language, PIN/biometric lock and change-phone UI are not built.)*
- [ ] **P0 · M** **Delete account** (Google Play requires in-app *and* web-accessible deletion): soft-delete + anonymise PII, block if balance > 0 or open withdrawal, retain ledger rows required by law, confirmation + cool-off. *(Backend done and tested: OTP-confirmed, blocked while money or an open withdrawal exists, 7-day cool-off then anonymise (ledger kept). In-app flow written (unverified). **Web-accessible deletion page not built** (required by Google Play).)*
- [ ] **P1 · M** Device/session management: `devices` table, list/revoke sessions, new-device login notification (requirements §3, §22). *(Backend done and tested: devices table, session list/revoke, new-device alert by notification and SMS. App sessions list is in the settings screen (unverified).)*

**3F. Deferred / cut candidates (decide D6)**
- [ ] **P2 · XL** Challenges (model, join/progress/rewards), XP and levels, goal/achievement sharing (share cards), referral program (needs fraud controls — remove placeholder card until then), friends & leaderboards (privacy review first).

### Phase 4 — Real money (only if D1 = real money; otherwise skip to Phase 5 and ship simulated)
**Goal:** safely accept, hold, and pay out real funds under a lawful structure.
**Exit criteria:** counsel signs off on the structure; PSP in live mode with reconciliation matching to the paisa for 14 consecutive days in staging/live-small.

- [ ] **P0 · XL — D4** Regulatory structure: decide holder-of-funds model, obtain/confirm required licences or partner agreements, T&Cs for locked savings, grievance officer, nodal/escrow account if applicable. *Start this on day 1 — it has the longest lead time.* *(Not done: needs counsel and partners, not code. `docs/real_money_checklist.md` lists what must be decided and built, and the API refuses `MONEY_MODE=real` until then.)*
- [ ] **P0 · L — DEF-01/02** Payment-gateway integration (e.g. Razorpay): real `PaymentProvider` implementing create-order, **server-side payment status fetch**, gateway-specific signature verification, webhook handling (event types: captured/failed/refunded, retries, ordering), amount/currency/order-id cross-checks, replay protection (event id dedupe), IP allow-list. Remove the client-asserted `SUCCESS`. *(No real gateway adapter (needs credentials and gateway test mode; I will not ship an unexercised money path). Done for the simulated provider: server-completed sandbox payments, legacy client callback disabled, provider event-id replay protection, amount/currency cross-check.)*
- [x] **P0 · L — DEF-05** Money-safety net: auto-refund (or credit to a suspense balance) when a captured payment cannot be credited; order expiry; **daily reconciliation** between PSP settlement reports, `payment_orders`, and `transactions` with an exceptions queue and alerting. *(Done against the mock provider: captured-but-uncreditable payments go to NEEDS_REFUND, are parked in suspense and refunded by a job (retried on provider failure); late captures on expired orders are credited; daily reconciliation with an exception queue and admin resolve-with-note (tests drive it with fake provider reports). Fetching a real gateway's settlement report is not built.)*
- [ ] **P0 · XL — DEF-06** Payouts: beneficiary (bank account/UPI) management with penny-drop or name-match verification; payout provider integration (e.g. RazorpayX/bank API); payout state machine (`INITIATED → PROCESSING → PAID/FAILED/REVERSED`) tied to the ledger (hold on request, debit on success, release on failure); payout idempotency; limits. *(Not built. Withdrawals move numbers only, which is accurate in practice mode.)*
- [ ] **P0 · XL — DEF-17** KYC/AML: provider integration (Aadhaar/PAN/CKYC as required), document handling and encryption, tiered limits per KYC status, sanction/PEP screening where required, suspicious-activity monitoring and reporting workflow, record retention. *(Only tiered deposit limits (`LimitService`, placeholder numbers). No KYC provider, no age gate, no AML or reporting.)*
- [ ] **P0 · L** Double-entry ledger upgrade: add an internal accounts model (user liabilities, PSP receivable, suspense, fees) so every rupee is balanced; immutable journal; period close. *(Done: accounts, append-only journal (ORM guard), balanced posting for deposit / withdrawal / release / refund / suspense, integrity job (books balance and equal goal balances), idempotent backfill. **Period close is not built**, so this stays open.)*
- [ ] **P1 · M** Fees, taxes (GST on fees), and statements/receipts; refund and dispute (chargeback) handling runbook. *(Not built (no fees are charged).)*
- [ ] **P1 · M** Auto-debit mandates (UPI AutoPay / e-mandate) for Phase 3A with pre-debit notification and mandate management UI. *(Not built; auto-save deposits straight into the ledger.)*
- [ ] **P1 · M** Fraud controls: velocity limits, device binding, new-contact + immediate-withdrawal flags, manual review queue in admin. *(Done: withdrawal velocity limit, new-contact-then-withdraw review flag that holds the money, admin review queue (clear / block). **Device binding is not built.**)*

**Taken because D1 was not stated: the simulated-money branch.** Done: server-authoritative sandbox provider; `MONEY_MODE` setting (`real` is refused at startup); `GET /meta/app-config`; "Practice mode: not real money" banner on the app's dashboard and every screen using the shared header (unverified), notice on the website landing page and the contact approval page (built). **Not done:** App Store / Play listing text (manual), and age/store-policy review.

**If D1 = simulated money:** instead ship a `sandbox` provider that is *server-authoritative* (no client-computed signatures), badge every amount "Practice mode — not real money" in the app, store listing, and website, and make sure Play/App Store listings do not imply real financial services. Revisit this phase before enabling real funds.

### Phase 5 — Security, privacy, and compliance hardening
**Exit criteria:** independent penetration test with no open High/Critical findings; privacy policy and data-handling documented and implemented.

- [x] **P0 · M — DEF-10** Rate limiting & abuse controls: global middleware (per-IP, per-user, per-route), stricter limits on OTP send/verify/approve/payments; SMS-pumping protection (country allow-list, per-number/IP/device caps, daily SMS budget cut-off + alert); CAPTCHA/attestation on OTP request (Play Integrity API). *(Global per-IP / per-user / sensitive-route limits, SMS country allow-list, per-IP and daily SMS budget with a critical log line. CAPTCHA / Play Integrity not built; no alert delivery until Phase 6.)*
- [ ] **P0 · M** Transport & headers: HTTPS-only (HSTS at the proxy), strict CORS, security headers, request-size/time limits, trusted-proxy handling so client IPs are real. *(Security headers, HSTS, trusted-proxy handling done; body limit existed. Still to do: HTTPS at the proxy, request timeouts.)*
- [ ] **P0 · M** Secrets management (cloud secret manager, no secrets in env files/images), JWT key rotation (`kid`, consider RS256/EdDSA), separate signing keys per purpose. *(`kid` rotation, `/run/secrets` support, separate keys. Cloud secret manager needs Phase 6; still HS256.)*
- [ ] **P0 · M** Admin hardening: admin accounts cannot be created via the public OTP flow — add an out-of-band bootstrap (CLI/migration), mandatory 2FA/IP allow-list for admin, audit log table for every admin action (who/what/when/before/after), four-eyes approval for admin withdrawal overrides and KYC changes. *(CLI bootstrap, TOTP, IP allow-list, audit log, four-eyes done. There is no admin UI for the new flow yet.)*
- [ ] **P1 · M** Data protection: encrypt sensitive columns (KYC docs, PAN, bank refs) with envelope encryption; TLS to DB/Redis; field-level masking in logs; **stop logging OTPs and full phone numbers** (the mock SMS provider logs both — make sure the real one never does). *(OTPs, phone numbers and approval tokens redacted in app logs. Column encryption and TLS to DB/Redis not done.)*
- [ ] **P1 · L** India DPDP Act 2023 readiness (verify current rules with counsel): consent capture and records, notice, purpose limitation, data-subject requests (access/erasure/correction), retention schedule, breach-notification procedure, data-processor agreements (SMS, PSP, KYC, cloud, analytics). *(Only data export (`GET /account/export`); erasure existed. Consent records, notices, retention need counsel.)*
- [ ] **P1 · M** App security: certificate pinning (with rotation plan), root/jailbreak and emulator detection (risk-based), `FLAG_SECURE` on sensitive screens, obfuscation (`--obfuscate`, R8), disable backups of secure data (`allowBackup=false`), biometric/PIN gate. *(`allowBackup=false` only (not yet built into an APK). Pinning, root detection, FLAG_SECURE, obfuscation, biometric not done.)*
- [ ] **P1 · M** Threat model (STRIDE) for auth, payments, withdrawals, admin; abuse-case tests added to the suite (self-approval, replay, IDOR on every `{id}` route, mass assignment). *(`docs/threat_model.md` and first abuse tests; not every `{id}` route is covered.)*
- [ ] **P1 · L** External penetration test + remediation; dependency/SBOM scanning in CI; secret scanning. *(SBOMs added to CI. Pen test and secret scanning not done.)*
- [ ] **P2 · M** Fraud/anomaly detection hooks (impossible travel, SIM-swap signals, rapid contact changes).

### Phase 6 — Infrastructure, operations, observability
**Exit criteria:** a fresh environment can be built from code; a restore drill has succeeded; on-call can see and be paged on every critical failure.

- [ ] **P0 · L** Cloud environment (staging + production) via IaC (Terraform/Pulumi): containers on managed runtime (ECS/Cloud Run/Fly/K8s), managed MySQL 8 (multi-AZ, automated backups, **point-in-time recovery**), managed Redis (persistence/HA as OTP/rate-limit depend on it), object storage, CDN, private networking, WAF.
- [ ] **P0 · M** CD pipeline: build once → deploy staging → run e2e smoke → manual approval → production; zero-downtime deploys; **backward-compatible migrations** (expand/contract) and a documented rollback path; migrations run as a release step, not on app start.
- [ ] **P0 · M** Observability: structured JSON logs with `request_id` (already generated) shipped to a log store; metrics (RED + business: signups, deposits, failures, payout lag); tracing; Sentry (API + Flutter + web); uptime checks on `/health/ready`; synthetic e2e every 5 min.
- [ ] **P0 · M** Alerting & on-call: alerts for 5xx rate, p95 latency, DB connections/replication lag, Redis down, queue lag, webhook failures, reconciliation mismatches, unusual SMS volume; paging policy; status page.
- [ ] **P0 · M** Backups & DR: daily encrypted backups + PITR; **quarterly restore drill**; defined RPO/RTO; ledger-invariant check after restore.
- [ ] **P1 · M** Performance: load test (k6/Locust) for deposit/withdraw concurrency on a *single hot goal* and for login bursts; DB index review (`transactions(user_id, created_at)`, `notifications(user_id, is_read)`, `withdrawal_requests(status, cooldown_ends_at)`); connection-pool sizing; pagination on all lists.
- [ ] **P1 · S** Runbooks: deploy, rollback, DB failover, secret rotation, "payment stuck", "payout failed", "SMS provider down" (+ fallback provider), incident template, post-mortem template.
- [ ] **P1 · S** Cost controls: budgets/alerts for SMS, cloud, PSP/KYC per-call fees.
- [ ] **P2 · M** Multi-provider failover for SMS; read replica for reporting; data warehouse export for analytics.

### Phase 7 — Android app: production readiness
**Exit criteria:** a signed release AAB installs from an internal track, passes the full manual regression, and crash-free sessions ≥ 99.5 % in beta.

- [ ] **P0 · S — DEF-16** Release config: real `applicationId` and app label ("SaveUp"), release signing with a keystore held in CI secrets + **Play App Signing**, add `INTERNET` (and `POST_NOTIFICATIONS` for Android 13+) to the main manifest, set `android:allowBackup="false"`, enable R8/ProGuard, set `minSdk`/`targetSdk` to current Play requirements, version scheme (`versionName`/`versionCode` from CI).
- [ ] **P0 · S** Environments: replace the hard-coded base URL with `--dart-define`/flavors (`dev`, `staging`, `prod`); production must be HTTPS; remove debug OTP banner from release builds (`kReleaseMode` guard in addition to the server flag).
- [ ] **P0 · M** Branding: launcher icon (adaptive), splash, store graphics, app name, permissions rationale.
- [ ] **P1 · M** Resilience: request timeouts and retry policy, offline/slow-network states, optimistic UI with idempotency keys, empty/error states on every screen, pull-to-refresh, skeleton loaders.
- [ ] **P1 · M** Quality: unit tests (models, repositories, formatters — money formatting from `Decimal` strings, never `double`), widget tests for each screen, integration tests against a staging API, golden tests for key cards. *Note: all money fields (`totalSaved`, `targetAmount`, `savedAmount`, transaction amounts…) are parsed as `double` in `api_models.dart`; switch to integer paise or a decimal type to avoid rounding drift in the UI.*
- [ ] **P1 · M** Accessibility & localisation: semantic labels, large-font layouts, contrast check (the UI uses very low-opacity white text for secondary content), screen-reader pass, externalise strings (English now, Hindi next).
- [ ] **P1 · M** Telemetry: Crashlytics/Sentry, privacy-respecting analytics (funnels: signup → first goal → first deposit → day-7 retention), remote config/feature flags, **force-update** mechanism (min supported version from the API).
- [ ] **P1 · M** Navigation: deep links (notifications → goal detail), auth guard in the router (currently only splash decides), back-stack correctness.
- [ ] **P2 · S** Reduce APK size, startup time profiling, `flutter build appbundle --obfuscate --split-debug-info`.

### Phase 8 — Web presence and admin panel
**Exit criteria:** every URL required by the store listing and by regulation exists and is accurate.

- [ ] **P0 · M** Public site: fix the dead `/login` link (or remove it); real "Get it on Google Play" CTA; remove "Watch Demo" until a demo exists; align copy with D1/D2 (the page currently advertises "Locked Savings" and "Emergency Access").
- [ ] **P0 · M** Legal & support pages: Privacy Policy, Terms of Service, Refund/Grievance policy, Contact/Support, **account-deletion request page** (Play requirement), security disclosure (`security.txt`).
- [ ] **P1 · L** Admin web panel (RBAC, 2FA, audit-logged): users & KYC queue, goal view, transaction search, withdrawal review/override, payment & payout exceptions, achievement/notification management, reports (the API for users/KYC/transactions/withdrawals/dashboard exists; goals/reports/analytics/support-tickets from requirements §23 do not).
- [ ] **P1 · M** Support tooling: help-center articles (how locks work, what happens if my emergency contact is unreachable), in-app "Contact support" with `request_id`, ticket system integration.
- [ ] **P2 · M** SEO/analytics for the marketing site; web app for users (optional — `web/` already contains shadcn/TanStack Query/axios dependencies that are unused today).

### Phase 9 — QA, beta, and store release
**Exit criteria (Go/No-Go checklist, §4) all green.**

- [ ] **P0 · L** Test plan & matrix: functional regression per requirement, devices (low-end Android, Android 8→current), networks (2G/3G, flaky), locales, time zones, interrupted flows (kill app mid-payment/mid-withdrawal), clock skew.
- [ ] **P0 · M** Financial correctness tests: property-based tests on the ledger (random interleavings of deposit/withdraw/refund never break invariants), nightly invariant job in staging, penny-rounding and boundary cases (`Numeric(12,2)` tops out at 9,999,999,999.99 — decide per-goal and per-user caps explicitly, well below that).
- [ ] **P0 · M** Store compliance: Play Console listing, Data Safety form (must match what the app/SDKs actually collect), content rating, financial-services declaration, privacy-policy URL, target-audience, permissions declarations. New developer accounts may be required to run a closed test with a minimum number of testers for a minimum period before production — **verify current Play policy** and schedule it.
- [ ] **P0 · L** Closed beta (internal → closed → open) with real devices, feedback channel, crash/ANR triage, daily metrics review; fix-forward until crash-free ≥ 99.5 % and no open Sev-1/2.
- [ ] **P1 · M** Legal review of all in-app copy for locks, fees, and refunds; customer-support readiness (macros, escalation, SLA).
- [ ] **P1 · S** Marketing/launch assets, waitlist migration, support inbox.

### Phase 10 — Launch and operate
- [ ] **P0 · S** Staged rollout (1 % → 5 % → 20 % → 100 %) with automatic halt on crash/ANR/error-rate/payment-failure thresholds.
- [ ] **P0 · S** Launch-week war-room: dashboards (signups, OTP success, deposit success, payout lag, errors), on-call rota, daily reconciliation sign-off.
- [ ] **P1 · S** Post-launch review at day 7/30: retention, funnel drop-offs, support themes, cost per user (SMS/PSP/KYC).
- [ ] **P2 · XL** Roadmap after launch: auto-save v2 (smart amounts/round-ups), challenges & levels, goal sharing, referrals (with fraud controls), friends/leaderboards, family/group goals, iOS, Hindi + regional languages, premium tier.

---

## 4. Go / No-Go checklist for public launch

**Money & correctness**
- [ ] End-to-end happy path and all failure paths verified against the real stack (deposit success/fail/duplicate webhook, payment captured-but-not-credited, payout success/fail, emergency flow, goal completion release, auto-save run).
- [ ] Ledger invariant job green for ≥ 14 days in staging/live-small; reconciliation matches PSP/bank reports exactly.
- [ ] DEF-01 … DEF-12 and DEF-26 … DEF-29 closed with regression tests.

**Security & compliance**
- [ ] No placeholder secrets; production config validation passes; `OTP_DEBUG_EXPOSE=false`; debug OTP UI absent from release builds.
- [ ] Pen-test High/Critical = 0 open; admin access is 2FA + audited; rate limits and SMS-budget kill-switch in place.
- [ ] Legal structure (D4) and KYC/AML controls signed off (if real money); privacy policy, ToS, grievance mechanism, account deletion live.

**Operations**
- [ ] Staging mirrors production; deploy + rollback rehearsed; restore drill passed; alerts routed to a real on-call; status page live.
- [ ] Load test passed at ≥ 3× expected launch traffic.

**Product & store**
- [ ] Every v1.0 feature in `docs/requirements.md` is ✅ or explicitly cut and removed from UI/marketing (no dead buttons, no fake banks, no phantom ₹250 referral).
- [ ] Signed AAB from CI, Play listing + Data Safety approved, closed-test requirements satisfied.
- [ ] Crash-free sessions ≥ 99.5 % and no Sev-1/2 bugs in beta for 7 consecutive days.

---

## 5. Suggested critical path

```
D1–D4 decisions ─┬─► Phase 1 (run + CI) ─► Phase 2 (core fixes) ─► Phase 3 (features, auto-save, jobs)
                 │                                         │
                 │                                         └─► Phase 7 (app release readiness) ─┐
                 ├─► Phase 6 (infra, observability) ───────────────────────────────────────────►├─► Phase 9 (QA/beta) ─► Phase 10 (launch)
                 ├─► Phase 5 (security/privacy) ───────────────────────────────────────────────►┤
                 ├─► Phase 8 (web, legal pages) ───────────────────────────────────────────────►┘
                 └─► Phase 4 (real money + compliance)  — longest lead time; start in parallel, gates a real-money launch
```

**Rough sequencing for one full-time engineer** (excluding Phase 4 and external waiting time):
Phases 1–2 ≈ 3–4 weeks; Phase 3 ≈ 8–10 weeks (auto-save + jobs are ~40 % of it); Phases 5–8 ≈ 6–8 weeks in
parallel with Phase 3; Phase 9 ≈ 4+ weeks including the closed test. A realistic *simulated-money* public beta
is therefore ≈ 3–4 months out; a *real-money* launch is gated by Phase 4 and regulation, typically 6–12 months.
These are estimates, not commitments; re-baseline after Phase 1 when the real state of the test suite is known.

---

## 6. Maintaining this file

- Keep IDs stable (`DEF-xx`, decisions `Dx`); strike items by ticking the box, not deleting them.
- When a defect is fixed, add the regression-test name next to it.
- Re-run the audit after Phase 2 and Phase 6 and append new findings to §2.3.
- Keep `docs/requirements.md` (status table) and this file consistent: that table is the per-feature view, this file is the per-phase view.
