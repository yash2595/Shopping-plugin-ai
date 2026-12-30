"""Travel (yatra): plan/options/compare/select, booking gate ki
imaandaar seema, reminder/expense link, owner-scope, privacy.

Pakka usool har test me: keemat/rating/samaya capture me na ho to
null rehta hai, invent kabhi nahi; bina confirmation/token ke
booking/payment ka raasta band hai; sahi token par bhi booked
nahi hota (not_configured).
"""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.calendar import Bill, Reminder
from app.models.travel import TravelPlan
from app.services.auth_service import AuthService
from app.services.calendar_service import IST
from app.services.maintenance_service import MaintenanceService


def _travel_date(days=30):
    return (datetime.now(IST).date() + timedelta(days=days)).isoformat()


def _other_headers(db_session: Session) -> dict[str, str]:
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _make_plan(client, headers, **overrides):
    payload = {
        "mode": "train",
        "origin": "Delhi",
        "destination": "Jaipur",
        "travel_date": _travel_date(),
        "return_date": _travel_date(32),
        "travellers": 2,
        "nights": 2,
        "budget_inr": 3000,
        "confirmed": True,
    }
    payload.update(overrides)
    resp = client.post("/v1/travel/plans", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _add_options(client, headers, plan_id, options):
    resp = client.post(
        f"/v1/travel/plans/{plan_id}/options",
        json={"options": options},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


OPTIONS = [
    {
        "name": "Shatabdi Express",
        "mode": "train",
        "departure_text": "06:05 NDLS",
        "arrival_text": "10:40 JP",
        "duration_minutes": 275,
        "price_inr": 1450,
        "rating": 4.2,
        "source_url": "https://example.com/train/shatabdi",
        "source_text": "IRCTC page par dikha",
    },
    {
        "name": "Double Decker",
        "mode": "train",
        "departure_text": "17:35 DEE",
        "arrival_text": "22:05 JP",
        "duration_minutes": 270,
        "price_inr": 980,
        "rating": 3.8,
        "source_url": "https://example.com/train/dd",
    },
    {
        "name": "Maharaja Luxury",
        "mode": "train",
        "duration_minutes": 240,
        "price_inr": 5200,
        "rating": 4.9,
    },
]


# -- poora flow -----------------------------------------------------------


def test_full_travel_flow(client: TestClient, auth_headers, db_session):
    plan = _make_plan(client, auth_headers)
    assert set(plan) == {
        "id", "mode", "origin", "destination", "travel_date",
        "return_date", "travellers", "nights", "budget_inr", "status",
        "options", "selected_option", "reminder_id", "bill_id",
        "created_at", "updated_at",
    }
    assert plan["status"] == "draft"
    assert plan["options"] == []
    assert plan["selected_option"] is None
    assert plan["budget_inr"] == 3000

    plan = _add_options(client, auth_headers, plan["id"], OPTIONS)
    assert plan["status"] == "options_ready"
    assert len(plan["options"]) == 3
    assert plan["options"][0]["price_inr"] == 1450

    compared = client.get(
        f"/v1/travel/plans/{plan['id']}/compare", headers=auth_headers
    )
    assert compared.status_code == 200, compared.text
    body = compared.json()
    assert body["cheapest"]["index"] == 1
    assert body["cheapest"]["price_inr"] == 980
    assert "Sabse sasta" in body["cheapest"]["reason"]
    assert body["fastest"]["index"] == 2
    assert body["fastest"]["duration_minutes"] == 240
    assert body["most_comfortable"]["index"] == 2
    assert body["most_comfortable"]["rating"] == 4.9
    assert body["within_budget_indexes"] == [0, 1]
    assert body["over_budget_indexes"] == [2]
    assert body["options"][2]["within_budget"] is False
    assert body["options"][2]["over_budget_by_inr"] == 2200

    selected = client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["status"] == "selected"
    assert selected.json()["selected_option"]["name"] == "Shatabdi Express"

    intent = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={},
        headers=auth_headers,
    )
    assert intent.status_code == 200, intent.text
    intent_body = intent.json()
    assert intent_body["price_inr"] == 1450
    assert intent_body["booking_execution"] is False
    assert intent_body["payment_execution"] is False
    assert "Shatabdi Express" in intent_body["summary"]
    assert "booking nahi hogi" in intent_body["summary"]
    token = intent_body["confirm_token"]
    assert token

    # Token ka hash DB me hai, asal token kahin store nahi.
    row = db_session.get(TravelPlan, uuid.UUID(plan["id"]))
    assert row.confirm_token_hash
    assert row.confirm_token_hash != token
    assert token not in str(row.options)

    # Bina token / galat token: 409, kuch book nahi hota.
    for attempt_body in ({}, {"confirm_token": None},
                         {"confirm_token": "galat-token"}):
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/booking-attempt",
            json=attempt_body,
            headers=auth_headers,
        )
        assert resp.status_code == 409, resp.text
        assert resp.json()["error"]["code"] == "confirmation_required"

    # Sahi token par bhi imaandaar seema: booked nahi hua.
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
    assert attempt_body["price_inr"] == 1450

    # Token ek-baar ka hai: dobara wahi token 409.
    again = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-attempt",
        json={"confirm_token": token},
        headers=auth_headers,
    )
    assert again.status_code == 409

    # Reminder link: asal Reminder, duplicate nahi.
    link = client.post(
        f"/v1/travel/plans/{plan['id']}/reminder-link",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert link.status_code == 200, link.text
    assert link.json()["created"] is True
    reminder_id = link.json()["reminder_id"]
    # Yatra se ek din pehle subah 9 IST.
    travel = datetime.fromisoformat(plan["travel_date"]).date()
    expected = datetime.combine(
        travel - timedelta(days=1),
        datetime.min.time().replace(hour=9),
        tzinfo=IST,
    )
    assert datetime.fromisoformat(
        link.json()["remind_at"]
    ) == expected.astimezone(timezone.utc)
    link2 = client.post(
        f"/v1/travel/plans/{plan['id']}/reminder-link",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert link2.json()["created"] is False
    assert link2.json()["reminder_id"] == reminder_id
    reminders = list(db_session.scalars(select(Reminder)).all())
    assert len(reminders) == 1
    listed = client.get("/v1/reminders", headers=auth_headers).json()
    assert [r["id"] for r in listed["reminders"]] == [reminder_id]

    # Expense note: asal Bill, rakam chune option ki asal keemat.
    expense = client.post(
        f"/v1/travel/plans/{plan['id']}/expense-note",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert expense.status_code == 200, expense.text
    assert expense.json()["created"] is True
    assert expense.json()["amount_inr"] == 1450
    assert expense.json()["due_date"] == plan["travel_date"]
    expense2 = client.post(
        f"/v1/travel/plans/{plan['id']}/expense-note",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert expense2.json()["created"] is False
    assert expense2.json()["bill_id"] == expense.json()["bill_id"]
    assert len(list(db_session.scalars(select(Bill)).all())) == 1

    detail = client.get(
        f"/v1/travel/plans/{plan['id']}", headers=auth_headers
    ).json()
    assert detail["reminder_id"] == reminder_id
    assert detail["bill_id"] == expense.json()["bill_id"]
    assert "confirm_token" not in str(detail)


# -- confirmation gate / validation ----------------------------------------


def test_create_needs_confirmation_and_sane_slots(client, auth_headers):
    base = {
        "mode": "flight",
        "origin": "Delhi",
        "destination": "Goa",
        "travel_date": _travel_date(),
    }
    for body in (base, {**base, "confirmed": False},
                 {**base, "confirmed": "true"}):
        resp = client.post("/v1/travel/plans", json=body,
                           headers=auth_headers)
        assert resp.status_code in (409, 422), resp.text
    assert client.get(
        "/v1/travel/plans", headers=auth_headers
    ).json()["plans"] == []

    past = client.post(
        "/v1/travel/plans",
        json={**base, "confirmed": True,
              "travel_date": _travel_date(-1)},
        headers=auth_headers,
    )
    assert past.status_code == 422
    assert past.json()["error"]["code"] == "travel_date_in_past"

    bad_bodies = [
        {**base, "confirmed": True, "return_date": _travel_date(1),
         "travel_date": _travel_date(5)},  # wapsi pehle
        {**base, "confirmed": True, "origin": None},  # flight bina origin
        {**base, "confirmed": True, "travellers": 0},
        {**base, "confirmed": True, "travellers": 21},
        {**base, "confirmed": True, "nights": 0},
        {**base, "confirmed": True, "budget_inr": -100},
        {**base, "confirmed": True, "mode": "bus"},
        {**base, "confirmed": True, "destination": "   "},
        {**base, "confirmed": True, "extra_field": 1},
    ]
    for body in bad_bodies:
        resp = client.post("/v1/travel/plans", json=body,
                           headers=auth_headers)
        assert resp.status_code == 422, (body, resp.text)

    # Hotel me origin zaroori nahi.
    hotel = _make_plan(
        client, auth_headers, mode="hotel", origin=None,
        destination="Manali", nights=3,
    )
    assert hotel["origin"] is None
    assert hotel["mode"] == "hotel"


def test_select_and_links_need_confirmation(client, auth_headers,
                                            db_session):
    plan = _make_plan(client, auth_headers)
    _add_options(client, auth_headers, plan["id"], OPTIONS[:1])

    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0},
        headers=auth_headers,
    )
    assert resp.status_code == 409
    detail = client.get(
        f"/v1/travel/plans/{plan['id']}", headers=auth_headers
    ).json()
    assert detail["status"] == "options_ready"
    assert detail["selected_option"] is None

    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 5, "confirmed": True},
        headers=auth_headers,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_option_index"

    # Bina chune option ke booking-intent / expense-note 409.
    for path in ("booking-intent", "expense-note"):
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/{path}",
            json={"confirmed": True},
            headers=auth_headers,
        )
        assert resp.status_code == 409, (path, resp.text)
        assert resp.json()["error"]["code"] == "no_selected_option"

    # Reminder/expense bina confirmation ke kuch nahi banata.
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    for path in ("reminder-link", "expense-note", "cancel"):
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/{path}",
            json={},
            headers=auth_headers,
        )
        assert resp.status_code == 409, (path, resp.text)
    assert list(db_session.scalars(select(Reminder)).all()) == []
    assert list(db_session.scalars(select(Bill)).all()) == []
    detail = client.get(
        f"/v1/travel/plans/{plan['id']}", headers=auth_headers
    ).json()
    assert detail["status"] == "selected"


def test_expired_and_reselect_invalidates_token(client, auth_headers,
                                                db_session):
    plan = _make_plan(client, auth_headers)
    _add_options(client, auth_headers, plan["id"], OPTIONS[:2])
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    intent = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={}, headers=auth_headers,
    ).json()
    # Chunav badla: purana token bekaar.
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 1, "confirmed": True},
        headers=auth_headers,
    )
    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-attempt",
        json={"confirm_token": intent["confirm_token"]},
        headers=auth_headers,
    )
    assert resp.status_code == 409

    # Expired token bhi 409.
    intent2 = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={}, headers=auth_headers,
    ).json()
    row = db_session.get(TravelPlan, uuid.UUID(plan["id"]))
    row.confirm_expires_at = datetime.now(timezone.utc) - timedelta(
        minutes=1
    )
    db_session.commit()
    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-attempt",
        json={"confirm_token": intent2["confirm_token"]},
        headers=auth_headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "confirmation_required"


# -- options capture seema / sanitize ---------------------------------------


def test_options_sanitize_bounds_and_dedupe(client, auth_headers):
    plan = _make_plan(client, auth_headers)
    dirty = {
        "name": "  Hotel <script>alert(1)</script>  Grand ",
        "mode": "hotel",
        "source_text": "page par <b>dikha</b>\x07 tha",
        "price_inr": 2500,
    }
    updated = _add_options(client, auth_headers, plan["id"], [dirty])
    stored = updated["options"][0]
    assert "<" not in stored["name"] and ">" not in stored["name"]
    assert "\x07" not in stored["source_text"]
    assert stored["rating"] is None
    assert stored["duration_minutes"] is None

    # Wahi option dobara capture: duplicate hatt ta hai.
    updated = _add_options(client, auth_headers, plan["id"], [dirty])
    assert len(updated["options"]) == 1

    bad_options = [
        {"name": "X", "mode": "train",
         "source_url": "http://example.com/x"},  # https hi chalega
        {"name": "X", "mode": "train",
         "source_url": "javascript:alert(1)"},
        {"name": "X", "mode": "train",
         "source_url": "https://user:pass@example.com/x"},
        {"name": "X", "mode": "train", "price_inr": 0},
        {"name": "X", "mode": "train", "price_inr": -5},
        {"name": "X", "mode": "train", "rating": 5.5},
        {"name": "X", "mode": "train", "rating": -1},
        {"name": "X", "mode": "train", "duration_minutes": 0},
        {"name": "X", "mode": "bus"},
        {"mode": "train"},  # name zaroori
        {"name": "X"},  # mode zaroori
    ]
    for option in bad_options:
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/options",
            json={"options": [option]},
            headers=auth_headers,
        )
        assert resp.status_code == 422, (option, resp.text)

    # Ek request me 31 options 422; kul 30 ki seema 409.
    many = [
        {"name": f"Option {i}", "mode": "train"} for i in range(31)
    ]
    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/options",
        json={"options": many},
        headers=auth_headers,
    )
    assert resp.status_code == 422
    _add_options(client, auth_headers, plan["id"], many[:29])
    detail = client.get(
        f"/v1/travel/plans/{plan['id']}", headers=auth_headers
    ).json()
    assert len(detail["options"]) == 30
    resp = client.post(
        f"/v1/travel/plans/{plan['id']}/options",
        json={"options": [{"name": "Ek Aur", "mode": "train"}]},
        headers=auth_headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "options_limit_reached"


# -- compare imaandaari: invent kabhi nahi ----------------------------------


def test_compare_never_invents_price_rating_duration(client, auth_headers):
    plan = _make_plan(client, auth_headers, budget_inr=None)
    # Khaali plan par compare: salah null, wajah notes me.
    body = client.get(
        f"/v1/travel/plans/{plan['id']}/compare", headers=auth_headers
    ).json()
    assert body["cheapest"] is None
    assert body["fastest"] is None
    assert body["most_comfortable"] is None
    assert body["notes"]

    _add_options(
        client, auth_headers, plan["id"],
        [
            {"name": "Bina Keemat Train", "mode": "train",
             "departure_text": "subah"},
            {"name": "Doosri Train", "mode": "train"},
        ],
    )
    body = client.get(
        f"/v1/travel/plans/{plan['id']}/compare", headers=auth_headers
    ).json()
    assert body["cheapest"] is None
    assert body["fastest"] is None
    assert body["most_comfortable"] is None
    assert body["within_budget_indexes"] == []
    assert body["over_budget_indexes"] == []
    for compared in body["options"]:
        assert compared["option"]["price_inr"] is None
        assert compared["option"]["rating"] is None
        assert compared["within_budget"] is None
    notes = " ".join(body["notes"])
    assert "invent nahi" in notes

    # Ek option ki keemat hai, doosre ki nahi: sasta sirf asal
    # keemat wala; bina keemat wala budget jaanch se bahar (null).
    plan2 = _make_plan(client, auth_headers)
    _add_options(
        client, auth_headers, plan2["id"],
        [
            {"name": "Keemat Wali", "mode": "train", "price_inr": 4000},
            {"name": "Bina Keemat", "mode": "train"},
        ],
    )
    body = client.get(
        f"/v1/travel/plans/{plan2['id']}/compare", headers=auth_headers
    ).json()
    assert body["cheapest"]["index"] == 0
    assert body["over_budget_indexes"] == [0]
    assert body["options"][1]["within_budget"] is None


def test_expense_note_amount_null_without_price(client, auth_headers):
    plan = _make_plan(client, auth_headers)
    _add_options(
        client, auth_headers, plan["id"],
        [{"name": "Bina Keemat Train", "mode": "train"}],
    )
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    intent = client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={}, headers=auth_headers,
    ).json()
    assert intent["price_inr"] is None
    assert "khaali hai" in intent["summary"]

    expense = client.post(
        f"/v1/travel/plans/{plan['id']}/expense-note",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert expense.status_code == 200, expense.text
    assert expense.json()["amount_inr"] is None
    assert "invent nahi" in expense.json()["note"]


# -- owner scope / auth -------------------------------------------------------


def test_unauthenticated_401_everywhere(client, auth_headers):
    plan = _make_plan(client, auth_headers)
    pid = plan["id"]
    calls = [
        ("POST", "/v1/travel/plans", {"confirmed": True}),
        ("GET", "/v1/travel/plans", None),
        ("GET", f"/v1/travel/plans/{pid}", None),
        ("POST", f"/v1/travel/plans/{pid}/options", {"options": []}),
        ("GET", f"/v1/travel/plans/{pid}/compare", None),
        ("POST", f"/v1/travel/plans/{pid}/select",
         {"option_index": 0, "confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/booking-intent", {}),
        ("POST", f"/v1/travel/plans/{pid}/booking-attempt", {}),
        ("POST", f"/v1/travel/plans/{pid}/reminder-link",
         {"confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/expense-note",
         {"confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/cancel",
         {"confirmed": True}),
    ]
    for method, path, body in calls:
        resp = client.request(method, path, json=body)
        assert resp.status_code == 401, (method, path, resp.text)


def test_other_user_404_everywhere(client, auth_headers, db_session):
    plan = _make_plan(client, auth_headers)
    _add_options(client, auth_headers, plan["id"], OPTIONS[:1])
    other = _other_headers(db_session)
    pid = plan["id"]
    calls = [
        ("GET", f"/v1/travel/plans/{pid}", None),
        ("POST", f"/v1/travel/plans/{pid}/options",
         {"options": OPTIONS[:1]}),
        ("GET", f"/v1/travel/plans/{pid}/compare", None),
        ("POST", f"/v1/travel/plans/{pid}/select",
         {"option_index": 0, "confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/booking-intent", {}),
        ("POST", f"/v1/travel/plans/{pid}/booking-attempt",
         {"confirm_token": "kuch-bhi"}),
        ("POST", f"/v1/travel/plans/{pid}/reminder-link",
         {"confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/expense-note",
         {"confirmed": True}),
        ("POST", f"/v1/travel/plans/{pid}/cancel",
         {"confirmed": True}),
    ]
    for method, path, body in calls:
        resp = client.request(method, path, json=body, headers=other)
        assert resp.status_code == 404, (method, path, resp.text)
    assert client.get(
        "/v1/travel/plans", headers=other
    ).json()["plans"] == []
    # Asal plan bilkul surakshit hai.
    detail = client.get(
        f"/v1/travel/plans/{pid}", headers=auth_headers
    ).json()
    assert detail["status"] == "options_ready"
    assert detail["reminder_id"] is None


# -- cancel -------------------------------------------------------------------


def test_cancel_flow(client, auth_headers):
    plan = _make_plan(client, auth_headers)
    _add_options(client, auth_headers, plan["id"], OPTIONS[:1])
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    cancelled = client.post(
        f"/v1/travel/plans/{plan['id']}/cancel",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    # Dobara cancel idempotent hai.
    again = client.post(
        f"/v1/travel/plans/{plan['id']}/cancel",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"
    # Cancel ke baad aage ka koi kadam nahi.
    for path, body in [
        ("options", {"options": OPTIONS[:1]}),
        ("select", {"option_index": 0, "confirmed": True}),
        ("booking-intent", {}),
        ("booking-attempt", {"confirm_token": "x"}),
        ("reminder-link", {"confirmed": True}),
        ("expense-note", {"confirmed": True}),
    ]:
        resp = client.post(
            f"/v1/travel/plans/{plan['id']}/{path}",
            json=body, headers=auth_headers,
        )
        assert resp.status_code == 409, (path, resp.text)
        assert resp.json()["error"]["code"] == "plan_cancelled"


# -- privacy / retention / health --------------------------------------------


def test_privacy_export_and_erasure_include_travel(
    client, auth_headers, db_session
):
    plan = _make_plan(client, auth_headers)
    _add_options(client, auth_headers, plan["id"], OPTIONS[:1])
    client.post(
        f"/v1/travel/plans/{plan['id']}/select",
        json={"option_index": 0, "confirmed": True},
        headers=auth_headers,
    )
    client.post(
        f"/v1/travel/plans/{plan['id']}/booking-intent",
        json={}, headers=auth_headers,
    )
    exported = client.get("/v1/privacy/export", headers=auth_headers)
    assert exported.status_code == 200, exported.text
    section = exported.json()["sections"]["travel_plans"]
    assert section["total"] == 1
    item = section["items"][0]
    assert item["destination"] == "Jaipur"
    assert item["selected_option"]["name"] == "Shatabdi Express"
    assert "confirm_token" not in str(section)

    deleted = client.request(
        "DELETE",
        "/v1/privacy/account",
        headers=auth_headers,
        json={"confirmation": "DELETE_MY_ACCOUNT"},
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted_counts"]["travel_plans"] == 1
    assert list(db_session.scalars(select(TravelPlan)).all()) == []


def test_retention_deletes_only_old_or_cancelled(
    client, auth_headers, db_session
):
    fresh = _make_plan(client, auth_headers)
    old_cancelled = _make_plan(client, auth_headers)
    client.post(
        f"/v1/travel/plans/{old_cancelled['id']}/cancel",
        json={"confirmed": True},
        headers=auth_headers,
    )
    row = db_session.get(TravelPlan, uuid.UUID(old_cancelled["id"]))
    row.updated_at = datetime.now(timezone.utc) - timedelta(days=400)
    db_session.commit()

    result = MaintenanceService().run_cleanup_job(db_session)
    assert result.deleted_travel_plans == 1
    remaining = list(db_session.scalars(select(TravelPlan)).all())
    assert [str(p.id) for p in remaining] == [fresh["id"]]


def test_health_reports_travel_without_secret(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    travel = resp.json()["travel"]
    assert travel["plans_enabled"] is True
    assert travel["booking_status"] == "not_configured"
    assert travel["booking_execution"] is False
    assert travel["payment_execution"] is False
    assert travel["options_source"] == "frontend_capture"


def test_brain_route_travel_slots_and_emergency_first(client, auth_headers):
    """Brain jod: yatra baat route=travel, slots bhare, plan proposal
    confirmation ke bina aage nahi; emergency hamesha pehle."""
    resp = client.post(
        "/v1/brain/route",
        json={"message": "Delhi se Jaipur kal train dikhao"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["route"] == "travel"
    assert body["intent"] == "travel_search"
    assert body["requires_confirmation"] is True
    assert body["dangerous_action"] == "create_travel_plan"
    assert body["slots"]["travel_mode"] == "train"
    assert body["slots"]["origin"] == "Delhi"
    assert body["slots"]["destination"] == "Jaipur"
    # Kal ki tareekh Asia/Calcutta se: aaj se ek din aage.
    tomorrow = (datetime.now(IST).date() + timedelta(days=1)).isoformat()
    assert body["slots"]["travel_date"] == tomorrow
    # Jo bola nahi wo null hai — budget invent nahi hota.
    assert body["slots"]["budget_inr"] is None
    assert "Sahi hai?" in body["understood"]
    assert body["plan"]["skill"] == "travel"

    # Adhuri baat (tareekh nahi): clarification, koi dangerous proposal
    # nahi, confirmation bhi nahi manga jata.
    resp = client.post(
        "/v1/brain/route",
        json={"message": "Delhi se Jaipur train dikhao"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["route"] == "travel"
    assert body["clarification_question"]
    assert body["dangerous_action"] is None
    assert body["requires_confirmation"] is False

    # Emergency travel flow ke beech me bhi sabse pehle jayegi.
    resp = client.post(
        "/v1/brain/route",
        json={
            "message": "train me seene me dard ho raha hai, "
            "saans nahi aa rahi",
            "active_flow": "travel",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["route"] == "emergency"
    assert body["emergency"] is True
    assert body["active_flow_overridden"] is True
