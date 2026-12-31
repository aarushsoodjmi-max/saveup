"""RFC 6238 TOTP (SHA-1, 6 digits, 30 s), as authenticator apps expect."""

import base64
import hashlib
import hmac
import struct
import time
from uuid import UUID

from app.core.config import settings

STEP = 30


def secret_for(user_id: UUID, version: int) -> bytes:
    message = f"totp:{user_id}:{version}".encode()
    return hmac.new(settings.admin_mfa_key.encode(), message, hashlib.sha256).digest()[:20]


def base32_secret(secret: bytes) -> str:
    return base64.b32encode(secret).decode().rstrip("=")


def code_at(secret: bytes, counter: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def matching_counter(secret: bytes, code: str, now: float | None = None) -> int | None:
    """The time step ``code`` belongs to, allowing one step of clock drift."""
    current = int((time.time() if now is None else now) // STEP)
    for counter in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, counter).encode(), code.encode()):
            return counter
    return None
