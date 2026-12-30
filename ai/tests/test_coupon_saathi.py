"""Coupon saathi: asal bachat hisaab, shak saboot ke saath, apply sirf propose."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from shopping_ai.coupon_saathi import CouponApplyProposal, analyze_coupons

TODAY = date(2026, 12, 28)


def pakka_coupon(**overrides):
    coupon = {
        "code": "SAVE10",
        "text": "10% off up to ₹300",
        "discount_percent": 10,
        "max_discount": 300,
        "min_order": 499,
        "expiry": "2027-01-31",
        "terms": "Ek user ke liye ek baar. Dusre offers ke saath nahi chalega.",
    }
    coupon.update(overrides)
    return coupon


def test_percent_cap_ke_baad_asal_bachat_aur_best_wajah():
    result = analyze_coupons(
        [
            pakka_coupon(code="BIG20", discount_percent=20, text="20% off up to ₹300"),
            {
                "code": "FLAT250",
                "text": "Flat ₹250 off",
                "discount_amount": 250,
                "min_order": 999,
                "expiry": "2027-01-15",
                "terms": "Selected items par.",
            },
        ],
        cart_total=2000,
        today=TODAY,
    )
    best = result.best
    assert best is not None and best.code == "BIG20"
    assert best.gross_saving == Decimal("400.00")  # 2000 ka 20%
    assert best.actual_saving == Decimal("300.00")  # cap ke baad
    assert best.cap_applied is True
    assert best.payable_after == Decimal("1700.00")
    assert "cap" in result.best_reason.lower()
    assert "50" in result.best_reason  # dusre se 50 zyada
    assert any("cap" in condition.lower() for condition in best.conditions)


def test_apply_action_sirf_propose_execute_kabhi_nahi():
    result = analyze_coupons([pakka_coupon()], cart_total=1000, today=TODAY)
    action = result.apply_action
    assert action is not None
    assert action.mode == "propose_only"
    assert action.requires_confirmation is True
    assert action.executed is False
    assert action.expected_saving == Decimal("100.00")
    assert "Maine abhi kuch lagaya nahi" in action.confirmation_text
    assert "Maine abhi kuch lagaya nahi" in result.spoken_text
    with pytest.raises(ValidationError):
        CouponApplyProposal(
            code="SAVE10",
            expected_saving=Decimal("100"),
            executed=True,
            confirmation_text="lagaa diya",
        )


def test_expired_coupon_nahi_lagega_saboot_ke_saath():
    result = analyze_coupons(
        [pakka_coupon(code="PURANA", discount_percent=50, expiry="2026-12-20")],
        cart_total=2000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "nahi_lagega"
    assert evaluation.is_expired is True
    assert evaluation.days_to_expiry == -8
    assert evaluation.actual_saving == Decimal("0.00")
    signal = next(s for s in evaluation.signals if s.code == "expired")
    assert signal.certainty == "pakka_sanket"
    assert any("2026-12-20" in evidence for evidence in signal.evidence)
    assert result.best is None
    assert result.apply_action is None


def test_expired_bada_coupon_chhodkar_chalta_hua_best():
    result = analyze_coupons(
        [
            pakka_coupon(code="KHATM", discount_percent=50, expiry="2026-12-01"),
            pakka_coupon(code="CHALTA", discount_percent=10),
        ],
        cart_total=1000,
        today=TODAY,
    )
    assert result.best is not None and result.best.code == "CHALTA"
    assert result.apply_action is not None and result.apply_action.code == "CHALTA"


def test_expiry_aaj_hai_to_chalega():
    result = analyze_coupons([pakka_coupon(expiry="2026-12-28")], cart_total=1000, today=TODAY)
    evaluation = result.evaluations[0]
    assert evaluation.is_expired is False
    assert evaluation.days_to_expiry == 0
    assert evaluation.status == "lag_sakta_hai"
    assert any("aakhri tareekh" in reason for reason in evaluation.reasons)


def test_min_order_na_poora_to_nahi_lagega_shortfall_ke_saath():
    result = analyze_coupons(
        [
            {
                "code": "FLAT200",
                "text": "Flat ₹200 off",
                "discount_amount": 200,
                "min_order": 1200,
                "expiry": "2027-01-31",
                "terms": "Ek baar chalega.",
            }
        ],
        cart_total=800,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "nahi_lagega"
    assert evaluation.min_order_met is False
    assert evaluation.min_order_shortfall == Decimal("400.00")
    assert evaluation.actual_saving == Decimal("0.00")
    assert evaluation.payable_after == Decimal("800.00")
    # 400 extra jodkar 200 bachana ghata hai — ye bhi saaf bola gaya.
    assert any("ghate" in reason for reason in evaluation.reasons)
    assert result.best is None
    assert result.apply_action is None


def test_min_order_barabar_hai_to_shart_poori():
    result = analyze_coupons([pakka_coupon(min_order=1000)], cart_total=1000, today=TODAY)
    assert result.evaluations[0].min_order_met is True
    assert result.best is not None


def test_jhootha_bada_percent_150_shak_pakka_best_nahi():
    result = analyze_coupons(
        [{"code": "DHAMAKA", "text": "150% off", "discount_percent": 150}],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "shak_wala"
    assert evaluation.actual_saving is None
    signal = next(s for s in evaluation.signals if s.code == "jhootha_percent")
    assert signal.severity == "high"
    assert signal.certainty == "pakka_sanket"
    assert result.best is None
    assert result.apply_action is None


def test_bina_shart_95_percent_shak_wala_chhota_pakka_best():
    result = analyze_coupons(
        [
            {"code": "FREE95", "text": "95% off sab kuch", "discount_percent": 95},
            pakka_coupon(code="ASLI10"),
        ],
        cart_total=1000,
        today=TODAY,
    )
    shak_wala = result.evaluations[0]
    assert shak_wala.status == "shak_wala"
    signal = next(s for s in shak_wala.signals if s.code == "bada_daava_bina_shart")
    assert signal.certainty == "shak"
    assert "pakka ilzaam nahi" in signal.detail
    assert result.best is not None and result.best.code == "ASLI10"


def test_bada_percent_saaf_sharton_ke_saath_shak_nahi():
    result = analyze_coupons(
        [pakka_coupon(code="CLEAR60", discount_percent=60, max_discount=600)],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "lag_sakta_hai"
    assert evaluation.actual_saving == Decimal("600.00")
    assert not any(s.code == "bada_daava_bina_shart" for s in evaluation.signals)


def test_khaali_list_koi_invent_nahi():
    result = analyze_coupons([], cart_total=1500, today=TODAY)
    assert result.coupon_count == 0
    assert result.best is None
    assert result.apply_action is None
    assert "invent nahi karunga" in result.spoken_text


def test_code_bina_terms_shak_saboot_ke_saath():
    result = analyze_coupons([{"code": "MYSTERY"}], cart_total=1000, today=TODAY)
    evaluation = result.evaluations[0]
    assert evaluation.status == "jaankari_adhuri"
    assert evaluation.actual_saving is None
    signal = next(s for s in evaluation.signals if s.code == "code_bina_terms")
    assert any("MYSTERY" in evidence for evidence in signal.evidence)
    assert result.best is None


def test_adhuri_jaankari_unknown_saaf_bachat_andaza():
    result = analyze_coupons(
        [{"code": "SIRF10", "text": "10% off", "discount_percent": 10}],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "lag_sakta_hai"
    assert evaluation.confidence == "adhura"
    assert evaluation.saving_is_estimate is True
    assert evaluation.actual_saving == Decimal("100.00")
    joined = " ".join(evaluation.unknowns)
    assert "cap" in joined
    assert "min order" in joined
    assert "Expiry" in joined
    assert "terms" in joined
    assert evaluation.expiry is None
    assert evaluation.is_expired is None
    assert evaluation.min_order_met is None


def test_page_text_se_flat_min_aur_expiry_parse():
    result = analyze_coupons(
        [
            {
                "code": "FLAT200",
                "text": "Flat ₹200 off on orders above ₹999",
                "terms": "Valid till 31 Dec 2026. Ek user ke liye ek baar.",
            }
        ],
        cart_total=1500,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.discount_amount == Decimal("200")
    assert evaluation.min_order == Decimal("999")
    assert evaluation.expiry == date(2026, 12, 31)
    assert evaluation.days_to_expiry == 3
    assert evaluation.actual_saving == Decimal("200.00")
    assert evaluation.payable_after == Decimal("1300.00")
    assert result.best is not None and result.best.code == "FLAT200"


def test_page_text_up_to_percent_cap_ke_saath():
    result = analyze_coupons(
        [
            {
                "code": "UPTO50",
                "text": "Up to 50% off up to ₹300",
                "terms": "Selected items. Valid till 2027-01-31.",
                "min_order": 499,
            }
        ],
        cart_total=2000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.discount_percent == Decimal("50")
    assert evaluation.max_discount_cap == Decimal("300.00")
    assert evaluation.gross_saving == Decimal("1000.00")
    assert evaluation.actual_saving == Decimal("300.00")
    assert evaluation.cap_applied is True
    assert evaluation.saving_is_estimate is True  # "up to" daava hai
    assert any("zyada se zyada" in condition for condition in evaluation.conditions)


def test_cashback_bill_abhi_kam_nahi_hota():
    result = analyze_coupons(
        [
            {
                "code": "CB200",
                "text": "₹200 cashback",
                "discount_amount": 200,
                "min_order": 999,
                "expiry": "2027-01-31",
                "terms": "Cashback 7 din me wallet me aayega.",
            }
        ],
        cart_total=1500,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.cashback_amount == Decimal("200.00")
    assert evaluation.actual_saving == Decimal("0.00")
    assert evaluation.payable_after == Decimal("1500.00")
    assert any("bill abhi kam nahi hoga" in condition for condition in evaluation.conditions)


def test_percent_aur_rakam_bemel_chhoti_rakam_li():
    result = analyze_coupons(
        [
            pakka_coupon(
                code="BEMEL",
                discount_percent=20,
                discount_amount=100,
                max_discount=500,
                text="20% off",
            )
        ],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    # Percent se 200, rakam se 100 — hisaab me 100, taaki bachat zyada na dikhe.
    assert evaluation.actual_saving == Decimal("100.00")
    assert any(s.code == "percent_rakam_bemel" for s in evaluation.signals)


def test_expiry_samajh_na_aaye_to_expired_invent_nahi():
    result = analyze_coupons([pakka_coupon(expiry="jald khatm hoga")], cart_total=1000, today=TODAY)
    evaluation = result.evaluations[0]
    assert evaluation.expiry is None
    assert evaluation.is_expired is None
    assert any("invent nahi karunga" in unknown for unknown in evaluation.unknowns)
    assert any(s.code == "expiry_samajh_nahi_aayi" for s in evaluation.signals)


def test_terms_ki_chhupi_shartein_hinglish_me():
    result = analyze_coupons(
        [
            pakka_coupon(
                terms="Sirf new user ke first order par. HDFC bank credit card se "
                "payment zaroori hai. Sirf app par chalega."
            )
        ],
        cart_total=1000,
        today=TODAY,
    )
    conditions = " ".join(result.evaluations[0].conditions)
    assert "naye user" in conditions
    assert "Payment ki shart" in conditions
    assert "sirf app" in conditions


def test_rakam_cart_se_badi_bina_shart_shak():
    result = analyze_coupons(
        [{"code": "MUFT", "text": "₹5000 off", "discount_amount": 5000}],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "shak_wala"
    assert any(s.code == "rakam_cart_se_badi_bina_shart" for s in evaluation.signals)
    assert result.best is None


def test_bina_code_offer_best_hai_par_proposal_nahi():
    result = analyze_coupons(
        [
            {
                "text": "Flat ₹150 off",
                "discount_amount": 150,
                "min_order": 499,
                "expiry": "2027-01-31",
                "terms": "Auto apply hoga.",
            }
        ],
        cart_total=1000,
        today=TODAY,
    )
    assert result.best is not None
    assert result.best.code is None
    assert result.apply_action is None
    assert "code page par nahi mila" in result.spoken_text


def test_duplicate_code_limitation_me_bola_gaya():
    result = analyze_coupons(
        [pakka_coupon(), pakka_coupon(discount_percent=15)],
        cart_total=1000,
        today=TODAY,
    )
    assert any("SAVE10" in item for item in result.limitations)


def test_cart_total_nahi_to_percent_bachat_invent_nahi():
    result = analyze_coupons([pakka_coupon()], cart_total=None, today=TODAY)
    evaluation = result.evaluations[0]
    assert evaluation.actual_saving is None
    assert evaluation.status == "jaankari_adhuri"
    assert result.best is None
    assert any("Cart total nahi mila" in item for item in result.limitations)


def test_galat_cart_total_rejected():
    with pytest.raises(ValueError):
        analyze_coupons([pakka_coupon()], cart_total=0, today=TODAY)
    with pytest.raises(ValueError):
        analyze_coupons([pakka_coupon()], cart_total=-500, today=TODAY)


def test_sirf_code_aur_free_delivery_bachat_unknown():
    result = analyze_coupons(
        [
            {
                "code": "FREEDEL",
                "text": "Free delivery",
                "terms": "Free shipping milegi.",
                "expiry": "2027-01-31",
            }
        ],
        cart_total=1000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    assert evaluation.status == "jaankari_adhuri"
    assert evaluation.actual_saving is None
    assert any("free delivery" in condition for condition in evaluation.conditions)
    assert result.best is None


def test_claimed_bachat_hisaab_bemel_pakka_sanket_ilzaam_nahi():
    result = analyze_coupons(
        [pakka_coupon(claimed_saving=900, source="page ka offer box")],
        cart_total=2000,
        today=TODAY,
    )
    evaluation = result.evaluations[0]
    # 10% of 2000 = 200 (cap 300 ke andar); daava 900 bemel hai.
    assert evaluation.actual_saving == Decimal("200.00")
    assert evaluation.source == "page ka offer box"
    signal = next(s for s in evaluation.signals if s.code == "bachat_hisaab_bemel")
    assert signal.certainty == "pakka_sanket"
    assert signal.evidence
    assert "nakli" not in result.spoken_text.casefold()


def test_claimed_bachat_hisaab_mile_to_signal_nahi():
    result = analyze_coupons([pakka_coupon(claimed_saving=200)], cart_total=2000, today=TODAY)
    assert not any(s.code == "bachat_hisaab_bemel" for s in result.evaluations[0].signals)
