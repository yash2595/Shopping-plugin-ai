"""Grocery list endpoint: asal list, gate, auth, anjaani dish."""

def test_grocery_plan_list_gate_aur_auth(client, auth_headers):
    headers = auth_headers
    response = client.post(
        "/v1/unique/grocery-plan",
        json={"dish": "veg_biryani", "servings": 4,
              "have_at_home": ["pyaaz"], "cart_requested": True},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True and body["dish_name"] == "Veg Biryani"
    names = {row["key"] for row in body["shopping_list"]}
    assert "basmati_chawal" in names and "pyaaz" not in names
    assert {row["key"] for row in body["removed_have_at_home"]} == {"pyaaz"}
    assert body["cart_proposal"]["requires_confirmation"] is True
    assert body["cart_proposal"]["executed"] is False
    assert body["cart_added"] is False and body["payment_done"] is False
    # Keemat list me kahin nahi — page saboot bina invent nahi.
    assert "price" not in str(body["shopping_list"]).lower()

    unknown = client.post(
        "/v1/unique/grocery-plan",
        json={"dish": "pizza", "servings": 4}, headers=headers)
    assert unknown.status_code == 200
    assert unknown.json()["ok"] is False
    assert unknown.json()["known_dishes"]

    unauth = client.post(
        "/v1/unique/grocery-plan", json={"dish": "veg_biryani", "servings": 4})
    assert unauth.status_code == 401

    bad = client.post(
        "/v1/unique/grocery-plan",
        json={"dish": "Veg Biryani!", "servings": 4}, headers=headers)
    assert bad.status_code == 422
