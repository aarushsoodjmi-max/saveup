import os
from functools import lru_cache

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

# Values shipped in the repo or in .env.example. Production must never run with them.
PLACEHOLDER_SECRETS = {
    "CHANGE_ME_IN_PRODUCTION_super_secret_key",
    "CHANGE_ME_OTP_PEPPER",
    "CHANGE_ME_PAYMENT_WEBHOOK_SECRET",
    "CHANGE_ME_APPROVAL_LINK_SECRET",
    "CHANGE_ME_ADMIN_MFA_KEY",
}
WEAK_DB_PASSWORDS = {"", "password", "root", "saveup", "sample_password", "saveup_dev_password"}
MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    # --- App ---
    app_name: str = "SaveUp API"
    app_version: str = "1.0.0"
    environment: str = "development"  # development | testing | production
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    # --- Database ---
    database_url: str
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # --- Redis ---
    redis_url: str

    # --- JWT ---
    jwt_secret_key: str = "CHANGE_ME_IN_PRODUCTION_super_secret_key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    # Key rotation: new tokens carry ``jwt_key_id``; retired keys listed as
    # "kid:secret,kid:secret" still verify until their tokens expire.
    jwt_key_id: str = "k1"
    jwt_previous_keys: str = ""

    # --- OTP ---
    otp_length: int = 6
    otp_expire_seconds: int = 300  # 5 minutes
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 60
    otp_hash_secret: str = "CHANGE_ME_OTP_PEPPER"
    # Only relevant outside production: echoes the generated OTP back in
    # the send-otp response so the API can be exercised without a real
    # SMS provider.
    otp_debug_expose: bool = False

    # --- Emergency withdrawals (DEF-03 / DEF-04 / DEF-27) ---
    # Max times the owner can re-send the approval code for one request.
    withdrawal_otp_max_resends: int = 3
    withdrawal_otp_resend_cooldown_seconds: int = 60
    # Wrong codes across *all* codes issued for one request before it locks.
    withdrawal_otp_max_total_failures: int = 5
    # Per-IP and per-request throttles on the public approve/reject endpoints.
    approval_attempts_per_request_per_hour: int = 20
    approval_attempts_per_ip_per_hour: int = 60
    # Signed link texted to the emergency contact, and how long it works.
    approval_link_secret: str = "CHANGE_ME_APPROVAL_LINK_SECRET"
    approval_link_ttl_hours: int = 48
    public_web_url: str = "http://localhost:3000"
    # A contact can only be used this long after it was added.
    emergency_contact_activation_hours: float = 24
    emergency_contact_max_per_user: int = 5
    # Cooling-off periods for emergency withdrawals.
    medium_lock_cooldown_hours: float = 24
    hard_lock_cooldown_hours: float = 72

    # --- Auto-save ---
    auto_save_run_hour_local: int = 9
    auto_save_max_failures: int = 3
    auto_save_retry_minutes: str = "5,30,120"  # backoff between attempts
    # A run more than this late is recorded as MISSED rather than deposited.
    auto_save_missed_grace_hours: int = 24
    auto_save_max_plans_per_user: int = 10

    # --- Account deletion ---
    account_deletion_cooloff_days: int = 7

    # --- Background jobs ---
    job_lock_ttl_seconds: int = 600

    # --- Refresh tokens ---
    # A just-rotated token presented again within this window is treated
    # as a client retry (e.g. parallel requests), not as theft.
    refresh_reuse_grace_seconds: int = 10

    # --- Request hygiene ---
    max_request_body_bytes: int = 65536

    # --- Rate limiting (Redis token counters) ---
    rate_limit_otp_per_hour: int = 5
    rate_limit_login_per_hour: int = 10
    # Global middleware (DEF-10).
    rate_limit_enabled: bool = True
    rate_limit_ip_per_minute: int = 300
    rate_limit_user_per_minute: int = 120
    rate_limit_sensitive_per_minute: int = 30  # per IP, per sensitive route group

    # --- SMS pumping protection ---
    sms_allowed_country_codes: str = ""  # e.g. "+91"; production defaults to +91
    sms_otp_per_ip_per_hour: int = 20
    sms_daily_budget: int = 2000

    # --- Transport ---
    # CIDRs of reverse proxies whose X-Forwarded-For is believed.
    trusted_proxies: str = ""

    # --- Admin hardening (both are forced on in production) ---
    admin_mfa_required: bool = False
    admin_mfa_key: str = "CHANGE_ME_ADMIN_MFA_KEY"
    admin_mfa_session_minutes: int = 15
    admin_four_eyes_required: bool = False
    admin_approval_ttl_hours: int = 24
    admin_ip_allowlist: str = ""  # CIDRs; empty allows any address

    # --- Ledger retry (transient MySQL write-conflict recovery) ---
    # Applies to retryable DBAPI errors surfaced during a row-locked
    # ledger operation -- e.g. MySQL 1020 ("Record has changed since
    # last read"), 1213 (deadlock), 1205 (lock wait timeout). The whole
    # locked operation (re-acquire lock, re-check idempotency, re-apply)
    # is retried, never just the failing statement.
    ledger_retry_max_attempts: int = 3
    ledger_retry_base_backoff_seconds: float = 0.05

    # --- Money mode (decision D1) ---
    # "simulated": a savings *tracker*; balances are not real money and every
    # surface says so. "real" would need a licensed structure, a payment
    # gateway, payouts and KYC that this codebase does not have yet, so the
    # API refuses to start in that mode rather than pretend.
    money_mode: str = "simulated"
    practice_mode_label: str = "Practice mode: not real money"

    # --- Limits by KYC tier (INR). Generous in simulated mode; set for real. ---
    limit_single_deposit_pending: int = 25_000
    limit_single_deposit_verified: int = 200_000
    limit_monthly_deposit_pending: int = 50_000
    limit_monthly_deposit_verified: int = 1_000_000

    # --- Fraud controls ---
    withdrawal_requests_per_day: int = 3
    # A request using a contact that only just became usable is held for review.
    new_contact_review_hours: int = 72

    # --- Payments hardening ---
    # The legacy client-asserted callback. Off: the server decides (DEF-02).
    payment_legacy_verify_enabled: bool = False

    # --- Mock payment provider ---
    payment_webhook_secret: str = "CHANGE_ME_PAYMENT_WEBHOOK_SECRET"
    # Lets the signed-in app ask the *server* to complete a mock payment
    # (POST /payments/orders/{id}/sandbox-complete). Refused in production.
    payment_sandbox_enabled: bool = False

    # --- CORS ---
    cors_origins: str = "http://localhost:3000,http://localhost:8080"

    # --- Pagination ---
    default_page_size: int = 20
    max_page_size: int = 100

    # --- Logging ---
    log_level: str = "INFO"

    # Files in /run/secrets (Docker / Kubernetes secret mounts) are read as
    # settings, so secrets need not live in env files or images.
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", secrets_dir="/run/secrets" if os.path.isdir("/run/secrets") else None
    )

    @field_validator("environment")
    @classmethod
    def _normalize_environment(cls, value: str) -> str:
        return value.strip().lower()

    @model_validator(mode="after")
    def _money_mode_is_supported(self) -> "Settings":
        if self.money_mode not in ("simulated", "real"):
            raise ValueError("MONEY_MODE must be 'simulated' or 'real'")
        if self.money_mode == "real":
            raise ValueError(
                "MONEY_MODE=real is not supported yet: there is no licensed structure, payment gateway, payout "
                "rail or KYC provider behind it. See docs/real_money_checklist.md"
            )
        return self

    @model_validator(mode="after")
    def _refuse_unsafe_production(self) -> "Settings":
        """Fail closed: a production process must not start with
        development defaults.
        """
        if not self.is_production:
            return self

        problems: list[str] = []
        for name in ("jwt_secret_key", "otp_hash_secret", "payment_webhook_secret", "approval_link_secret", "admin_mfa_key"):
            value = getattr(self, name)
            if value in PLACEHOLDER_SECRETS:
                problems.append(f"{name.upper()} is still the placeholder value")
            elif len(value) < MIN_SECRET_LENGTH:
                problems.append(f"{name.upper()} must be at least {MIN_SECRET_LENGTH} characters")
        if len({self.jwt_secret_key, self.otp_hash_secret, self.payment_webhook_secret, self.approval_link_secret}) < 4:
            problems.append("JWT_SECRET_KEY, OTP_HASH_SECRET, PAYMENT_WEBHOOK_SECRET and APPROVAL_LINK_SECRET must all differ")
        if self.admin_mfa_key == self.jwt_secret_key:
            problems.append("ADMIN_MFA_KEY must differ from JWT_SECRET_KEY")
        if not self.rate_limit_enabled:
            problems.append("RATE_LIMIT_ENABLED must be true")
        if self.debug:
            problems.append("DEBUG must be false")
        if self.otp_debug_expose:
            problems.append("OTP_DEBUG_EXPOSE must be false")
        if self.payment_sandbox_enabled and self.money_mode != "simulated":
            problems.append("PAYMENT_SANDBOX_ENABLED is only allowed with MONEY_MODE=simulated")
        if self.payment_legacy_verify_enabled:
            problems.append("PAYMENT_LEGACY_VERIFY_ENABLED must be false")
        if any("localhost" in o or "127.0.0.1" in o for o in self.cors_origin_list):
            problems.append("CORS_ORIGINS must not contain localhost")
        if not self.public_web_url.startswith("https://"):
            problems.append("PUBLIC_WEB_URL must be an https:// URL")
        try:
            password = make_url(self.database_url).password or ""
        except Exception:
            password = ""
        if password in WEAK_DB_PASSWORDS or len(password) < 12:
            problems.append("DATABASE_URL must use a strong, non-default password")
        if self.medium_lock_cooldown_hours < 24 or self.hard_lock_cooldown_hours < 72:
            problems.append("lock cooldown hours must not be shortened below 24 (MEDIUM) / 72 (HARD)")
        if self.emergency_contact_activation_hours < 24:
            problems.append("EMERGENCY_CONTACT_ACTIVATION_HOURS must be at least 24")

        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def sms_country_codes(self) -> list[str]:
        raw = self.sms_allowed_country_codes or ("+91" if self.is_production else "")
        return [c.strip().lstrip("+") for c in raw.split(",") if c.strip()]

    @property
    def mfa_enforced(self) -> bool:
        return self.admin_mfa_required or self.is_production

    @property
    def four_eyes_enforced(self) -> bool:
        return self.admin_four_eyes_required or self.is_production

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor.

    Using ``lru_cache`` means the ``.env`` file is only parsed once per
    process, while still allowing tests to override it after
    monkeypatching environment variables and calling
    ``get_settings.cache_clear()``.
    """
    return Settings()


# Module-level singleton used throughout the app. Prefer importing this
# directly (``from app.core.config import settings``) over instantiating
# ``Settings()`` again in individual modules.
settings = get_settings()
