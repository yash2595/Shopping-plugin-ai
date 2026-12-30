"""Orchestration API proof: persisted workflow, confirmation gate,
pause/resume/cancel, checkpoint resume naye instance se, cross-user 404,
metrics. Khatarnak action bina haan kabhi execute nahi hota."""

import asyncio

from app.models.user import User
from app.schemas.workflow import WorkflowCreate
from app.services.auth_service import AuthService
from app.services.workflow_service import WorkflowService


def _other_headers(client):
    response = client.post("/v1/auth/register")
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _create_general(client, headers):
    response = client.post(
        "/v1/workflows",
        headers=headers,
        json={
            "goal": "baarish kyun hoti hai",
            "skill": "general",
            "intent": "general_question",
            "understood": "Samajh gaya, general sawaal hai.",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_dangerous(client, headers):
    response = client.post(
        "/v1/workflows",
        headers=headers,
        json={
            "goal": "ye wala order kar do",
            "skill": "shopping",
            "intent": "requirements",
            "steps": [
                {
                    "step_id": "prep",
                    "title": "Taiyaari",
                    "kind": "propose",
                    "tool": "propose_answer",
                    "verification": "proposal dikha",
                    "max_retries": 0,
                },
                {
                    "step_id": "buy",
                    "title": "Order karna",
                    "kind": "dangerous_proposal",
                    "tool": "purchase",
                    "verification": "receipt mila",
                    "depends_on": ["prep"],
                    "dangerous_action": "purchase",
                    "max_retries": 0,
                },
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_from_brain_route_and_run_done_with_white_box(client, auth_headers):
    workflow = _create_general(client, auth_headers)
    assert workflow["status"] == "pending"
    assert workflow["skill"] == "general"
    tools = [s["tool"] for s in workflow["steps"]]
    assert tools[0] == "brain_understand"

    ran = client.post(f"/v1/workflows/{workflow['id']}/run", headers=auth_headers)
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["status"] == "done"
    assert all(s["status"] == "done" for s in body["steps"])
    assert body["records"], "white-box records frontend ke liye hone chahiye"
    record = body["records"][0]["white_box"]
    assert record["heard"] and record["understood"] and record["doing"]
    assert record["done"]
    assert body["version"] > workflow["version"]


def test_confirmation_gate_blocks_then_deny_cancels_safely(client, auth_headers):
    workflow = _create_dangerous(client, auth_headers)
    ran = client.post(f"/v1/workflows/{workflow['id']}/run", headers=auth_headers)
    body = ran.json()
    assert body["status"] == "waiting_confirmation"
    buy = [s for s in body["steps"] if s["step_id"] == "buy"][0]
    assert buy["status"] == "waiting_confirmation"
    assert buy["attempts"] == 0  # bina haan executor chala hi nahi

    denied = client.post(
        f"/v1/workflows/{workflow['id']}/confirm",
        headers=auth_headers,
        json={"step_id": "buy", "approved": False},
    )
    assert denied.status_code == 200
    assert denied.json()["status"] == "cancelled"
    assert denied.json()["pause_code"] == "CONFIRMATION_DENIED"


def test_confirmation_yes_then_step_attempted_honestly(client, auth_headers):
    workflow = _create_dangerous(client, auth_headers)
    client.post(f"/v1/workflows/{workflow['id']}/run", headers=auth_headers)
    approved = client.post(
        f"/v1/workflows/{workflow['id']}/confirm",
        headers=auth_headers,
        json={"step_id": "buy", "approved": True},
    )
    assert approved.json()["status"] == "pending"
    ran = client.post(f"/v1/workflows/{workflow['id']}/resume", headers=auth_headers)
    body = ran.json()
    buy = [s for s in body["steps"] if s["step_id"] == "buy"][0]
    # Haan ke baad hi attempt hua; asal purchase handler wired nahi hai,
    # isliye imaandaar fail — order ho gaya ka jhooth nahi.
    assert buy["attempts"] == 1
    assert buy["status"] == "failed"
    assert "wired nahi" in buy["detail"]
    assert body["status"] == "failed"


def test_pause_resume_and_cancel(client, auth_headers):
    workflow = _create_general(client, auth_headers)
    paused = client.post(f"/v1/workflows/{workflow['id']}/pause", headers=auth_headers)
    assert paused.json()["status"] == "paused"
    resumed = client.post(
        f"/v1/workflows/{workflow['id']}/resume", headers=auth_headers
    )
    assert resumed.json()["status"] == "done"

    second = _create_general(client, auth_headers)
    cancelled = client.post(
        f"/v1/workflows/{second['id']}/cancel", headers=auth_headers
    )
    assert cancelled.json()["status"] == "cancelled"
    assert all(s["status"] == "cancelled" for s in cancelled.json()["steps"])
    # Terminal workflow dobara run nahi hota.
    again = client.post(f"/v1/workflows/{second['id']}/run", headers=auth_headers)
    assert again.status_code == 409


def test_cross_user_workflow_is_404_everywhere(client, auth_headers):
    workflow = _create_dangerous(client, auth_headers)
    other = _other_headers(client)
    wid = workflow["id"]
    assert client.get(f"/v1/workflows/{wid}", headers=other).status_code == 404
    assert client.post(f"/v1/workflows/{wid}/run", headers=other).status_code == 404
    assert client.post(f"/v1/workflows/{wid}/pause", headers=other).status_code == 404
    assert client.post(f"/v1/workflows/{wid}/cancel", headers=other).status_code == 404
    assert (
        client.post(
            f"/v1/workflows/{wid}/confirm",
            headers=other,
            json={"step_id": "buy", "approved": True},
        ).status_code
        == 404
    )
    assert client.get("/v1/workflows", headers=other).json() == []
    # Asli owner ko ab bhi dikhta hai, haalat badli nahi.
    mine = client.get(f"/v1/workflows/{wid}", headers=auth_headers)
    assert mine.status_code == 200
    assert mine.json()["status"] == "pending"


def test_metrics_counts_done_waiting_and_stuck(client, auth_headers):
    done = _create_general(client, auth_headers)
    client.post(f"/v1/workflows/{done['id']}/run", headers=auth_headers)
    waiting = _create_dangerous(client, auth_headers)
    client.post(f"/v1/workflows/{waiting['id']}/run", headers=auth_headers)

    metrics = client.get("/v1/workflows/metrics", headers=auth_headers)
    assert metrics.status_code == 200
    body = metrics.json()
    assert body["total"] == 2
    assert body["done"] == 1
    assert body["by_status"]["waiting_confirmation"] == 1
    assert body["stuck_by_reason"]["CONFIRMATION_REQUIRED"] == 1
    assert body["steps_by_status"]["waiting_confirmation"] == 1


def test_restart_resume_new_service_instance_from_persisted_state(db_session):
    """Band/restart ke baad: naya service instance DB checkpoint se wahin
    se aage badhta hai, done step dobara nahi chalta."""
    AuthService().register_anonymous_user(db_session)
    user = db_session.query(User).order_by(User.created_at.desc()).first()
    calls = []

    async def counting_handler(step):
        from shopping_ai.planner import StepOutcome

        calls.append(step.step_id)
        return StepOutcome(verified=True, detail=f"{step.step_id} ho gaya")

    payload = WorkflowCreate(
        goal="do kaam karo",
        skill="general",
        intent="general_question",
        steps=[
            {
                "step_id": "a",
                "title": "Pehla",
                "kind": "propose",
                "tool": "custom_a",
                "verification": "verify",
                "max_retries": 0,
            },
            {
                "step_id": "b",
                "title": "Dusra",
                "kind": "propose",
                "tool": "custom_b",
                "verification": "verify",
                "depends_on": ["a"],
                "max_retries": 0,
            },
        ],
    )
    service = WorkflowService(
        handlers={"custom_a": counting_handler, "custom_b": counting_handler}
    )
    run = service.create_custom(db_session, user, payload)
    run, paused = service.pause(db_session, user, run)
    assert paused.status == "paused"

    # "Restart": bilkul naya instance, state sirf DB se.
    fresh = WorkflowService(
        handlers={"custom_a": counting_handler, "custom_b": counting_handler}
    )
    reloaded = fresh.get(db_session, user, run.id)
    run, result = asyncio.run(fresh.run(db_session, user, reloaded))
    assert result.status == "done"
    assert calls == ["a", "b"]
    assert run.status == "done" and run.version == result.version

    # Dusra user service layer par bhi nahi pa sakta.
    AuthService().register_anonymous_user(db_session)
    other = (
        db_session.query(User)
        .filter(User.id != user.id)
        .order_by(User.created_at.desc())
        .first()
    )
    assert fresh.get(db_session, other, run.id) is None
