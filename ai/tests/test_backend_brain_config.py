"""Backend config ke brain/mock fail-closed rules.

Backend tests dusre hisse ke scope me hain, isliye ye checks ai/tests me
hain aur backend package ko path se import karte hain. JOB_SECRET wala
fail-closed rule yahan bhi barkarar verify hota hai.
"""

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

pytest.importorskip("pydantic_settings")

from app.config import Settings  # noqa: E402
from pydantic import ValidationError  # noqa: E402

STRONG = "x" * 40


def test_production_mock_fails_closed_even_in_demo_mode():
    with pytest.raises(ValidationError, match="Mock AI"):
        Settings(_env_file=None, ENV="production", JOB_SECRET=STRONG)
    with pytest.raises(ValidationError, match="Mock AI"):
        Settings(_env_file=None, ENV="production", JOB_SECRET=STRONG, AI_DEMO_MODE=True)


def test_development_mock_needs_explicit_demo_mode():
    with pytest.raises(ValidationError, match="AI_DEMO_MODE"):
        Settings(_env_file=None, ENV="development", JOB_SECRET=STRONG)
    settings = Settings(_env_file=None, ENV="development", JOB_SECRET=STRONG, AI_DEMO_MODE=True)
    assert settings.AI_PROVIDER == "mock"


def test_test_environment_demo_still_runs():
    assert Settings(_env_file=None, ENV="test").ENV == "test"


def test_production_real_model_starts_and_gemini_needs_key():
    with pytest.raises(ValidationError, match="GEMINI_API_KEY"):
        Settings(
            _env_file=None,
            ENV="production",
            DATABASE_URL="postgresql+psycopg://u:p@db:5432/saarthi",
            JOB_SECRET=STRONG,
            AI_PROVIDER="gemini",
        )
    settings = Settings(
        _env_file=None,
        ENV="production",
        DATABASE_URL="postgresql+psycopg://u:p@db:5432/saarthi",
        JOB_SECRET=STRONG,
        AI_PROVIDER="gemini",
        GEMINI_API_KEY="test-key",
        AI_RUNTIME_ENABLED=True,
        AI_RUNTIME_PROVIDER="local",
    )
    assert settings.AI_RUNTIME_PROVIDER == "local"


def test_job_secret_fail_closed_rule_unchanged():
    with pytest.raises(ValidationError, match="JOB_SECRET"):
        Settings(_env_file=None, ENV="development", JOB_SECRET="", AI_DEMO_MODE=True)
    with pytest.raises(ValidationError, match="JOB_SECRET"):
        Settings(
            _env_file=None,
            ENV="production",
            JOB_SECRET="dev-job-secret-token",
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="test-key",
        )
