"""Coupon Saathi backend proof: POST /v1/unique/coupon-analysis.

Asal core (shopping_ai.coupon_saathi) ke saath happy path, 401,
validation, core-absent par imaandaar 503, aur negative: nakli
coupon pakka nahi bola jata, apply executed kabhi nahi hota.
"""

from datetime import date, timedelta
from decimal import Decimal

FUTURE = (date.today() + timedelta(days=30)).isoformat()
PAST = (date.today() - timedelta(days=30)).isoformat()

PAKKA = {
    "code": "SAVE10",
    "title": "10% off up to 300",
    "discount_type": "percent",
    "value": "10",
    "value_is_percent": True,
    "min_order_amount": "499",
    "max_discount_cap": "300",
    "expiry_date": FUTURE,
    "terms_text": "Ek user ke liye ek baar. Dusre offers ke saath nahi.",
    "source": "page ka offer box",
}


def _post(client, headers, coupons, cart="2000"):
    return client.post(
        "/v1/unique/coupon-analysis",
        json={"cart_amount": cart, "coupons": coupons},
        headers=headers,
    )


def test_coupon_analysis_requires_auth_401(client):
    response = client.post(
        "/v1/unique/coupon-analysis",
        json={"cart_amount": "2000", "coupons": [PAKKA]},
    )
    assert response.status_code == 401


def test_coupon_analysis_validation_422(client, auth_headers):
    # Khaali coupon list, galat cart, percent > 100, extra field.
    assert _post(client, auth_headers, []).status_code == 422
    assert _post(client, auth_headers, [PAKKA], cart="0").status_code == 422
    bada = dict(PAKKA, value="150")
    assert _post(client, auth_headers, [bada]).status_code == 422
    extra = dict(PAKKA, password="nahi-chalega")
    assert _post(client, auth_headers, [extra]).status_code == 422
    bina_code_title = dict(PAKKA, code=None, title=None)
    assert _post(client, auth_headers, [bina_code_title]).status_code == 422
    zyada = [dict(PAKKA, code=f"C{i}") for i in range(21)]
    assert _post(client, auth_headers, zyada).status_code == 422


def test_coupon_hisaab_cap_cashback_best_aur_gate(client, auth_headers):
    cashback = {
        "code": "CB5",
        "title": "5% cashback",
        "discount_type": "cashback",
        "value": "5",
        "value_is_percent": True,
        "expiry_date": FUTURE,
        "terms_text": "Cashback wallet me aayega.",
    }
    response = _post(client, auth_headers, [PAKKA, cashback], cart="5000")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["coupon_applied"] is False
    assert body["payment_done"] is False
    save10, cb5 = body["results"]
    # 10% of 5000 = 500, cap 300 -> asal bachat 300, dene 4700.
    assert Decimal(save10["instant_saving"]) == Decimal("300.00")
    assert Decimal(save10["payable_after"]) == Decimal("4700.00")
    assert save10["cap_applied"] is True
    assert save10["status"] == "lag_sakta_hai"
    # Cashback alag: turant bachat 0, bill kam nahi.
    assert Decimal(cb5["instant_saving"]) == Decimal("0.00")
    assert Decimal(cb5["cashback_amount"]) == Decimal("250.00")
    assert Decimal(cb5["payable_after"]) == Decimal("5000.00")
    assert body["best_code"] == "SAVE10"
    assert body["best_reason_hi"]
    proposal = body["apply_proposal"]
    assert proposal["code"] == "SAVE10"
    assert proposal["requires_confirmation"] is True
    assert proposal["executed"] is False
    assert proposal["confirmation_phrase"] == "HAAN COUPON LAGAO"


def test_min_order_fail_bachat_zero_wajah_ke_saath(client, auth_headers):
    response = _post(client, auth_headers, [PAKKA], cart="400")
    assert response.status_code == 200, response.text
    row = response.json()["results"][0]
    assert row["status"] == "nahi_lagega"
    assert Decimal(row["instant_saving"]) == Decimal("0.00")
    assert row["min_order_met"] is False
    assert Decimal(row["min_order_shortfall"]) == Decimal("99.00")
    assert response.json()["best_code"] is None
    assert response.json()["apply_proposal"] is None


def test_expired_aur_shak_wala_pakka_ilzaam_nahi(client, auth_headers):
    expired = dict(PAKKA, code="OLD10", expiry_date=PAST)
    shak_wala = {
        "code": "FREE95",
        "title": "95% off",
        "discount_type": "percent",
        "value": "95",
        "value_is_percent": True,
    }
    response = _post(client, auth_headers, [expired, shak_wala])
    assert response.status_code == 200, response.text
    body = response.json()
    old, free95 = body["results"]
    assert old["status"] == "nahi_lagega"
    assert old["is_expired"] is True
    expired_signal = next(s for s in old["signals"] if s["code"] == "expired")
    assert expired_signal["certainty"] == "pakka_sanket"
    assert expired_signal["evidence"]
    assert free95["status"] == "shak_wala"
    assert any(s["certainty"] == "shak" for s in free95["signals"])
    # Negative: shak ko pakka ilzaam kabhi nahi bola gaya.
    poora = str(body).casefold()
    assert "coupon nakli hai" not in poora
    assert "nakli pakka" not in poora
    assert body["best_code"] is None
    assert body["apply_proposal"] is None


def test_core_absent_imaandaar_503(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "app.services.unique_service.core_adapter.availability",
        lambda: {"coupon_saathi": False},
    )
    response = _post(client, auth_headers, [PAKKA])
    assert response.status_code == 503
    assert "results" not in response.json()
