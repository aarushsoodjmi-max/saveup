# SaveUp threat model (Phase 5, STRIDE)

Scope: auth, payments (simulated), withdrawals, admin. Not a substitute for a penetration test.

| Area | Threat | Control | Test | Residual risk |
|---|---|---|---|---|
| Auth | SMS pumping with rotating numbers | per-IP cap, country allow-list, daily budget | `test_security_hardening.py` | Distributed sources; no device attestation yet |
| Auth | OTP guessing | hashed OTP, attempt and hourly limits | `test_auth.py` | SIM swap |
| Auth | Stolen refresh token | rotation with reuse detection | `test_auth.py` | 10 s retry grace window |
| Auth | Signing key leak | `kid` rotation, `/run/secrets` | rotation test | No cloud secret manager yet |
| Payments | Forged or replayed confirmation | signed webhook, event-id dedupe | `test_payments_webhook.py` | No real gateway |
| Withdrawals | Self-approval, code brute force | verified contact, lockout, cooldown | `test_emergency_*.py` | Colluding contact |
| All | Access to another user's records (IDOR) | owner checks in services | goal IDOR test, plus per-feature tests | Not every `{id}` route has its own abuse test |
| All | Mass assignment | explicit request schemas | role/KYC test | |
| Admin | Stolen admin session | TOTP, IP allow-list | MFA tests | TOTP is phishable |
| Admin | Rogue admin | four-eyes on KYC and withdrawal override, append-only audit log | four-eyes, audit tests | Append-only is enforced by the ORM, not the database |
| Privacy | Codes, numbers, tokens in logs | redaction | log test | Proxy and uvicorn access logs still record approval URLs |
| Transport | Spoofed client IP | `X-Forwarded-For` only from `TRUSTED_PROXIES` | proxy test | Misconfiguration |

## Admin operations

```
python -m app.admin_cli create-admin +919876543210 --name "Name"
python -m app.admin_cli enroll-totp +919876543210      # add the printed URI to an authenticator
POST /api/v1/admin/mfa/verify {"code": "123456"}       # valid 15 minutes for that token
GET  /api/v1/admin/approvals                            # a second admin approves or rejects
GET  /api/v1/admin/audit-log
```

Production needs **two** enrolled admins, or four-eyes actions cannot complete.
