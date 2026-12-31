import logging
import sys
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

from app.core.config import settings
from app.core.net import forwarded_client
from app.core.redaction import redact_path

REQUEST_ID_HEADER = "X-Request-ID"

logger = logging.getLogger("saveup.request")


def configure_logging(log_level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(log_level.upper())

    # Avoid duplicate handlers on reload.
    if root.handlers:
        return

    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    handler.setFormatter(formatter)
    root.addHandler(handler)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches a request ID to every request/response and logs timing.

    The request ID is read from an inbound ``X-Request-ID`` header when
    present (useful for tracing across services) and otherwise
    generated. It is stashed on ``request.state`` so error handlers and
    route handlers can include it in responses/logs, and echoed back on
    the response header.
    """

    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.state.request_id = request_id

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000

        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "%s %s -> %s (%.2fms) [%s]",
            request.method,
            redact_path(request.url.path),
            response.status_code,
            duration_ms,
            request_id,
        )
        return response


class BodySizeLimitMiddleware:
    """Rejects request bodies over ``max_bytes`` with 413 before they reach
    a handler. Checks ``Content-Length`` up front and also counts streamed
    bytes, so a client can't dodge it with chunked encoding. Pure ASGI (not
    ``BaseHTTPMiddleware``) so it can cut the stream off mid-request.
    """

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(scope, receive, send)
            return

        received = 0
        too_big = False

        async def limited_receive():
            nonlocal received, too_big
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    too_big = True
                    return {"type": "http.request", "body": b"", "more_body": False}
            return message

        responded = False

        async def tracking_send(message):
            nonlocal responded
            if too_big and not responded:
                return  # swallow whatever the handler tried to say
            if message["type"] == "http.response.start":
                responded = True
            await send(message)

        await self.app(scope, limited_receive, tracking_send)
        if too_big and not responded:
            await self._reject(scope, receive, send)

    async def _reject(self, scope, receive, send):
        body = b'{"success":false,"error":{"code":"PAYLOAD_TOO_LARGE","message":"Request body is too large","details":{}}}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": body})


class ProxyHeadersMiddleware:
    """Rewrites the client address from X-Forwarded-For, but only when the
    request came from a configured proxy, so IP limits cannot be spoofed.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and settings.trusted_proxies and scope.get("client"):
            headers = dict(scope["headers"])
            forwarded = headers.get(b"x-forwarded-for", b"").decode("latin-1")
            host, port = scope["client"]
            scope = {**scope, "client": (forwarded_client(host, forwarded, settings.trusted_proxies), port)}
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
        ]
        if scope["path"].startswith(settings.api_v1_prefix):
            extra += [
                (b"cache-control", b"no-store"),
                (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
            ]
        if settings.is_production:
            extra.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

        async def with_headers(message):
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [h for h in extra if h[0] not in present]
            await send(message)

        await self.app(scope, receive, with_headers)
