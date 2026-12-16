"""Logging, request ids, metrics and security headers.

One pure-ASGI middleware does all of it, so streaming responses and WebSockets pass
through untouched.
"""

import json
import logging
import re
import sys
import time
import uuid
from datetime import UTC, datetime

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from app.core import context
from app.core.config import get_settings

REQUESTS = Counter("skillos_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("skillos_http_request_duration_seconds", "HTTP request latency", ["method", "route"],
                    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))
IN_FLIGHT = Gauge("skillos_http_requests_in_flight", "HTTP requests being served")
WEBSOCKETS = Gauge("skillos_websockets_open", "Open live-session WebSockets")

_RID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
access_log = logging.getLogger("skillos.access")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
               "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        if rid := context.request_id.get():
            out["request_id"] = rid
        for key in ("method", "path", "route", "status", "duration_ms", "client_ip", "user_id"):
            if hasattr(record, key):
                out[key] = getattr(record, key)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self):
        super().__init__("%(asctime)s %(levelname)-7s %(name)s %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        rid = context.request_id.get()
        return f"{line} [rid={rid}]" if rid else line


def configure_logging() -> None:
    s = get_settings()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if s.log_format == "json" else TextFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(s.log_level.upper())
    # Our access log replaces uvicorn's (which lacks request ids and route templates).
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers[:] = []
        logging.getLogger(name).propagate = True


def metrics_body() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST


_DOCS = ("/docs", "/redoc", "/openapi.json")


def _security_headers(path: str, production: bool) -> list[tuple[bytes, bytes]]:
    h = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
         (b"referrer-policy", b"no-referrer"), (b"cross-origin-opener-policy", b"same-origin"),
         (b"permissions-policy", b"camera=(), microphone=(), geolocation=()")]
    if not path.startswith(_DOCS):
        # The API serves JSON only; the interactive docs need scripts, so they're left out.
        h.append((b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"))
    if production:
        h.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
    return h


class ObservabilityMiddleware:
    def __init__(self, app):
        self.app = app
        self.production = get_settings().is_production

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        incoming = headers.get("x-request-id", "")
        rid = incoming if _RID.match(incoming) else uuid.uuid4().hex
        client = scope.get("client")
        tokens = [context.request_id.set(rid), context.client_ip.set(client[0] if client else None),
                  context.user_agent.set(headers.get("user-agent"))]
        try:
            if scope["type"] == "websocket":
                WEBSOCKETS.inc()
                try:
                    return await self.app(scope, receive, send)
                finally:
                    WEBSOCKETS.dec()
            await self._http(scope, receive, send, rid)
        finally:
            for var, tok in zip((context.request_id, context.client_ip, context.user_agent), tokens, strict=True):
                var.reset(tok)

    async def _http(self, scope, receive, send, rid: str):
        start = time.perf_counter()
        status = {"code": 500}
        path = scope.get("path", "")
        extra = _security_headers(path, self.production) + [(b"x-request-id", rid.encode())]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", [])
                existing = {k.lower() for k, _ in message["headers"]}
                message["headers"] = list(message["headers"]) + [(k, v) for k, v in extra if k not in existing]
            await send(message)

        IN_FLIGHT.inc()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            IN_FLIGHT.dec()
            elapsed = time.perf_counter() - start
            route_obj = scope.get("route")
            route = getattr(route_obj, "path", None) or "unmatched"
            method = scope.get("method", "")
            if path != "/metrics":
                REQUESTS.labels(method, route, str(status["code"])).inc()
                LATENCY.labels(method, route).observe(elapsed)
            if path not in ("/health", "/ready", "/metrics"):
                state = scope.get("state") or {}
                access_log.info("%s %s %s %.0fms", method, path, status["code"], elapsed * 1000,
                                extra={"method": method, "path": path, "route": route, "status": status["code"],
                                       "duration_ms": round(elapsed * 1000, 1),
                                       "client_ip": context.client_ip.get(), "user_id": state.get("user_id")})
