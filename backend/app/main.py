import json
import logging
import math
import os
from pathlib import Path
import re
import time
import uuid
from collections import defaultdict, deque
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.deps import create_ai_provider
from app.observability import RequestContext, configure_logging, request_id_var
from app.routers import (
    alerts,
    bills,
    brain,
    buyer_guide,
    feedback,
    integrations,
    memory,
    auth,
    health,
    internal,
    listings,
    notifications,
    parity,
    privacy,
    reminders,
    sessions,
    snapshots,
    travel,
    unique,
    workflows,
)

logger = logging.getLogger("ai_shopping_copilot")


class BoundedJSONRequests:
    """Bound JSON before route parsing, including streams without Content-Length."""

    max_bytes = 262_144

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        body = bytearray()
        content_type = (
            dict(scope.get("headers", []))
            .get(b"content-type", b"")
            .split(b";", 1)[0]
            .strip()
            .lower()
        )
        audio = (
            scope.get("method") == "POST"
            and re.fullmatch(r"/v1/ai/conversations/[a-zA-Z0-9_.:-]{1,100}/audio", scope["path"])
            and content_type in {b"audio/wav", b"audio/webm", b"audio/ogg", b"audio/mpeg"}
        )
        voice_transcribe = (
            scope.get("method") == "POST"
            and scope["path"] == "/v1/ai/voice/transcribe"
            and content_type == b"application/json"
        )
        # 90 second ki 64kbps recording base64 me lagbhag 0.96 MB hoti hai;
        # sirf isi authenticated voice raaste ko badi seema, baaki JSON waisa hi.
        limit = 5_000_000 if audio else 1_400_000 if voice_transcribe else self.max_bytes
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "REQUEST_TOO_LARGE",
                            "message": "Request body is too large.",
                        }
                    },
                )
                return await response(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if body and not audio:
            headers = dict(scope.get("headers", []))
            content_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
            if content_type != b"application/json":
                response = JSONResponse(
                    status_code=415,
                    content={
                        "error": {
                            "code": "UNSUPPORTED_MEDIA_TYPE",
                            "message": "Expected application/json.",
                        }
                    },
                )
                return await response(scope, receive, send)
            try:
                parsed = json.loads(
                    body, object_pairs_hook=self._unique, parse_constant=self._invalid
                )
                self._depth(parsed)
            except (ValueError, RecursionError, UnicodeError):
                response = JSONResponse(
                    status_code=422,
                    content={
                        "error": {
                            "code": "validation_error",
                            "message": "Request validation failed",
                        }
                    },
                )
                return await response(scope, receive, send)
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        async def private_response(message):
            if message["type"] == "http.response.start" and scope["path"].startswith("/v1/"):
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"
                ]
                message = {**message, "headers": headers + [(b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, bounded_receive, private_response)

    @staticmethod
    def _invalid(value):
        raise ValueError("INVALID_JSON")

    @staticmethod
    def _unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("INVALID_JSON")
            result[key] = value
        return result

    @classmethod
    def _depth(cls, value, depth=0):
        if depth > 32:
            raise ValueError("INVALID_JSON")
        if isinstance(value, dict):
            for key, child in value.items():
                cls._depth(key, depth + 1)
                cls._depth(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                cls._depth(child, depth + 1)
        elif isinstance(value, str):
            value.encode("utf-8")
            if "\x00" in value:
                raise ValueError("INVALID_JSON")
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("INVALID_JSON")


class SecurityHeaders:
    """Security headers on every response, including errors.

    API jawabon par sakht CSP (default-src 'none') hai, lekin wahi CSP
    frontend HTML par lagne se browser script/style rok deta tha aur live
    page blank dikhta tha (title aata tha, body nahi). Isliye page/asset
    jawabon par sirf apni hi origin se script/style/media ki izaazat hai;
    bahar ki koi origin ab bhi band hai.
    """

    _API_CSP = b"default-src 'none'; frame-ancestors 'none'"
    _PAGE_CSP = (
        b"default-src 'self'; script-src 'self'; "
        b"style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        b"media-src 'self' blob:; font-src 'self' data:; "
        b"connect-src 'self'; worker-src 'self' blob:; "
        b"object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        csp = (
            self._API_CSP
            if path.startswith(("/v1/", "/health"))
            else self._PAGE_CSP
        )

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower()
                    not in {
                        b"x-content-type-options",
                        b"x-frame-options",
                        b"referrer-policy",
                        b"content-security-policy",
                        b"cache-control",
                    }
                ]
                headers += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", csp),
                    (b"cache-control", b"no-store"),
                ]
                message = {**message, "headers": headers}
            await send(message)

        return await self.app(scope, receive, send_with_headers)


class IpRateLimit:
    """Per-IP fixed-window limits for abuse-prone unauthenticated routes.

    In-process only: with several workers each keeps its own counters, so an
    edge limiter is still recommended. X-Forwarded-For sirf tab mana jata
    hai jab seedha peer TRUSTED_PROXY_IPS me ho; warna wo attacker ke
    haath me hai, isliye ignore hota hai (spoof-proof).
    """

    @staticmethod
    def client_ip(scope) -> str:
        peer = (scope.get("client") or ("unknown", 0))[0]
        settings = get_settings()
        trusted = set(settings.TRUSTED_PROXY_IPS)
        if settings.TRUST_PROXY_HEADERS:
            forwarded = (
                dict(scope.get("headers", []))
                .get(b"x-forwarded-for", b"")
                .decode("latin-1")
            )
            chain = [part.strip() for part in forwarded.split(",") if part.strip()]
            # Aakhri wala platform proxy ne lagaya hai; usse pehle
            # wale client khud ghusa sakta hai, isliye wahi maano.
            if chain:
                return chain[-1]
            return peer
        if peer not in trusted:
            return peer
        forwarded = (
            dict(scope.get("headers", []))
            .get(b"x-forwarded-for", b"")
            .decode("latin-1")
        )
        chain = [part.strip() for part in forwarded.split(",") if part.strip()]
        # Right se chalo: trusted proxies ko chhodo, pehla untrusted hi
        # asal client hai. Poori chain trusted ho to sabse pehla wala.
        for candidate in reversed(chain):
            if candidate not in trusted:
                return candidate
        return chain[0] if chain else peer

    def __init__(self, app):
        self.app = app
        self.hits = defaultdict(deque)

    def _rule(self, scope):
        settings = get_settings()
        path, method = scope.get("path", ""), scope.get("method", "")
        if path == "/v1/auth/register" and method == "POST":
            return "register", settings.REGISTER_RATE_LIMIT_PER_HOUR, 3600
        if path.startswith("/internal/"):
            return "internal", settings.INTERNAL_RATE_LIMIT_PER_MINUTE, 60
        if path in {"/health/ready", "/health/db"}:
            return "health", settings.HEALTH_RATE_LIMIT_PER_MINUTE, 60
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rule = self._rule(scope)
        if rule is not None:
            name, limit, window = rule
            key = (name, self.client_ip(scope))
            now = time.monotonic()
            bucket = self.hits[key]
            while bucket and bucket[0] <= now - window:
                bucket.popleft()
            if len(bucket) >= limit:
                response = JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "error": {
                            "code": "rate_limited",
                            "message": "Too many requests. Please retry later.",
                        }
                    },
                    headers={"Retry-After": str(window)},
                )
                return await response(scope, receive, send)
            bucket.append(now)
        return await self.app(scope, receive, send)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        from app.services.auth_service import AuthService

        app.state.auth_service = AuthService()
        provider = create_ai_provider()
        app.state.ai_provider = provider
        settings = get_settings()
        if settings.AI_PROVIDER == "mock":
            logger.warning(
                "AI_PROVIDER=mock: legacy chat/review AI is a deterministic mock, "
                "not a real model (ENV=%s)",
                settings.ENV,
            )
        if settings.AI_RUNTIME_ENABLED and settings.AI_RUNTIME_PROVIDER == "mock":
            logger.warning(
                "AI_RUNTIME_PROVIDER=mock: AI runtime answers come from a mock "
                "provider, not a real model (ENV=%s)",
                settings.ENV,
            )
        # Voice engine pehle se bana lo: provider module import aur
        # config jaanch startup par ho jaye, pehli boli hui baat par
        # nahi (cold start par har second bhaari padta hai). Koi
        # network/quota call nahi hoti; nakami par app phir bhi
        # chalegi aur voice status imaandaar not-ready dikhayega.
        try:
            from app.services.local_voice import engine_from_settings

            engine_from_settings(settings).status()
        except Exception:
            logger.warning("voice engine warm-up failed", exc_info=False)
        worker_handle = None
        try:
            async with AsyncExitStack() as stack:
                if get_settings().AI_RUNTIME_ENABLED:
                    from app.ai.runtime import configured_runtime
                    from app.services.runtime_service import RuntimeService

                    runtime = await stack.enter_async_context(configured_runtime(get_settings()))
                    app.state.runtime_service = RuntimeService(runtime, get_settings())
                # Render par alag worker nahi hai: due scheduled/
                # reminder/bill web process ke andar ke loop se
                # chalta hai (env INTERNAL_WORKER_ENABLED=false se
                # band; test me default band). Claim atomic hai,
                # isliye alag worker ke saath bhi duplicate nahi.
                from app.services.internal_worker import (
                    start_internal_worker,
                )

                worker_handle = start_internal_worker(get_settings())
                app.state.internal_worker = worker_handle
                yield
        finally:
            if worker_handle is not None:
                from app.services.internal_worker import (
                    stop_internal_worker,
                )

                await stop_internal_worker(worker_handle)
            close = getattr(provider, "close", None)
            if close is not None:
                close()

    configure_logging(get_settings().LOG_LEVEL, get_settings().LOG_FORMAT)
    production = get_settings().ENV == "production"
    app = FastAPI(
        title="AI Shopping Copilot Backend",
        description="Backend API for AI Shopping Copilot Chrome Extension",
        version="0.3.0",
        lifespan=lifespan,
        # API schema/docs are not public in production.
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    # Last added runs outermost: security headers wrap every response,
    # including rate-limit and body-limit rejections.
    app.add_middleware(BoundedJSONRequests)
    app.add_middleware(IpRateLimit)
    app.add_middleware(SecurityHeaders)
    # Sabse bahar: har jawab (error samet) par request id + access log.
    app.add_middleware(RequestContext)
    if get_settings().CORS_ALLOWED_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(get_settings().CORS_ALLOWED_ORIGINS),
            allow_credentials=False,
            # PUT bhi hai: workflow tool-context PUT se aata hai, bina
            # iske browser preflight wahi rok deta tha.
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Event-ID", "X-Expected-Version", "X-Shopping-Cloud-Opt-In", "X-Request-ID"],
            expose_headers=["Idempotent-Replay", "X-Conversation-Version", "X-Request-ID"],
        )

    # 1. Custom Error Handlers (Consistent format: {"error": {"code": "...", "message": "..."}})
    @app.exception_handler(HTTPException)
    def http_exception_handler(request: Request, exc: HTTPException):
        code_mapping = {
            status.HTTP_400_BAD_REQUEST: "bad_request",
            status.HTTP_401_UNAUTHORIZED: "unauthorized",
            status.HTTP_403_FORBIDDEN: "forbidden",
            status.HTTP_404_NOT_FOUND: "not_found",
            status.HTTP_409_CONFLICT: "conflict",
            status.HTTP_422_UNPROCESSABLE_CONTENT: "validation_error",
            status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
            status.HTTP_500_INTERNAL_SERVER_ERROR: "internal_error",
            status.HTTP_503_SERVICE_UNAVAILABLE: "service_unavailable",
        }

        if isinstance(exc.detail, dict) and "code" in exc.detail:
            error_code = exc.detail["code"]
            message = exc.detail.get("message", "")
        else:
            custom_code = exc.headers.get("X-Error-Code") if exc.headers else None
            error_code = custom_code or code_mapping.get(exc.status_code, "error")
            message = exc.detail if isinstance(exc.detail, str) else str(exc.detail)

        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": error_code,
                    "message": message,
                }
            },
            headers=exc.headers,
        )

    # DB band/pool-timeout imaandaar 503 hai, 500 ka jhooth nahi:
    # client retry kar sakta hai, aur /health/ready bhi yahi batata
    # hai. Sirf OperationalError (connection gaya) aur pool Timeout;
    # IntegrityError jaise asal bug 500 hi rahenge, chhupenge nahi.
    from sqlalchemy.exc import OperationalError as _DBOperationalError
    from sqlalchemy.exc import TimeoutError as _DBPoolTimeoutError

    @app.exception_handler(_DBOperationalError)
    @app.exception_handler(_DBPoolTimeoutError)
    def database_unavailable_handler(request: Request, exc: Exception):
        request_id = request_id_var.get()
        if request_id == "-":
            request_id = uuid.uuid4().hex
        logger.error(
            "Database unavailable request_id=%s type=%s",
            request_id,
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": {
                    "code": "service_unavailable",
                    "message": "Database abhi uplabdh nahi hai. Thodi der baad dobara koshish karo.",
                }
            },
            headers={"X-Request-ID": request_id, "Retry-After": "5"},
        )

    @app.exception_handler(RequestValidationError)
    def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed",
                }
            },
        )

    @app.exception_handler(Exception)
    def unhandled_exception_handler(request: Request, exc: Exception):
        # Database/provider exception strings can contain SQL parameters and user
        # text. Log only a correlation ID and exception class, never its payload.
        request_id = request_id_var.get()
        if request_id == "-":
            request_id = uuid.uuid4().hex
        logger.error(
            "Unhandled server exception request_id=%s type=%s", request_id, type(exc).__name__
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An internal server error occurred.",
                }
            },
            headers={"X-Request-ID": request_id},
        )

    # 2. Register Routers
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(privacy.router)
    app.include_router(sessions.router)
    app.include_router(snapshots.router)
    app.include_router(listings.router)
    app.include_router(alerts.router)
    app.include_router(reminders.router)
    app.include_router(bills.router)
    app.include_router(travel.router)
    app.include_router(notifications.router)
    app.include_router(memory.router)
    app.include_router(feedback.router)
    app.include_router(brain.router)
    app.include_router(buyer_guide.router)
    app.include_router(workflows.router)
    app.include_router(integrations.router)
    app.include_router(unique.router)
    app.include_router(parity.shortcuts_router)
    app.include_router(parity.scheduled_router)
    app.include_router(parity.site_router)
    app.include_router(internal.router)
    if get_settings().AI_RUNTIME_ENABLED:
        from app.routers.runtime import router

        app.include_router(router)

    # Live web deploy: frontend build yahin se serve hota hai taaki ek hi
    # link par UI + API dono milein. API routes upar pehle lag chuke hain,
    # isliye static mount unhe kabhi nahi dabata. Folder na ho (local dev,
    # extension/Electron) to kuch nahi lagta.
    dist = Path(os.environ.get("FRONTEND_DIST_DIR", "/srv/frontend-dist"))
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")

    return app


app = create_app()
