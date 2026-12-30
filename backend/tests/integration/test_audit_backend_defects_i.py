"""Audit round I regression proof (backend gehri jaanch).

Har test ek asal user-bol / asal API raaste par mili galti band
karta hai: phone girne ke saath asal emergency lakshan, dusre ki
purani pasand apni nafrat banna, purana sheher aaj ka banna,
email sender ka jhootha label, shortcut mana-bol ka galat clause
par lagna, memory PATCH par ulta rang bacha rehna, privacy notice
ka purana shopping-only varnan, aur auth/owner negative raaste.
"""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.deps import get_integration_service
from app.integrations import SmtpEmailProvider, StubBookingProvider
from app.services.auth_service import AuthService
from app.services.brain_routing_service import detect_emergency
from app.services.emergency_text import looks_like_emergency
from app.services.integration_service import IntegrationService
from app.services.memory_capture import extract_facts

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


def _facts(message):
    return {fact[1]: fact[2] for fact in extract_facts(message)}


def _consent(client, headers):
    resp = client.post(
        "/v1/memory/consent", headers=headers,
        json={"memory_enabled": True},
    )
    assert resp.status_code == 200, resp.text


def _draft(client, headers):
    resp = client.post(
        "/v1/email-drafts",
        headers=headers,
        json={
            "recipient_email": "sir@example.com",
            "subject": "Report",
            "body_text": "Namaste sir, report taiyaar hai.",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _override(client, service):
    client.app.dependency_overrides[get_integration_service] = (
        lambda: service
    )


def _make_shortcut(client, headers):
    resp = client.post(
        "/v1/shortcuts",
        headers=headers,
        json={
            "name": "Subah wala kaam",
            "trigger_phrase": "mera subah wala kaam",
            "goal": "subah ki khabar aur mausam batao",
            "skill": "general",
            "intent": "general_question",
            "steps": SAFE_STEPS,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# -- emergency: cheez giri, par banda bhi museebat me -----------------------


@pytest.mark.parametrize(
    "message",
    [
        "phone gir gaya aur mujhe daura pad raha hai",
        "phone toot gaya, saap ne kaat liya",
        "glass gir gaya, bachche ne sikka nigal liya",
        "mera phone gir gaya, muh tedha ho gaya hai",
        "phone gir gaya, main khud ko nuksan pahunchaunga",
        "phone gir gaya hai, emergency hai jaldi aao",
        "main gir gaya, chot lagi hai",
    ],
)
def test_object_fall_never_vetoes_real_symptom(message):
    assert detect_emergency(message) is True
    assert looks_like_emergency(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "mera phone gir gaya, screen toot gayi",
        "gir gaya phone toot gaya",
        "maine dawai ki goli nigal li hai",
        "mirgi ki dawai chahiye",
        "koi emergency nahi hai, ghadi chahiye",
    ],
)
def test_no_emergency_false_positive(message):
    assert detect_emergency(message) is False


# -- memory capture: dusre ki / purani baat apni aaj ki yaad nahi -----------


@pytest.mark.parametrize(
    "message",
    [
        "meri behen ko kala pasand tha, ab nahi",
        "usko kala pasand tha, ab pasand nahi",
        "behen ko kala rang pasand tha, ab neela pasand hai",
    ],
)
def test_other_person_old_preference_not_mine(message):
    facts = _facts(message)
    assert "nafrat_rang" not in facts
    assert "pasand_rang" not in facts


def test_old_and_new_colour_both_captured():
    facts = _facts("kala pasand tha ab nahi, ab neela pasand hai")
    assert facts["nafrat_rang"] == "kala"
    assert facts["pasand_rang"] == "neela"


def test_city_change_current_wins_old_dropped():
    assert _facts(
        "main Delhi me rehta tha, ab Mumbai me rehta hoon"
    )["sheher"] == "Mumbai"
    assert "sheher" not in _facts("main pehle Delhi me rehta tha")
    assert _facts("mera sheher ab Mumbai hai")["sheher"] == "Mumbai"


def test_diet_and_work_change_with_ab():
    assert "mansahari" in _facts(
        "main pehle shakahari tha, ab mansahari hoon"
    )["diet"]
    assert _facts(
        "main pehle teacher tha, ab developer hoon"
    )["kaam"] == "developer"


def test_product_budget_not_user_budget():
    assert "budget" not in _facts("is phone ka budget 20000 hai")
    assert _facts("mera budget 20000 hai")["budget"] == "20000"


# -- memory API: PATCH same key + rang ke paryay shabd -----------------------


def test_memory_patch_same_key_removes_opposite_colour(
    client, auth_headers
):
    _consent(client, auth_headers)
    for key, value in (("nafrat_rang", "kala"), ("pasand_rang", "neela")):
        resp = client.post(
            "/v1/memory", headers=auth_headers,
            json={"kind": "preference", "key": key, "value": value},
        )
        assert resp.status_code in (200, 201), resp.text
    listed = client.get("/v1/memory", headers=auth_headers).json()
    pasand = next(r for r in listed if r["key"] == "pasand_rang")
    resp = client.patch(
        f"/v1/memory/{pasand['id']}", headers=auth_headers,
        json={"key": "pasand_rang", "value": "kala"},
    )
    assert resp.status_code == 200, resp.text
    memories = {
        r["key"]: r["value"]
        for r in client.get("/v1/memory", headers=auth_headers).json()
    }
    assert memories == {"pasand_rang": "kala"}


def test_memory_colour_synonym_clash_removes_opposite(
    client, auth_headers
):
    _consent(client, auth_headers)
    for key, value in (("pasand_rang", "black"), ("nafrat_rang", "kala")):
        resp = client.post(
            "/v1/memory", headers=auth_headers,
            json={"kind": "preference", "key": key, "value": value},
        )
        assert resp.status_code in (200, 201), resp.text
    memories = {
        r["key"]: r["value"]
        for r in client.get("/v1/memory", headers=auth_headers).json()
    }
    assert memories == {"nafrat_rang": "kala"}


# -- email sender: jhootha label kabhi confirm nahi --------------------------


def test_outlook_smtp_is_not_microsoft_graph(client, auth_headers):
    _override(
        client,
        IntegrationService(
            email_provider=SmtpEmailProvider(
                name="outlook", host="smtp.office365.com", port=587,
                from_address="yash@company.example", use_tls=True,
            ),
            booking_provider=StubBookingProvider(),
        ),
    )
    draft = _draft(client, auth_headers)
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "microsoft_graph",
              "sender_from_address": "yash@company.example"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SENDER_PROVIDER_MISMATCH"
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "outlook",
              "sender_from_address": "yash@company.example"},
    )
    assert resp.status_code == 200, resp.text


def test_graph_user_id_must_be_confirmable_mailbox():
    # GUID mailbox confirm-intent par kabhi confirm ho hi nahi sakta
    # (sender_from_address email hona chahiye) — config par hi rok,
    # aadha-configured provider chupchaap nahi chalega.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None, ENV="test",
            JOB_SECRET="test-only-job-secret-at-least-32-chars",
            EMAIL_PROVIDER="microsoft_graph",
            EMAIL_FROM_ADDRESS="yash@company.example",
            EMAIL_GRAPH_TENANT_ID="tenant-1",
            EMAIL_GRAPH_CLIENT_ID="client-1",
            EMAIL_GRAPH_CLIENT_SECRET="test-only-secret",
            EMAIL_GRAPH_USER_ID="12345678-1234-1234-1234-123456789abc",
        )


# -- parity: mana bol sirf apne clause par ------------------------------------


def test_shortcut_negation_in_other_clause_does_not_block(
    client, auth_headers
):
    created = _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        headers=auth_headers,
        json={
            "phrase": "mera subah wala kaam chalao, alarm band karo"
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["shortcut_id"] == created["id"]


@pytest.mark.parametrize(
    "phrase",
    [
        "mera subah wala kaam, mat chalao",
        "mera subah wala kaam mat chalao",
        "alarm band karo, mera subah wala kaam mat chalao",
    ],
)
def test_shortcut_negation_still_blocks(client, auth_headers, phrase):
    _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        headers=auth_headers,
        json={"phrase": phrase},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SHORTCUT_NEGATED"


# -- privacy notice: asal Vaani, shopping-only nahi ---------------------------


def test_privacy_notice_describes_vaani_not_only_shopping(client):
    notice = client.get("/v1/auth/privacy").json()
    assert "shopping" not in notice["purpose"].lower() or (
        "universal" in notice["purpose"].lower()
        or "roz" in notice["purpose"].lower()
    )
    collected = " ".join(notice["collected"]).lower()
    for word in ("memory", "reminder", "email"):
        assert word in collected
    assert "saved shortcuts" in notice["account_deletion"]
    assert "reminders" in notice["account_deletion"]


# -- auth / owner negative -----------------------------------------------------


def test_revoked_and_garbage_token_401_everywhere(client, auth_headers):
    assert client.post(
        "/v1/auth/logout", headers=auth_headers
    ).status_code == 204
    for headers in (
        auth_headers,
        {"Authorization": "Bearer " + "x" * 43},
        {"Authorization": "Bearer"},
        {},
    ):
        assert client.get(
            "/v1/memory", headers=headers
        ).status_code == 401
        assert client.get(
            "/v1/privacy/export", headers=headers
        ).status_code == 401


def test_cross_user_objects_404_and_erasure_isolated(
    client, auth_headers, db_session
):
    other_token, _ = AuthService().register_anonymous_user(db_session)
    other = {"Authorization": f"Bearer {other_token}"}
    draft = _draft(client, auth_headers)
    shortcut = _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/reminders", headers=auth_headers,
        json={
            "title": "Dawai",
            "remind_at": "2027-01-15T09:00:00+05:30",
            "recurrence": "none",
        },
    )
    assert resp.status_code == 201, resp.text
    reminder = resp.json()

    for method, path in (
        ("GET", f"/v1/email-drafts/{draft['id']}"),
        ("GET", f"/v1/shortcuts/{shortcut['id']}"),
        ("POST", f"/v1/shortcuts/{shortcut['id']}/run"),
        ("GET", "/v1/reminders"),
    ):
        resp = getattr(client, method.lower())(
            path, headers=other,
            **({"json": {}} if method == "POST" else {}),
        )
        if path == "/v1/reminders":
            assert resp.status_code == 200
            assert resp.json()["reminders"] == []
        else:
            assert resp.status_code == 404, (path, resp.text)

    # Dusre ki erasure meri cheezein nahi mitati.
    resp = client.request(
        "DELETE", "/v1/auth/data", headers=other,
        json={"confirm": True},
    )
    assert resp.status_code == 204, resp.text
    assert client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    ).status_code == 200
    listed = client.get("/v1/reminders", headers=auth_headers).json()
    assert [r["id"] for r in listed["reminders"]] == [reminder["id"]]
