"""Reliability portion proof: retention asal me chalta hai, DB band
par imaandaar 503, model timeout par labelled fallback, frontend
report na aaye to pending TTL se expire, cleanup fail par rollback
aur agla cycle safal, bade data par bounded queries.

Live server/model/retailer NOT VERIFIED — sab test DB + fake hai.
"""

import decimal
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func, select

from app.config import get_settings

settings = get_settings()
NOW = datetime.now(timezone.utc)


def _user(db_session):
    from app.models.user import User

    user = User(is_anonymous=True)
    db_session.add(user)
    db_session.flush()
    return user


def _workflow(db_session, user_id, *, status, updated_at):
    from app.models.workflow import WorkflowRun

    run = WorkflowRun(
        user_id=user_id,
        workflow_key=uuid.uuid4().hex,
        skill="shopping",
        intent="market_search",
        goal="reliability test",
        status=status,
        version=1,
        state_json='{"steps": [{"status": "done"}, {"status": "pending"}]}',
        created_at=updated_at,
        updated_at=updated_at,
    )
    db_session.add(run)
    db_session.flush()
    return run


def _pending(db_session, run, *, status, expires_at, updated_at):
    from app.models.workflow import WorkflowPendingAction

    row = WorkflowPendingAction(
        workflow_run_id=run.id,
        user_id=run.user_id,
        step_id=f"step-{uuid.uuid4().hex[:6]}",
        tool="open_offer",
        status=status,
        command_json="{}",
        expires_at=expires_at,
        created_at=updated_at,
        updated_at=updated_at,
    )
    db_session.add(row)
    db_session.flush()
    return row


def test_retention_cleans_memory_workflow_pending_context_observations(
    client, db_session
):
    from app.models.brain import MemoryConsent, UserMemory
    from app.models.product import Listing, PriceObservation
    from app.models.workflow import (
        WorkflowPendingAction,
        WorkflowRun,
        WorkflowToolContext,
    )

    user = _user(db_session)
    db_session.add(
        MemoryConsent(user_id=user.id, memory_enabled=True, consented_at=NOW)
    )
    expired = UserMemory(
        user_id=user.id, kind="conversation_summary", key="old",
        value="purani baat", expires_at=NOW - timedelta(days=1),
    )
    fresh = UserMemory(
        user_id=user.id, kind="conversation_summary", key="new",
        value="taaza baat", expires_at=NOW + timedelta(days=30),
    )
    forever = UserMemory(
        user_id=user.id, kind="preference", key="color", value="neela",
        expires_at=None,
    )
    db_session.add_all([expired, fresh, forever])

    old_terminal = _workflow(
        db_session, user.id, status="done",
        updated_at=NOW - timedelta(days=settings.WORKFLOW_RETENTION_DAYS + 1),
    )
    old_active = _workflow(
        db_session, user.id, status="paused",
        updated_at=NOW - timedelta(days=settings.WORKFLOW_RETENTION_DAYS + 30),
    )
    db_session.add_all([
        WorkflowToolContext(
            workflow_run_id=old_terminal.id, user_id=user.id,
            context_json='{"offers": []}',
        ),
        WorkflowToolContext(
            workflow_run_id=old_active.id, user_id=user.id,
            context_json='{"offers": []}',
        ),
    ])
    # Terminal workflow ke saath mitne wala pending (taaza bhi).
    _pending(
        db_session, old_terminal, status="reported",
        expires_at=NOW + timedelta(days=1), updated_at=NOW,
    )
    # Active workflow ka TTL-beeta pending: expire hoga, delete nahi
    # (terminal retention abhi nahi beeti) — workflow atka nahi rahega.
    stale = _pending(
        db_session, old_active, status="pending",
        expires_at=NOW - timedelta(minutes=5), updated_at=NOW,
    )
    # Purana terminal pending: retention se delete.
    ancient = _pending(
        db_session, old_active, status="failed",
        expires_at=NOW - timedelta(days=60),
        updated_at=NOW - timedelta(
            days=settings.PENDING_ACTION_RETENTION_DAYS + 1
        ),
    )

    listing = Listing(
        retailer="amazon",
        retailer_product_id=f"REL{uuid.uuid4().hex[:8]}",
        title="Reliability Shoes",
    )
    db_session.add(listing)
    db_session.flush()
    old_obs = PriceObservation(
        listing_id=listing.id, user_id=user.id,
        price=decimal.Decimal("1000.00"), in_stock=True,
        captured_at=NOW - timedelta(days=settings.OBSERVATION_RETENTION_DAYS + 1),
        recorded_at=NOW - timedelta(days=settings.OBSERVATION_RETENTION_DAYS + 1),
    )
    fresh_obs = PriceObservation(
        listing_id=listing.id, user_id=user.id,
        price=decimal.Decimal("900.00"), in_stock=True,
        captured_at=NOW, recorded_at=NOW,
    )
    db_session.add_all([old_obs, fresh_obs])
    db_session.flush()
    ids = {
        "expired": expired.id, "fresh": fresh.id, "forever": forever.id,
        "old_terminal": old_terminal.id, "old_active": old_active.id,
        "stale": stale.id, "ancient": ancient.id,
        "old_obs": old_obs.id, "fresh_obs": fresh_obs.id,
    }

    response = client.post(
        "/internal/jobs/run", headers={"X-Job-Secret": settings.JOB_SECRET}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_expired_memories"] >= 1
    assert body["expired_pending_actions"] >= 1
    assert body["deleted_pending_actions"] >= 2
    assert body["deleted_tool_contexts"] >= 1
    assert body["deleted_workflow_runs"] >= 1
    assert body["deleted_price_observations"] >= 1

    db_session.expire_all()
    # Memory: expired gaya, fresh + bina-expiry + consent bache.
    assert db_session.get(UserMemory, ids["expired"]) is None
    assert db_session.get(UserMemory, ids["fresh"]) is not None
    assert db_session.get(UserMemory, ids["forever"]) is not None
    assert db_session.get(MemoryConsent, user.id) is not None
    # Workflow: terminal purana gaya, active purana bacha (context samet).
    assert db_session.get(WorkflowRun, ids["old_terminal"]) is None
    assert db_session.get(WorkflowRun, ids["old_active"]) is not None
    contexts = db_session.scalar(
        select(func.count()).select_from(WorkflowToolContext).where(
            WorkflowToolContext.workflow_run_id == ids["old_active"]
        )
    )
    assert contexts == 1
    # Pending: stale expire hua (row hai), ancient delete hua.
    stale_row = db_session.get(WorkflowPendingAction, ids["stale"])
    assert stale_row is not None and stale_row.status == "expired"
    assert db_session.get(WorkflowPendingAction, ids["ancient"]) is None
    # Observations: purana gaya, taaza bacha.
    assert db_session.get(PriceObservation, ids["old_obs"]) is None
    assert db_session.get(PriceObservation, ids["fresh_obs"]) is not None

    # Idempotent: dusra run wahi counts dobara nahi ginata.
    again = client.post(
        "/internal/jobs/run", headers={"X-Job-Secret": settings.JOB_SECRET}
    ).json()
    assert again["deleted_expired_memories"] == 0
    assert again["deleted_workflow_runs"] == 0
    assert again["expired_pending_actions"] == 0


def test_cleanup_failure_rolls_back_and_next_cycle_succeeds(db_session):
    """Worker ek cycle fail ho jaye to aadha-mita data nahi bachta;
    agla cycle wahi retention poora karta hai."""
    from app.models.brain import UserMemory
    from app.repositories.maintenance_repo import MaintenanceRepository
    from app.services.maintenance_service import MaintenanceService

    user = _user(db_session)
    memory = UserMemory(
        user_id=user.id, kind="conversation_summary", key="old",
        value="purani", expires_at=NOW - timedelta(days=1),
    )
    db_session.add(memory)
    db_session.commit()  # seed pakka; rollback sirf cleanup ko undo kare
    memory_id = memory.id

    class ExplodingRepo(MaintenanceRepository):
        def delete_old_workflow_runs(self, db, cutoff):
            raise RuntimeError("simulated worker failure")

    try:
        MaintenanceService(ExplodingRepo()).run_cleanup_job(db_session)
        raise AssertionError("cleanup ko fail hona chahiye tha")
    except RuntimeError:
        pass
    db_session.expire_all()
    # Rollback: expired memory abhi bhi hai, aadha cleanup nahi hua.
    assert db_session.get(UserMemory, memory_id) is not None

    result = MaintenanceService().run_cleanup_job(db_session)
    assert result.deleted_expired_memories >= 1
    db_session.expire_all()
    assert db_session.get(UserMemory, memory_id) is None


def test_database_down_is_honest_503_not_500(client, auth_headers):
    from sqlalchemy.exc import OperationalError

    from app.db import get_db

    def broken_db():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        yield  # pragma: no cover

    client.app.dependency_overrides[get_db] = broken_db
    try:
        response = client.get("/v1/workflows", headers=auth_headers)
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "service_unavailable"
        assert response.headers.get("Retry-After") == "5"
        ready = client.get("/health/ready")
        assert ready.status_code == 503
        # Process zinda hai: /health DB ke bina bhi sach batata hai.
        assert client.get("/health").status_code == 200
    finally:
        client.app.dependency_overrides.pop(get_db, None)


class _TimeoutModel:
    name = "timeout_model"

    def __init__(self):
        self.calls = 0

    async def understand(self, message, *, active_flow=None):
        self.calls += 1
        raise TimeoutError("model timeout (fake)")


def test_model_timeout_labelled_rules_fallback(client, auth_headers):
    from app.ai.brain_route import BrainStats, ModelBrainRouter
    from app.routers.brain import get_model_brain_router

    provider = _TimeoutModel()
    values = dict(get_settings().__dict__)
    router = ModelBrainRouter(
        SimpleNamespace(**values),
        provider_factory=lambda: (
            provider,
            {
                "provider": "gemini_chat", "model": "fake", "is_mock": False,
                "is_real_model": True, "configured": True, "detail": "fake",
            },
        ),
        stats=BrainStats(),
    )
    client.app.dependency_overrides[get_model_brain_router] = lambda: router
    try:
        response = client.post(
            "/v1/brain/route",
            headers=auth_headers,
            json={"message": "mujhe runner shoes kharidne hain"},
        )
    finally:
        client.app.dependency_overrides.pop(get_model_brain_router, None)
    assert response.status_code == 200, response.text
    body = response.json()
    # Timeout chhupa nahi: labelled fallback, model ka jhootha daava nahi.
    assert body["brain_source"] in ("rules_fallback", "rules_only")
    assert body["fallback_used"] is True
    assert body["fallback_reason"]
    assert provider.calls >= 1


def test_session_detail_messages_bounded_and_rows_survive(
    client, auth_headers, db_session
):
    from app.models.session import Message
    from app.repositories.session_repo import SessionRepository
    from app.services.auth_service import AuthService
    from app.services.session_service import SessionService

    token = auth_headers["Authorization"].split()[1]
    user = AuthService().authenticate_token(db_session, token)
    session = SessionService().create_session(db_session, user)
    for index in range(10):
        db_session.add(Message(
            session_id=session.id, user_id=user.id, role="user",
            content=f"message {index}",
            created_at=NOW + timedelta(seconds=index),
        ))
    db_session.commit()

    response = client.get(
        f"/v1/sessions/{session.id}",
        headers=auth_headers,
        params={"message_limit": 3},
    )
    assert response.status_code == 200, response.text
    contents = [m["content"] for m in response.json()["messages"]]
    assert contents == ["message 7", "message 8", "message 9"]

    # Internal raasta messages load nahi karta, aur delete-orphan
    # cascade galti se rows bhi nahi mitata.
    loaded = SessionRepository().get_session_by_id(
        db_session, session_id=session.id, user_id=user.id
    )
    assert loaded.messages == []
    db_session.commit()
    total = db_session.scalar(
        select(func.count()).select_from(Message).where(
            Message.session_id == session.id
        )
    )
    assert total == 10


def test_price_history_daily_and_stats_over_many_observations(db_session):
    from app.models.product import Listing, PriceObservation
    from app.services.snapshot_service import SnapshotService

    listing = Listing(
        retailer="amazon",
        retailer_product_id=f"HIST{uuid.uuid4().hex[:8]}",
        title="History Shoes",
    )
    db_session.add(listing)
    db_session.flush()
    # 10 din x 5 observations; har din sabse sasta = 1000 - din.
    for day in range(10):
        for slot in range(5):
            when = NOW - timedelta(days=9 - day, hours=slot)
            db_session.add(PriceObservation(
                listing_id=listing.id,
                price=decimal.Decimal(1000 - day + slot * 10),
                in_stock=True, captured_at=when, recorded_at=when,
            ))
    db_session.flush()

    service = SnapshotService()
    daily = service.get_price_history(
        db_session, listing_id=listing.id, days=30, resolution="daily"
    )
    assert daily.count == 50
    assert len(daily.observations) == 10
    assert daily.min == decimal.Decimal("991.00")
    assert daily.max == decimal.Decimal("1040.00")
    raw = service.get_price_history(
        db_session, listing_id=listing.id, days=30, resolution="raw"
    )
    assert raw.count == 50
    assert len(raw.observations) == 50


def test_workflow_metrics_db_counts_and_sample_label(client, auth_headers, db_session):
    from app.services.auth_service import AuthService

    token = auth_headers["Authorization"].split()[1]
    user = AuthService().authenticate_token(db_session, token)
    _workflow(db_session, user.id, status="done", updated_at=NOW)
    _workflow(db_session, user.id, status="failed", updated_at=NOW)
    _workflow(db_session, user.id, status="paused", updated_at=NOW)
    db_session.commit()

    response = client.get("/v1/workflows/metrics", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert body["done"] == 1 and body["failed"] == 1 and body["active"] == 1
    assert body["steps_sampled_workflows"] == 3
    assert body["steps_by_status"] == {"done": 3, "pending": 3}
    assert body["stuck_by_reason"] == {"paused": 1}


def test_alert_qualifying_cursor_batches_cover_all(db_session):
    from app.models.alert import PriceAlert
    from app.models.product import Listing
    from app.repositories.alert_repo import AlertRepository

    listing = Listing(
        retailer="amazon",
        retailer_product_id=f"ALERT{uuid.uuid4().hex[:8]}",
        title="Alert Shoes",
    )
    db_session.add(listing)
    db_session.flush()
    for _ in range(5):
        owner = _user(db_session)
        db_session.add(PriceAlert(
            user_id=owner.id, listing_id=listing.id,
            target_price=decimal.Decimal("2000.00"), status="active",
            arm_count=1, version=1,
        ))
    db_session.flush()

    repo = AlertRepository()
    seen, after = [], None
    while True:
        batch = repo.get_qualifying_active_alerts_for_listing(
            db_session, listing_id=listing.id,
            price=decimal.Decimal("1500.00"), limit=2, after_id=after,
        )
        if not batch:
            break
        seen.extend(alert.id for alert in batch)
        after = batch[-1].id
    assert len(seen) == 5
    assert len(set(seen)) == 5
