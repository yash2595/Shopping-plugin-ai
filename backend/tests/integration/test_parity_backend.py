"""Parity backend proof: saved shortcut (A7), scheduled browser
task (A6), per-site permission (A4 backend).

Owner-scope (dusre ka 404), confirmation gate (delete/cancel aur
dangerous kadam dobara chalane par bhi), emergency pehle, due
claim idempotent (dohra run kabhi nahi), Asia/Kolkata ghadi,
financial site extra confirm, privacy export/erasure.
"""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import AlertNotification
from app.models.parity import ScheduledBrowserTask
from app.services.auth_service import AuthService
from app.services.calendar_service import IST
from app.services.parity_service import ParityService

FUTURE = "2027-01-15T09:00:00+05:30"

SAFE_STEPS = [
    {
        "step_id": "samjho",
        "title": "Baat samjho",
        "kind": "local",
        "tool": "brain_understand",
        "verification": "plan bana",
        "max_retries": 0,
    },
    {
        "step_id": "jawab",
        "title": "Jawab taiyaar karo",
        "kind": "local",
        "tool": "propose_answer",
        "verification": "proposal dikha",
        "depends_on": ["samjho"],
        "max_retries": 0,
    },
]

DANGEROUS_STEPS = [
    {
        "step_id": "taiyaari",
        "title": "Taiyaari",
        "kind": "propose",
        "tool": "propose_answer",
        "verification": "proposal dikha",
        "max_retries": 0,
    },
    {
        "step_id": "kharido",
        "title": "Order karna",
        "kind": "dangerous_proposal",
        "tool": "purchase",
        "verification": "receipt mila",
        "depends_on": ["taiyaari"],
        "dangerous_action": "purchase",
        "max_retries": 0,
    },
]


def _other_headers(db_session: Session) -> dict[str, str]:
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _make_shortcut(client, headers, **overrides):
    payload = {
        "name": "Subah wala kaam",
        "trigger_phrase": "mera subah wala kaam",
        "goal": "subah ki khabar aur mausam batao",
        "skill": "general",
        "intent": "general_question",
        "steps": SAFE_STEPS,
    }
    payload.update(overrides)
    resp = client.post("/v1/shortcuts", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _make_schedule(client, headers, **overrides):
    payload = {
        "title": "Daam jaanch",
        "run_at": FUTURE,
        "recurrence": "none",
        "goal": "ghadi ka daam jaancho",
        "skill": "general",
        "intent": "general_question",
        "steps": SAFE_STEPS,
    }
    payload.update(overrides)
    resp = client.post(
        "/v1/scheduled-tasks", json=payload, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# -- saved shortcuts -------------------------------------------------------


def test_shortcut_crud_and_contract(client, auth_headers):
    created = _make_shortcut(client, auth_headers)
    assert set(created) == {
        "id", "name", "trigger_phrase", "goal", "skill", "intent",
        "dangerous_action", "steps", "has_dangerous_step",
        "source_workflow_run_id", "run_count", "last_run_at",
        "created_at", "updated_at",
    }
    assert created["has_dangerous_step"] is False
    assert created["run_count"] == 0

    listed = client.get("/v1/shortcuts", headers=auth_headers)
    assert [s["id"] for s in listed.json()["shortcuts"]] == [created["id"]]

    patched = client.patch(
        f"/v1/shortcuts/{created['id']}",
        json={"name": "Subah ka kaam", "goal": "mausam batao"},
        headers=auth_headers,
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Subah ka kaam"
    assert patched.json()["goal"] == "mausam batao"


def test_shortcut_duplicate_trigger_rejected(client, auth_headers):
    _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts",
        json={
            "name": "Doosra",
            "trigger_phrase": "Mera  Subah wala kaam!",
            "goal": "kuch aur",
            "skill": "general",
            "intent": "general_question",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "SHORTCUT_TRIGGER_EXISTS"


def test_shortcut_other_user_404_and_unauth_401(
    client, auth_headers, db_session
):
    created = _make_shortcut(client, auth_headers)
    other = _other_headers(db_session)
    for method, path, body in [
        ("get", f"/v1/shortcuts/{created['id']}", None),
        ("patch", f"/v1/shortcuts/{created['id']}", {"name": "X"}),
        ("post", f"/v1/shortcuts/{created['id']}/run", {}),
        ("post", f"/v1/shortcuts/{created['id']}/delete",
         {"confirmed": True}),
    ]:
        resp = getattr(client, method)(
            path, json=body, headers=other
        ) if body is not None else getattr(client, method)(
            path, headers=other
        )
        assert resp.status_code == 404, (method, path, resp.text)
    assert client.get(
        "/v1/shortcuts", headers=other
    ).json()["shortcuts"] == []
    # Bol se bhi dusre ka shortcut nahi chalta.
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        json={"phrase": "mera subah wala kaam chalao"},
        headers=other,
    )
    assert resp.status_code == 404
    for path in ("/v1/shortcuts", "/v1/scheduled-tasks",
                 "/v1/site-permissions"):
        assert client.get(path).status_code == 401


def test_shortcut_delete_needs_confirmation(client, auth_headers):
    created = _make_shortcut(client, auth_headers)
    for body in ({}, {"confirmed": False}, {"confirmed": "true"}):
        resp = client.post(
            f"/v1/shortcuts/{created['id']}/delete",
            json=body,
            headers=auth_headers,
        )
        assert resp.status_code in (409, 422), resp.text
        assert len(
            client.get("/v1/shortcuts", headers=auth_headers)
            .json()["shortcuts"]
        ) == 1
    resp = client.post(
        f"/v1/shortcuts/{created['id']}/delete",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": created["id"]}


def test_shortcut_run_by_phrase_creates_fresh_workflow(
    client, auth_headers
):
    created = _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        json={"phrase": "Bhai, mera subah wala kaam chalao please"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["shortcut_id"] == created["id"]
    assert body["workflow_status"] == "done"
    assert body["needs_confirmation"] is False

    again = client.post(
        f"/v1/shortcuts/{created['id']}/run",
        json={},
        headers=auth_headers,
    )
    assert again.status_code == 200
    # Har baar naya workflow, purana dobara nahi chalta.
    assert again.json()["workflow_id"] != body["workflow_id"]
    read = client.get(
        f"/v1/shortcuts/{created['id']}", headers=auth_headers
    ).json()
    assert read["run_count"] == 2
    assert read["last_run_at"] is not None


def test_shortcut_dangerous_gate_every_run(client, auth_headers):
    created = _make_shortcut(
        client,
        auth_headers,
        name="Order wala",
        trigger_phrase="mera order wala kaam",
        goal="ye wala order kar do",
        skill="shopping",
        intent="requirements",
        steps=DANGEROUS_STEPS,
    )
    assert created["has_dangerous_step"] is True
    for _ in range(2):
        resp = client.post(
            f"/v1/shortcuts/{created['id']}/run",
            json={},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["workflow_status"] == "waiting_confirmation"
        assert body["needs_confirmation"] is True
        workflow = client.get(
            f"/v1/workflows/{body['workflow_id']}", headers=auth_headers
        ).json()
        buy = [s for s in workflow["steps"] if s["step_id"] == "kharido"][0]
        assert buy["confirmed"] is False
        assert buy["status"] == "waiting_confirmation"


def test_shortcut_from_workflow_resets_confirmation(
    client, auth_headers
):
    workflow = client.post(
        "/v1/workflows",
        json={
            "goal": "ye wala order kar do",
            "skill": "shopping",
            "intent": "requirements",
            "steps": DANGEROUS_STEPS,
        },
        headers=auth_headers,
    ).json()
    client.post(
        f"/v1/workflows/{workflow['id']}/run", headers=auth_headers
    )
    confirmed = client.post(
        f"/v1/workflows/{workflow['id']}/confirm",
        json={"step_id": "kharido", "approved": True},
        headers=auth_headers,
    )
    assert confirmed.status_code == 200, confirmed.text

    shortcut = client.post(
        "/v1/shortcuts",
        json={
            "name": "Order shortcut",
            "trigger_phrase": "order shortcut chalao",
            "from_workflow_id": workflow["id"],
        },
        headers=auth_headers,
    )
    assert shortcut.status_code == 201, shortcut.text
    assert shortcut.json()["source_workflow_run_id"] == workflow["id"]
    assert shortcut.json()["has_dangerous_step"] is True

    resp = client.post(
        f"/v1/shortcuts/{shortcut.json()['id']}/run",
        json={},
        headers=auth_headers,
    )
    # Purani haan copy nahi hui: gate phir laga.
    assert resp.json()["workflow_status"] == "waiting_confirmation"


def test_shortcut_emergency_phrase_first(client, auth_headers):
    _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        json={"phrase": "mera subah wala kaam, seene me dard ho raha hai"},
        headers=auth_headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "emergency_first"
    assert "112" in resp.json()["error"]["message"]
    workflows = client.get("/v1/workflows", headers=auth_headers).json()
    assert workflows == []


def test_shortcut_phrase_not_found_and_ambiguous(client, auth_headers):
    _make_shortcut(client, auth_headers)
    _make_shortcut(
        client,
        auth_headers,
        name="Shaam wala",
        trigger_phrase="mera shaam wala kaam",
    )
    missing = client.post(
        "/v1/shortcuts/run-by-phrase",
        json={"phrase": "kuch ajnabee bol"},
        headers=auth_headers,
    )
    assert missing.status_code == 404
    ambiguous = client.post(
        "/v1/shortcuts/run-by-phrase",
        json={
            "phrase": "mera subah wala kaam aur mera shaam wala kaam"
        },
        headers=auth_headers,
    )
    # Dono trigger ek jitne lambe: andaza nahi, saaf sawaal.
    assert ambiguous.status_code == 409
    assert ambiguous.json()["error"]["code"] == "SHORTCUT_AMBIGUOUS"


def test_shortcut_invalid_steps_rejected(client, auth_headers):
    cycle = [
        {**SAFE_STEPS[0], "depends_on": ["jawab"]},
        SAFE_STEPS[1],
    ]
    for steps in (
        cycle,
        [SAFE_STEPS[0], SAFE_STEPS[0]],
        [{**SAFE_STEPS[0], "depends_on": ["gayab"]}],
    ):
        resp = client.post(
            "/v1/shortcuts",
            json={
                "name": "Galat",
                "trigger_phrase": f"galat bol {uuid.uuid4().hex[:6]}",
                "goal": "galat kaam",
                "skill": "general",
                "intent": "general_question",
                "steps": steps,
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422, resp.text


# -- scheduled browser tasks ------------------------------------------------


def test_schedule_crud_pause_resume_cancel(client, auth_headers):
    created = _make_schedule(client, auth_headers)
    assert created["status"] == "active"
    assert created["timezone_name"] == "Asia/Kolkata"
    assert created["next_run_at"] == created["run_at"]

    paused = client.patch(
        f"/v1/scheduled-tasks/{created['id']}",
        json={"status": "paused"},
        headers=auth_headers,
    )
    assert paused.json()["status"] == "paused"
    resumed = client.patch(
        f"/v1/scheduled-tasks/{created['id']}",
        json={"status": "active"},
        headers=auth_headers,
    )
    assert resumed.json()["status"] == "active"

    unconfirmed = client.post(
        f"/v1/scheduled-tasks/{created['id']}/cancel",
        json={"confirmed": False},
        headers=auth_headers,
    )
    assert unconfirmed.status_code == 409
    cancelled = client.post(
        f"/v1/scheduled-tasks/{created['id']}/cancel",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["next_run_at"] is None


def test_schedule_past_naive_and_timezone_rejected(client, auth_headers):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    for overrides in (
        {"run_at": past},
        {"run_at": "2027-01-15T09:00:00"},
        {"timezone_name": "UTC"},
        {"recurrence": "monthly"},
    ):
        payload = {
            "title": "Galat",
            "run_at": FUTURE,
            "goal": "kaam",
            "skill": "general",
            "intent": "general_question",
        }
        payload.update(overrides)
        resp = client.post(
            "/v1/scheduled-tasks", json=payload, headers=auth_headers
        )
        assert resp.status_code == 422, (overrides, resp.text)


def test_schedule_from_shortcut_and_other_user_404(
    client, auth_headers, db_session
):
    shortcut = _make_shortcut(client, auth_headers)
    created = _make_schedule(
        client,
        auth_headers,
        title="Subah schedule",
        shortcut_id=shortcut["id"],
        goal=None,
        skill=None,
        intent=None,
        steps=None,
    )
    assert created["shortcut_id"] == shortcut["id"]
    assert created["goal"] == shortcut["goal"]

    other = _other_headers(db_session)
    assert client.get(
        f"/v1/scheduled-tasks/{created['id']}", headers=other
    ).status_code == 404
    assert client.patch(
        f"/v1/scheduled-tasks/{created['id']}",
        json={"status": "paused"},
        headers=other,
    ).status_code == 404
    # Dusre ke shortcut se schedule bhi nahi banta.
    resp = client.post(
        "/v1/scheduled-tasks",
        json={
            "title": "Chori",
            "run_at": FUTURE,
            "shortcut_id": shortcut["id"],
        },
        headers=other,
    )
    assert resp.status_code == 404


def _force_due(db_session, task_id, due_at):
    row = db_session.get(ScheduledBrowserTask, uuid.UUID(task_id))
    row.run_at = due_at
    row.next_run_at = due_at
    db_session.commit()
    return row


def test_schedule_due_fires_once_with_notification(
    client, auth_headers, db_session
):
    created = _make_schedule(client, auth_headers)
    due = datetime.now(timezone.utc) - timedelta(minutes=5)
    _force_due(db_session, created["id"], due)

    service = ParityService()
    first = service.process_due_scheduled(db_session)
    assert first["scheduled_tasks_fired"] == 1
    assert first["scheduled_workflows_created"] == 1
    assert first["scheduled_notifications_created"] == 1
    second = service.process_due_scheduled(db_session)
    assert second["scheduled_tasks_fired"] == 0
    assert second["scheduled_notifications_created"] == 0

    read = client.get(
        f"/v1/scheduled-tasks/{created['id']}", headers=auth_headers
    ).json()
    assert read["status"] == "done"
    assert read["run_count"] == 1
    assert read["last_workflow_run_id"] is not None
    assert read["last_result"] == "workflow_created"

    notes = list(
        db_session.scalars(
            select(AlertNotification).where(
                AlertNotification.kind == "scheduled_task"
            )
        ).all()
    )
    assert len(notes) == 1
    assert notes[0].payload["workflow_id"] == read["last_workflow_run_id"]


def test_schedule_daily_advances_in_ist_and_collapses_missed(
    client, auth_headers, db_session
):
    created = _make_schedule(
        client, auth_headers, recurrence="daily"
    )
    # 15 Jan 09:00 IST due tha; worker 18 Jan 10:00 IST par utha.
    due = datetime(2027, 1, 15, 9, 0, tzinfo=IST)
    _force_due(db_session, created["id"], due.astimezone(timezone.utc))
    now = datetime(2027, 1, 18, 10, 0, tzinfo=IST).astimezone(
        timezone.utc
    )
    result = ParityService().process_due_scheduled(
        db_session, now=now
    )
    assert result["scheduled_tasks_fired"] == 1
    assert result["scheduled_notifications_created"] == 1
    read = client.get(
        f"/v1/scheduled-tasks/{created['id']}", headers=auth_headers
    ).json()
    assert read["status"] == "active"
    nxt = datetime.fromisoformat(read["next_run_at"]).astimezone(IST)
    assert (nxt.day, nxt.hour, nxt.minute) == (19, 9, 0)


def test_schedule_paused_and_cancelled_never_fire(
    client, auth_headers, db_session
):
    paused = _make_schedule(client, auth_headers, title="Ruka hua")
    client.patch(
        f"/v1/scheduled-tasks/{paused['id']}",
        json={"status": "paused"},
        headers=auth_headers,
    )
    cancelled = _make_schedule(client, auth_headers, title="Band")
    client.post(
        f"/v1/scheduled-tasks/{cancelled['id']}/cancel",
        json={"confirmed": True},
        headers=auth_headers,
    )
    due = datetime.now(timezone.utc) - timedelta(minutes=5)
    for task in (paused, cancelled):
        row = db_session.get(
            ScheduledBrowserTask, uuid.UUID(task["id"])
        )
        row.next_run_at = due
    db_session.commit()
    result = ParityService().process_due_scheduled(db_session)
    assert result["scheduled_tasks_fired"] == 0


def test_schedule_dangerous_waits_for_confirmation(
    client, auth_headers, db_session
):
    created = _make_schedule(
        client,
        auth_headers,
        title="Order schedule",
        goal="ye wala order kar do",
        skill="shopping",
        intent="requirements",
        steps=DANGEROUS_STEPS,
    )
    assert created["has_dangerous_step"] is True
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    _force_due(db_session, created["id"], due)
    result = asyncio.run(
        ParityService().run_due_scheduled(db_session)
    )
    assert result["scheduled_tasks_fired"] == 1
    read = client.get(
        f"/v1/scheduled-tasks/{created['id']}", headers=auth_headers
    ).json()
    assert read["last_result"] == "waiting_confirmation"
    note = db_session.scalars(
        select(AlertNotification).where(
            AlertNotification.kind == "scheduled_task"
        )
    ).first()
    assert note.payload["needs_confirmation"] is True
    assert "haan" in note.body


def test_schedule_and_shortcut_blocked_site_never_runs(
    client, auth_headers, db_session
):
    client.put(
        "/v1/site-permissions",
        json={"host": "bad.example", "permission": "block"},
        headers=auth_headers,
    )
    shortcut = _make_shortcut(
        client,
        auth_headers,
        name="Band site wala",
        trigger_phrase="band site wala kaam",
        goal="https://bad.example/deal dekho",
    )
    resp = client.post(
        f"/v1/shortcuts/{shortcut['id']}/run",
        json={},
        headers=auth_headers,
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "SITE_NOT_ALLOWED"

    created = _make_schedule(
        client,
        auth_headers,
        title="Band site schedule",
        goal="https://sub.bad.example/deal dekho",
    )
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    _force_due(db_session, created["id"], due)
    result = ParityService().process_due_scheduled(db_session)
    assert result["scheduled_tasks_fired"] == 1
    assert result["scheduled_blocked"] == 1
    assert result["scheduled_workflows_created"] == 0
    read = client.get(
        f"/v1/scheduled-tasks/{created['id']}", headers=auth_headers
    ).json()
    assert read["last_result"] == "blocked_site"
    assert read["last_workflow_run_id"] is None


# -- per-site permissions ----------------------------------------------------


def test_site_permission_crud_upsert_and_delete_gate(
    client, auth_headers, db_session
):
    created = client.put(
        "/v1/site-permissions",
        json={
            "host": "https://Shop.Example/path?q=1",
            "permission": "confirm",
            "note": "pehle poochna",
        },
        headers=auth_headers,
    )
    assert created.status_code == 200, created.text
    assert created.json()["host"] == "shop.example"
    assert created.json()["financial"] is False

    updated = client.put(
        "/v1/site-permissions",
        json={"host": "shop.example", "permission": "allow"},
        headers=auth_headers,
    )
    assert updated.json()["id"] == created.json()["id"]
    assert updated.json()["permission"] == "allow"
    listed = client.get(
        "/v1/site-permissions", headers=auth_headers
    ).json()["site_permissions"]
    assert len(listed) == 1

    other = _other_headers(db_session)
    assert client.get(
        "/v1/site-permissions", headers=other
    ).json()["site_permissions"] == []
    assert client.post(
        f"/v1/site-permissions/{created.json()['id']}/delete",
        json={"confirmed": True},
        headers=other,
    ).status_code == 404

    unconfirmed = client.post(
        f"/v1/site-permissions/{created.json()['id']}/delete",
        json={},
        headers=auth_headers,
    )
    assert unconfirmed.status_code == 409
    deleted = client.post(
        f"/v1/site-permissions/{created.json()['id']}/delete",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert deleted.status_code == 200


def test_site_check_policy_decisions(client, auth_headers):
    def check(url, action="read"):
        resp = client.post(
            "/v1/site-permissions/check",
            json={"url": url, "action": action},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    # Koi rule nahi: aam site padhna theek, kharid par confirm.
    assert check("https://shop.example")["allowed"] is True
    assert check("https://shop.example")["needs_confirmation"] is False
    assert check(
        "https://shop.example", "purchase"
    )["needs_confirmation"] is True
    # Financial site: bina rule ke bhi extra confirm.
    bank = check("https://mybank.example")
    assert bank["financial"] is True
    assert bank["needs_confirmation"] is True
    # Private/local pata hamesha band.
    assert check("http://127.0.0.1/admin")["allowed"] is False
    assert check("http://router.local")["allowed"] is False

    client.put(
        "/v1/site-permissions",
        json={"host": "bad.example", "permission": "block"},
        headers=auth_headers,
    )
    blocked = check("https://sub.bad.example/x")
    assert blocked["allowed"] is False
    assert blocked["permission"] == "block"

    client.put(
        "/v1/site-permissions",
        json={"host": "mybank.example", "permission": "allow"},
        headers=auth_headers,
    )
    # Allow ke baad bhi financial extra confirm nahi hatta.
    assert check("https://mybank.example")["needs_confirmation"] is True
    # Allow list hai to uske bahar ki site par izaazat pehle.
    outside = check("https://other.example")
    assert outside["allowed"] is False
    assert outside["needs_confirmation"] is True

    client.put(
        "/v1/site-permissions",
        json={"host": "other.example", "permission": "confirm"},
        headers=auth_headers,
    )
    confirm = check("https://other.example")
    assert confirm["allowed"] is True
    assert confirm["needs_confirmation"] is True
    assert confirm["permission"] == "confirm"


def test_site_permission_invalid_and_private_host_rejected(
    client, auth_headers
):
    for host in ("bad host", "example", "127.0.0.1", "localhost",
                 "router.local"):
        resp = client.put(
            "/v1/site-permissions",
            json={"host": host, "permission": "allow"},
            headers=auth_headers,
        )
        assert resp.status_code == 422, (host, resp.text)


# -- privacy + maintenance ----------------------------------------------------


def test_privacy_export_and_erasure_include_parity(
    client, auth_headers
):
    _make_shortcut(client, auth_headers)
    _make_schedule(client, auth_headers)
    client.put(
        "/v1/site-permissions",
        json={"host": "shop.example", "permission": "confirm"},
        headers=auth_headers,
    )
    exported = client.get("/v1/privacy/export", headers=auth_headers)
    assert exported.status_code == 200, exported.text
    sections = exported.json()["sections"]
    assert sections["saved_shortcuts"]["total"] == 1
    assert sections["scheduled_browser_tasks"]["total"] == 1
    assert sections["site_permission_rules"]["total"] == 1
    assert "last_claimed_for" not in str(
        sections["scheduled_browser_tasks"]
    )

    deleted = client.request(
        "DELETE",
        "/v1/privacy/account",
        json={"confirmation": "DELETE_MY_ACCOUNT"},
        headers=auth_headers,
    )
    assert deleted.status_code == 200, deleted.text
    counts = deleted.json()["deleted_counts"]
    assert counts["saved_shortcuts"] == 1
    assert counts["scheduled_browser_tasks"] == 1
    assert counts["site_permission_rules"] == 1


def test_maintenance_job_fires_due_schedule_once(
    client, auth_headers, db_session
):
    created = _make_schedule(client, auth_headers)
    due = datetime.now(timezone.utc) - timedelta(minutes=1)
    _force_due(db_session, created["id"], due)
    from app.services.maintenance_service import MaintenanceService

    result = MaintenanceService().run_cleanup_job(db_session)
    assert result.scheduled_tasks_fired == 1
    assert result.scheduled_notifications_created == 1
    again = MaintenanceService().run_cleanup_job(db_session)
    assert again.scheduled_tasks_fired == 0
    assert again.scheduled_notifications_created == 0
