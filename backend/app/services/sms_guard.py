"""SMS-pumping protection for the OTP endpoints anyone can trigger."""

import logging

import redis

from app.core.config import settings
from app.core.exceptions import RateLimitedError, ValidationAppError
from app.core.time_utils import utc_now
from app.services.rate_limit_service import RateLimitService

logger = logging.getLogger("saveup.sms")


class SmsGuard:
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client

    def check(self, phone_number: str, ip: str | None) -> None:
        codes = settings.sms_country_codes
        digits = phone_number.lstrip("+")
        if codes and not (phone_number.startswith("+") and any(digits.startswith(c) for c in codes)):
            raise ValidationAppError(
                "SMS is not available for this country code", error_code="COUNTRY_NOT_SUPPORTED"
            )
        RateLimitService(self.redis).hit(
            f"sms_ip:{ip or 'unknown'}", limit=settings.sms_otp_per_ip_per_hour, window_seconds=3600
        )
        key = f"sms_budget:{utc_now():%Y%m%d}"
        sent = self.redis.incr(key)
        if sent == 1:
            self.redis.expire(key, 2 * 86400)
        if sent > settings.sms_daily_budget:
            if sent == settings.sms_daily_budget + 1:
                logger.critical("ALERT: daily SMS budget of %s exhausted", settings.sms_daily_budget)
            raise RateLimitedError(
                "Verification codes are temporarily unavailable", error_code="SMS_BUDGET_EXHAUSTED"
            )
