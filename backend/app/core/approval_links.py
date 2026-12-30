"""Signed approval links for emergency contacts (DEF-27).

The contact has no SaveUp account, so the link texted to them is the
first factor ("you were sent this") and the OTP in the same SMS is the
second ("you are holding this phone"). The link is
``<request id, base64url>.<HMAC of that id>``: it cannot be forged or
enumerated from a request id alone, and it carries no expiry of its own,
because the server enforces ``approval_link_ttl_hours`` from the
request's creation time and the request's status.
"""

import base64
import hashlib
import hmac
from uuid import UUID

from app.core.config import settings


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(request_id: UUID) -> str:
    key = settings.approval_link_secret.encode("utf-8")
    return _b64(hmac.new(key, b"approval:" + request_id.bytes, hashlib.sha256).digest()[:16])


def make_approval_token(request_id: UUID) -> str:
    return f"{_b64(request_id.bytes)}.{_sign(request_id)}"


def parse_approval_token(token: str) -> UUID | None:
    """Returns the request id, or None for anything malformed or forged."""
    try:
        raw_id, signature = token.split(".", 1)
        padded = raw_id + "=" * (-len(raw_id) % 4)
        request_id = UUID(bytes=base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeEncodeError):
        return None
    if not hmac.compare_digest(_sign(request_id).encode("ascii"), signature.encode("utf-8", errors="replace")):
        return None
    return request_id


def approval_url(request_id: UUID) -> str:
    return f"{settings.public_web_url.rstrip('/')}/approve/{make_approval_token(request_id)}"
