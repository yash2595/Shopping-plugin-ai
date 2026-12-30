"""Hissa B tests: memory consent/owner-scope/PII, feedback, brain routing."""

import uuid

import pytest
from fastapi.testclient import TestClient


def _other_headers(client: TestClient) -> dict:
    token = client.post("/v1/auth/register").json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _consent(client, headers, enabled=True, delete_existing=False):
    return client.post(
        "/v1/memory/consent",
        headers=headers,
        json={"memory_enabled": enabled, "delete_existing": delete_existing},
    )


def _add_memory(client, headers, key="pasand_rang", value="mujhe kaala rang pasand hai"):
    return client.post(
        "/v1/memory",
        headers=headers,
        json={"kind": "preference", "key": key, "value": value},
    )


# -- memory consent ------------------------------------------------------

def test_memory_write_rejected_without_consent(client, auth_headers):
    assert client.get("/v1/memory/consent", headers=auth_headers).json()[
        "memory_enabled"
    ] is False
    rejected = _add_memory(client, auth_headers)
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "memory_consent_required"
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_memory_consent_then_store_read_update_delete(client, auth_headers):
    assert _consent(client, auth_headers).json()["memory_enabled"] is True
    created = _add_memory(client, auth_headers)
    assert created.status_code == 201
    memory_id = created.json()["id"]

    # Wahi kind+key dobara = update, doosri row nahi.
    updated = _add_memory(client, auth_headers, value="ab neela rang pasand hai")
    assert updated.status_code == 200
    assert updated.json()["id"] == memory_id
    listed = client.get("/v1/memory", headers=auth_headers).json()
    assert len(listed) == 1
    assert listed[0]["value"] == "ab neela rang pasand hai"

    patched = client.patch(
        f"/v1/memory/{memory_id}",
        headers=auth_headers,
        json={"value": "hara rang sabse best"},
    )
    assert patched.status_code == 200
    assert patched.json()["value"] == "hara rang sabse best"

    assert client.delete(f"/v1/memory/{memory_id}", headers=auth_headers).status_code == 204
    assert client.get(f"/v1/memory/{memory_id}", headers=auth_headers).status_code == 404
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_memory_summary_kind_and_delete_all(client, auth_headers):
    _consent(client, auth_headers)
    summary = client.post(
        "/v1/memory",
        headers=auth_headers,
        json={
            "kind": "conversation_summary",
            "key": "pichli_baat",
            "value": "user ne kal shoes ki baat ki thi",
            "source": "assistant",
        },
    )
    assert summary.status_code == 201
    _add_memory(client, auth_headers)
    only_summary = client.get(
        "/v1/memory", headers=auth_headers, params={"kind": "conversation_summary"}
    ).json()
    assert len(only_summary) == 1
    assert client.delete("/v1/memory", headers=auth_headers).status_code == 204
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_consent_revoke_blocks_write_and_can_wipe(client, auth_headers):
    _consent(client, auth_headers)
    _add_memory(client, auth_headers)
    revoked = _consent(client, auth_headers, enabled=False, delete_existing=True)
    assert revoked.json()["memory_enabled"] is False
    assert revoked.json()["deleted_memories"] == 1
    assert client.get("/v1/memory", headers=auth_headers).json() == []
    assert _add_memory(client, auth_headers).status_code == 403


def test_memory_never_leaks_across_users(client, auth_headers):
    _consent(client, auth_headers)
    memory_id = _add_memory(client, auth_headers).json()["id"]
    other = _other_headers(client)
    _consent(client, other)

    assert client.get("/v1/memory", headers=other).json() == []
    assert client.get(f"/v1/memory/{memory_id}", headers=other).status_code == 404
    assert client.patch(
        f"/v1/memory/{memory_id}", headers=other, json={"value": "chori"}
    ).status_code == 404
    assert client.delete(f"/v1/memory/{memory_id}", headers=other).status_code == 404
    # Asli malik ki yaad sahi-salaamat hai.
    own = client.get(f"/v1/memory/{memory_id}", headers=auth_headers)
    assert own.status_code == 200
    assert own.json()["value"] == "mujhe kaala rang pasand hai"


def test_memory_pii_is_masked_not_stored_plain(client, auth_headers):
    _consent(client, auth_headers)
    created = _add_memory(
        client,
        auth_headers,
        key="sampark",
        value="mera number 9876543210 hai aur email yash.test@example.com hai",
    )
    assert created.status_code == 201
    body = created.json()
    assert "9876543210" not in body["value"]
    assert "yash.test@example.com" not in body["value"]
    assert set(body["pii_masked"]) == {"phone", "email"}
    fetched = client.get(f"/v1/memory/{body['id']}", headers=auth_headers).json()
    assert "9876543210" not in fetched["value"]


def test_memory_key_with_pii_rejected(client, auth_headers):
    _consent(client, auth_headers)
    rejected = client.post(
        "/v1/memory",
        headers=auth_headers,
        json={"kind": "preference", "key": "9876543210", "value": "kuch"},
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "pii_not_allowed_in_key"


def test_memory_requires_auth(client):
    assert client.get("/v1/memory").status_code == 401
    assert client.post("/v1/memory/consent", json={"memory_enabled": True}).status_code == 401


# -- feedback ------------------------------------------------------------

def test_feedback_correct_and_incorrect_flow(client, auth_headers):
    ok = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "correct",
            "route": "shopping",
            "user_message": "saste shoes dikhao",
            "assistant_response": "ye rahe teen options",
        },
    )
    assert ok.status_code == 201

    bad = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "shopping",
            "user_message": "saste shoes dikhao",
            "assistant_response": "ye mehenga wala lo",
            "correction": "budget ke andar wale dikhane the",
            "reason": "budget ignore kiya",
        },
    )
    assert bad.status_code == 201
    assert len(client.get("/v1/feedback", headers=auth_headers).json()) == 2


def test_feedback_incorrect_without_detail_rejected(client, auth_headers):
    rejected = client.post(
        "/v1/feedback", headers=auth_headers, json={"verdict": "incorrect"}
    )
    assert rejected.status_code == 422


def test_feedback_export_is_eval_format_and_owner_scoped(client, auth_headers):
    client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "email",
            "user_message": "mail bhejo 9876543210 par",
            "correction": "draft banana tha, bhejna nahi tha",
        },
    )
    other = _other_headers(client)
    assert client.get("/v1/feedback/export", headers=other).json()["count"] == 0
    assert client.get("/v1/feedback", headers=other).json() == []

    export = client.get("/v1/feedback/export", headers=auth_headers).json()
    assert export["format"] == "saarthi-feedback-eval/v1"
    assert export["count"] == 1
    item = export["items"][0]
    assert item["verdict"] == "incorrect"
    assert "9876543210" not in item["user_message"]  # PII masked
    assert "train nahi" in export["note"]


def test_feedback_never_leaks_across_users(client, auth_headers):
    feedback_id = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={"verdict": "correct", "route": "general"},
    ).json()["id"]
    other = _other_headers(client)
    assert client.get(f"/v1/feedback/{feedback_id}", headers=other).status_code == 404
    assert client.delete(f"/v1/feedback/{feedback_id}", headers=other).status_code == 404
    assert client.delete(f"/v1/feedback/{feedback_id}", headers=auth_headers).status_code == 204
    assert client.get("/v1/feedback", headers=auth_headers).json() == []


# -- brain routing -------------------------------------------------------

def _route(client, headers, message, active_flow=None):
    payload = {"message": message}
    if active_flow:
        payload["active_flow"] = active_flow
    return client.post("/v1/brain/route", headers=headers, json=payload)


@pytest.mark.parametrize(
    "message,expected",
    [
        ("mujhe saste shoes kharidne hain, budget 2000 hai", "shopping"),
        ("boss ko email bhejo ki kal chhutti chahiye", "email"),
        ("doctor ka appointment book karna hai, bukhar hai", "doctor"),
        ("namaste saarthi", "general"),
        ("aaj mausam kaisa hai", "general"),
    ],
)
def test_brain_routing_basic(client, auth_headers, message, expected):
    response = _route(client, auth_headers, message)
    assert response.status_code == 200
    body = response.json()
    assert body["route"] == expected
    assert body["heard"] == message
    assert body["understood"]
    assert body["reason"]
    assert body["emergency"] is False
    # Test env me mock/demo hai: source imaandaar rules label hoga,
    # model ka daava kabhi nahi.
    assert body["brain_source"] in ("rules_only", "backend_rules", "deterministic_route")
    assert body["fallback_used"] is False
    assert body["plan"]["steps"]
    assert body["white_box"]["heard"] == message


@pytest.mark.parametrize("active_flow", ["shopping", "email", "doctor", "general"])
def test_emergency_always_first_even_mid_flow(client, auth_headers, active_flow):
    response = _route(
        client,
        auth_headers,
        "ruko, seene me dard ho raha hai, saans nahi aa rahi",
        active_flow=active_flow,
    )
    body = response.json()
    assert body["route"] == "emergency"
    assert body["emergency"] is True
    assert body["active_flow_overridden"] is True
    assert "112" in body["understood"]


def test_emergency_negated_without_symptom_is_not_emergency(client, auth_headers):
    body = _route(
        client, auth_headers, "koi emergency nahi hai, bas shoes dikhao"
    ).json()
    assert body["route"] != "emergency"
    assert body["emergency"] is False


def test_active_flow_continuation_stays(client, auth_headers):
    body = _route(client, auth_headers, "haan, ye wala", active_flow="shopping").json()
    assert body["route"] == "shopping"


def test_brain_routing_requires_auth(client):
    assert client.post(
        "/v1/brain/route", json={"message": "shoes dikhao"}
    ).status_code == 401


def test_unknown_memory_id_is_404(client, auth_headers):
    _consent(client, auth_headers)
    assert client.get(
        f"/v1/memory/{uuid.uuid4()}", headers=auth_headers
    ).status_code == 404
