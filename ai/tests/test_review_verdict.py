from decimal import Decimal

from shopping_ai.review_verdict import build_review_verdict

GOOD = [
    {"rating": 5, "text": "Battery backup badhiya hai, do din chal jati hai", "verified": True},
    {"rating": 5, "text": "Sound quality zabardast hai, bass mast hai", "verified": True},
    {"rating": 4, "text": "Comfortable hai, kaan me dard nahi hota", "verified": False},
    {"rating": 5, "text": "Paisa vasool hai is keemat me", "verified": True},
    {"rating": 4, "text": "Battery acchi hai aur build mazboot hai"},
    {"rating": 5, "text": "Awaaz clear hai, sound badhiya"},
    {"rating": 4, "text": "Fit comfortable hai gym ke liye"},
    {"rating": 5, "text": "Quality excellent hai, paisa vasool"},
    {"rating": 4, "text": "Sound accha hai, battery bhi theek hai"},
    {"rating": 3, "text": "Theek hai, kuch khaas nahi"},
]
BAD = [
    {"rating": 1, "text": "Battery bakwaas hai, do ghante me band ho gaya"},
    {"rating": 2, "text": "Sound kharab hai, awaaz phati hui aati hai"},
    {"rating": 1, "text": "Ek hafte me toot gaya, quality ghatiya hai"},
    {"rating": 2, "text": "Bluetooth baar baar disconnect hota hai"},
    {"rating": 1, "text": "Garam ho jata hai, heating problem hai"},
    {"rating": 2, "text": "Battery kam hai, backup bekar hai"},
]


def test_good_reviews_lena_chahiye_with_exact_numbers():
    verdict = build_review_verdict(GOOD, price=Decimal("1499"), budget=Decimal("2000"))
    assert verdict.suggestion == "lena_chahiye"
    assert verdict.sample_size == 10
    assert verdict.duplicates_removed == 0
    assert verdict.average_rating == 4.4
    assert verdict.rating_distribution == {"5": 5, "4": 4, "3": 1, "2": 0, "1": 0}
    assert verdict.positive_count == 9 and verdict.negative_count == 0
    assert verdict.verified_count == 3
    assert verdict.budget_fit == "within_budget"
    assert verdict.praise_themes
    assert all(theme.evidence for theme in verdict.praise_themes)
    assert "le sakte ho" in verdict.spoken_text
    assert "4.4" in verdict.spoken_text


def test_bad_reviews_nahi():
    verdict = build_review_verdict(BAD)
    assert verdict.suggestion == "nahi"
    assert verdict.average_rating == 1.5
    assert verdict.negative_count == 6
    assert verdict.complaint_themes
    assert "mat lo" in verdict.spoken_text


def test_no_reviews_invents_nothing():
    verdict = build_review_verdict([])
    assert verdict.suggestion == "soch_kar"
    assert verdict.confidence == "low"
    assert verdict.sample_size == 0
    assert verdict.average_rating is None
    assert verdict.rating_distribution == {"5": 0, "4": 0, "3": 0, "2": 0, "1": 0}
    assert "invent nahi" in verdict.spoken_text


def test_few_reviews_honest_limit():
    verdict = build_review_verdict(GOOD[:2])
    assert verdict.suggestion == "soch_kar"
    assert verdict.confidence == "low"
    assert any("kam data" in limit for limit in verdict.limitations)


def test_duplicates_not_counted_twice():
    reviews = GOOD + [GOOD[0], dict(GOOD[0], rating=1)]
    verdict = build_review_verdict(reviews)
    assert verdict.total_received == 12
    assert verdict.duplicates_removed == 2
    assert verdict.sample_size == 10
    assert verdict.average_rating == 4.4  # duplicate 1-star average nahi bigaadta


def test_over_budget_downgrades_to_soch_kar():
    verdict = build_review_verdict(GOOD, price=Decimal("2999"), budget=Decimal("2000"))
    assert verdict.budget_fit == "over_budget"
    assert verdict.suggestion == "soch_kar"
    assert any("999" in reason for reason in verdict.reasons)


def test_use_case_complaint_downgrades():
    reviews = [
        {"rating": 5, "text": "Sound zabardast hai"},
        {"rating": 5, "text": "Battery badhiya hai"},
        {"rating": 4, "text": "Quality acchi hai, paisa vasool"},
        {"rating": 4, "text": "Awaaz clear aur bass mast"},
        {"rating": 5, "text": "Build mazboot hai"},
        {"rating": 4, "text": "Comfort kharab hai, kaan me dard hota hai, fit tight hai"},
        {"rating": 4, "text": "Comfort bekar hai, dard hota hai"},
        {"rating": 5, "text": "Sound excellent hai"},
        {"rating": 4, "text": "Battery acchi chalti hai"},
        {"rating": 5, "text": "Paisa vasool product hai"},
    ]
    verdict = build_review_verdict(reviews, use_case="gym")
    assert verdict.suggestion == "soch_kar"
    assert any("gym" in reason for reason in verdict.reasons)


def test_mixed_reviews_soch_kar_and_spoken_hinglish_roman():
    reviews = GOOD[:4] + BAD[:2]  # 4 positive, 2 negative, average 3.67
    verdict = build_review_verdict(reviews)
    assert verdict.suggestion == "soch_kar"
    assert verdict.praise_themes and verdict.complaint_themes
    # Devanagari kabhi nahi, sunane wala text Roman Hinglish hai.
    assert not any("\u0900" <= ch <= "\u097f" for ch in verdict.spoken_text)


def test_analysis_observation_shape_accepted():
    from shopping_ai.analysis import ReviewObservation

    reviews = [
        ReviewObservation(review_id=f"r{i}", rating=5, text=text, verified_purchase_observed=True)
        for i, text in enumerate(
            ["Battery badhiya hai", "Sound zabardast hai", "Quality excellent hai"]
        )
    ]
    verdict = build_review_verdict(reviews)
    assert verdict.sample_size == 3
    assert verdict.verified_count == 3
    assert verdict.verified_average_rating == 5.0
