"""Pending-action waiting state proof: command bante hi step done
NAHI hota.

Browser-action step waiting_external rehta hai, workflow bhi
waiting_external (FRONTEND_REPORT_WAIT), dependents report tak nahi
chalte. Report success par step done aur dependent chal sakta hai;
fail/expired par step failed, dependents cancelled, workflow status
dobara hisaab. Expiry list/read par bhi imaandaar fail. Dobara report
409, dusre user ka command 404 — dono barkarar. Metrics me
waiting_external active gina jata hai.
"""

import uuid
from datetime import datetime, timedelta, timezone

OFFERS = [
    {
        "title": "Runner Shoes Blue",
        "retailer": "amazon",
        "url": "https://www.amazon.in/runner-blue/dp/B001",
        "price_inr": "1499.00",
        "rating": "4.5",
        "rating_count": 800,
        "in_stock": True,
    },
    {
        "title": "Runner Shoes Red",
        "retailer": "flipkart",
        "url": "https://www.flipkart.com/runner-red/p/itm1",
        "price_inr": "1999.00",
        "rating": "4.2",
        "rating_count": 1200,
        "in_stock": True,
    },
]

REVIEWS = [
    {"rating": 5, "text": "Battery backup is excellent and charging is fast"},
    {"rating": 4, "text": "Camera photo quality is great for the price"},
]


def _step(step_id, tool, depends_on=None, **extra):
    step = {
        "step_id": step_id,
        "title": step_id,
        "kind": "tool",
        "tool": tool,
        "verification": "record me saaf ho",
        "depends_on": depends_on or [],
        "max_retries": 2,
    }
    step.update(extra)
    return step


def _create(client, headers, steps):
    response = client.post(
        "/v1/workflows",
        headers=headers,
        json={
            "goal": "runner shoes reviews dekhne hain",
            "skill": "shopping",
            "intent": "open_offer",
            "understood": "Product kholkar reviews dekhne hain.",
            "steps": steps,
        },
    )
    assert response.status_code == 201, response.text
    wid = response.json()["id"]
    put = client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=headers,
        json={"query": "runner shoes", "budget_inr": "2000.00", "offers": OFFERS},
    )
    assert put.status_code == 200, put.text
    return wid


def _chain(client, headers):
    return _create(
        client,
        headers,
        [
            _step("open", "open_offer"),
            _step("scroll", "scroll_to_reviews", ["open"]),
            _step("capture", "capture_reviews", ["scroll"]),
            _step("analyze", "analyze_reviews", ["capture"]),
        ],
    )


def _get(client, headers, wid):
    response = client.get(f"/v1/workflows/{wid}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _steps(body):
    return {s["step_id"]: s for s in body["steps"]}


def _pending(client, headers, wid):
    response = client.get(
        f"/v1/workflows/{wid}/pending-actions?only_pending=true",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return {row["tool"]: row for row in response.json()}


def _report(client, headers, wid, action_id, payload):
    return client.post(
        f"/v1/workflows/{wid}/pending-actions/{action_id}/report",
        headers=headers,
        json=payload,
    )


def _expire(db_session, action_id):
    from sqlalchemy import update

    from app.models.workflow import WorkflowPendingAction

    db_session.execute(
        update(WorkflowPendingAction)
        .where(WorkflowPendingAction.id == uuid.UUID(action_id))
        .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    )
    db_session.commit()


def test_command_created_step_waiting_external_not_done(client, auth_headers):
    wid = _chain(client, auth_headers)
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    assert ran.status_code == 200, ran.text
    body = ran.json()
    steps = _steps(body)
    assert body["status"] == "waiting_external"
    assert body["pause_code"] == "FRONTEND_REPORT_WAIT"
    assert steps["open"]["status"] == "waiting_external"
    assert steps["open"]["attempts"] == 1  # retries ke bawjud ek koshish
    assert "abhi hua nahi" in steps["open"]["detail"]
    for step_id in ("scroll", "capture", "analyze"):
        assert steps[step_id]["status"] == "pending"
        assert steps[step_id]["attempts"] == 0
    assert set(_pending(client, auth_headers, wid)) == {"open_offer"}

    # Dobara run: waiting step retry nahi, duplicate command nahi,
    # version bhi nahi badhta.
    again = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    assert again.json()["status"] == "waiting_external"
    assert again.json()["version"] == body["version"]
    assert _steps(again.json())["open"]["attempts"] == 1
    assert len(_pending(client, auth_headers, wid)) == 1


def test_report_success_step_done_dependent_runs(client, auth_headers):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    before = _get(client, auth_headers, wid)
    pending = _pending(client, auth_headers, wid)

    opened = _report(
        client, auth_headers, wid, pending["open_offer"]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert opened.status_code == 200, opened.text

    body = _get(client, auth_headers, wid)
    assert _steps(body)["open"]["status"] == "done"
    assert body["status"] == "pending"
    assert body["version"] > before["version"]
    record = [r for r in body["records"] if r["step_id"] == "open"][-1]
    assert record["status"] == "done"
    assert record["white_box"]["done"]

    # Dependent ab chal sakta hai: resume par scroll command.
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    assert body["status"] == "waiting_external"
    assert _steps(body)["scroll"]["status"] == "waiting_external"
    assert _steps(body)["capture"]["status"] == "pending"
    assert set(_pending(client, auth_headers, wid)) == {"scroll_to_reviews"}


def test_report_fail_step_failed_dependents_cancelled(client, auth_headers):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)

    failed = _report(
        client, auth_headers, wid, pending["open_offer"]["id"],
        {"success": False, "detail": "Page load nahi hua"},
    )
    assert failed.status_code == 200, failed.text
    body = _get(client, auth_headers, wid)
    steps = _steps(body)
    assert steps["open"]["status"] == "failed"
    assert steps["open"]["detail"] == "Page load nahi hua"
    for step_id in ("scroll", "capture", "analyze"):
        assert steps[step_id]["status"] == "cancelled"
    assert body["status"] == "failed"
    record = [r for r in body["records"] if r["step_id"] == "open"][-1]
    assert record["status"] == "failed"
    assert record["white_box"]["failed"] == "Page load nahi hua"

    # Dobara report 409 barkarar, step sach nahi badalta.
    again = _report(
        client, auth_headers, wid, pending["open_offer"]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert again.status_code == 409
    assert _steps(_get(client, auth_headers, wid))["open"]["status"] == "failed"


def test_expired_on_list_and_read_fails_step_honestly(
    client, auth_headers, db_session
):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    _expire(db_session, pending["open_offer"]["id"])

    # Pending list par expiry: command pending me nahi, step failed.
    assert _pending(client, auth_headers, wid) == {}
    body = _get(client, auth_headers, wid)
    steps = _steps(body)
    assert steps["open"]["status"] == "failed"
    assert steps["open"]["error_code"] == "PENDING_ACTION_EXPIRED"
    assert steps["scroll"]["status"] == "cancelled"
    assert body["status"] == "failed"

    # Workflow list par bhi wahi sach (waiting_external atka nahi).
    listed = client.get("/v1/workflows", headers=auth_headers).json()
    mine = [w for w in listed if w["id"] == wid][0]
    assert mine["status"] == "failed"

    # Resume par naya command bankar dobara koshish ho sakti hai.
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    assert body["status"] == "waiting_external"
    assert _steps(body)["open"]["status"] == "waiting_external"
    assert _steps(body)["open"]["attempts"] == 2
    assert set(_pending(client, auth_headers, wid)) == {"open_offer"}


def test_expired_on_workflow_read_without_pending_list(
    client, auth_headers, db_session
):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    _expire(db_session, pending["open_offer"]["id"])

    # Seedha workflow read: response me hi step failed, stale waiting
    # nahi (version aur steps aapas me sach bolte hain).
    body = _get(client, auth_headers, wid)
    assert _steps(body)["open"]["status"] == "failed"
    assert body["status"] == "failed"
    assert body["pending_actions"] == []


def test_metrics_waiting_external_is_active(client, auth_headers):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    metrics = client.get("/v1/workflows/metrics", headers=auth_headers)
    assert metrics.status_code == 200, metrics.text
    body = metrics.json()
    assert body["by_status"]["waiting_external"] == 1
    assert body["active"] >= 1
    assert body["stuck_by_reason"]["FRONTEND_REPORT_WAIT"] == 1
    assert body["steps_by_status"]["waiting_external"] == 1


def test_capture_and_scroll_report_validation_keeps_waiting(
    client, auth_headers
):
    # Independent browser steps: teeno commands ek saath waiting.
    wid = _create(
        client,
        auth_headers,
        [
            _step("scroll", "scroll_to_reviews"),
            _step("capture", "capture_reviews"),
            _step("analyze", "analyze_reviews", ["capture"]),
        ],
    )
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    body = ran.json()
    assert body["status"] == "waiting_external"
    assert _steps(body)["scroll"]["status"] == "waiting_external"
    assert _steps(body)["capture"]["status"] == "waiting_external"
    assert _steps(body)["analyze"]["status"] == "pending"
    pending = _pending(client, auth_headers, wid)
    assert set(pending) == {"scroll_to_reviews", "capture_reviews"}

    # Capture success par reviews zaroor: 422, step waiting hi.
    bad = _report(
        client, auth_headers, wid, pending["capture_reviews"]["id"],
        {"success": True},
    )
    assert bad.status_code == 422
    assert "capture_reviews" in _pending(client, auth_headers, wid)
    assert _steps(_get(client, auth_headers, wid))["capture"]["status"] == (
        "waiting_external"
    )

    # Scroll ke baad reviews na dikhe: step failed; capture abhi bhi
    # waiting hai isliye workflow waiting_external hi rahega.
    scroll = _report(
        client, auth_headers, wid, pending["scroll_to_reviews"]["id"],
        {"success": True, "reviews_visible": False},
    )
    assert scroll.json()["status"] == "failed"
    body = _get(client, auth_headers, wid)
    assert _steps(body)["scroll"]["status"] == "failed"
    assert body["status"] == "waiting_external"

    # Capture success: capture done, analyze chal sakta hai; scroll
    # fail ki wajah se aakhir me workflow failed sach dikhega.
    captured = _report(
        client, auth_headers, wid, pending["capture_reviews"]["id"],
        {"success": True, "reviews": REVIEWS},
    )
    assert captured.status_code == 200, captured.text
    body = _get(client, auth_headers, wid)
    assert _steps(body)["capture"]["status"] == "done"
    assert body["status"] == "pending"
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    assert _steps(body)["analyze"]["status"] == "done"
    assert body["status"] == "failed"  # scroll branch fail hua tha


def test_other_user_report_404_and_step_unchanged(client, auth_headers):
    wid = _chain(client, auth_headers)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    other = client.post("/v1/auth/register")
    assert other.status_code == 201
    other_headers = {
        "Authorization": "Bearer " + other.json()["access_token"]
    }
    report = _report(
        client, other_headers, wid, pending["open_offer"]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert report.status_code == 404
    body = _get(client, auth_headers, wid)
    assert _steps(body)["open"]["status"] == "waiting_external"
    assert body["status"] == "waiting_external"
