"""SMS provider abstraction.

``MockSMSProvider`` just logs the message -- swap in a real provider
(Twilio, MSG91, etc.) by implementing the same interface and wiring it
up in place of ``MockSMSProvider`` where it's constructed.
"""

import logging
from abc import ABC, abstractmethod

from app.core.config import settings
from app.core.redaction import mask_phone

logger = logging.getLogger("saveup.sms")


class SMSProvider(ABC):
    @abstractmethod
    def send(self, phone_number: str, message: str) -> bool:
        """Returns True if the message was accepted for delivery."""


class MockSMSProvider(SMSProvider):
    def send(self, phone_number: str, message: str) -> bool:
        # The body carries codes and approval links: only shown when the
        # developer has explicitly opted into exposing OTPs.
        body = message if settings.otp_debug_expose else "[redacted]"
        logger.info("[MOCK SMS] to=%s message=%s", mask_phone(phone_number), body)
        return True


sms_provider: SMSProvider = MockSMSProvider()
