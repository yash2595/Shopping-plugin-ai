"""Erasure me workflow tables + pending-action polling contract proof.

Negative proof sabse zaroori hai: ek user ka erasure dusre user ke
workflow runs / tool context / pending commands ko kabhi nahi chhu
sakta, aur apna sab kuch (steps state_json ke saath) mit jata hai.
Polling contract: purana command pehle, only_pending halka, limit
bounded, expired/cancelled/dobara report par alag imaandaar 409 code,
dusre user ka pending har raaste par 404."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from app.models.workflow import (
    WorkflowPendingAction,
    WorkflowRun,
    WorkflowToolContext,
)
from app.services.auth_service import AuthService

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


def _other_headers(client):
    response = client.post("/v1/auth/register")
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _user_id(db_session, headers):
    token = headers["Authorization"].split()[1]
    return AuthService().authenticate_token(db_session, token).id


def _step(step_id, tool, depends_on=None):
    return {
        "step_id": step_id,
        "title": step_id,
        "kind": "tool",
        "tool": tool,
        "verification": "record me saaf ho",
        "depends_on": depends_on or [],
        "max_retries": 0,
    }


def _flow_with_pending(client, headers):
    """Workflow banao, offers rakho, chalao: open/scroll/capture
    independent browser steps hain, isliye teen pending commands ek
    saath bante hain aur teeno steps waiting_external rehte hain
    (done nahi); analyze capture report tak pending rehta hai,
    workflow waiting_external."""
    created = client.post(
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
                # Independent browser steps: teeno commands ek saath
                # pending, teeno steps waiting_external.
                _step("open", "open_offer"),
                _step("scroll", "scroll_to_reviews"),
                _step("capture", "capture_reviews"),
                _step("analyze", "analyze_reviews", ["capture"]),
            ],
        },
    )
    assert created.status_code == 201, created.text
    wid = created.json()["id"]
    put = client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=headers,
        json={"query": "runner shoes", "budget_inr": "2000.00", "offers": OFFERS},
    )
    assert put.status_code == 200, put.text
    ran = client.post(f"/v1/workflows/{wid}/run", headers=headers)
    assert ran.status_code == 200, ran.text
    return wid


def _pending(client, headers, wid, **params):
    response = client.get(
        f"/v1/workflows/{wid}/pending-actions", headers=headers, params=params
    )
    assert response.status_code == 200, response.text
    return response.json()


def _report(client, headers, wid, action_id, payload):
    return client.post(
        f"/v1/workflows/{wid}/pending-actions/{action_id}/report",
        headers=headers,
        json=payload,
    )


def _counts(db_session, user_id):
    return {
        model.__tablename__: db_session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.user_id == user_id)
        )
        for model in (WorkflowRun, WorkflowToolContext, WorkflowPendingAction)
    }


def test_erasure_deletes_own_workflow_tables_and_spares_other_user(
    client, auth_headers, db_session
):
    owner = _user_id(db_session, auth_headers)
    other = _other_headers(client)
    other_id = _user_id(db_session, other)

    own_wid = _flow_with_pending(client, auth_headers)
    other_wid = _flow_with_pending(client, other)

    # Har status ka pending row erasure me mite: ek reported, ek failed
    # bana kar bhi proof rakho (sirf pending nahi).
    own_pending = _pending(client, auth_headers, own_wid, only_pending=True)
    by_tool = {row["tool"]: row for row in own_pending}
    reported = _report(
        client,
        auth_headers,
        own_wid,
        by_tool["open_offer"]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert reported.status_code == 200, reported.text
    failed = _report(
        client,
        auth_headers,
        own_wid,
        by_tool["scroll_to_reviews"]["id"],
        {"success": False, "detail": "Page load nahi hua"},
    )
    assert failed.json()["status"] == "failed"

    assert _counts(db_session, owner) == {
        "workflow_runs": 1,
        "workflow_tool_contexts": 1,
        "workflow_pending_actions": 3,
    }
    other_before = _counts(db_session, other_id)
    assert other_before == {
        "workflow_runs": 1,
        "workflow_tool_contexts": 1,
        "workflow_pending_actions": 3,
    }

    erased = client.request(
        "DELETE", "/v1/auth/data", headers=auth_headers, json={"confirm": True}
    )
    assert erased.status_code == 204, erased.text

    # Apna sab mita: runs (steps state_json samet), context, pending.
    assert _counts(db_session, owner) == {
        "workflow_runs": 0,
        "workflow_tool_contexts": 0,
        "workflow_pending_actions": 0,
    }
    assert client.get(f"/v1/workflows/{own_wid}", headers=auth_headers).status_code == 404
    assert (
        client.get(f"/v1/workflows/{own_wid}/pending-actions", headers=auth_headers).status_code
        == 404
    )
    assert (
        client.get(f"/v1/workflows/{own_wid}/tool-context", headers=auth_headers).status_code
        == 404
    )
    # Pehchan bachi hai (erasure account band nahi karta): khaali list.
    own_list = client.get("/v1/workflows", headers=auth_headers)
    assert own_list.status_code == 200 and own_list.json() == []

    # Dusre user ka sab bacha — rows bhi, aur pending command ab bhi
    # asal me report ho sakta hai (sirf count nahi, jeeta-jagta proof).
    assert _counts(db_session, other_id) == other_before
    assert client.get(f"/v1/workflows/{other_wid}", headers=other).status_code == 200
    other_pending = _pending(client, other, other_wid, only_pending=True)
    assert [row["tool"] for row in other_pending] == [
        "open_offer",
        "scroll_to_reviews",
        "capture_reviews",
    ]
    other_open = other_pending[0]
    done = _report(
        client,
        other,
        other_wid,
        other_open["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "reported"

    # Dobara erasure bhi surakshit hai aur dusre ko phir bhi nahi chhuta.
    assert (
        client.request(
            "DELETE", "/v1/auth/data", headers=auth_headers, json={"confirm": True}
        ).status_code
        == 204
    )
    assert _counts(db_session, other_id) == other_before


def test_pending_polling_order_only_pending_and_limit(client, auth_headers):
    wid = _flow_with_pending(client, auth_headers)

    # Polling order = banne ka order, taaki frontend open pehle chalaye.
    pending = _pending(client, auth_headers, wid, only_pending=True)
    assert [row["tool"] for row in pending] == [
        "open_offer",
        "scroll_to_reviews",
        "capture_reviews",
    ]
    assert all(row["status"] == "pending" for row in pending)
    # Halka polling response: command hai, result abhi nahi (jhooth nahi).
    assert all(row["result"] is None for row in pending)
    assert pending[0]["command"]["url"] == "https://www.amazon.in/runner-blue/dp/B001"

    # Limit bounded hai aur sabse purana command pehle milta hai.
    first_two = _pending(client, auth_headers, wid, only_pending=True, limit=2)
    assert [row["tool"] for row in first_two] == ["open_offer", "scroll_to_reviews"]
    for bad_limit in (0, 51):
        response = client.get(
            f"/v1/workflows/{wid}/pending-actions",
            headers=auth_headers,
            params={"only_pending": True, "limit": bad_limit},
        )
        assert response.status_code == 422

    # Report ke baad only_pending use chhod deta hai, poori list me
    # reported haal ke saath dikhta hai.
    opened = _report(
        client,
        auth_headers,
        wid,
        pending[0]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert opened.status_code == 200 and opened.json()["status"] == "reported"
    assert [row["tool"] for row in _pending(client, auth_headers, wid, only_pending=True)] == [
        "scroll_to_reviews",
        "capture_reviews",
    ]
    everything = _pending(client, auth_headers, wid)
    assert [row["status"] for row in everything] == ["reported", "pending", "pending"]


def test_pending_report_conflicts_have_honest_codes(client, auth_headers, db_session):
    wid = _flow_with_pending(client, auth_headers)
    pending = {row["tool"]: row for row in _pending(client, auth_headers, wid, only_pending=True)}

    # Success report, phir dobara report: 409 ALREADY_REPORTED, purana
    # result overwrite nahi hota.
    ok = _report(
        client,
        auth_headers,
        wid,
        pending["open_offer"]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert ok.status_code == 200
    again = _report(
        client,
        auth_headers,
        wid,
        pending["open_offer"]["id"],
        {"success": False, "detail": "badal do"},
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "PENDING_ACTION_ALREADY_REPORTED"
    kept = [
        row
        for row in _pending(client, auth_headers, wid)
        if row["tool"] == "open_offer"
    ][0]
    assert kept["status"] == "reported"
    assert kept["result"]["opened_url"] == "https://www.amazon.in/runner-blue/dp/B001"

    # Imaandaar fail report bhi final hai: dobara success nahi ghusta.
    failed = _report(
        client,
        auth_headers,
        wid,
        pending["scroll_to_reviews"]["id"],
        {"success": False, "detail": "Reviews section nahi mila"},
    )
    assert failed.status_code == 200 and failed.json()["status"] == "failed"
    retry = _report(
        client,
        auth_headers,
        wid,
        pending["scroll_to_reviews"]["id"],
        {"success": True, "reviews_visible": True},
    )
    assert retry.status_code == 409
    assert retry.json()["error"]["code"] == "PENDING_ACTION_ALREADY_REPORTED"

    # Expired command: seedha report bhi 409 EXPIRED, aur polling list
    # me pending bankar kabhi wapas nahi aata.
    db_session.execute(
        update(WorkflowPendingAction)
        .where(WorkflowPendingAction.id == uuid.UUID(pending["capture_reviews"]["id"]))
        .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    )
    db_session.commit()
    expired = _report(
        client,
        auth_headers,
        wid,
        pending["capture_reviews"]["id"],
        {
            "success": True,
            "reviews": [{"rating": 5, "text": "Battery backup is excellent"}],
        },
    )
    assert expired.status_code == 409
    assert expired.json()["error"]["code"] == "PENDING_ACTION_EXPIRED"
    assert _pending(client, auth_headers, wid, only_pending=True) == []
    statuses = {row["tool"]: row["status"] for row in _pending(client, auth_headers, wid)}
    assert statuses["capture_reviews"] == "expired"
    # Expire hone ke baad dobara report par bhi wahi imaandaar code.
    expired_again = _report(
        client,
        auth_headers,
        wid,
        pending["capture_reviews"]["id"],
        {"success": False},
    )
    assert expired_again.status_code == 409
    assert expired_again.json()["error"]["code"] == "PENDING_ACTION_EXPIRED"


def test_cancelled_pending_report_is_409_cancelled(client, auth_headers):
    wid = _flow_with_pending(client, auth_headers)
    pending = _pending(client, auth_headers, wid, only_pending=True)
    cancelled = client.post(f"/v1/workflows/{wid}/cancel", headers=auth_headers)
    assert cancelled.status_code == 200, cancelled.text
    assert _pending(client, auth_headers, wid, only_pending=True) == []

    report = _report(
        client,
        auth_headers,
        wid,
        pending[0]["id"],
        {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
    )
    assert report.status_code == 409
    assert report.json()["error"]["code"] == "PENDING_ACTION_CANCELLED"


def test_other_user_pending_is_404_on_every_route(client, auth_headers):
    wid = _flow_with_pending(client, auth_headers)
    pending = _pending(client, auth_headers, wid, only_pending=True)
    other = _other_headers(client)
    other_wid = _flow_with_pending(client, other)

    # Dusre user ka workflow: list aur report dono 404.
    assert (
        client.get(
            f"/v1/workflows/{wid}/pending-actions",
            headers=other,
            params={"only_pending": True},
        ).status_code
        == 404
    )
    assert (
        _report(
            client,
            other,
            wid,
            pending[0]["id"],
            {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
        ).status_code
        == 404
    )
    # Apna workflow, par dusre ka action id: bhi 404 (id guess kaam nahi).
    assert (
        _report(
            client,
            other,
            other_wid,
            pending[0]["id"],
            {"success": True, "opened_url": "https://www.amazon.in/runner-blue/dp/B001"},
        ).status_code
        == 404
    )
    # Bilkul anjaan action id apne workflow me: 404 saaf code ke saath.
    unknown = _report(
        client, auth_headers, wid, str(uuid.uuid4()), {"success": False}
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "PENDING_ACTION_NOT_FOUND"
    # Bina login polling bhi nahi.
    assert (
        client.get(
            f"/v1/workflows/{wid}/pending-actions", params={"only_pending": True}
        ).status_code
        == 401
    )
    # Itne hamlo ke baad bhi asal commands pending hi hain, bache hue.
    assert len(_pending(client, auth_headers, wid, only_pending=True)) == 3
