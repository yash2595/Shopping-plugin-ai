"""Portion 2 production setup: config fail-closed, proxy IP, request id,
structured log, health/readiness farak, backup URL roop."""

import json
import logging

import pytest
from pydantic import ValidationError

from app.backup import _libpq_url
from app.config import Settings
from app.main import IpRateLimit
from app.observability import JsonFormatter

STRONG = "x" * 40


def _prod(**overrides):
    base = {
        "ENV": "production",
        "JOB_SECRET": STRONG,
        "DATABASE_URL": "postgresql+psycopg://u:p@db.internal:5432/saarthi",
        "AI_PROVIDER": "gemini",
        "GEMINI_API_KEY": "test-key-not-real",
        "AI_RUNTIME_ENABLED": True,
        "AI_RUNTIME_PROVIDER": "local",
    }
    base.update(overrides)
    return Settings(**base)


def test_production_requires_explicit_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            ENV="production",
            JOB_SECRET=STRONG,
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="k",
            AI_RUNTIME_ENABLED=True,
            AI_RUNTIME_PROVIDER="local",
        )


def test_production_requires_brain_runtime():
    with pytest.raises(ValidationError):
        _prod(AI_RUNTIME_ENABLED=False)


def test_production_config_ok_with_real_model():
    assert _prod().ENV == "production"


def test_trusted_proxy_ips_must_be_ips():
    with pytest.raises(ValidationError):
        _prod(TRUSTED_PROXY_IPS=("not-an-ip",))


def _scope(peer, forwarded=None):
    headers = []
    if forwarded:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    return {"client": (peer, 1234), "headers": headers}


def test_forwarded_for_ignored_without_trusted_proxy(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "[]")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        # Attacker apna IP chhupane ke liye XFF bana raha hai — mana nahi jayega.
        assert IpRateLimit.client_ip(_scope("9.9.9.9", "1.1.1.1")) == "9.9.9.9"
    finally:
        get_settings.cache_clear()


def test_forwarded_for_used_behind_trusted_proxy(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", '["10.0.0.1"]')
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        assert IpRateLimit.client_ip(_scope("10.0.0.1", "1.1.1.1, 10.0.0.1")) == "1.1.1.1"
        # Seedha aaya client proxy nahi hai to XFF ignore.
        assert IpRateLimit.client_ip(_scope("9.9.9.9", "1.1.1.1")) == "9.9.9.9"
    finally:
        get_settings.cache_clear()


def test_request_id_header_and_no_query_in_access_log(client):
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger("saarthi.access")
    handler = Capture(level=logging.INFO)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.disabled = False
    try:
        response = client.get("/health?token=should-not-appear")
    finally:
        logger.removeHandler(handler)
    assert response.status_code == 200
    assert response.headers["x-request-id"]
    assert records and records[-1].path == "/health"
    assert "should-not-appear" not in records[-1].getMessage()


def test_client_request_id_echoed_when_safe(client):
    response = client.get("/health", headers={"X-Request-ID": "my-trace-id-123"})
    assert response.headers["x-request-id"] == "my-trace-id-123"
    bad = client.get("/health", headers={"X-Request-ID": "bad id with spaces!!"})
    assert bad.headers["x-request-id"] != "bad id with spaces!!"


def test_health_is_liveness_ready_checks_db(client):
    assert client.get("/health").status_code == 200
    assert client.get("/health/ready").status_code == 200


def test_json_log_formatter_whitelists_fields():
    record = logging.LogRecord(
        "saarthi.access", logging.INFO, __file__, 1, "request", (), None
    )
    record.method = "GET"
    record.path = "/health"
    record.status = 200
    record.authorization = "Bearer secret-token"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["path"] == "/health"
    assert "secret-token" not in json.dumps(payload)


def test_backup_url_converted_to_libpq():
    assert _libpq_url("postgresql+psycopg://u:p@h:5432/db").startswith(
        "postgresql://u:p@h:5432/db"
    )
