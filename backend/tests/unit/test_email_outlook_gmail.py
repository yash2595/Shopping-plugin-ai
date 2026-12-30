"""Gmail / Outlook SMTP preset + Microsoft Graph email tests.

Sick leave flow provider se alag hai: bolna -> draft -> preview ->
pakki haan -> bhejna. Yahan sirf adapter + config factory proof hai;
confirmation gate/idempotency integration tests me hai. Wahi ek
EmailMessage har provider par chalta hai — provider badalna sirf
config hai, code nahi. Live Outlook/Gmail NOT VERIFIED — fake
transport/factory proof hai, asli credential kabhi nahi.
"""

import json
import logging
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.integrations import build_email_provider
from app.integrations.base import EmailMessage, StubEmailProvider
from app.integrations.email_providers import (
    HttpEmailProvider,
    MicrosoftGraphEmailProvider,
    SmtpEmailProvider,
)

MSG = EmailMessage(
    to_address="hr@example.com",
    subject="Sick leave request",
    body_text="Tabiyat kharab hai, aaj sick leave chahiye.",
    idempotency_key="sick-leave-1",
)
SECRET = "client-secret-not-real"
TOKEN = "access-token-not-real"


def _settings(**overrides):
    base = {"_env_file": None, "EMAIL_FROM_ADDRESS": "yash@example.com"}
    base.update(overrides)
    return Settings(**base)


def _graph_settings(**overrides):
    base = {
        "EMAIL_PROVIDER": "microsoft_graph",
        "EMAIL_GRAPH_TENANT_ID": "tenant-123",
        "EMAIL_GRAPH_CLIENT_ID": "client-123",
        "EMAIL_GRAPH_CLIENT_SECRET": SECRET,
        "EMAIL_GRAPH_USER_ID": "yash@company.example",
    }
    base.update(overrides)
    return _settings(**base)


def _graph_provider(handler, **kwargs):
    return MicrosoftGraphEmailProvider(
        tenant_id="tenant-123",
        client_id="client-123",
        client_secret=SECRET,
        user_id="yash@company.example",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def _token_response(token=TOKEN, expires_in=3600):
    return httpx.Response(
        200, json={"access_token": token, "expires_in": expires_in}
    )


# ---- Gmail / Outlook SMTP preset (sirf config) -----------------------


def test_gmail_preset_host_port_tls_and_name():
    provider = build_email_provider(
        _settings(
            EMAIL_PROVIDER="gmail",
            EMAIL_SMTP_USERNAME="yash@gmail.com",
            EMAIL_SMTP_PASSWORD="app-password-not-real",
        )
    )
    assert provider.name == "gmail"
    assert provider.host == "smtp.gmail.com"
    assert provider.port == 587
    assert provider.use_tls is True


def test_outlook_preset_host_port_tls_and_name():
    provider = build_email_provider(
        _settings(
            EMAIL_PROVIDER="outlook",
            EMAIL_SMTP_USERNAME="yash@company.example",
            EMAIL_SMTP_PASSWORD="password-not-real",
        )
    )
    assert provider.name == "outlook"
    assert provider.host == "smtp.office365.com"
    assert provider.port == 587
    assert provider.use_tls is True


@pytest.mark.parametrize("provider", ["gmail", "outlook"])
def test_gmail_outlook_without_credentials_fail_closed(provider):
    with pytest.raises(ValidationError):
        _settings(EMAIL_PROVIDER=provider)
    with pytest.raises(ValidationError):
        _settings(
            EMAIL_PROVIDER=provider,
            EMAIL_SMTP_USERNAME="yash@example.com",
        )


@pytest.mark.parametrize("provider", ["gmail", "outlook"])
def test_gmail_outlook_without_tls_fail_closed(provider):
    with pytest.raises(ValidationError):
        _settings(
            EMAIL_PROVIDER=provider,
            EMAIL_SMTP_USERNAME="yash@example.com",
            EMAIL_SMTP_PASSWORD="password-not-real",
            EMAIL_SMTP_USE_TLS=False,
        )


# ---- Graph config fail-closed ----------------------------------------


@pytest.mark.parametrize(
    "missing",
    [
        "EMAIL_GRAPH_TENANT_ID",
        "EMAIL_GRAPH_CLIENT_ID",
        "EMAIL_GRAPH_CLIENT_SECRET",
        "EMAIL_GRAPH_USER_ID",
    ],
)
def test_graph_half_config_fail_closed(missing):
    with pytest.raises(ValidationError):
        _graph_settings(**{missing: "" if "SECRET" not in missing else None})


def test_graph_factory_from_config_only_secret_not_in_repr():
    settings = _graph_settings()
    provider = build_email_provider(settings)
    assert provider.name == "microsoft_graph"
    assert provider.user_id == "yash@company.example"
    assert SECRET not in repr(settings)
    assert settings.email_configured is True


# ---- Graph token + sendMail happy path -------------------------------


def test_graph_token_then_sendmail_202_accepted_no_invented_id(caplog):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        # Secret/token URL me kabhi nahi.
        assert SECRET not in str(request.url)
        assert TOKEN not in str(request.url)
        if request.url.host == "login.microsoftonline.com":
            assert request.url.path == "/tenant-123/oauth2/v2.0/token"
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["client_credentials"]
            assert form["client_id"] == ["client-123"]
            assert form["client_secret"] == [SECRET]  # sirf body me
            assert form["scope"] == ["https://graph.microsoft.com/.default"]
            return _token_response()
        assert request.url.host == "graph.microsoft.com"
        assert (
            request.url.path
            == "/v1.0/users/yash@company.example/sendMail"
        )
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        payload = json.loads(request.content)
        assert payload["message"]["subject"] == MSG.subject
        assert payload["message"]["body"] == {
            "contentType": "Text",
            "content": MSG.body_text,
        }
        assert payload["message"]["toRecipients"] == [
            {"emailAddress": {"address": MSG.to_address}}
        ]
        assert payload["saveToSentItems"] is True
        return httpx.Response(202)  # Graph id nahi deta

    with caplog.at_level(logging.DEBUG):
        result = _graph_provider(handler).send(MSG)
    assert result.sent is True
    assert result.provider == "microsoft_graph"
    # Id invent nahi: None + reason me saaf note.
    assert result.provider_message_id is None
    assert "message id nahi diya" in (result.reason or "")
    assert len(calls) == 2
    assert SECRET not in caplog.text
    assert TOKEN not in caplog.text
    assert MSG.to_address not in caplog.text


def test_graph_token_cached_until_expiry_then_refetched():
    now = [1000.0]
    token_calls = []
    send_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            token_calls.append(request)
            return _token_response(
                token=f"token-{len(token_calls)}", expires_in=3600
            )
        send_calls.append(request.headers["Authorization"])
        return httpx.Response(202)

    provider = _graph_provider(handler, time_fn=lambda: now[0])
    assert provider.send(MSG).sent is True
    assert provider.send(MSG).sent is True
    assert len(token_calls) == 1  # cache: dusri baar token nahi manga
    assert send_calls == ["Bearer token-1", "Bearer token-1"]

    now[0] += 3600  # expiry paar (60s skew samet)
    assert provider.send(MSG).sent is True
    assert len(token_calls) == 2
    assert send_calls[-1] == "Bearer token-2"


def test_graph_401_refreshes_token_once_and_sends():
    token_calls = []
    send_statuses = [401, 202]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            token_calls.append(request)
            return _token_response(token=f"token-{len(token_calls)}")
        return httpx.Response(send_statuses.pop(0))

    result = _graph_provider(handler).send(MSG)
    assert result.sent is True
    assert len(token_calls) == 2


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_graph_send_failures_honest_no_sent_no_raw_leak(status, caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            return _token_response()
        return httpx.Response(
            status,
            json={"error": {"message": f"raw provider text {SECRET}"}},
        )

    with caplog.at_level(logging.DEBUG):
        result = _graph_provider(handler).send(MSG)
    assert result.sent is False
    assert result.provider_message_id is None
    assert result.error_code == f"graph_{status}"
    assert "raw provider text" not in (result.reason or "")
    assert SECRET not in (result.reason or "")
    assert SECRET not in caplog.text
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_graph_token_failure_honest_no_send_attempt(status, caplog):
    send_attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(
                status, json={"error_description": f"raw {SECRET}"}
            )
        send_attempts.append(request)
        return httpx.Response(202)

    with caplog.at_level(logging.DEBUG):
        result = _graph_provider(handler).send(MSG)
    assert result.sent is False
    assert result.error_code == f"graph_token_{status}"
    assert send_attempts == []  # token bina bhejne ki koshish nahi
    assert SECRET not in (result.reason or "")
    assert SECRET not in caplog.text


def test_graph_token_invalid_response_fail_closed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"expires_in": 3600})

    result = _graph_provider(handler).send(MSG)
    assert result.sent is False
    assert result.error_code == "graph_token_invalid_response"


def test_graph_unreachable_honest_fail():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    result = _graph_provider(handler).send(MSG)
    assert result.sent is False
    assert result.error_code == "graph_token_unreachable"


# ---- Wahi EmailMessage, har provider ---------------------------------


class _FakeSmtp:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, username, password):
        self.username = username

    def send_message(self, mime, from_addr=None, to_addrs=None):
        _FakeSmtp.sent.append((self.host, mime["Subject"], to_addrs))
        return {}


def test_same_email_message_flow_every_provider():
    _FakeSmtp.sent = []
    gmail = SmtpEmailProvider(
        name="gmail",
        host="smtp.gmail.com",
        port=587,
        from_address="yash@gmail.com",
        username="yash@gmail.com",
        password="app-password-not-real",
        smtp_factory=_FakeSmtp,
    )
    outlook = SmtpEmailProvider(
        name="outlook",
        host="smtp.office365.com",
        port=587,
        from_address="yash@company.example",
        username="yash@company.example",
        password="password-not-real",
        smtp_factory=_FakeSmtp,
    )

    def graph_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            return _token_response()
        return httpx.Response(202)

    def http_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "http-msg-1"})

    providers = [
        gmail,
        outlook,
        _graph_provider(graph_handler),
        HttpEmailProvider(
            endpoint="https://mail.example.com/send",
            api_key="key-not-real",
            from_address="yash@example.com",
            transport=httpx.MockTransport(http_handler),
        ),
    ]
    results = [provider.send(MSG) for provider in providers]
    assert [r.provider for r in results] == [
        "gmail",
        "outlook",
        "microsoft_graph",
        "http",
    ]
    assert all(r.sent for r in results)
    # SMTP Message-ID header record; Graph id None (invent nahi);
    # HTTP provider ki di id.
    assert results[0].provider_message_id
    assert results[1].provider_message_id
    assert results[2].provider_message_id is None
    assert results[3].provider_message_id == "http-msg-1"
    assert _FakeSmtp.sent == [
        ("smtp.gmail.com", MSG.subject, [MSG.to_address]),
        ("smtp.office365.com", MSG.subject, [MSG.to_address]),
    ]

    # Provider none = imaandaar stub, wahi message par bhi sent nahi.
    stub_result = StubEmailProvider().send(MSG)
    assert stub_result.sent is False
    assert stub_result.error_code == "EMAIL_NOT_CONFIGURED"
