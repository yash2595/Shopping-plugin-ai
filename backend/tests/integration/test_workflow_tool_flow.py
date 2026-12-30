"""Hissa C proof: poora voice-agent flow backend taraf —
search results state -> market_search -> compare_offers -> open_offer
command (step waiting_external) -> report -> scroll command -> report
-> capture command -> capture report -> analyze_reviews -> verdict,
checkpoint/resume/cancel ke saath. Browser action backend kabhi khud
success nahi maanta; command bante hi step done nahi hota, frontend
report hi asal saboot hai aur dependents report tak nahi chalte."""

import uuid
from datetime import datetime, timedelta, timezone

OFFERS = [
    {
        "title": "Runner Shoes Red",
        "retailer": "flipkart",
        "url": "https://www.flipkart.com/runner-red/p/itm1?pid=secret-track",
        "price_inr": "1999.00",
        "rating": "4.2",
        "rating_count": 1200,
        "in_stock": True,
    },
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
        "title": "Runner Shoes Black",
        "retailer": "amazon",
        "url": "https://www.amazon.in/runner-black/dp/B002",
        "price_inr": "2499.00",
        "rating": "3.9",
        "rating_count": 300,
        "in_stock": False,
    },
]

REVIEWS = [
    {"rating": 5, "text": "Battery backup is excellent and charging is fast"},
    {"rating": 5, "text": "Display screen brightness is superb outdoors"},
    {"rating": 4, "text": "Camera photo quality is great for the price"},
    {"rating": 4, "text": "Battery charging speed is really good daily"},
    {"rating": 5, "text": "Build quality feels sturdy and premium"},
    {"rating": 4, "text": "Performance speed is fast, no lag in gaming"},
    {"rating": 2, "text": "Heating issue while charging, phone gets hot"},
    {"rating": 5, "text": "Value for money, price is totally worth it"},
]


def _other_headers(client):
    response = client.post("/v1/auth/register")
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _step(step_id, tool, depends_on=None, **extra):
    step = {
        "step_id": step_id,
        "title": step_id,
        "kind": "tool",
        "tool": tool,
        "verification": "record me saaf ho",
        "depends_on": depends_on or [],
        "max_retries": 0,
    }
    step.update(extra)
    return step


def _create_flow(client, headers):
    response = client.post(
        "/v1/workflows",
        headers=headers,
        json={
            "goal": "runner shoes saste me chahiye",
            "skill": "shopping",
            "intent": "market_search",
            "understood": "Runner shoes compare karke reviews dekhne hain.",
            "steps": [
                _step("search", "market_search"),
                _step("compare", "compare_offers", ["search"]),
                _step("open", "open_offer", ["compare"]),
                _step("scroll", "scroll_to_reviews", ["open"]),
                _step("capture", "capture_reviews", ["scroll"]),
                _step("analyze", "analyze_reviews", ["capture"]),
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _put_offers(client, headers, workflow_id):
    response = client.put(
        f"/v1/workflows/{workflow_id}/tool-context",
        headers=headers,
        json={
            "query": "runner shoes",
            "budget_inr": "2000.00",
            "use_case": "roz running ke liye",
            "offers": OFFERS,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _pending(client, headers, workflow_id):
    response = client.get(
        f"/v1/workflows/{workflow_id}/pending-actions?only_pending=true",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return {row["tool"]: row for row in response.json()}


def _get(client, headers, workflow_id):
    response = client.get(f"/v1/workflows/{workflow_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _steps(body):
    return {s["step_id"]: s for s in body["steps"]}


def _report(client, headers, workflow_id, action_id, payload):
    return client.post(
        f"/v1/workflows/{workflow_id}/pending-actions/{action_id}/report",
        headers=headers,
        json=payload,
    )


def test_full_flow_search_to_verdict_with_reports_and_resume(client, auth_headers):
    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    context = _put_offers(client, auth_headers, wid)
    assert len(context["offers"]) == 3
    # Tracking query URL se hat gayi, keemat invent nahi hui.
    assert "secret-track" not in str(context["offers"])

    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    assert ran.status_code == 200, ran.text
    body = ran.json()
    steps = {s["step_id"]: s for s in body["steps"]}
    assert steps["search"]["status"] == "done"
    assert "3 offer mile" in steps["search"]["detail"]
    assert steps["compare"]["status"] == "done"
    assert "1499" in steps["compare"]["detail"]
    # Browser-action step: sirf open ka command bana hai, action abhi
    # hua NAHI hai — step waiting_external hai, done bilkul nahi.
    # Dependent scroll/capture/analyze report tak pending hain.
    assert steps["open"]["status"] == "waiting_external"
    assert "abhi hua nahi" in steps["open"]["detail"]
    for step_id in ("scroll", "capture", "analyze"):
        assert steps[step_id]["status"] == "pending"
        assert steps[step_id]["attempts"] == 0
    assert body["status"] == "waiting_external"
    assert body["pause_code"] == "FRONTEND_REPORT_WAIT"

    # Sasta offer pehle, selected wahi; comparison record me hai.
    tool_context = body["tool_context"]
    assert tool_context["offers"][0]["price_inr"] == "1499.00"
    assert tool_context["selected_offer"]["title"] == "Runner Shoes Blue"
    assert tool_context["comparison"]["offers_compared"] == 3
    assert tool_context["comparison"]["saving_vs_priciest_inr"] == "1000.00"
    assert tool_context["comparison"]["within_budget_count"] == 2

    pending = _pending(client, auth_headers, wid)
    assert set(pending) == {"open_offer"}
    assert pending["open_offer"]["command"]["url"] == (
        "https://www.amazon.in/runner-blue/dp/B001"
    )
    assert len(body["pending_actions"]) == 1

    # Frontend asal action karke report karta hai.
    opened = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['open_offer']['id']}/report",
        headers=auth_headers,
        json={
            "success": True,
            "opened_url": "https://www.amazon.in/runner-blue/dp/B001?tag=track",
        },
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["status"] == "reported"
    assert opened.json()["result"]["opened_url"] == (
        "https://www.amazon.in/runner-blue/dp/B001"
    )
    # Dobara report purana result overwrite nahi karta.
    again = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['open_offer']['id']}/report",
        headers=auth_headers,
        json={"success": False, "detail": "badal do"},
    )
    assert again.status_code == 409

    # Report lagte hi open step done, workflow pending (scroll chal
    # sakta hai), white-box record me report saaf hai.
    body = _get(client, auth_headers, wid)
    assert _steps(body)["open"]["status"] == "done"
    assert body["status"] == "pending"
    assert any(
        r["step_id"] == "open" and r["status"] == "done"
        for r in body["records"]
    )

    # Resume par scroll command banta hai, step waiting_external.
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    assert body["status"] == "waiting_external"
    assert _steps(body)["scroll"]["status"] == "waiting_external"
    assert _steps(body)["capture"]["status"] == "pending"
    pending = _pending(client, auth_headers, wid)
    assert set(pending) == {"scroll_to_reviews"}

    scrolled = _report(
        client, auth_headers, wid, pending["scroll_to_reviews"]["id"],
        {"success": True, "reviews_visible": True},
    )
    assert scrolled.json()["status"] == "reported"
    body = _get(client, auth_headers, wid)
    assert _steps(body)["scroll"]["status"] == "done"
    assert body["status"] == "pending"

    # Resume par capture command; analyze abhi bhi pending.
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    assert _steps(body)["capture"]["status"] == "waiting_external"
    assert _steps(body)["analyze"]["status"] == "pending"
    pending = _pending(client, auth_headers, wid)
    assert set(pending) == {"capture_reviews"}
    assert pending["capture_reviews"]["command"]["max_reviews"] == 30

    captured = _report(
        client, auth_headers, wid, pending["capture_reviews"]["id"],
        {
            "success": True,
            "reviews": REVIEWS + [REVIEWS[0]],  # ek duplicate jaan-boojh kar
            "displayed_total_reviews": 4321,
            "displayed_average_rating": "4.3",
        },
    )
    assert captured.status_code == 200, captured.text
    result = captured.json()["result"]
    assert result["reviews_received"] == 9
    assert result["reviews_captured"] == 8
    assert result["duplicates_removed"] == 1

    # Capture report par capture done; resume par analyze pehli baar
    # asal data par chalta hai, done steps dobara nahi chalte.
    body = _get(client, auth_headers, wid)
    assert _steps(body)["capture"]["status"] == "done"
    assert body["status"] == "pending"
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    assert resumed.status_code == 200, resumed.text
    body = resumed.json()
    assert body["status"] == "done", body
    steps = {s["step_id"]: s for s in body["steps"]}
    assert all(s["status"] == "done" for s in steps.values())
    assert steps["analyze"]["attempts"] == 1
    assert steps["search"]["attempts"] == 1
    assert steps["open"]["attempts"] == 1
    assert body["pending_actions"] == []

    verdict = body["tool_context"]["verdict"]
    assert verdict["suggestion"] == "lena_chahiye"
    assert verdict["reviews_received"] == 8
    assert verdict["reviews_analyzed"] == 8
    assert verdict["average_rating_in_sample"] == "4.25"
    assert verdict["rating_distribution"] == {
        "star_1": 0, "star_2": 1, "star_3": 0, "star_4": 3, "star_5": 4,
    }
    assert verdict["summary_available"] is False  # mock kabhi consensus nahi
    assert verdict["pros"], "grounded pros evidence ke saath hone chahiye"
    assert all(p["review_refs"] for p in verdict["pros"])
    assert verdict["budget_note"] and "budget" in verdict["budget_note"]
    assert "4321" in verdict["caveat"]


def test_market_search_without_data_fails_honestly_then_own_snapshots(
    client, auth_headers
):
    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    body = ran.json()
    steps = {s["step_id"]: s for s in body["steps"]}
    assert steps["search"]["status"] == "failed"
    assert "asal data nahi mila" in steps["search"]["detail"]
    assert steps["compare"]["status"] == "cancelled"

    # Apna purana snapshot ho to market_search usi se offer banata hai.
    snapshot = client.post(
        "/v1/snapshots",
        headers=auth_headers,
        json={
            "retailer": "amazon",
            "retailer_product_id": uuid.uuid4().hex,
            "title": "Runner Shoes Green",
            "url": "https://www.amazon.in/runner-green/dp/B003",
            "price": "1799.00",
            "availability": "in_stock",
        },
    )
    assert snapshot.status_code == 201, snapshot.text
    client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=auth_headers,
        json={"query": "runner shoes"},
    )
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    body = resumed.json()
    steps = {s["step_id"]: s for s in body["steps"]}
    assert steps["search"]["status"] == "done", steps["search"]
    assert "snapshots" in steps["search"]["detail"]
    assert body["tool_context"]["offers"][0]["source"] == "own_snapshot"
    assert body["tool_context"]["offers"][0]["price_inr"] == "1799.00"
    # Ek hi offer hai, compare imaandaar fail (2 chahiye).
    assert steps["compare"]["status"] == "failed"


def test_other_user_cannot_see_context_or_report(client, auth_headers):
    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    _put_offers(client, auth_headers, wid)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    other = _other_headers(client)
    assert client.get(f"/v1/workflows/{wid}/tool-context", headers=other).status_code == 404
    assert client.get(f"/v1/workflows/{wid}/pending-actions", headers=other).status_code == 404
    assert client.put(
        f"/v1/workflows/{wid}/tool-context", headers=other, json={"query": "x"}
    ).status_code == 404
    report = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['open_offer']['id']}/report",
        headers=other,
        json={"success": True, "opened_url": "https://www.amazon.in/x"},
    )
    assert report.status_code == 404


def test_report_validation_and_failed_report(client, auth_headers):
    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    _put_offers(client, auth_headers, wid)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    assert set(pending) == {"open_offer"}

    # Open report me ganda URL nahi chalega: 422, command pending aur
    # step waiting_external hi rehta hai (done/failed jhooth nahi).
    bad_url = _report(
        client, auth_headers, wid, pending["open_offer"]["id"],
        {"success": True, "opened_url": "http://127.0.0.1/admin"},
    )
    assert bad_url.status_code == 422
    assert "open_offer" in _pending(client, auth_headers, wid)
    body = _get(client, auth_headers, wid)
    assert _steps(body)["open"]["status"] == "waiting_external"
    assert body["status"] == "waiting_external"

    # Frontend ka imaandaar fail record hota hai aur step failed,
    # dependents cancelled, workflow failed.
    failed = _report(
        client, auth_headers, wid, pending["open_offer"]["id"],
        {"success": False, "detail": "Page load nahi hua"},
    )
    assert failed.json()["status"] == "failed"
    assert failed.json()["detail"] == "Page load nahi hua"
    body = _get(client, auth_headers, wid)
    steps = _steps(body)
    assert steps["open"]["status"] == "failed"
    assert steps["open"]["error_code"] == "FRONTEND_REPORT_FAILED"
    for step_id in ("scroll", "capture", "analyze"):
        assert steps[step_id]["status"] == "cancelled"
    assert body["status"] == "failed"


def test_cancel_cancels_pending_commands_and_pause_resume(
    client, auth_headers
):
    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    _put_offers(client, auth_headers, wid)
    paused = client.post(f"/v1/workflows/{wid}/pause", headers=auth_headers)
    assert paused.json()["status"] == "paused"
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    assert resumed.json()["status"] == "waiting_external"
    assert len(_pending(client, auth_headers, wid)) == 1

    # waiting_external bhi pause ho sakta hai; resume par wahi command
    # intezaar me rehta hai, duplicate command/step retry nahi hota.
    paused = client.post(f"/v1/workflows/{wid}/pause", headers=auth_headers)
    assert paused.json()["status"] == "paused"
    assert _steps(paused.json())["open"]["status"] == "waiting_external"
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    assert resumed.json()["status"] == "waiting_external"
    assert resumed.json()["pause_code"] == "FRONTEND_REPORT_WAIT"
    assert _steps(resumed.json())["open"]["attempts"] == 1
    assert len(_pending(client, auth_headers, wid)) == 1

    # Cancel: waiting step + baaki sab cancelled, pending command band.
    cancelled = client.post(f"/v1/workflows/{wid}/cancel", headers=auth_headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert _steps(cancelled.json())["open"]["status"] == "cancelled"
    assert cancelled.json()["pending_actions"] == []
    actions = client.get(
        f"/v1/workflows/{wid}/pending-actions", headers=auth_headers
    ).json()
    assert actions and all(a["status"] == "cancelled" for a in actions)
    # Cancelled workflow dobara nahi chalta.
    assert client.post(
        f"/v1/workflows/{wid}/run", headers=auth_headers
    ).status_code == 409


def test_expired_command_report_is_409(client, auth_headers, db_session):
    from sqlalchemy import update

    from app.models.workflow import WorkflowPendingAction

    workflow = _create_flow(client, auth_headers)
    wid = workflow["id"]
    _put_offers(client, auth_headers, wid)
    client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    pending = _pending(client, auth_headers, wid)
    db_session.execute(
        update(WorkflowPendingAction)
        .where(WorkflowPendingAction.id == uuid.UUID(pending["open_offer"]["id"]))
        .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    )
    db_session.commit()
    report = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['open_offer']['id']}/report",
        headers=auth_headers,
        json={"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert report.status_code == 409
    actions = client.get(
        f"/v1/workflows/{wid}/pending-actions", headers=auth_headers
    ).json()
    expired = [a for a in actions if a["tool"] == "open_offer"][0]
    assert expired["status"] == "expired"
    # Expired report par step imaandaar failed, dependents cancelled.
    body = _get(client, auth_headers, wid)
    steps = _steps(body)
    assert steps["open"]["status"] == "failed"
    assert steps["open"]["error_code"] == "PENDING_ACTION_EXPIRED"
    assert steps["scroll"]["status"] == "cancelled"
    assert body["status"] == "failed"


def test_doctor_search_command_and_report_no_invented_doctor(
    client, auth_headers
):
    response = client.post(
        "/v1/workflows",
        headers=auth_headers,
        json={
            "goal": "pet ke doctor chahiye",
            "skill": "doctor",
            "intent": "doctor_search",
            "understood": "Doctor khojna hai.",
            "steps": [_step("doctor", "doctor_search")],
        },
    )
    assert response.status_code == 201, response.text
    wid = response.json()["id"]
    client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=auth_headers,
        json={"doctor_query": "gastro doctor", "doctor_area": "Muzaffarnagar"},
    )
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    body = ran.json()
    # Command bana hai, doctor mila nahi: waiting_external, done nahi.
    assert body["status"] == "waiting_external"
    assert body["pause_code"] == "FRONTEND_REPORT_WAIT"
    assert body["steps"][0]["status"] == "waiting_external"
    assert "invent nahi kiya" in body["steps"][0]["detail"]
    assert body["tool_context"]["doctor_search"]["results"] == []
    pending = _pending(client, auth_headers, wid)
    assert pending["doctor_search"]["command"]["query"] == "gastro doctor"

    report = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['doctor_search']['id']}/report",
        headers=auth_headers,
        json={
            "success": True,
            "doctors": [
                {"name": "Dr Example", "specialty": "gastro", "area": "Muzaffarnagar"}
            ],
        },
    )
    assert report.status_code == 200, report.text
    # Report par hi step/workflow done.
    body = _get(client, auth_headers, wid)
    assert body["status"] == "done"
    assert body["steps"][0]["status"] == "done"
    context = client.get(
        f"/v1/workflows/{wid}/tool-context", headers=auth_headers
    ).json()
    assert context["doctor_search"]["source"] == "frontend_capture"
    assert context["doctor_search"]["results"][0]["name"] == "Dr Example"


def test_dangerous_step_still_gated_with_tool_handlers(client, auth_headers):
    response = client.post(
        "/v1/workflows",
        headers=auth_headers,
        json={
            "goal": "ye shoes order kar do",
            "skill": "shopping",
            "intent": "purchase",
            "steps": [
                _step("search", "market_search"),
                _step(
                    "buy",
                    "purchase",
                    ["search"],
                    dangerous_action="purchase",
                    requires_confirmation=True,
                ),
            ],
        },
    )
    assert response.status_code == 201, response.text
    wid = response.json()["id"]
    _put_offers(client, auth_headers, wid)
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    body = ran.json()
    assert body["status"] == "waiting_confirmation"
    buy = [s for s in body["steps"] if s["step_id"] == "buy"][0]
    assert buy["attempts"] == 0
    # Haan ke baad bhi asal purchase handler nahi hai: imaandaar fail.
    client.post(
        f"/v1/workflows/{wid}/confirm",
        headers=auth_headers,
        json={"step_id": "buy", "approved": True},
    )
    resumed = client.post(f"/v1/workflows/{wid}/resume", headers=auth_headers)
    buy = [s for s in resumed.json()["steps"] if s["step_id"] == "buy"][0]
    assert buy["status"] == "failed"
    assert "wired nahi" in buy["detail"]
    # Failed dangerous step retry-reset se kabhi dobara nahi chalta.
    assert client.post(
        f"/v1/workflows/{wid}/run", headers=auth_headers
    ).status_code == 409
