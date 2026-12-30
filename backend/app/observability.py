"""Structured logging and request correlation.

Logs are single-line JSON by default so a log collector can parse them.
Only whitelisted fields are emitted: method, path (no query string), status,
duration and client IP. Headers, bodies, query strings and exception payloads
are never logged, so tokens/PII cannot leak through access logs.
"""

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)

_EXTRA_FIELDS = ("method", "path", "status", "duration_ms", "client_ip", "event")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info and record.exc_info[0] is not None:
            # Exception class + stack frames only; the exception message can
            # contain SQL parameters or user text, so it is not emitted.
            payload["exc_type"] = record.exc_info[0].__name__
            payload["stack"] = self.formatStack(record.exc_info[2])
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Uvicorn's own access log is disabled in app.server; our middleware
    # emits one structured access line per request instead.
    logging.getLogger("uvicorn.access").disabled = True


import re
import time
import uuid

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,64}$")
_access_logger = logging.getLogger("saarthi.access")


class RequestContext:
    """Har request ko ek id do, jawab me wapas do, ek structured access
    line likho. Query string, headers aur body kabhi log nahi hote —
    isliye token/PII access log se leak nahi ho sakta."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = dict(scope.get("headers", [])).get(b"x-request-id", b"").decode(
            "latin-1"
        )
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.monotonic()
        status_holder = {"status": 0}

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            client = scope.get("client") or ("unknown", 0)
            _access_logger.info(
                "request",
                extra={
                    "method": scope.get("method", ""),
                    "path": scope.get("path", ""),
                    "status": status_holder["status"],
                    "duration_ms": round((time.monotonic() - started) * 1000, 1),
                    "client_ip": client[0],
                    "event": "http_request",
                },
            )
            request_id_var.reset(token)
