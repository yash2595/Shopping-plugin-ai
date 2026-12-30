"""Audit defects H1/H3/H4/H5/H6/H8/H9/H10/M3/M4 regression proof.

Har test ek asal audit break band karta hai: form credential gate,
erasure me parity, shortcut mana bol, bare-domain blocked site,
layman emergency, email sender asal provider se bandha, memory
dusre ki pasand/correction/purani pasand, OTP mask, reminder/bill
past + double mark-paid, appointment naive/past, Vaani naam.
"""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings
from app.deps import get_integration_service
from app.integrations import (
    HttpEmailProvider,
    MicrosoftGraphEmailProvider,
    SmtpEmailProvider,
    StubBookingProvider,
    StubEmailProvider,
)
from app.models.parity import SavedShortcut, ScheduledBrowserTask, SitePermissionRule
from app.services.auth_service import AuthService
from app.services.brain_routing_service import detect_emergency
from app.services.calendar_service import IST, CalendarService
from app.services.integration_service import IntegrationService
from app.services.memory_capture import detect_command, extract_facts
from app.services.parity_service import ParityService
from app.services.text_safety import mask_pii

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


def _consent(client, headers):
    resp = client.post(
        "/v1/memory/consent", headers=headers,
        json={"memory_enabled": True},
    )
    assert resp.status_code == 200, resp.text


def _route(client, headers, message):
    resp = client.post(
        "/v1/brain/route", headers=headers, json={"message": message}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _memories(client, headers):
    resp = client.get("/v1/memory", headers=headers)
    assert resp.status_code == 200, resp.text
    return {row["key"]: row["value"] for row in resp.json()}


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
    client.app.dependency_overrides[get_integration_service] = lambda: service


# -- H1 form credential gate --------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        {"label": "Verification Code"},
        {"label": "Security Code"},
        {"label": "MPIN"},
        {"label": "Pass word"},
        {"label": "पासवर्ड"},
        {"label": "One Time Code"},
        {"label": "Code", "field_id": "password"},
        {"label": "Code", "field_id": "verification_code"},
        {"label": "Naam", "help_text": "apna password yahan likho"},
        {"label": "Naam", "help_text": "verification code bheja gaya hai"},
    ],
)
def test_h1_form_credential_field_422(client, auth_headers, field):
    payload_field = {"field_type": "text", "required": True}
    payload_field.update(field)
    resp = client.post(
        "/v1/form-saathi/sessions",
        headers=auth_headers,
        json={"fields": [payload_field], "form_title": "Test form"},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "CREDENTIAL_FIELD_NOT_COLLECTED"
    assert "Vaani" in resp.json()["error"]["message"]


def test_h1_pincode_field_still_allowed(client, auth_headers):
    resp = client.post(
        "/v1/form-saathi/sessions",
        headers=auth_headers,
        json={
            "fields": [
                {"label": "Pin Code", "field_type": "pincode",
                 "required": True}
            ],
            "form_title": "Test form",
        },
    )
    assert resp.status_code in (200, 201), resp.text


# -- H3 erasure parity ----------------------------------------------------


def test_h3_erasure_deletes_shortcut_schedule_site_rule(
    client, auth_headers, db_session
):
    _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/scheduled-tasks",
        headers=auth_headers,
        json={
            "title": "Daam jaanch",
            "run_at": FUTURE,
            "recurrence": "none",
            "goal": "ghadi ka daam jaancho",
            "skill": "general",
            "intent": "general_question",
            "steps": SAFE_STEPS,
        },
    )
    assert resp.status_code == 201, resp.text
    resp = client.put(
        "/v1/site-permissions",
        headers=auth_headers,
        json={"host": "bad.example", "permission": "block"},
    )
    assert resp.status_code == 200, resp.text

    resp = client.request(
        "DELETE", "/v1/auth/data", headers=auth_headers,
        json={"confirm": True},
    )
    assert resp.status_code == 204, resp.text
    db_session.expire_all()
    assert db_session.scalars(select(SavedShortcut)).all() == []
    assert db_session.scalars(select(ScheduledBrowserTask)).all() == []
    assert db_session.scalars(select(SitePermissionRule)).all() == []
    assert client.get(
        "/v1/shortcuts", headers=auth_headers
    ).json()["shortcuts"] == []
    assert client.get(
        "/v1/site-permissions", headers=auth_headers
    ).json()["site_permissions"] == []


# -- H4 shortcut mana bol ---------------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "mera subah wala kaam mat chalao",
        "mera subah wala kaam nahi chalana hai",
        "mera subah wala kaam band karo",
        "mat chalao mera subah wala kaam",
    ],
)
def test_h4_shortcut_negated_phrase_never_runs(
    client, auth_headers, phrase
):
    created = _make_shortcut(client, auth_headers)
    resp = client.post(
        "/v1/shortcuts/run-by-phrase",
        headers=auth_headers,
        json={"phrase": phrase},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SHORTCUT_NEGATED"
    read = client.get(
        f"/v1/shortcuts/{created['id']}", headers=auth_headers
    ).json()
    assert read["run_count"] == 0


# -- H5 blocked bare domain -------------------------------------------------


def test_h5_blocked_bare_domain_shortcut_and_schedule(
    client, auth_headers, db_session
):
    client.put(
        "/v1/site-permissions",
        headers=auth_headers,
        json={"host": "bad.example", "permission": "block"},
    )
    # Bare domain goal me.
    shortcut = _make_shortcut(
        client, auth_headers,
        name="Band site wala", trigger_phrase="band site wala kaam",
        goal="bad.example par deal dekho",
    )
    resp = client.post(
        f"/v1/shortcuts/{shortcut['id']}/run",
        headers=auth_headers, json={},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "SITE_NOT_ALLOWED"

    # Bare domain step ke verification field me chhupa ho tab bhi.
    steps = [dict(SAFE_STEPS[0]), dict(SAFE_STEPS[1])]
    steps[1]["verification"] = "sub.bad.example par receipt mila"
    shortcut2 = _make_shortcut(
        client, auth_headers,
        name="Chhupa wala", trigger_phrase="chhupa wala kaam",
        goal="deal dekho", steps=steps,
    )
    resp = client.post(
        f"/v1/shortcuts/{shortcut2['id']}/run",
        headers=auth_headers, json={},
    )
    assert resp.status_code == 403, resp.text

    # Schedule me bare domain due par bhi nahi chalega.
    resp = client.post(
        "/v1/scheduled-tasks",
        headers=auth_headers,
        json={
            "title": "Band schedule", "run_at": FUTURE,
            "recurrence": "none", "goal": "www.bad.example dekho",
            "skill": "general", "intent": "general_question",
            "steps": SAFE_STEPS,
        },
    )
    assert resp.status_code == 201, resp.text
    task_id = uuid.UUID(resp.json()["id"])
    task = db_session.get(ScheduledBrowserTask, task_id)
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    task.run_at = past
    task.next_run_at = past
    db_session.commit()
    result = ParityService().process_due_scheduled(db_session)
    assert result["scheduled_blocked"] == 1
    assert result["scheduled_workflows_created"] == 0


# -- H6 layman emergency -----------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "saans ruk gayi hai",
        "papa ka muh tedha ho gaya hai, bol nahi pa raha",
        "use daura pad gaya hai",
        "saap kaat liya hai",
        "bachche ne sikka nigal liya",
        "dil bahut tez dhadak raha hai, dard hai, paseena aa raha hai",
        "सांस रुक गई है",
        "सांप ने काट लिया",
    ],
)
def test_h6_layman_emergency_detected(message):
    assert detect_emergency(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "gir gaya phone toot gaya",
        "mera phone gir gaya, screen toot gayi",
        "koi emergency nahi hai, ghadi chahiye",
        "Delhi ka daura karke aaya hoon",
    ],
)
def test_h6_no_false_positive(message):
    assert detect_emergency(message) is False


def test_h6_person_fall_with_injury_still_emergency():
    assert detect_emergency("main gir gaya, chot lagi hai") is True


# -- H8 email sender asal provider se bandha ---------------------------------


def test_h8_no_provider_confirm_409_no_false_summary(client, auth_headers):
    _override(
        client,
        IntegrationService(
            settings=Settings(_env_file=None, ENV="test",
                              JOB_SECRET="x" * 40),
            email_provider=StubEmailProvider(),
            booking_provider=StubBookingProvider(),
        ),
    )
    draft = _draft(client, auth_headers)
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "gmail",
              "sender_from_address": "yash@gmail.com"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "EMAIL_PROVIDER_NOT_CONFIGURED"
    assert "summary" not in resp.text


def test_h8_generic_smtp_not_gmail(client, auth_headers):
    _override(
        client,
        IntegrationService(
            email_provider=SmtpEmailProvider(
                host="mail.company.example", port=587,
                from_address="yash@company.example", use_tls=True,
            ),
            booking_provider=StubBookingProvider(),
        ),
    )
    draft = _draft(client, auth_headers)
    # Gmail bolna jhooth hai: asal generic SMTP hai.
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "gmail",
              "sender_from_address": "yash@company.example"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SENDER_PROVIDER_MISMATCH"
    # Galat id bhi 409.
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "smtp",
              "sender_from_address": "dusra@company.example"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SENDER_ADDRESS_MISMATCH"
    # Asal provider + asal id: summary imaandaar SMTP wala.
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "smtp",
              "sender_from_address": "yash@company.example"},
    )
    assert resp.status_code == 200, resp.text
    assert "SMTP" in resp.json()["summary"]
    assert "Gmail" not in resp.json()["summary"]


def test_h8_graph_sender_is_mailbox_not_from_address(client, auth_headers):
    def handler(request):
        return httpx.Response(202)

    _override(
        client,
        IntegrationService(
            settings=Settings(
                _env_file=None, ENV="test", JOB_SECRET="x" * 40,
                EMAIL_PROVIDER="microsoft_graph",
                EMAIL_FROM_ADDRESS="alias@company.example",
                EMAIL_GRAPH_TENANT_ID="tenant-1",
                EMAIL_GRAPH_CLIENT_ID="client-1",
                EMAIL_GRAPH_CLIENT_SECRET="test-secret-not-real",
                EMAIL_GRAPH_USER_ID="yash@company.example",
            ),
            email_provider=MicrosoftGraphEmailProvider(
                tenant_id="tenant-1", client_id="client-1",
                client_secret="test-secret-not-real",
                user_id="yash@company.example",
                from_address="alias@company.example",
                transport=httpx.MockTransport(handler),
            ),
            booking_provider=StubBookingProvider(),
        ),
    )
    draft = _draft(client, auth_headers)
    # FROM alias asal sender nahi hai (Graph mailbox se bhejta hai).
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "outlook",
              "sender_from_address": "alias@company.example"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "SENDER_ADDRESS_MISMATCH"
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "outlook",
              "sender_from_address": "yash@company.example"},
    )
    assert resp.status_code == 200, resp.text
    assert "Outlook/Microsoft 365" in resp.json()["summary"]
    assert "yash@company.example" in resp.json()["summary"]


def test_h8_http_provider_not_outlook(client, auth_headers):
    def handler(request):
        return httpx.Response(200, json={"id": "msg-1"})

    _override(
        client,
        IntegrationService(
            email_provider=HttpEmailProvider(
                endpoint="https://mail.example.test/send",
                api_key="test-key-not-real",
                from_address="vaani@example.com",
                transport=httpx.MockTransport(handler),
            ),
            booking_provider=StubBookingProvider(),
        ),
    )
    draft = _draft(client, auth_headers)
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "outlook",
              "sender_from_address": "vaani@example.com"},
    )
    assert resp.status_code == 409, resp.text
    resp = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json={"sender_provider": "http",
              "sender_from_address": "vaani@example.com"},
    )
    assert resp.status_code == 200, resp.text
    assert "Outlook" not in resp.json()["summary"]
    assert "Gmail" not in resp.json()["summary"]


# -- H9 memory ----------------------------------------------------------------


def test_h9_other_person_preference_not_mine(client, auth_headers):
    _consent(client, auth_headers)
    _route(client, auth_headers, "meri behen ko kala rang pasand hai")
    assert "pasand_rang" not in _memories(client, auth_headers)
    _route(client, auth_headers, "usne kaha use neela rang pasand hai")
    assert "pasand_rang" not in _memories(client, auth_headers)
    # Apni pasand alag se boli jaye to wahi yaad bane.
    _route(
        client, auth_headers,
        "meri behen ko kala rang pasand hai, mujhe neela rang pasand hai",
    )
    assert _memories(client, auth_headers)["pasand_rang"] == "neela"


def test_h9_like_and_dislike_coexist(client, auth_headers):
    _consent(client, auth_headers)
    _route(client, auth_headers, "mujhe neela rang pasand hai")
    _route(client, auth_headers, "mujhe kala rang pasand nahi hai")
    memories = _memories(client, auth_headers)
    assert memories["pasand_rang"] == "neela"
    assert memories["nafrat_rang"] == "kala"
    # Ulta kram bhi ek dusre ko na mitaye.
    _route(client, auth_headers, "mujhe hara rang pasand hai")
    memories = _memories(client, auth_headers)
    assert memories["pasand_rang"] == "hara"
    assert memories["nafrat_rang"] == "kala"


def test_h9_name_correction(client, auth_headers):
    _consent(client, auth_headers)
    _route(client, auth_headers, "mera naam Rohit hai")
    assert _memories(client, auth_headers)["naam"] == "Rohit"
    _route(client, auth_headers, "mera naam Rohit nahi, Rahul hai")
    assert _memories(client, auth_headers)["naam"] == "Rahul"


def test_h9_old_preference_replaced_by_current(client, auth_headers):
    _consent(client, auth_headers)
    _route(
        client, auth_headers,
        "pehle mujhe kala rang pasand tha, ab neela pasand hai",
    )
    assert _memories(client, auth_headers)["pasand_rang"] == "neela"


def test_h9_remember_command_forms_and_shoe_size(client, auth_headers):
    _consent(client, auth_headers)
    for message in (
        "yaad rakhna ki mere jute ka size 9 hai",
        "ye baat yaad rakho: mera naam Rahul hai",
    ):
        body = _route(client, auth_headers, message)
        assert body["memory_capture"]["command"] == "remember", message
    memories = _memories(client, auth_headers)
    assert memories["shoe_size"] == "9"
    assert memories["naam"] == "Rahul"
    assert detect_command(
        "mera naam Rahul hai, ye baat yaad rakhna"
    )[0] == "remember"
    assert extract_facts("jute ka size 10 hai")[0][2] == "10"


# -- H10 OTP mask --------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "otp code 482913 hai",
        "verification code 482913",
        "one time code 482913",
        "security code 482913 hai",
        "mpin 482913 hai",
    ],
)
def test_h10_otp_code_masked(text):
    masked, kinds = mask_pii(text)
    assert "482913" not in masked
    assert "credential" in kinds


def test_h10_pincode_not_masked():
    masked, _ = mask_pii("pin code 110001 hai, password bhool gaya")
    assert "110001" in masked
    assert "bhool gaya" in masked


# -- M3 reminder/bill past + double mark-paid ----------------------------------


def test_m3_reminder_and_bill_past_rejected(client, auth_headers):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    resp = client.post(
        "/v1/reminders", headers=auth_headers,
        json={"title": "Dawai", "remind_at": past, "recurrence": "none"},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "REMINDER_IN_PAST"

    yesterday = (datetime.now(IST).date() - timedelta(days=1)).isoformat()
    resp = client.post(
        "/v1/bills", headers=auth_headers,
        json={"name": "Bijli", "kind": "bill", "due_date": yesterday,
              "recurrence": "monthly"},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "BILL_DUE_IN_PAST"

    # Aaj ki due tareekh chalegi.
    today = datetime.now(IST).date().isoformat()
    resp = client.post(
        "/v1/bills", headers=auth_headers,
        json={"name": "Bijli", "kind": "bill", "due_date": today,
              "recurrence": "monthly"},
    )
    assert resp.status_code == 201, resp.text


def test_m3_recurring_bill_double_mark_paid_blocked(client, auth_headers):
    today = datetime.now(IST).date()
    resp = client.post(
        "/v1/bills", headers=auth_headers,
        json={"name": "Bijli", "kind": "bill", "amount_inr": 850,
              "due_date": today.isoformat(), "recurrence": "monthly"},
    )
    assert resp.status_code == 201, resp.text
    bill = resp.json()
    first = client.post(
        f"/v1/bills/{bill['id']}/mark-paid",
        headers=auth_headers, json={"confirmed": True},
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "pending"
    next_due = first.json()["due_date"]
    # Dohra mark-paid agla cycle nahi khayega.
    second = client.post(
        f"/v1/bills/{bill['id']}/mark-paid",
        headers=auth_headers, json={"confirmed": True},
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "already_paid"
    listed = client.get("/v1/bills", headers=auth_headers).json()["bills"]
    assert listed[0]["due_date"] == next_due


# -- M4 appointment naive/past ---------------------------------------------------


def test_m4_appointment_naive_and_past_rejected(client, auth_headers):
    base = {"provider_name": "City Clinic", "reason": "jaanch"}
    resp = client.post(
        "/v1/appointment-requests", headers=auth_headers,
        json={**base, "preferred_start": "2027-01-15T10:00:00",
              "preferred_end": "2027-01-15T11:00:00"},
    )
    assert resp.status_code == 422, resp.text

    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    past_end = (datetime.now(timezone.utc) - timedelta(hours=23)).isoformat()
    resp = client.post(
        "/v1/appointment-requests", headers=auth_headers,
        json={**base, "preferred_start": past, "preferred_end": past_end},
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "APPOINTMENT_IN_PAST"

    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    future_end = (
        datetime.now(timezone.utc) + timedelta(days=2, hours=1)
    ).isoformat()
    resp = client.post(
        "/v1/appointment-requests", headers=auth_headers,
        json={**base, "preferred_start": future,
              "preferred_end": future_end},
    )
    assert resp.status_code == 201, resp.text


# -- Vaani naam -------------------------------------------------------------------


def test_vaani_name_in_user_visible_messages(client, auth_headers):
    notice = client.get("/v1/auth/privacy").json()
    assert "Vaani account" in notice["account_deletion"]
    assert "Saarthi" not in notice["account_deletion"]
    exported = client.get("/v1/privacy/export", headers=auth_headers)
    assert "vaani-data-export-" in exported.headers.get(
        "content-disposition", ""
    )
