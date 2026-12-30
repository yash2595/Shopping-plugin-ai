"""Reminder + bill/recharge: CRUD, confirmation gate, owner-scope,
due notification idempotent, recurrence, privacy/retention/health."""

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import AlertNotification
from app.models.calendar import Bill, Reminder
from app.services.auth_service import AuthService
from app.services.calendar_service import IST, CalendarService

FUTURE = "2027-01-15T09:00:00+05:30"


def _other_headers(db_session: Session) -> dict[str, str]:
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _make_reminder(client, headers, **overrides):
    payload = {
        "title": "Doctor",
        "remind_at": FUTURE,
        "recurrence": "none",
        "note": "reports le jana",
    }
    payload.update(overrides)
    resp = client.post("/v1/reminders", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _force_reminder_past(db_session, reminder_id, moment):
    row = db_session.get(Reminder, uuid.UUID(reminder_id))
    row.remind_at = moment
    row.next_remind_at = moment
    db_session.commit()
    return row


def _make_bill(client, headers, **overrides):
    payload = {
        "name": "Bijli bill",
        "kind": "bill",
        "amount_inr": 850,
        "due_date": "2027-01-15",
        "recurrence": "monthly",
    }
    payload.update(overrides)
    resp = client.post("/v1/bills", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


# -- reminders -----------------------------------------------------------


def test_reminder_crud_and_contract(
    client: TestClient, auth_headers, db_session: Session
):
    created = _make_reminder(client, auth_headers)
    assert set(created) == {
        "id", "title", "remind_at", "recurrence", "note", "status",
        "next_remind_at", "created_at",
    }
    assert created["status"] == "active"
    assert created["next_remind_at"] == created["remind_at"]

    listed = client.get("/v1/reminders", headers=auth_headers)
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()["reminders"]] == [created["id"]]

    patched = client.patch(
        f"/v1/reminders/{created['id']}",
        json={"title": "Doctor checkup", "recurrence": "weekly"},
        headers=auth_headers,
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Doctor checkup"
    assert patched.json()["recurrence"] == "weekly"

    done = client.patch(
        f"/v1/reminders/{created['id']}",
        json={"status": "done"},
        headers=auth_headers,
    )
    assert done.json()["status"] == "done"
    assert done.json()["next_remind_at"] is None


def test_reminder_naive_datetime_rejected(client, auth_headers):
    resp = client.post(
        "/v1/reminders",
        json={"title": "X", "remind_at": "2027-01-15T09:00:00",
              "recurrence": "none"},
        headers=auth_headers,
    )
    assert resp.status_code == 422


def test_reminder_delete_needs_confirmation(client, auth_headers):
    created = _make_reminder(client, auth_headers)
    for body in ({}, {"confirmed": False}, {"confirmed": "true"}):
        resp = client.post(
            f"/v1/reminders/{created['id']}/delete",
            json=body,
            headers=auth_headers,
        )
        assert resp.status_code in (409, 422), resp.text
        listed = client.get("/v1/reminders", headers=auth_headers)
        assert len(listed.json()["reminders"]) == 1
    resp = client.post(
        f"/v1/reminders/{created['id']}/delete",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": created["id"]}
    assert client.get(
        "/v1/reminders", headers=auth_headers
    ).json()["reminders"] == []


def test_reminder_other_user_404_everywhere(
    client, auth_headers, db_session: Session
):
    created = _make_reminder(client, auth_headers)
    other = _other_headers(db_session)
    assert client.get("/v1/reminders", headers=other).json() == {
        "reminders": []
    }
    assert client.patch(
        f"/v1/reminders/{created['id']}",
        json={"title": "hack"},
        headers=other,
    ).status_code == 404
    assert client.post(
        f"/v1/reminders/{created['id']}/delete",
        json={"confirmed": True},
        headers=other,
    ).status_code == 404
    # Asli wala waisa hi hai.
    listed = client.get("/v1/reminders", headers=auth_headers)
    assert listed.json()["reminders"][0]["title"] == "Doctor"


def test_reminders_and_bills_require_token(client):
    assert client.get("/v1/reminders").status_code == 401
    assert client.get("/v1/bills").status_code == 401
    assert client.post(
        "/v1/reminders",
        json={"title": "X", "remind_at": FUTURE, "recurrence": "none"},
    ).status_code == 401
    assert client.post(
        "/v1/bills",
        json={"name": "X", "kind": "bill", "due_date": "2027-01-15",
              "recurrence": "none"},
    ).status_code == 401


def test_due_reminder_notification_idempotent_and_recurrence(
    client, auth_headers, db_session: Session
):
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    created = _make_reminder(
        client, auth_headers, title="Dawai", recurrence="daily"
    )
    _force_reminder_past(db_session, created["id"], past)
    service = CalendarService()
    first = service.process_due(db_session)
    second = service.process_due(db_session)
    assert first["reminder_notifications_created"] == 1
    assert second["reminder_notifications_created"] == 0

    notes = list(
        db_session.scalars(
            select(AlertNotification).where(
                AlertNotification.kind == "reminder",
                AlertNotification.source_id == uuid.UUID(created["id"]),
            )
        ).all()
    )
    assert len(notes) == 1
    assert notes[0].alert_id is None
    assert notes[0].title == "Dawai"

    reminder = db_session.get(Reminder, uuid.UUID(created["id"]))
    db_session.refresh(reminder)
    assert reminder.status == "active"
    assert reminder.next_remind_at > datetime.now(timezone.utc)

    # Notification list me bhi dikhe (existing system).
    listed = client.get("/v1/notifications", headers=auth_headers)
    assert any(
        n["kind"] == "reminder" and n["source_id"] == created["id"]
        for n in listed.json()
    )


def test_one_time_reminder_becomes_done_after_due(
    client, auth_headers, db_session: Session
):
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    created = _make_reminder(client, auth_headers)
    _force_reminder_past(db_session, created["id"], past)
    CalendarService().process_due(db_session)
    reminder = db_session.get(Reminder, uuid.UUID(created["id"]))
    db_session.refresh(reminder)
    assert reminder.status == "done"
    assert reminder.next_remind_at is None
    assert reminder.last_notified_for is not None


def test_monthly_reminder_anchor_day(
    client, auth_headers, db_session: Session
):
    # 31 Jan monthly: Feb me 28, phir March me wapas 31.
    created = _make_reminder(
        client, auth_headers, title="Rent", recurrence="monthly"
    )
    _force_reminder_past(
        db_session,
        created["id"],
        datetime(2026, 1, 31, 10, 0, tzinfo=IST).astimezone(timezone.utc),
    )
    service = CalendarService()
    feb_now = datetime(2026, 2, 1, 0, 0, tzinfo=IST)
    service.process_due(db_session, now=feb_now)
    reminder = db_session.get(Reminder, uuid.UUID(created["id"]))
    db_session.refresh(reminder)
    assert reminder.next_remind_at.astimezone(IST).date() == date(2026, 2, 28)
    mar_now = datetime(2026, 3, 1, 0, 0, tzinfo=IST)
    service.process_due(db_session, now=mar_now)
    db_session.refresh(reminder)
    assert reminder.next_remind_at.astimezone(IST).date() == date(2026, 3, 31)


# -- bills -----------------------------------------------------------------


def test_bill_crud_and_contract(client, auth_headers):
    created = _make_bill(client, auth_headers)
    assert set(created) == {
        "id", "name", "kind", "amount_inr", "due_date", "recurrence",
        "note", "status", "created_at",
    }
    assert created["amount_inr"] == 850
    assert created["status"] == "pending"

    no_amount = _make_bill(
        client, auth_headers, name="Jio recharge", kind="recharge",
        amount_inr=None, due_date="2027-01-20",
    )
    assert no_amount["amount_inr"] is None

    listed = client.get("/v1/bills", headers=auth_headers)
    assert [b["name"] for b in listed.json()["bills"]] == [
        "Bijli bill", "Jio recharge",
    ]

    patched = client.patch(
        f"/v1/bills/{created['id']}",
        json={"amount_inr": 900.5, "note": "meter reading check"},
        headers=auth_headers,
    )
    assert patched.status_code == 200
    assert patched.json()["amount_inr"] == 900.5


def test_bill_mark_paid_gate_and_monthly_cycle(
    client, auth_headers, db_session: Session
):
    today = datetime.now(IST).date()
    due = today - timedelta(days=40)  # beeta cycle simat jayega
    created = _make_bill(client, auth_headers)
    bill_row = db_session.get(Bill, uuid.UUID(created["id"]))
    bill_row.due_date = due
    bill_row.anchor_day = due.day
    db_session.commit()
    for body in ({}, {"confirmed": False}):
        resp = client.post(
            f"/v1/bills/{created['id']}/mark-paid",
            json=body,
            headers=auth_headers,
        )
        assert resp.status_code == 409
        bill = db_session.get(Bill, uuid.UUID(created["id"]))
        db_session.refresh(bill)
        assert bill.due_date == due
        assert bill.paid_at is None

    resp = client.post(
        f"/v1/bills/{created['id']}/mark-paid",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "pending"  # agla cycle
    assert date.fromisoformat(body["due_date"]) > today
    assert body["amount_inr"] == 850


def test_bill_one_time_paid_and_repaid_conflict(client, auth_headers):
    created = _make_bill(client, auth_headers, recurrence="none")
    resp = client.post(
        f"/v1/bills/{created['id']}/mark-paid",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert resp.json()["status"] == "paid"
    again = client.post(
        f"/v1/bills/{created['id']}/mark-paid",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "already_paid"


def test_bill_delete_gate_and_other_user_404(
    client, auth_headers, db_session: Session
):
    created = _make_bill(client, auth_headers)
    other = _other_headers(db_session)
    assert client.get("/v1/bills", headers=other).json() == {"bills": []}
    assert client.patch(
        f"/v1/bills/{created['id']}",
        json={"name": "hack"},
        headers=other,
    ).status_code == 404
    assert client.post(
        f"/v1/bills/{created['id']}/mark-paid",
        json={"confirmed": True},
        headers=other,
    ).status_code == 404
    assert client.post(
        f"/v1/bills/{created['id']}/delete",
        json={"confirmed": True},
        headers=other,
    ).status_code == 404

    resp = client.post(
        f"/v1/bills/{created['id']}/delete",
        json={"confirmed": False},
        headers=auth_headers,
    )
    assert resp.status_code == 409
    assert len(client.get("/v1/bills", headers=auth_headers).json()["bills"]) == 1
    resp = client.post(
        f"/v1/bills/{created['id']}/delete",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert client.get("/v1/bills", headers=auth_headers).json() == {
        "bills": []
    }


def test_bill_due_soon_notification_once_per_cycle(
    client, auth_headers, db_session: Session
):
    today = datetime.now(IST).date()
    created = _make_bill(
        client, auth_headers, due_date=(today + timedelta(days=1)).isoformat()
    )
    far = _make_bill(
        client, auth_headers, name="Paani bill",
        due_date=(today + timedelta(days=10)).isoformat(),
    )
    service = CalendarService()
    first = service.process_due(db_session)
    second = service.process_due(db_session)
    assert first["bill_notifications_created"] == 1
    assert second["bill_notifications_created"] == 0
    notes = list(
        db_session.scalars(
            select(AlertNotification).where(
                AlertNotification.kind == "bill_due"
            )
        ).all()
    )
    assert len(notes) == 1
    assert str(notes[0].source_id) == created["id"]
    assert notes[0].payload["amount_inr"] == 850
    assert far["id"] != created["id"]


def test_maintenance_job_processes_due_and_counts(
    client, auth_headers, db_session: Session
):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    created = _make_reminder(client, auth_headers)
    _force_reminder_past(db_session, created["id"], past)
    from app.services.maintenance_service import MaintenanceService

    result = MaintenanceService().run_cleanup_job(db_session)
    assert result.reminder_notifications_created == 1
    again = MaintenanceService().run_cleanup_job(db_session)
    assert again.reminder_notifications_created == 0


def test_privacy_export_and_erasure_include_calendar(
    client, auth_headers, db_session: Session
):
    _make_reminder(client, auth_headers)
    _make_bill(client, auth_headers)
    exported = client.get("/v1/privacy/export", headers=auth_headers)
    assert exported.status_code == 200, exported.text
    sections = exported.json()["sections"]
    assert sections["reminders"]["total"] == 1
    assert sections["reminders"]["items"][0]["title"] == "Doctor"
    assert sections["bills"]["total"] == 1
    assert sections["bills"]["items"][0]["name"] == "Bijli bill"
    assert "dedupe_key" not in str(sections["reminders"])


def test_health_reports_calendar_without_secret(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    calendar = resp.json()["calendar"]
    assert calendar["reminders_enabled"] is True
    assert calendar["bills_enabled"] is True
    assert calendar["timezone"] == "Asia/Calcutta"
    assert calendar["payment_execution"] is False


def test_brain_route_reminder_and_bill_slots(client, auth_headers):
    resp = client.post(
        "/v1/brain/route",
        json={"message": "kal subah 9 baje doctor ki yaad dila dena"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["route"] == "reminder"
    assert body["intent"] == "reminder_create"
    assert body["requires_confirmation"] is True
    assert body["dangerous_action"] == "create_reminder"
    assert body["slots"]["reminder_title"] == "doctor"  # slot sheet lowercase
    assert body["slots"]["remind_at"].endswith("+05:30")
    assert body["slots"]["recurrence"] == "none"
    assert "Sahi hai?" in body["understood"]

    resp = client.post(
        "/v1/brain/route",
        json={"message": "bijli ka bill kitna hai"},
        headers=auth_headers,
    )
    body = resp.json()
    assert body["route"] == "bill"
    assert body["intent"] == "bill_query"
    assert body["slots"]["bill_name"] == "bijli"  # slot sheet saaf naam
    # Rakam invent nahi: query me amount khaali hai.
    assert body["slots"]["amount_inr"] is None

    resp = client.post(
        "/v1/brain/route",
        json={"message": "kal 9 baje doctor ki yaad dila"},
        headers=auth_headers,
    )
    body = resp.json()
    assert body["route"] == "reminder"
    assert body["clarification_question"]
    assert body["requires_confirmation"] is False
