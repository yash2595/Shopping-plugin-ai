"""DEMO CHAKKAR proof: email sick-leave, hospital booking, hotel
booking, reminder — sab ka ek-saath end-to-end saboot, ek hi file me.

Ye naya feature nahi hai; pehle se bane flows ka demo-wala poora
chakkar hai, bilkul usi kram me jisme demo me dikhaya jayega:

1. Email: draft -> preview -> bina confirm bhejna ruke (409, provider
   tak baat hi nahi) -> confirm-intent summary -> confirm -> send ->
   provider message id; dohra send idempotent (ek hi baar gaya);
   bina provider stub imaandaar sent=false.
2. Hospital: request -> summary -> confirm gate -> provider
   confirmation id; bina confirm book nahi; bina provider imaandaar
   booked=false + clinic number wala next step.
3. Hotel/travel: plan -> option -> select gate -> booking gate ->
   booking nahi hui imaandaar seema (payment kabhi nahi) — jo
   existing vyavhaar hai wahi assert hota hai.
4. Reminder: banao -> samay aane par notification bane -> dohra
   notification nahi -> list me dikhe.
5. Auth: bina token 401, dusre user ka draft/reminder/plan 404.

Sab fixture/fake provider par hai (httpx MockTransport); asal
email/booking live NOT VERIFIED hai — yahan sirf chakkar ka saboot
hai, kisi asal provider ka nahi. Koi asal key istemal nahi hoti.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from app.deps import get_integration_service
from app.integrations import (
    HttpBookingProvider,
    HttpEmailProvider,
    StubBookingProvider,
    StubEmailProvider,
)
from app.models.alert import AlertNotification
from app.models.integration import BookingAttempt, EmailSendAttempt
from app.services.auth_service import AuthService
from app.services.calendar_service import IST, CalendarService
from app.services.integration_service import IntegrationService


# Email bhejne se pehle sender confirm compulsory hai aur asal
# provider/id se bandha hai — demo fake HTTP provider hai, isliye
# confirm bhi imaandaar "http" + wahi id hai, Gmail ka jhooth nahi.
SENDER = {
    "sender_provider": "http",
    "sender_from_address": "vaani@example.com",
}


# ---- helpers ---------------------------------------------------------------
def _other_headers(db_session):
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _override(client, service):
    client.app.dependency_overrides[get_integration_service] = lambda: service


def _fake_email_service(calls):
    """Fake email provider: har call gin-ta hai, message id deta hai."""

    def handler(request):
        calls.append(
            {
                "url": str(request.url),
                "idem": request.headers.get("idempotency-key"),
                "payload": json.loads(request.content),
            }
        )
        return httpx.Response(200, json={"id": "demo-msg-001"})

    return IntegrationService(
        email_provider=HttpEmailProvider(
            endpoint="https://mail.example.test/send",
            api_key="test-email-key-not-real",
            from_address="vaani@example.com",
            transport=httpx.MockTransport(handler),
        ),
        booking_provider=StubBookingProvider(),
    )


def _fake_booking_service(calls, slot_start, slot_end):
    """Fake booking provider: har call gin-ta hai, confirmation deta hai."""

    def handler(request):
        calls.append(
            {
                "url": str(request.url),
                "idem": request.headers.get("idempotency-key"),
                "payload": json.loads(request.content),
            }
        )
        return httpx.Response(
            200,
            json={
                "confirmation_id": "DEMO-BK-7788",
                "slot_start": slot_start,
                "slot_end": slot_end,
            },
        )

    return IntegrationService(
        email_provider=StubEmailProvider(),
        booking_provider=HttpBookingProvider(
            endpoint="https://booking.example.test/book",
            api_key="test-booking-key-not-real",
            transport=httpx.MockTransport(handler),
        ),
    )


def _sick_leave_draft(client, headers):
    response = client.post(
        "/v1/email-drafts",
        headers=headers,
        json={
            "recipient_email": "sir@example.com",
            "subject": "Sick leave ke liye aavedan — aaj",
            "body_text": (
                "Namaste sir, tabiyat kharab hai (bukhaar), "
                "aaj ki chhutti de dijiye. Kaam kal pura kar dunga. — Yash"
            ),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _hospital_request(client, headers):
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=1)
    response = client.post(
        "/v1/appointment-requests",
        headers=headers,
        json={
            "provider_name": "City Hospital",
            "reason": "bukhaar ki jaanch",
            "preferred_start": start.isoformat(),
            "preferred_end": end.isoformat(),
            "contact_phone": "+91 98765 43210",
            "clinic_phone": "011-4155-1234",
        },
    )
    assert response.status_code == 201, response.text
    return response.json(), start, end


# ---- 1. Email sick-leave poora chakkar --------------------------------------
def test_demo_email_sick_leave_poora_chakkar(client, auth_headers, db_session):
    calls = []
    _override(client, _fake_email_service(calls))

    # Draft banao + preview: abhi bheja kuch nahi gaya.
    draft = _sick_leave_draft(client, auth_headers)
    assert draft["status"] == "draft"
    assert draft["sent_at"] is None
    preview = client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["recipient_email"] == "sir@example.com"
    assert "Sick leave" in preview.json()["subject"]
    assert "bukhaar" in preview.json()["body_text"]
    assert calls == []

    # Bina confirm seedha send: 409 gate, provider tak baat hi nahi gayi.
    bina_gate = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={
            "confirm_token": "bina-gate-token-123",
            "idempotency_key": "demo-sick-0",
            **SENDER,
        },
    )
    assert bina_gate.status_code == 409, bina_gate.text
    # Bina confirm-intent gate ke send 409 par hi rukta hai.
    assert bina_gate.json()["error"]["code"] in (
        "CONFIRMATION_REQUIRED",
        "SENDER_CONFIRMATION_REQUIRED",
    )
    assert calls == []

    # Confirm-intent: summary/hash preview se milta hai.
    intent = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json=SENDER,
    )
    assert intent.status_code == 200, intent.text
    intent_body = intent.json()
    assert intent_body["recipient_email"] == "sir@example.com"
    assert intent_body["sender_provider"] == "http"
    assert intent_body["sender_from_address"] == "vaani@example.com"
    assert "server ke email provider" in intent_body["summary"]
    assert "Gmail" not in intent_body["summary"]
    assert intent_body["content_hash"] == draft["content_hash"]
    assert "sir@example.com" in intent_body["summary"]
    assert intent_body["confirm_token"]
    assert calls == []  # summary dikhana bhejna nahi hai

    # Galat token: phir bhi 409, provider phir bhi chup.
    galat = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={
            "confirm_token": "galat-token-123456",
            "idempotency_key": "demo-sick-0b",
            **SENDER,
        },
    )
    assert galat.status_code == 409
    assert calls == []

    # Sahi confirm: send hua, provider message id saboot hai.
    sent = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={
            "confirm_token": intent_body["confirm_token"],
            "idempotency_key": "demo-sick-1",
            **SENDER,
        },
    )
    assert sent.status_code == 200, sent.text
    sent_body = sent.json()
    assert sent_body["sent"] is True
    assert sent_body["status"] == "sent"
    assert sent_body["provider_message_id"] == "demo-msg-001"
    assert sent_body["idempotent_replay"] is False
    assert len(calls) == 1
    assert calls[0]["payload"]["to"] == ["sir@example.com"]
    assert "Sick leave" in calls[0]["payload"]["subject"]
    assert "bukhaar" in calls[0]["payload"]["text"]
    assert calls[0]["idem"] == "demo-sick-1"

    # Draft ab sent hai, sent_at ke saath.
    after = client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    ).json()
    assert after["status"] == "sent" and after["sent_at"]

    # Dohra send (wahi idempotency key): purana result, dusra email nahi.
    replay = client.post(
        f"/v1/email-drafts/{draft['id']}/send",
        headers=auth_headers,
        json={
            "confirm_token": "replay-token-123456",
            "idempotency_key": "demo-sick-1",
            **SENDER,
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["provider_message_id"] == "demo-msg-001"
    assert len(calls) == 1  # ek hi baar gaya

    # Nayi key se dobara bhejne ka raasta bhi band: intent hi 409.
    again = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json=SENDER,
    )
    assert again.status_code == 409
    assert len(calls) == 1
    attempts = db_session.scalars(select(EmailSendAttempt)).all()
    assert len(attempts) == 1 and attempts[0].status == "sent"


def test_demo_email_bina_provider_imaandaar_409(client, auth_headers):
    # Koi override nahi: default stub. Confirm-intent par hi
    # imaandaar 409 — jhootha summary/token kabhi nahi banta.
    draft = _sick_leave_draft(client, auth_headers)
    intent = client.post(
        f"/v1/email-drafts/{draft['id']}/confirm-intent",
        headers=auth_headers,
        json=SENDER,
    )
    assert intent.status_code == 409, intent.text
    assert intent.json()["error"]["code"] == "EMAIL_PROVIDER_NOT_CONFIGURED"
    assert "summary" not in intent.text
    got = client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    ).json()
    assert got["status"] == "draft"
    assert got["sent_at"] is None


# ---- 2. Hospital booking poora chakkar --------------------------------------
def test_demo_hospital_booking_poora_chakkar(client, auth_headers, db_session):
    request, start, end = _hospital_request(client, auth_headers)
    assert request["status"] == "requested"
    assert request["confirmation_id"] is None
    calls = []
    _override(
        client,
        _fake_booking_service(calls, start.isoformat(), end.isoformat()),
    )

    # Preview: jo manga wahi dikhta hai, book kuch nahi hua.
    preview = client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["provider_name"] == "City Hospital"
    assert preview.json()["status"] == "requested"

    # Bina confirm book: 409 gate, provider tak baat hi nahi gayi.
    bina_gate = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": "bina-gate-token-123",
            "idempotency_key": "demo-hosp-0",
        },
    )
    assert bina_gate.status_code == 409, bina_gate.text
    assert calls == []

    # Confirm-intent summary, phir galat token par bhi 409.
    intent = client.post(
        f"/v1/appointment-requests/{request['id']}/confirm-intent",
        headers=auth_headers,
    )
    assert intent.status_code == 200, intent.text
    assert intent.json()["provider_name"] == "City Hospital"
    assert intent.json()["content_hash"] == request["content_hash"]
    assert "City Hospital" in intent.json()["summary"]
    galat = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": "galat-token-123456",
            "idempotency_key": "demo-hosp-0b",
        },
    )
    assert galat.status_code == 409
    assert calls == []

    # Sahi confirm: booked, provider confirmation id + slot saboot hai.
    booked = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": intent.json()["confirm_token"],
            "idempotency_key": "demo-hosp-1",
        },
    )
    assert booked.status_code == 200, booked.text
    body = booked.json()
    assert body["booked"] is True
    assert body["status"] == "booked"
    assert body["confirmation_id"] == "DEMO-BK-7788"
    assert body["slot_start"] and body["slot_end"]
    assert len(calls) == 1
    assert calls[0]["idem"] == "demo-hosp-1"

    after = client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    ).json()
    assert after["status"] == "booked"
    assert after["confirmation_id"] == "DEMO-BK-7788"
    assert after["booked_at"]

    # Dohra book (wahi key): purana result, dusri booking nahi gayi.
    replay = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": "replay-token-123456",
            "idempotency_key": "demo-hosp-1",
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["confirmation_id"] == "DEMO-BK-7788"
    assert len(calls) == 1
    attempts = db_session.scalars(select(BookingAttempt)).all()
    assert len(attempts) == 1 and attempts[0].status == "booked"


def test_demo_hospital_bina_provider_imaandaar_seema(client, auth_headers):
    # Default stub: confirm ke baad bhi jhoothi booking nahi —
    # booked=false, confirmation invent nahi, next step me user ka
    # diya clinic number hi hai.
    request, _, _ = _hospital_request(client, auth_headers)
    intent = client.post(
        f"/v1/appointment-requests/{request['id']}/confirm-intent",
        headers=auth_headers,
    )
    assert intent.status_code == 200, intent.text
    booked = client.post(
        f"/v1/appointment-requests/{request['id']}/book",
        headers=auth_headers,
        json={
            "confirm_token": intent.json()["confirm_token"],
            "idempotency_key": "demo-hosp-stub-1",
        },
    )
    assert booked.status_code == 200, booked.text
    body = booked.json()
    assert body["booked"] is False
    assert body["status"] == "not_configured"
    assert body["confirmation_id"] is None
    assert "account juda nahi hai" in body["reason"]
    assert "011-4155-1234" in body["next_step"]
    after = client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    ).json()
    assert after["status"] == "requested"
    assert after["confirmation_id"] is None


# ---- 3. Hotel/travel booking: imaandaar seema --------------------------------
def test_demo_hotel_booking_imaandaar_seema(client, auth_headers):
    travel_date = (datetime.now(IST).date() + timedelta(days=30)).isoformat()
    return_date = (datetime.now(IST).date() + timedelta(days=32)).isoformat()
    plan_payload = {
        "mode": "hotel",
        "destination": "Jaipur",
        "travel_date": travel_date,
        "return_date": return_date,
        "travellers": 2,
        "nights": 2,
        "budget_inr": 6000,
    }

    # Bina confirmed plan banta hi nahi.
    bina_confirm = client.post(
        "/v1/travel/plans", json=plan_payload, headers=auth_headers
    )
    assert bina_confirm.status_code in (409, 422), bina_confirm.text
    assert client.get(
        "/v1/travel/plans", headers=auth_headers
    ).json()["plans"] == []

    plan = client.post(
        "/v1/travel/plans",
        json={**plan_payload, "confirmed": True},
        headers=auth_headers,
    )
    assert plan.status_code == 201, plan.text
    plan = plan.json()
    assert plan["mode"] == "hotel" and plan["status"] == "draft"

    # Option jodo (capture keemat ke saath).
    with_options = client.post(
        f"/v1/travel/plans/{plan['id']}/options",
        json={
            "options": [
                {
                    "name": "Hotel Demo Palace",
                    "mode": "hotel",
                    "price_inr": 4500,
                    "rating": 4.3,
                    "source_url": "https://example.com/hotel/demo-palace",
                    "source_text": "hotel page par dikha",
                }
            ]
        },
        headers=auth_headers,
    )
    assert with_options.status_code == 200, with_options.text
    assert with_options.json()["status"] == "options_ready"
    assert with_options.json()["options"][0]["price_inr"] == 4500

    # Bina confirmed select nahi hota.
    bina_select = client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0},
        headers=auth_headers,
    )
    assert bina_select.status_code == 409
    selected = client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["status"] == "selected"
    assert selected.json()["selected_option"]["name"] == "Hotel Demo Palace"

    # Booking-intent summary me seema saaf likhi hai.
    intent = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={},
        headers=auth_headers,
    )
    assert intent.status_code == 200, intent.text
    intent_body = intent.json()
    assert intent_body["mode"] == "hotel"
    assert intent_body["price_inr"] == 4500
    assert intent_body["booking_execution"] is False
    assert intent_body["payment_execution"] is False
    assert "Hotel Demo Palace" in intent_body["summary"]
    assert "booking nahi hogi" in intent_body["summary"]
    token = intent_body["confirm_token"]
    assert token

    # Bina token / galat token: 409, kuch book nahi hota.
    for attempt_body in ({}, {"confirm_token": "galat-token"}):
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/booking-attempt",
            json=attempt_body,
            headers=auth_headers,
        )
        assert resp.status_code == 409, resp.text
        assert resp.json()["error"]["code"] == "confirmation_required"

    # Sahi token par bhi imaandaar seema: booking nahi hui,
    # payment kabhi nahi — existing vyavhaar yahi hai.
    attempt = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-attempt",
        json={"confirm_token": token},
        headers=auth_headers,
    )
    assert attempt.status_code == 200, attempt.text
    attempt_body = attempt.json()
    assert attempt_body["booked"] is False
    assert attempt_body["status"] == "not_configured"
    assert attempt_body["booking_execution"] is False
    assert attempt_body["payment_execution"] is False
    assert attempt_body["price_inr"] == 4500
    assert attempt_body["selected_option"]["name"] == "Hotel Demo Palace"

    # Token ek-baar ka hai; plan ab bhi sirf selected hai, booked nahi.
    again = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-attempt",
        json={"confirm_token": token},
        headers=auth_headers,
    )
    assert again.status_code == 409
    detail = client.get(
        f"/v1/travel/plans/{plan['id']}", headers=auth_headers
    ).json()
    assert detail["status"] == "selected"


# ---- 4. Reminder poora chakkar ----------------------------------------------
def test_demo_reminder_poora_chakkar(client, auth_headers, db_session):
    due_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    # Past reminder create ab 422 hai; future bana kar DB me samay
    # peeche karte hain taaki due chakkar waisa hi proof ho.
    created = client.post(
        "/v1/reminders",
        headers=auth_headers,
        json={
            "title": "Dawai leni hai",
            "remind_at": (
                datetime.now(timezone.utc) + timedelta(hours=1)
            ).isoformat(),
            "recurrence": "none",
            "note": "khane ke baad",
        },
    )
    assert created.status_code == 201, created.text
    reminder = created.json()
    assert reminder["status"] == "active"
    from app.models.calendar import Reminder

    row = db_session.get(Reminder, uuid.UUID(reminder["id"]))
    row.remind_at = due_at
    row.next_remind_at = due_at
    db_session.commit()

    # List me dikhta hai.
    listed = client.get("/v1/reminders", headers=auth_headers)
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()["reminders"]] == [reminder["id"]]

    # Samay aa gaya: due processing se notification banta hai.
    service = CalendarService()
    first = service.process_due(db_session)
    assert first["reminder_notifications_created"] == 1

    # Dohra processing: dohra notification nahi.
    second = service.process_due(db_session)
    assert second["reminder_notifications_created"] == 0
    notes = list(
        db_session.scalars(
            select(AlertNotification).where(
                AlertNotification.kind == "reminder",
                AlertNotification.source_id == uuid.UUID(reminder["id"]),
            )
        ).all()
    )
    assert len(notes) == 1
    assert notes[0].title == "Dawai leni hai"

    # Notification list me bhi ek hi baar dikhta hai.
    notifications = client.get("/v1/notifications", headers=auth_headers)
    assert notifications.status_code == 200, notifications.text
    matching = [
        n
        for n in notifications.json()
        if n["kind"] == "reminder" and n["source_id"] == reminder["id"]
    ]
    assert len(matching) == 1

    # Ek-baar wala reminder due ke baad done ho jata hai.
    listed_after = client.get("/v1/reminders", headers=auth_headers).json()
    assert listed_after["reminders"][0]["status"] == "done"
    assert listed_after["reminders"][0]["next_remind_at"] is None


# ---- 5. Auth: bina token 401, dusre ka 404 -----------------------------------
def test_demo_auth_bina_token_401_dusre_ka_404(
    client, auth_headers, db_session
):
    draft = _sick_leave_draft(client, auth_headers)
    request, _, _ = _hospital_request(client, auth_headers)
    reminder = client.post(
        "/v1/reminders",
        headers=auth_headers,
        json={
            "title": "Doctor",
            "remind_at": (
                datetime.now(timezone.utc) + timedelta(days=1)
            ).isoformat(),
            "recurrence": "none",
        },
    ).json()
    travel_date = (datetime.now(IST).date() + timedelta(days=30)).isoformat()
    plan = client.post(
        "/v1/travel/plans",
        json={
            "mode": "hotel",
            "destination": "Jaipur",
            "travel_date": travel_date,
            "nights": 1,
            "confirmed": True,
        },
        headers=auth_headers,
    ).json()

    # Bina token: har demo raasta 401.
    for method, path, payload in (
        ("get", "/v1/email-drafts", None),
        ("get", f"/v1/email-drafts/{draft['id']}", None),
        ("get", "/v1/appointment-requests", None),
        ("get", f"/v1/appointment-requests/{request['id']}", None),
        ("get", "/v1/reminders", None),
        ("get", "/v1/travel/plans", None),
        ("get", f"/v1/travel/plans/{plan['id']}", None),
        ("get", "/v1/notifications", None),
        (
            "post",
            "/v1/email-drafts",
            {
                "recipient_email": "sir@example.com",
                "subject": "Hi",
                "body_text": "hello",
            },
        ),
        (
            "post",
            f"/v1/email-drafts/{draft['id']}/send",
            {
                "confirm_token": "bina-token-12345",
                "idempotency_key": "a1",
                **SENDER,
            },
        ),
        (
            "post",
            f"/v1/appointment-requests/{request['id']}/book",
            {"confirm_token": "bina-token-12345", "idempotency_key": "a2"},
        ),
    ):
        resp = getattr(client, method)(path, json=payload) if payload else getattr(client, method)(path)
        assert resp.status_code == 401, (method, path, resp.text)

    # Dusra user: draft/request/reminder/plan sab 404, list khaali.
    other = _other_headers(db_session)
    assert (
        client.get(f"/v1/email-drafts/{draft['id']}", headers=other).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/email-drafts/{draft['id']}/confirm-intent",
            headers=other,
            json=SENDER,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/email-drafts/{draft['id']}/send",
            headers=other,
            json={
                "confirm_token": "dusre-ka-token-123",
                "idempotency_key": "demo-x1",
                **SENDER,
            },
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/v1/appointment-requests/{request['id']}", headers=other
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/appointment-requests/{request['id']}/book",
            headers=other,
            json={
                "confirm_token": "dusre-ka-token-123",
                "idempotency_key": "demo-x2",
            },
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/v1/reminders/{reminder['id']}",
            json={"title": "hack"},
            headers=other,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/reminders/{reminder['id']}/delete",
            json={"confirmed": True},
            headers=other,
        ).status_code
        == 404
    )
    assert (
        client.get(f"/v1/travel/plans/{plan['id']}", headers=other).status_code
        == 404
    )
    assert client.get("/v1/email-drafts", headers=other).json() == []
    assert client.get("/v1/appointment-requests", headers=other).json() == []
    assert client.get("/v1/reminders", headers=other).json() == {
        "reminders": []
    }
    assert client.get("/v1/travel/plans", headers=other).json() == {
        "plans": []
    }

    # Owner ka sab waisa hi hai, kuch badla nahi.
    assert client.get(
        f"/v1/email-drafts/{draft['id']}", headers=auth_headers
    ).json()["status"] == "draft"
    assert client.get(
        f"/v1/appointment-requests/{request['id']}", headers=auth_headers
    ).json()["status"] == "requested"
    assert (
        client.get("/v1/reminders", headers=auth_headers).json()["reminders"][
            0
        ]["title"]
        == "Doctor"
    )
