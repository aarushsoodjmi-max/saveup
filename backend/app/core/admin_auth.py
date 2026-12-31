"""What it takes to act as an admin: the role, an allowed network, and (when
enforced) a recent second factor.
"""

import hashlib

import redis
from fastapi import Depends, Request

from app.core.config import settings
from app.core.dependencies import require_admin
from app.core.exceptions import ForbiddenError
from app.core.net import in_networks
from app.core.redis import get_redis
from app.models.user import User


def require_admin_network(request: Request, admin: User = Depends(require_admin)) -> User:
    ip = request.client.host if request.client else None
    if settings.admin_ip_allowlist and not in_networks(ip, settings.admin_ip_allowlist):
        raise ForbiddenError("Admin access is not allowed from this network", error_code="ADMIN_IP_BLOCKED")
    return admin


def mfa_session_key(request: Request, admin: User) -> str:
    # Bound to the access token, so another session of the same admin must verify too.
    token = request.headers.get("authorization", "")
    return f"admin_mfa:{admin.id}:{hashlib.sha256(token.encode()).hexdigest()}"


def require_admin_session(
    request: Request,
    admin: User = Depends(require_admin_network),
    redis_client: redis.Redis = Depends(get_redis),
) -> User:
    if settings.mfa_enforced and not redis_client.exists(mfa_session_key(request, admin)):
        raise ForbiddenError("Verify your authenticator code first", error_code="MFA_REQUIRED")
    return admin
