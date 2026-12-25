import logging
import re
import time
import uuid

from ledger.logging_config import request_id_var
from ledger.metrics import HTTP_LATENCY, HTTP_REQUESTS

log = logging.getLogger("ledger.http")
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
QUIET = {"/metrics", "/health", "/ready"}


class ObservabilityMiddleware:
    """Request id, JSON access log and RED metrics. Pure ASGI to stay cheap."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if SAFE_ID.match(incoming) else uuid.uuid4().hex
        request_id_var.set(request_id)
        status, start = 500, time.perf_counter()

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message["headers"], (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - start
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            method = scope["method"]
            HTTP_REQUESTS.labels(method, route, str(status)).inc()
            HTTP_LATENCY.labels(method, route).observe(elapsed)
            if scope["path"] not in QUIET:
                log.info("request", extra={"method": method, "route": route,
                                           "status": status,
                                           "duration_ms": round(elapsed * 1000, 1)})
