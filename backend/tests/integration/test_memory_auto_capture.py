"""Memory auto-capture: baat-cheet se khud seekhna, poora chakkar.

Audit ka gap yahi tha: yaad banane ka API tha, bulane wala koi nahi.
Ab brain route ke har turn par naam/pasand/kaam/saar consent ke saath
store hota hai, "yaad rakho/bhool jao" asal me chalta hai, aur dusri
baar greeting pehchan ke saath aati hai. Consent band ho to kuch
store nahi; dusre user ki yaad kabhi nahi; emergency kabhi store
nahi; password kabhi yaad nahi banta.
"""

from app.services.auth_service import AuthService


def _consent(client, headers, enabled=True):
    response = client.post(
        "/v1/memory/consent", headers=headers,
        json={"memory_enabled": enabled},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _route(client, headers, message):
    response = client.post(
        "/v1/brain/route", headers=headers, json={"message": message}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _memories(client, headers):
    response = client.get("/v1/memory", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _greeting(client, headers):
    response = client.get("/v1/memory/greeting", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_full_circle_name_learned_then_greeting_recognizes(client, auth_headers):
    # Onboarding: izaazat abhi poochhi hi nahi gayi.
    greeting = _greeting(client, auth_headers)
    assert greeting["recognized"] is False
    assert greeting["consent_asked"] is False
    consent = client.get("/v1/memory/consent", headers=auth_headers).json()
    assert consent["consent_asked"] is False
    assert consent["memory_enabled"] is False

    _consent(client, auth_headers, True)
    body = _route(
        client, auth_headers,
        "mera naam Yash hai, mujhe kala rang pasand hai",
    )
    capture = body["memory_capture"]
    keys = {item["key"] for item in capture["captured"]}
    assert keys == {"naam", "pasand_rang"}
    assert "Yash" in capture["note"]
    assert "bhai" not in capture["note"].casefold()

    # Dusri baar: pehchan asal yaad se.
    greeting = _greeting(client, auth_headers)
    assert greeting["recognized"] is True
    assert "Yash" in greeting["greeting"]
    assert "naam" in greeting["based_on"]


def test_no_consent_nothing_stored(client, auth_headers):
    body = _route(client, auth_headers, "mera naam Yash hai")
    capture = body["memory_capture"]
    assert capture["captured"] == []
    assert capture["memory_enabled"] is False
    # Izaazat kabhi poochhi nahi gayi: note wajah saaf bolta hai.
    assert "izaazat" in capture["note"]
    assert _memories(client, auth_headers) == []
    assert _greeting(client, auth_headers)["recognized"] is False

    # Izaazat saaf mana karne ke baad chup-chaap kuch store nahi,
    # baar-baar tang bhi nahi karta.
    _consent(client, auth_headers, False)
    body = _route(client, auth_headers, "mera naam Yash hai")
    assert body["memory_capture"]["captured"] == []
    assert body["memory_capture"]["note"] is None
    assert _memories(client, auth_headers) == []


def test_remember_command_stores_fact_and_forget_removes_it(client, auth_headers):
    _consent(client, auth_headers, True)
    body = _route(
        client, auth_headers,
        "yaad rakho mujhe subah 6 baje uthna hai",
    )
    capture = body["memory_capture"]
    assert capture["command"] == "remember"
    assert len(capture["captured"]) == 1
    assert "subah 6 baje" in capture["captured"][0]["value"]
    assert "Yaad rakh liya" in capture["note"]

    body = _route(client, auth_headers, "mera naam Yash hai")
    assert {i["key"] for i in body["memory_capture"]["captured"]} == {"naam"}

    # Bhool jao asal me mitaye, summary me bacha naam bhi jaye.
    body = _route(client, auth_headers, "mera naam bhool jao")
    capture = body["memory_capture"]
    assert capture["command"] == "forget"
    assert "naam" in capture["forgotten"]
    keys = {row["key"] for row in _memories(client, auth_headers)}
    assert "naam" not in keys
    greeting = _greeting(client, auth_headers)
    assert "Yash" not in greeting["greeting"]


def test_forget_all_and_forget_works_without_consent(client, auth_headers):
    _consent(client, auth_headers, True)
    _route(client, auth_headers, "mera naam Yash hai")
    _route(client, auth_headers, "mujhe neela rang pasand hai")
    assert len(_memories(client, auth_headers)) >= 2

    # Consent band karne ke baad bhi bhoolna chalta hai.
    _consent(client, auth_headers, False)
    body = _route(client, auth_headers, "saari yaadein bhool jao")
    capture = body["memory_capture"]
    assert capture["forgotten_all"] is True
    assert _memories(client, auth_headers) == []


def test_forget_unclear_deletes_nothing(client, auth_headers):
    _consent(client, auth_headers, True)
    _route(client, auth_headers, "mera naam Yash hai")
    body = _route(client, auth_headers, "ye baat bhool jao")
    capture = body["memory_capture"]
    assert capture["forgotten"] == []
    assert "kuch mitaya nahi" in capture["note"]
    assert {row["key"] for row in _memories(client, auth_headers)} == {"naam"}


def test_remember_without_consent_stores_nothing(client, auth_headers):
    body = _route(client, auth_headers, "yaad rakho mera naam Yash hai")
    capture = body["memory_capture"]
    assert capture["captured"] == []
    assert "izaazat" in capture["note"]
    assert _memories(client, auth_headers) == []


def test_password_never_remembered(client, auth_headers):
    _consent(client, auth_headers, True)
    body = _route(
        client, auth_headers, "yaad rakho mera password hunter2 hai"
    )
    capture = body["memory_capture"]
    assert capture["captured"] == []
    assert "kabhi nahi rakhti" in capture["note"]
    assert _memories(client, auth_headers) == []


def test_question_and_third_person_not_learned(client, auth_headers):
    _consent(client, auth_headers, True)
    body = _route(client, auth_headers, "mera naam kya hai?")
    assert body["memory_capture"]["captured"] == []
    body = _route(client, auth_headers, "usko kala rang pasand hai")
    assert body["memory_capture"]["captured"] == []
    assert _memories(client, auth_headers) == []


def test_summary_merges_and_greeting_uses_it(client, auth_headers):
    _consent(client, auth_headers, True)
    body = _route(
        client, auth_headers, "mujhe 10000 ke andar ghadi chahiye"
    )
    assert body["memory_capture"]["summary_updated"] is True
    body = _route(client, auth_headers, "mera budget 10000 hai")
    assert {i["key"] for i in body["memory_capture"]["captured"]} == {"budget"}
    greeting = _greeting(client, auth_headers)
    assert greeting["recognized"] is True
    assert "ghadi" in greeting["greeting"]


def test_emergency_never_stored(client, auth_headers):
    _consent(client, auth_headers, True)
    body = _route(
        client, auth_headers,
        "mera naam Yash hai aur seene me tez dard hai, saans nahi aa rahi",
    )
    assert body["route"] == "emergency"
    assert body["memory_capture"]["captured"] == []
    assert _memories(client, auth_headers) == []


def test_other_user_memory_never_touched(client, auth_headers, db_session):
    _consent(client, auth_headers, True)
    _route(client, auth_headers, "mera naam Yash hai")

    other_token, _ = AuthService().register_anonymous_user(db_session)
    other = {"Authorization": f"Bearer {other_token}"}
    assert _memories(client, other) == []
    assert _greeting(client, other)["recognized"] is False
    # Dusra user bhoolne ko bole to pehle ki yaad nahi mitti.
    _route(client, other, "saari yaadein bhool jao")
    assert {row["key"] for row in _memories(client, auth_headers)} == {"naam"}


def test_correction_updates_memory(client, auth_headers):
    _consent(client, auth_headers, True)
    _route(client, auth_headers, "mujhe kala rang pasand hai")
    body = _route(client, auth_headers, "mujhe neela rang pasand hai")
    captured = body["memory_capture"]["captured"]
    assert captured and captured[0]["value"] == "neela"
    rows = [r for r in _memories(client, auth_headers)
            if r["key"] in {"pasand_rang", "nafrat_rang"}]
    assert len(rows) == 1
    assert rows[0]["value"] == "neela"
