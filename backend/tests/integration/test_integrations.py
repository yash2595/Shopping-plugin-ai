"""Integrations portion proof: email/booking providers, confirmation
gate, idempotency, imaandaar stub, owner-scope 404, header injection,
production aadha-config fail-closed, workflow gate jod, privacy.

Asal chakkar fake se hota hai: SMTP ke liye local socket fake server
(asli smtplib usse baat karta hai), HTTP ke liye httpx MockTransport.
Asli email/booking live NOT VERIFIED hai — yahan sirf adapter ka
chakkar proof hota hai, kisi asal provider ka nahi.
"""

import asyncio
import json
import socket
import threading
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.config import Settings
from app.deps import get_integration_service
from app.integrations import (
    HttpBookingProvider,
    HttpEmailProvider,
    SmtpEmailProvider,
    StubBookingProvider,
    StubEmailProvider,
)
from app.models.integration import (
    AppointmentRequest,
    BookingAttempt,
    EmailDraft,
    EmailSendAttempt,
    IntegrationAuditEvent,
)
from app.models.user import User
from app.schemas.tool_flow import ToolContextPut
from app.schemas.workflow import WorkflowCreate
from app.services.auth_service import AuthService
from app.services.integration_service import IntegrationService
from app.services.workflow_service import WorkflowService

STRONG = "x" * 40


# ---- helpers ---------------------------------------------------------------
def _other_headers(client):
    response = client.post("/v1/auth/register")
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _override(client, service):
    client.app.dependency_overrides[get_integration_service] = lambda: service


def _draft(client, headers, **overrides):
    payload = {
        "recipient_email": "sir@example.com",
        "subject": "Report taiyaar hai",
        "body_text": "Namaste sir, report taiyaar hai.",
    }
    payload.update(overrides)
    response = client.post("/v1/email-drafts", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _appointment(client, headers, **overrides):
    payload = {
        "provider_name": "City Clinic",
        "reason": "bukhaar ki jaanch",
        "preferred_start": "2027-01-15T10:00:00+05:30",
        "preferred_end": "2027-01-15T11:00:00+05:30",
        "contact_phone": "+91 98765 43210",
        "clinic_phone": "011-4155-1234",
    }
    payload.update(overrides)
    response = client.post(
        "/v1/appointment-requests", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


SENDER = {"sender_provider": "outlook", "sender_from_address": "yash@company.example"}
# HTTP fake provider ka asal sender yahi hai — confirm usi se bandha hai.
HTTP_SENDER = {"sender_provider": "http", "sender_from_address": "yash@company.example"}


def _confirm_send(client, headers, draft_id, key, sender=SENDER):
    intent = client.post(
        f"/v1/email-drafts/{draft_id}/confirm-intent", headers=headers, json=sender
    )
    assert intent.status_code == 200, intent.text
    return client.post(
        f"/v1/email-drafts/{draft_id}/send",
        headers=headers,
        json={
            "confirm_token": intent.json()["confirm_token"],
            "idempotency_key": key,
            **sender,
        },
    )


def _confirm_book(client, headers, request_id, key):
    intent = client.post(
        f"/v1/appointment-requests/{request_id}/confirm-intent",
        headers=headers,
    )
    assert intent.status_code == 200, intent.text
    return client.post(
        f"/v1/appointment-requests/{request_id}/book",
        headers=headers,
        json={
            "confirm_token": intent.json()["confirm_token"],
            "idempotency_key": key,
        },
    )


class FakeSmtpServer:
    """Local socket fake SMTP: asli smtplib isse baat karta hai."""

    def __init__(self, refuse_rcpt=False):
        self.refuse_rcpt = refuse_rcpt
        self.messages = []
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(5)
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._sock.close()

    def _serve(self):
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(
                target=self._handle, args=(conn,), daemon=True
            ).start()

    def _handle(self, conn):
        stream = conn.makefile("rb")

        def send(line):
            conn.sendall((line + "\r\n").encode())

        send("220 fake.local ESMTP ready")
        data_lines = None
        while True:
            raw = stream.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if data_lines is not None:
                if line == ".":
                    self.messages.append("\n".join(data_lines))
                    data_lines = None
                    send("250 OK queued")
                else:
                    data_lines.append(line)
                continue
            upper = line.upper()
            if upper.startswith(("EHLO", "HELO")):
                send("250-fake.local")
                send("250 OK")
            elif upper.startswith("MAIL FROM"):
                send("250 OK")
            elif upper.startswith("RCPT TO"):
                if self.refuse_rcpt:
                    send("550 mailbox unavailable")
                else:
                    send("250 OK")
            elif upper == "DATA":
                send("354 end with .")
                data_lines = []
            elif upper == "QUIT":
                send("221 bye")
                break
            elif upper in ("RSET", "NOOP"):
                send("250 OK")
            else:
                send("502 command not implemented")
        conn.close()


def _http_email_service(handler):
    return IntegrationService(
        email_provider=HttpEmailProvider(
            endpoint="https://mail.example.test/send",
            api_key="test-email-key-not-real",
            from_address="yash@company.example",
            transport=httpx.MockTransport(handler),
        ),
        booking_provider=StubBookingProvider(),
    )


def _http_booking_service(handler):
    return IntegrationService(
        email_provider=StubEmailProvider(),
        booking_provider=HttpBookingProvider(
            endpoint="https://booking.example.test/book",
            api_key="test-booking-key-not-real",
            transport=httpx.MockTransport(handler),
        ),
    )


# ---- imaandaar stub ----------------------------------------------------------
def test_stub_email_confirm_409_no_false_summary(
    client, auth_headers, db_session
):
    # Provider juda hi nahi: confirm-intent par hi imaandaar 409,
    # Gmail/Outlook ka jhootha summary/token kabhi nahi banta.
    draft = _draft(client, auth_headers)
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers, json=SENDER,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "EMAIL_PROVIDER_NOT_CONFIGURED"
    assert "summary" not in resp.text
    got = client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    ).json()
    assert got["status"] == "draft" and got["sent_at"] is None
    assert db_session.scalar(select(IntegrationAuditEvent)) is None


def test_stub_booking_booked_false_next_step_user_number(
    client, auth_headers, db_session
):
    request = _appointment(client, auth_headers)
    booked = _confirm_book(client, auth_headers, request["id"], "stub-b1")
    assert booked.status_code == 200, booked.text
    body = booked.json()
    assert body["booked"] is False
    assert body["status"] == "not_configured"
    assert body["confirmation_id"] is None
    assert "account juda nahi hai" in body["reason"]
    # Next step me user ka diya clinic number hi hai.
    assert "011-4155-1234" in body["next_step"]
    got = client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    ).json()
    assert got["status"] == "requested" and got["confirmation_id"] is None
    audit = db_session.scalar(select(IntegrationAuditEvent))
    assert audit.recipient_masked == "***3210"  # phone masked
    assert "98765" not in (audit.recipient_masked or "")


def test_stub_booking_without_number_invents_nothing(client, auth_headers):
    request = _appointment(client, auth_headers, clinic_phone=None)
    body = _confirm_book(client, auth_headers, request["id"], "stub-b2").json()
    assert body["booked"] is False
    assert "mere paas unka number nahi hai" in body["next_step"]
    assert not any(ch.isdigit() for ch in body["next_step"])


# ---- confirmation gate ---------------------------------------------------------
def test_send_without_gate_409_provider_never_called(client, auth_headers):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "msg-1"})

    _override(client, _http_email_service(handler))
    draft = _draft(client, auth_headers)
    # Bina confirm-intent ke seedha send.
    response = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={"confirm_token": "bina-gate-token-123", "idempotency_key": "g1", **HTTP_SENDER},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] in ("CONFIRMATION_REQUIRED", "SENDER_CONFIRMATION_REQUIRED")
    # Intent ke baad galat token bhi 409.
    intent = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent", headers=auth_headers, json=HTTP_SENDER
    ).json()
    assert intent["content_hash"] == draft["content_hash"]
    assert "sir@example.com" in intent["summary"]
    wrong = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={"confirm_token": "galat-token-123456", "idempotency_key": "g2", **SENDER},
    )
    assert wrong.status_code == 409
    assert calls == []  # provider tak baat pahunchi hi nahi


def test_book_without_gate_409_and_expired_token_409(
    client, auth_headers, db_session
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"confirmation_id": "BK-1"})

    _override(client, _http_booking_service(handler))
    request = _appointment(client, auth_headers)
    response = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={"confirm_token": "bina-gate-token-123", "idempotency_key": "bg1"},
    )
    assert response.status_code == 409
    intent = client.post(
        f"/v1/appointment-requests/{request['id']}/confirm-intent",
        headers=auth_headers,
    ).json()
    # Token expire kar do: wahi token ab nahi chalega.
    row = db_session.get(AppointmentRequest, uuid.UUID(request["id"]))
    row.confirm_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    expired = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": intent["confirm_token"],
            "idempotency_key": "bg2",
        },
    )
    assert expired.status_code == 409
    assert calls == []


# ---- SMTP asal chakkar ---------------------------------------------------------
def test_smtp_send_records_message_id_and_idempotent_replay(
    client, auth_headers, db_session
):
    with FakeSmtpServer() as server:
        _override(
            client,
            IntegrationService(
                email_provider=SmtpEmailProvider(
                    name="outlook",
                    host="127.0.0.1",
                    port=server.port,
                    from_address="yash@company.example",
                    from_name="Vaani",
                    use_tls=False,
                ),
                booking_provider=StubBookingProvider(),
            ),
        )
        draft = _draft(client, auth_headers)
        sent = _confirm_send(client, auth_headers, draft["id"], "smtp-1")
        assert sent.status_code == 200, sent.text
        body = sent.json()
        assert body["sent"] is True
        assert body["provider"] == "outlook"
        assert body["provider_message_id"]
        assert len(server.messages) == 1
        raw = server.messages[0]
        assert "To: sir@example.com" in raw
        assert "Subject: Report taiyaar hai" in raw
        assert body["provider_message_id"] in raw  # Message-ID wahi record
        assert "report taiyaar hai" in raw
        got = client.get(
            f"/v1/email-drafts/{draft['id']}", headers=auth_headers
        ).json()
        assert got["status"] == "sent" and got["sent_at"]
        # Wahi idempotency key dobara: purana result, dusra email nahi.
        replay = client.post(
            f"/v1/email-drafts/{draft['id']}/send",
            headers=auth_headers,
            json={
                "confirm_token": "replay-token-123456",
                "idempotency_key": "smtp-1",
                **SENDER,
            },
        )
        assert replay.status_code == 200
        assert replay.json()["idempotent_replay"] is True
        assert replay.json()["provider_message_id"] == body["provider_message_id"]
        assert len(server.messages) == 1
        # Nayi key par dobara bhejna bhi nahi (already sent: intent hi 409).
        again = client.post(
            f"/v1/email-drafts/{draft['id']}/confirm-intent",
            headers=auth_headers,
            json=SENDER,
        )
        assert again.status_code == 409
        assert len(server.messages) == 1
        attempts = db_session.scalars(select(EmailSendAttempt)).all()
        assert len(attempts) == 1 and attempts[0].status == "sent"


def test_smtp_recipient_refused_honest_failure(client, auth_headers):
    with FakeSmtpServer(refuse_rcpt=True) as server:
        _override(
            client,
            IntegrationService(
                email_provider=SmtpEmailProvider(
                    name="outlook",
                    host="127.0.0.1",
                    port=server.port,
                    from_address="yash@company.example",
                    use_tls=False,
                ),
                booking_provider=StubBookingProvider(),
            ),
        )
        draft = _draft(client, auth_headers)
        body = _confirm_send(client, auth_headers, draft["id"], "smtp-f1").json()
        assert body["sent"] is False
        assert body["status"] == "failed"
        assert body["error_code"] == "smtp_550"
        assert "bheja nahi gaya" in body["reason"]
        assert server.messages == []


# ---- HTTP email ------------------------------------------------------------------
def test_http_email_send_header_key_and_message_id(client, auth_headers):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["idem"] = request.headers.get("idempotency-key")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "prov-msg-42"})

    _override(client, _http_email_service(handler))
    draft = _draft(client, auth_headers)
    body = _confirm_send(client, auth_headers, draft["id"], "http-1", sender=HTTP_SENDER).json()
    assert body["sent"] is True
    assert body["provider_message_id"] == "prov-msg-42"
    assert seen["auth"] == "Bearer test-email-key-not-real"
    assert "test-email-key-not-real" not in seen["url"]
    assert seen["idem"] == "http-1"
    assert seen["payload"]["to"] == ["sir@example.com"]


def test_http_email_provider_failure_and_missing_id(client, auth_headers):
    def handler_401(request):
        return httpx.Response(401, json={"error": "bad key test-email-key"})

    _override(client, _http_email_service(handler_401))
    draft = _draft(client, auth_headers)
    response = _confirm_send(client, auth_headers, draft["id"], "http-f1", sender=HTTP_SENDER)
    body = response.json()
    assert body["sent"] is False and body["status"] == "failed"
    assert body["error_code"] == "http_401"
    assert "test-email-key" not in response.text  # secret/raw leak nahi

    def handler_no_id(request):
        return httpx.Response(200, json={"ok": True})

    _override(client, _http_email_service(handler_no_id))
    draft2 = _draft(client, auth_headers, subject="Dusra")
    body2 = _confirm_send(client, auth_headers, draft2["id"], "http-f2", sender=HTTP_SENDER).json()
    assert body2["sent"] is False
    assert body2["error_code"] == "http_invalid_response"


def test_idempotency_key_reuse_on_other_draft_conflicts(client, auth_headers):
    def handler(request):
        return httpx.Response(200, json={"id": "m1"})

    _override(client, _http_email_service(handler))
    first = _draft(client, auth_headers)
    assert _confirm_send(client, auth_headers, first["id"], "same-key", sender=HTTP_SENDER).json()[
        "sent"
    ]
    second = _draft(client, auth_headers, subject="Alag draft")
    conflict = _confirm_send(client, auth_headers, second["id"], "same-key", sender=HTTP_SENDER)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


# ---- HTTP booking ------------------------------------------------------------------
def test_http_booking_confirmation_slot_and_replay(
    client, auth_headers, db_session
):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers.get("authorization") == (
            "Bearer test-booking-key-not-real"
        )
        assert "test-booking-key-not-real" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "confirmation_id": "BK-7788",
                "slot_start": "2027-01-15T10:30:00+05:30",
                "slot_end": "2027-01-15T11:00:00+05:30",
            },
        )

    _override(client, _http_booking_service(handler))
    request = _appointment(client, auth_headers)
    body = _confirm_book(client, auth_headers, request["id"], "book-1").json()
    assert body["booked"] is True
    assert body["confirmation_id"] == "BK-7788"
    assert body["slot_start"].startswith("2027-01-15T05:00") or body[
        "slot_start"
    ].startswith("2027-01-15T10:30")
    assert body["next_step"] is None
    got = client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    ).json()
    assert got["status"] == "booked"
    assert got["confirmation_id"] == "BK-7788"
    replay = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={"confirm_token": "replay-token-123456", "idempotency_key": "book-1"},
    ).json()
    assert replay["idempotent_replay"] is True
    assert replay["confirmation_id"] == "BK-7788"
    assert len(calls) == 1  # dusri booking nahi gayi
    attempts = db_session.scalars(select(BookingAttempt)).all()
    assert len(attempts) == 1 and attempts[0].status == "booked"


def test_http_booking_failure_and_missing_confirmation(client, auth_headers):
    def handler_422(request):
        return httpx.Response(422, json={"error": "slot full"})

    _override(client, _http_booking_service(handler_422))
    request = _appointment(client, auth_headers)
    body = _confirm_book(client, auth_headers, request["id"], "book-f1").json()
    assert body["booked"] is False and body["status"] == "failed"
    assert body["error_code"] == "http_422"
    assert body["confirmation_id"] is None
    assert "011-4155-1234" in body["next_step"]

    def handler_no_id(request):
        return httpx.Response(200, json={"status": "ok"})

    _override(client, _http_booking_service(handler_no_id))
    request2 = _appointment(client, auth_headers)
    body2 = _confirm_book(client, auth_headers, request2["id"], "book-f2").json()
    assert body2["booked"] is False
    assert body2["error_code"] == "http_invalid_response"
    assert body2["confirmation_id"] is None  # token invent nahi hua


# ---- owner scope / auth / injection ------------------------------------------------
def test_cross_user_404_everywhere(client, auth_headers):
    draft = _draft(client, auth_headers)
    request = _appointment(client, auth_headers)
    other = _other_headers(client)
    did, rid = draft["id"], request["id"]
    assert client.get(f"/v1/email-drafts/{did}", headers=other).status_code == 404
    assert (
        client.post(
            f"/v1/email-drafts/{did}/confirm-intent", headers=other, json=SENDER
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/email-drafts/{did}/send",
            headers=other,
            json={
                "confirm_token": "dusre-ka-token-123",
                "idempotency_key": "x1",
                **SENDER,
            },
        ).status_code
        == 404
    )
    assert (
        client.get(f"/v1/appointment-requests/{rid}", headers=other).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/appointment-requests/{rid}/confirm-intent", headers=other
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/appointment-requests/{rid}/book",
            headers=other,
            json={
                "confirm_token": "dusre-ka-token-123",
                "idempotency_key": "x2",
            },
        ).status_code
        == 404
    )
    assert client.get("/v1/email-drafts", headers=other).json() == []
    assert client.get("/v1/appointment-requests", headers=other).json() == []
    # Owner ko ab bhi dikhta hai, haalat badli nahi.
    assert client.get(f"/v1/email-drafts/{did}", headers=auth_headers).json()[
        "status"
    ] == "draft"


def test_auth_required_and_header_injection_rejected(client, auth_headers):
    assert client.get("/v1/email-drafts").status_code == 401
    assert client.get("/v1/appointment-requests").status_code == 401
    assert (
        client.post(
            "/v1/email-drafts",
            json={
                "recipient_email": "sir@example.com",
                "subject": "Hi",
                "body_text": "hello",
            },
        ).status_code
        == 401
    )
    for payload in (
        {  # subject me newline = header injection
            "recipient_email": "sir@example.com",
            "subject": "Hi\r\nBcc: chor@example.com",
            "body_text": "hello",
        },
        {  # recipient me newline
            "recipient_email": "sir@example.com\nBcc: chor@example.com",
            "subject": "Hi",
            "body_text": "hello",
        },
        {  # galat email
            "recipient_email": "sir-at-example",
            "subject": "Hi",
            "body_text": "hello",
        },
    ):
        response = client.post(
            "/v1/email-drafts", headers=auth_headers, json=payload
        )
        assert response.status_code == 422, payload
    response = client.post(
        "/v1/appointment-requests",
        headers=auth_headers,
        json={"provider_name": "Clinic\r\nX-Injected: 1"},
    )
    assert response.status_code == 422


def test_rate_limit_and_body_cap(client, auth_headers):
    settings = Settings(
        _env_file=None,
        ENV="test",
        JOB_SECRET=STRONG,
        MAX_EMAIL_SENDS_PER_USER_PER_DAY=1,
        EMAIL_MAX_BODY_CHARS=100,
    )
    _override(
        client,
        IntegrationService(
            settings=settings,
            email_provider=HttpEmailProvider(
                endpoint="https://mail.example.test/send",
                api_key="test-key-not-real",
                from_address="yash@company.example",
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, json={"id": "rl-msg"})
                ),
            ),
            booking_provider=StubBookingProvider(),
        ),
    )
    too_big = client.post(
        "/v1/email-drafts",
        headers=auth_headers,
        json={
            "recipient_email": "sir@example.com",
            "subject": "Bada",
            "body_text": "x" * 101,
        },
    )
    assert too_big.status_code == 422
    first = _draft(client, auth_headers)
    assert _confirm_send(client, auth_headers, first["id"], "rl-1", sender=HTTP_SENDER).status_code == 200
    second = _draft(client, auth_headers, subject="Dusra")
    limited = _confirm_send(client, auth_headers, second["id"], "rl-2", sender=HTTP_SENDER)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "EMAIL_RATE_LIMITED"


def test_health_integrations_block_no_secret(client):
    body = client.get("/health").json()
    assert body["integrations"] == {
        "email_provider": "none",
        "email_configured": False,
        "booking_provider": "none",
        "booking_configured": False,
    }


# ---- config fail-closed --------------------------------------------------------------
def _prod(**overrides):
    base = {
        "ENV": "production",
        "JOB_SECRET": STRONG,
        "DATABASE_URL": "postgresql+psycopg://u:p@db.example.test:5432/app",
        "AI_PROVIDER": "gemini",
        "GEMINI_API_KEY": "test-key-not-real",
        "AI_RUNTIME_ENABLED": True,
        "AI_RUNTIME_PROVIDER": "local",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_production_provider_none_runs_stub():
    settings = _prod()
    assert settings.EMAIL_PROVIDER == "none"
    assert settings.email_configured is False
    assert settings.booking_configured is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"EMAIL_PROVIDER": "smtp"},  # host/from gayab
        {"EMAIL_PROVIDER": "smtp", "EMAIL_FROM_ADDRESS": "a@example.com"},
        {
            "EMAIL_PROVIDER": "smtp",
            "EMAIL_FROM_ADDRESS": "a@example.com",
            "EMAIL_SMTP_HOST": "smtp.example.com",
            "EMAIL_SMTP_USERNAME": "user",  # password gayab
        },
        {
            "EMAIL_PROVIDER": "smtp",
            "EMAIL_FROM_ADDRESS": "a@example.com",
            "EMAIL_SMTP_HOST": "smtp.example.com",
            "EMAIL_SMTP_USE_TLS": False,  # production me TLS band nahi
        },
        {"EMAIL_PROVIDER": "http", "EMAIL_FROM_ADDRESS": "a@example.com"},
        {
            "EMAIL_PROVIDER": "http",
            "EMAIL_FROM_ADDRESS": "a@example.com",
            "EMAIL_HTTP_ENDPOINT": "https://mail.example.com/send",
            # key gayab
        },
        {
            "EMAIL_PROVIDER": "http",
            "EMAIL_FROM_ADDRESS": "a@example.com",
            "EMAIL_HTTP_ENDPOINT": "https://mail.example.com/send?key=abc",
            "EMAIL_HTTP_API_KEY": "test-key",
        },
        {
            "EMAIL_PROVIDER": "http",
            "EMAIL_FROM_ADDRESS": "a@example.com",
            "EMAIL_HTTP_ENDPOINT": "http://127.0.0.1:8025/send",
            "EMAIL_HTTP_API_KEY": "test-key",  # production me http nahi
        },
        {"BOOKING_PROVIDER": "http"},
        {
            "BOOKING_PROVIDER": "http",
            "BOOKING_HTTP_ENDPOINT": "https://booking.example.com/book",
            # key gayab
        },
    ],
)
def test_production_half_configured_provider_fail_closed(overrides):
    with pytest.raises(ValidationError):
        _prod(**overrides)


def test_production_fully_configured_providers_ok():
    settings = _prod(
        EMAIL_PROVIDER="smtp",
        EMAIL_FROM_ADDRESS="vaani@example.com",
        EMAIL_SMTP_HOST="smtp.example.com",
        EMAIL_SMTP_USERNAME="user",
        EMAIL_SMTP_PASSWORD="test-password-not-real",
        BOOKING_PROVIDER="http",
        BOOKING_HTTP_ENDPOINT="https://booking.example.com/book",
        BOOKING_HTTP_API_KEY="test-key-not-real",
    )
    assert settings.email_configured is True
    assert settings.booking_configured is True
    # Secret repr me kabhi nahi.
    assert "test-password-not-real" not in repr(settings)
    assert "test-key-not-real" not in repr(settings)


# ---- workflow jod ----------------------------------------------------------------------
def _workflow_user(db_session):
    AuthService().register_anonymous_user(db_session)
    return db_session.query(User).order_by(User.created_at.desc()).first()


def _dangerous_workflow(service, db_session, user, tool, action):
    payload = WorkflowCreate(
        goal="ye kaam kar do",
        skill="email" if tool == "send_email" else "doctor",
        intent="email_send" if tool == "send_email" else "doctor_appointment",
        steps=[
            {
                "step_id": "danger",
                "title": "Khatarnak step",
                "kind": "dangerous_proposal",
                "tool": tool,
                "verification": "asal receipt mila",
                "dangerous_action": action,
                "requires_confirmation": True,
                "max_retries": 0,
            }
        ],
    )
    return service.create_custom(db_session, user, payload)


def test_workflow_send_email_gate_then_real_send(db_session):
    user = _workflow_user(db_session)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "wf-msg-1"})

    integration = _http_email_service(handler)
    from app.schemas.integration import EmailDraftCreate

    draft = integration.create_draft(
        db_session,
        user,
        EmailDraftCreate(
            recipient_email="sir@example.com",
            subject="Workflow report",
            body_text="Namaste sir.",
        ),
    )
    # Sender confirmation user pehle de chuka hai (Gmail/Outlook + id).
    draft.sender_provider = HTTP_SENDER["sender_provider"]
    draft.sender_from_address = HTTP_SENDER["sender_from_address"]
    db_session.commit()
    service = WorkflowService(integration_service=integration)
    run = _dangerous_workflow(
        service, db_session, user, "send_email", "send_email"
    )
    service.put_tool_context(
        db_session, user, run, ToolContextPut(email_draft_id=draft.id)
    )
    run, _ = asyncio.run(service.run(db_session, user, run))
    state = service.load_state(user, run)
    assert state.status == "waiting_confirmation"
    assert state.steps[0].attempts == 0
    assert calls == []  # gate bina provider nahi chala
    service.confirm(
        db_session, user, run, step_id="danger", approved=True
    )
    run, _ = asyncio.run(service.run(db_session, user, run))
    state = service.load_state(user, run)
    assert state.status == "done", state.steps[0].detail
    assert "wf-msg-1" in (state.steps[0].detail or "")
    assert len(calls) == 1
    db_session.refresh(draft)
    assert draft.status == "sent"
    audit = db_session.scalar(select(IntegrationAuditEvent))
    assert audit.confirmed_via == "workflow_gate"
    assert audit.outcome == "sent"


def test_workflow_book_appointment_stub_honest_fail(db_session):
    user = _workflow_user(db_session)
    integration = IntegrationService(
        email_provider=StubEmailProvider(),
        booking_provider=StubBookingProvider(),
    )
    from app.schemas.integration import AppointmentRequestCreate

    request = integration.create_appointment(
        db_session,
        user,
        AppointmentRequestCreate(
            provider_name="City Clinic", clinic_phone="011-4155-1234"
        ),
    )
    service = WorkflowService(integration_service=integration)
    run = _dangerous_workflow(
        service, db_session, user, "book_appointment", "book_appointment"
    )
    service.put_tool_context(
        db_session,
        user,
        run,
        ToolContextPut(appointment_request_id=request.id),
    )
    run, _ = asyncio.run(service.run(db_session, user, run))
    assert service.load_state(user, run).status == "waiting_confirmation"
    service.confirm(db_session, user, run, step_id="danger", approved=True)
    run, _ = asyncio.run(service.run(db_session, user, run))
    state = service.load_state(user, run)
    assert state.status == "failed"
    detail = state.steps[0].detail or ""
    assert "account juda nahi hai" in detail
    assert "011-4155-1234" in detail  # next step user ka number
    db_session.refresh(request)
    assert request.status == "requested"  # book ka jhooth nahi


# ---- privacy erasure/export -------------------------------------------------------------
def test_privacy_export_and_erasure_cover_integrations(
    client, auth_headers, db_session
):
    _override(
        client,
        _http_email_service(
            lambda request: httpx.Response(200, json={"id": "priv-msg"})
        ),
    )
    draft = _draft(client, auth_headers)
    _confirm_send(
        client, auth_headers, draft["id"], "priv-1", sender=HTTP_SENDER
    )
    request = _appointment(client, auth_headers)
    _confirm_book(client, auth_headers, request["id"], "priv-2")

    export = client.get("/v1/privacy/export", headers=auth_headers)
    assert export.status_code == 200
    sections = export.json()["sections"]
    for name in (
        "email_drafts",
        "email_send_attempts",
        "appointment_requests",
        "booking_attempts",
    ):
        assert sections[name]["total"] == 1, name
    assert sections["integration_audit_events"]["total"] == 2
    assert "confirm_token_hash" not in export.text

    deleted = client.request(
        "DELETE",
        "/v1/privacy/account",
        headers=auth_headers,
        json={"confirmation": "DELETE_MY_ACCOUNT"},
    )
    assert deleted.status_code == 200, deleted.text
    counts = deleted.json()["deleted_counts"]
    flat = json.dumps(counts)
    for table in (
        "email_drafts",
        "email_send_attempts",
        "appointment_requests",
        "booking_attempts",
        "integration_audit_events",
    ):
        assert table in flat
    for model in (
        EmailDraft,
        EmailSendAttempt,
        AppointmentRequest,
        BookingAttempt,
        IntegrationAuditEvent,
    ):
        assert (
            db_session.scalar(select(func.count()).select_from(model)) == 0
        ), model.__tablename__
