"""Tool-context capture wiring + doctor capture + brain metrics proof.

Frontend capture (offers/reviews) PUT se workflow context me aata hai,
phir market/compare/analyze asal data par chalte hain. Doctor report me
page par dikhi rating/distance store hoti hai, duplicate hat-ta hai.
Brain route ka samay/provider/attempts health metrics me dikhta hai;
currency cost ka daava kabhi nahi.
"""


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


def _create(client, headers, steps, skill="shopping", intent="market_search"):
    response = client.post(
        "/v1/workflows",
        headers=headers,
        json={
            "goal": "ghadi compare karke reviews batao",
            "skill": skill,
            "intent": intent,
            "understood": "Capture data par workflow chalana hai.",
            "steps": steps,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_put_capture_then_market_compare_verdict_and_owner_scope(
    client, auth_headers
):
    wid = _create(
        client,
        auth_headers,
        [
            _step("search", "market_search"),
            _step("compare", "compare_offers", ["search"]),
            _step("analyze", "analyze_reviews", ["compare"]),
        ],
    )
    put = client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=auth_headers,
        json={
            "query": "ghadi",
            "budget_inr": "10000",
            "use_case": "roz pehenne ke liye",
            "offers": [
                {
                    "title": "Watch One",
                    "retailer": "flipkart",
                    "url": "https://www.flipkart.com/watch-one/p/itm111",
                    "price_inr": "2999",
                    "rating": "4.4",
                },
                {
                    "title": "Watch Two",
                    "retailer": "amazon",
                    "url": "https://www.amazon.in/watch-two/dp/B0FIXTURE2",
                    "price_inr": "1999",
                    "rating": "4.6",
                },
            ],
            "selected_offer_index": 1,
            "reviews": [
                {"rating": 5, "text": "Battery backup excellent hai"},
                {"rating": 5, "text": "Battery backup excellent hai"},
                {"rating": 4, "text": "Display bright aur saaf hai"},
                {"rating": 5, "text": "Build quality premium lagti hai"},
                {"rating": 4, "text": "Price ke hisaab se value achhi hai"},
            ],
        },
    )
    assert put.status_code == 200, put.text
    assert put.json()["captured_reviews_count"] == 4  # duplicate hata

    other = client.post("/v1/auth/register")
    other_headers = {"Authorization": "Bearer " + other.json()["access_token"]}
    assert (
        client.get(
            f"/v1/workflows/{wid}/tool-context", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/v1/workflows/{wid}/tool-context",
            headers=other_headers,
            json={"query": "chori"},
        ).status_code
        == 404
    )

    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    assert ran.status_code == 200, ran.text
    body = ran.json()
    steps = {step["step_id"]: step for step in body["steps"]}
    assert steps["search"]["status"] == "done"
    assert steps["compare"]["status"] == "done"
    assert steps["analyze"]["status"] == "done"
    context = body["tool_context"]
    assert context["comparison"]["offers_compared"] == 2
    assert context["selected_offer"]["title"] == "Watch Two"
    assert context["verdict"]["reviews_analyzed"] == 4
    assert context["verdict"]["suggestion"] in {
        "lena_chahiye",
        "nahi",
        "soch_kar",
    }

    # Naya capture purani comparison/verdict ko chipka nahi rakhta.
    replaced = client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=auth_headers,
        json={
            "offers": [
                {
                    "title": "Watch Three",
                    "retailer": "amazon",
                    "url": "https://www.amazon.in/watch-three/dp/B0FIXTURE3",
                    "price_inr": "3999",
                }
            ],
            "reviews": [{"rating": 2, "text": "Strap jaldi toot gaya"}],
        },
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["comparison"] is None
    assert replaced.json()["verdict"] is None
    assert replaced.json()["captured_reviews_count"] == 1


def test_doctor_report_stores_visible_rating_distance_and_dedupes(
    client, auth_headers
):
    wid = _create(
        client,
        auth_headers,
        [_step("doctor", "doctor_search")],
        skill="doctor",
        intent="doctor_search",
    )
    put = client.put(
        f"/v1/workflows/{wid}/tool-context",
        headers=auth_headers,
        json={"doctor_query": "dentist", "doctor_area": "Muzaffarnagar"},
    )
    assert put.status_code == 200, put.text
    ran = client.post(f"/v1/workflows/{wid}/run", headers=auth_headers)
    assert ran.status_code == 200, ran.text
    pending = ran.json()["pending_actions"][0]
    report = client.post(
        f"/v1/workflows/{wid}/pending-actions/{pending['id']}/report",
        headers=auth_headers,
        json={
            "success": True,
            "detail": "2 doctor result capture hue",
            "doctors": [
                {
                    "name": "Fixture Dental Clinic",
                    "specialty": "Dentist",
                    "area": "MG Road, Muzaffarnagar",
                    "rating": "4.6",
                    "rating_count": 128,
                    "distance_text": "1.2 km",
                    "source_url": "https://www.google.com/maps/place/Fixture+Dental",
                },
                {
                    "name": "Fixture Dental Clinic",
                    "specialty": "Dentist",
                    "area": "MG Road, Muzaffarnagar",
                    "rating": "4.6",
                    "rating_count": 128,
                    "distance_text": "1.2 km",
                },
                {
                    "name": "Fixture Care Hospital",
                    "specialty": "Hospital",
                    "area": "Civil Lines, Muzaffarnagar",
                    "distance_text": "850 m",
                    "source_url": "https://example.com/maps/place/fake",
                },
            ],
        },
    )
    assert report.status_code == 200, report.text
    assert report.json()["result"]["doctors_found"] == 2
    context = client.get(
        f"/v1/workflows/{wid}/tool-context", headers=auth_headers
    ).json()
    results = context["doctor_search"]["results"]
    assert results[0]["rating"] == "4.6"
    assert results[0]["rating_count"] == 128
    assert results[0]["distance_text"] == "1.2 km"
    assert results[1]["rating"] is None  # page par nahi thi, invent nahi
    assert results[1]["source_url"] is None  # Maps ke bahar ka link hata


def test_brain_route_latency_and_health_metrics(client, auth_headers):
    before = client.get("/health").json()["brain"]["metrics"]
    response = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={"message": "10 hazaar ke andar ghadi dikhao"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["latency_ms"] >= 0
    assert body["admission_units"] == body["attempts"]
    assert body["cost_status"] == "not_priced_no_live_billing_claim"

    brain = client.get("/health").json()["brain"]
    metrics = brain["metrics"]
    assert metrics["call_count"] == before["call_count"] + 1
    assert metrics["average_latency_ms"] is not None
    assert metrics["max_latency_ms"] >= metrics["last_latency_ms"] >= 0
    assert metrics["cost_status"] == "not_priced_no_live_billing_claim"
    provider = body["provider"]
    assert metrics["by_provider"][provider]["calls"] >= 1
    assert brain["live_provider_verified"] is False



def test_brain_route_structured_action_contract_over_http(client, auth_headers):
    # Shopping slots asal BrainIntent se, budget JSON number.
    body = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={"message": "mujhe phone chahiye 15000 tak"},
    ).json()
    assert body["slots"]["category"] == "phone"
    assert body["slots"]["budget"] == 15000.0
    assert body["slots"]["colour"] is None
    assert body["actions"] == []
    assert body["negated"] is False
    assert body["clarification_question"] is None

    # Compound open+reviews: actions bole hue kram me.
    body = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={
            "message": "dusra wala kholo aur reviews padhke batao "
            "lena chahiye ya nahi"
        },
    ).json()
    assert [a["tool"] for a in body["actions"]] == [
        "open_offer",
        "analyze_reviews",
        "review_verdict",
    ]
    assert all(
        a["reference"] == "ordinal" and a["ordinal"] == 2
        for a in body["actions"]
    )

    # Negated: actions khaali, frontend mana ki hui cheez nahi chalega.
    body = client.post(
        "/v1/brain/route",
        headers=auth_headers,
        json={"message": "pehla mat kholo"},
    ).json()
    assert body["negated"] is True
    assert body["actions"] == []
