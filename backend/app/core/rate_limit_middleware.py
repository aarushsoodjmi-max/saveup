"""Global rate limiting (DEF-10): per address, per signed-in user, and a
tighter per-address budget on the routes worth attacking. Route-specific limits
(per phone number, per approval request) still apply on top.
"""

import logging

import redis
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.exceptions import RateLimitedError
from app.core.redis import get_redis
from app.core.security import TokenError, TokenType, decode_token
from app.services.rate_limit_service import RateLimitService

logger = logging.getLogger("saveup.ratelimit")

_SENSITIVE = ("auth", "payments", "withdrawals", "public", "emergency-contacts", "account")


def _sensitive_group(request: Request) -> str | None:
    if request.method in ("GET", "HEAD"):
        return None
    path = request.url.path.removeprefix(settings.api_v1_prefix).strip("/")
    group = path.split("/")[0]
    # Provider webhooks arrive in bursts from one address and are signed.
    if group not in _SENSITIVE or path.endswith("webhook"):
        return None
    return group


def _user_id(request: Request) -> str | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        return str(decode_token(token, TokenType.ACCESS)["sub"])
    except (TokenError, KeyError):
        return None


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not settings.rate_limit_enabled or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        if request.url.path.startswith("/health"):
            await self.app(scope, receive, send)
            return
        try:
            await run_in_threadpool(self._check, request)
        except RateLimitedError as exc:
            response = JSONResponse(
                status_code=429,
                headers={"Retry-After": str(exc.details.get("retry_after_seconds", 60))},
                content={
                    "success": False,
                    "error": {"code": exc.error_code, "message": exc.message, "details": exc.details},
                },
            )
            await response(scope, receive, send)
            return
        except redis.RedisError:
            # Fail open: OTP endpoints need Redis themselves and will fail there.
            logger.error("Rate limiter unavailable: Redis error")
        await self.app(scope, receive, send)

    def _check(self, request: Request) -> None:
        provider = request.app.dependency_overrides.get(get_redis, get_redis)
        resource = provider()
        client = next(resource) if hasattr(resource, "__next__") else resource
        limiter = RateLimitService(client)
        ip = request.client.host if request.client else "unknown"
        limiter.hit(f"ip:{ip}", limit=settings.rate_limit_ip_per_minute, window_seconds=60)
        group = _sensitive_group(request)
        if group:
            limiter.hit(f"route:{group}:{ip}", limit=settings.rate_limit_sensitive_per_minute, window_seconds=60)
        user_id = _user_id(request)
        if user_id:
            limiter.hit(f"user:{user_id}", limit=settings.rate_limit_user_per_minute, window_seconds=60)
