"""Price Guardian: salah saboot ke saath, nakli discount sirf sanket."""

from datetime import date
from decimal import Decimal

import pytest

from shopping_ai.price_guardian import analyze_price_guardian

TODAY = date(2026, 12, 20)


def points(*rows):
    return [{"date": day, "price": price} for day, price in rows]


def test_no_points_data_kam_no_invented_price():
    result = analyze_price_guardian([], today=TODAY)
    assert result.advice == "data_kam"
    assert result.current_price is None
    assert result.point_count == 0


def test_few_points_data_kam():
    result = analyze_price_guardian(points(("2026-12-18", 999), ("2026-12-19", 899)), today=TODAY)
    assert result.advice == "data_kam"
    assert result.trend == "data_kam"
    assert any("kam data" in item for item in result.limitations)


def test_falling_price_near_min_abhi_lo():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 2000),
            ("2026-11-15", 1800),
            ("2026-12-01", 1600),
            ("2026-12-15", 1400),
        ),
        today=TODAY,
    )
    assert result.trend == "gir_raha"
    assert result.advice == "abhi_lo"
    assert result.min_price == Decimal("1400")
    assert result.min_date == date(2026, 12, 15)
    assert result.current_price == Decimal("1400")


def test_falling_but_not_near_min_ruko():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 2000),
            ("2026-11-10", 1500),
            ("2026-11-20", 1300),
            ("2026-12-01", 1700),
            ("2026-12-10", 1650),
            ("2026-12-18", 1600),
        ),
        today=TODAY,
    )
    assert result.advice in {"ruko", "soch_kar"}
    assert result.median_price is not None
    assert result.max_price == Decimal("2000")


def test_target_price_met_abhi_lo():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 1500),
            ("2026-11-20", 1400),
            ("2026-12-10", 1350),
        ),
        target_price=Decimal("1400"),
        today=TODAY,
    )
    assert result.advice == "abhi_lo"
    assert any("target" in reason for reason in result.reasons)


def test_hike_then_discount_signal_with_evidence():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 1000),
            ("2026-11-15", 1020),
            ("2026-12-01", 1500),
            ("2026-12-10", 990),
        ),
        claimed_discount_percent=50,
        mrp=Decimal("2000"),
        today=date(2026, 12, 12),
    )
    codes = {signal.code for signal in result.discount_signals}
    assert "hike_then_discount" in codes
    signal = next(s for s in result.discount_signals if s.code == "hike_then_discount")
    assert signal.certainty == "shak"
    assert any("2026-12-01" in evidence for evidence in signal.evidence)
    assert "pakka ilzaam nahi" in result.spoken_text


def test_claimed_discount_arithmetic_mismatch_is_pakka_sanket():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 1800),
            ("2026-11-20", 1750),
            ("2026-12-10", 1700),
        ),
        claimed_discount_percent=50,
        mrp=Decimal("2000"),
        today=TODAY,
    )
    signal = next(
        s for s in result.discount_signals if s.code == "claimed_discount_arithmetic_mismatch"
    )
    assert signal.certainty == "pakka_sanket"
    assert "15" in signal.detail  # hisaab se 15% katauti


def test_genuine_discount_no_signal():
    result = analyze_price_guardian(
        points(
            ("2026-11-01", 2000),
            ("2026-11-20", 1900),
            ("2026-12-10", 1000),
        ),
        claimed_discount_percent=50,
        mrp=Decimal("2000"),
        today=TODAY,
    )
    assert result.discount_signals == ()


def test_stale_data_softens_advice_and_states_limit():
    result = analyze_price_guardian(
        points(
            ("2026-09-01", 2000),
            ("2026-09-20", 1600),
            ("2026-10-10", 1200),
        ),
        today=TODAY,
    )
    assert result.advice == "soch_kar"
    assert any("purana" in item for item in result.limitations)


def test_same_date_points_merged_with_note():
    result = analyze_price_guardian(
        points(
            ("2026-12-01", 1000),
            ("2026-12-01", 950),
            ("2026-12-10", 900),
            ("2026-12-18", 880),
        ),
        today=TODAY,
    )
    assert result.point_count == 3
    assert any("dohre" in item for item in result.limitations)


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        analyze_price_guardian(points(("2026-12-01", 100)), claimed_discount_percent=150)
    with pytest.raises(ValueError):
        analyze_price_guardian([{"date": "2026-12-01"}])
    with pytest.raises(ValueError):
        analyze_price_guardian(points(("2026-12-01", 0), ("2026-12-05", 10)))
