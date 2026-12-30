"""Review Trust: sanket saboot ke saath, ilzaam kabhi nahi."""

from shopping_ai.review_trust import analyze_review_trust

GOOD = [
    {"rating": 5, "text": "Battery backup bahut badhiya hai, do din chal jata hai aaram se"},
    {"rating": 4, "text": "Sound quality acchi hai, bass thoda kam hai lekin chalega"},
    {"rating": 5, "text": "Comfortable hai, kaan me dard nahi hota lambe samay tak"},
    {"rating": 4, "text": "Build quality mazboot lagi, paisa vasool product hai ye"},
    {"rating": 3, "text": "Average hai, delivery late hui lekin product theek hai"},
    {"rating": 5, "text": "Bluetooth connection stable hai, disconnect nahi hota kabhi"},
    {"rating": 4, "text": "Camera photo saaf aata hai din ki roshni me bilkul"},
    {"rating": 2, "text": "Heating problem hai, garam ho jata hai zyada use par"},
    {"rating": 5, "text": "Display brightness acchi hai, dhoop me bhi dikhta hai"},
    {"rating": 4, "text": "Halka hai vajan me, travel ke liye sahi rahega ye"},
    {"rating": 5, "text": "Service support ne turant replacement bhej diya tha"},
    {"rating": 4, "text": "Charging fast hai, ek ghante me poora charge ho gaya"},
]


def test_clean_reviews_high_trust_no_signals():
    trust = analyze_review_trust(GOOD)
    assert trust.trust_score is not None and trust.trust_score >= 75
    assert trust.level == "accha_bharosa"
    assert trust.signals == ()
    assert "ilzaam" not in trust.spoken_text or "nahi" in trust.spoken_text


def test_small_sample_no_score_no_false_confidence():
    trust = analyze_review_trust(GOOD[:3])
    assert trust.trust_score is None
    assert trust.level == "data_kam"
    assert trust.confidence == "low"
    assert any("score" in item for item in trust.limitations)


def test_empty_reviews_data_kam():
    trust = analyze_review_trust([])
    assert trust.total_received == 0
    assert trust.trust_score is None
    assert trust.level == "data_kam"


def test_exact_duplicates_are_pakka_sanket_with_evidence():
    dup = {"rating": 5, "text": "Super product hai sabko lena chahiye bilkul best hai"}
    trust = analyze_review_trust([dup] * 6 + GOOD[:6])
    signal = next(s for s in trust.signals if s.code == "exact_duplicate_text")
    assert signal.certainty == "pakka_sanket"
    assert signal.count == 6
    assert signal.share_percent == 50.0
    assert signal.evidence and "Super product" in signal.evidence[0]
    assert trust.level in {"darmiyana_bharosa", "kam_bharosa"}
    assert "nakli pakka" not in trust.spoken_text.casefold()


def test_near_duplicates_are_only_shak():
    reviews = [
        {"rating": 5, "text": "ye product bahut hi badhiya hai sab log zaroor kharido isko"},
        {"rating": 5, "text": "ye product bahut hi badhiya hai sab log zaroor kharido isey"},
        {"rating": 5, "text": "ye product bahut hi badhiya hai sab log zaroor kharido ise"},
    ] + GOOD
    trust = analyze_review_trust(reviews)
    signal = next(s for s in trust.signals if s.code == "near_duplicate_text")
    assert signal.certainty == "shak"
    assert signal.count >= 3


def test_same_day_burst_with_date_evidence():
    reviews = [
        {"rating": 5, "text": f"Product number {i} badhiya laga mujhe bahut", "date": "2026-12-01"}
        for i in range(8)
    ] + [{"rating": 4, "text": GOOD[i]["text"], "date": f"2026-11-{10 + i:02d}"} for i in range(4)]
    trust = analyze_review_trust(reviews)
    signal = next(s for s in trust.signals if s.code == "same_day_burst")
    assert signal.certainty == "shak"
    assert signal.count == 8
    assert "2026-12-01" in signal.evidence[0]


def test_no_dates_no_burst_signal_but_limitation():
    trust = analyze_review_trust(GOOD)
    assert all(s.code != "same_day_burst" for s in trust.signals)
    assert any("taareekh" in item for item in trust.limitations)


def test_rating_text_mismatch_is_shak():
    reviews = [
        {"rating": 5, "text": "Bakwaas hai, kharab product, mat lo bilkul bekar"},
        {"rating": 5, "text": "Worst quality, paisa waste, refund chahiye mujhe"},
        {"rating": 1, "text": "Zabardast hai, excellent quality, sabko recommend karunga"},
    ] + GOOD[:9]
    trust = analyze_review_trust(reviews)
    signal = next(s for s in trust.signals if s.code == "rating_text_mismatch")
    assert signal.certainty == "shak"
    assert signal.count == 3


def test_unverified_signal_only_when_verified_field_present():
    without_field = analyze_review_trust(GOOD)
    assert all(s.code != "mostly_unverified" for s in without_field.signals)
    assert any("verified field hi nahi" in item for item in without_field.limitations)

    with_field = analyze_review_trust(
        [{**review, "verified": False} for review in GOOD[:10]] + [{**GOOD[10], "verified": True}]
    )
    signal = next(s for s in with_field.signals if s.code == "mostly_unverified")
    assert signal.certainty == "shak"
    assert signal.count == 10


def test_verified_purchase_observed_alias_accepted():
    reviews = [{**review, "verified_purchase_observed": True} for review in GOOD]
    trust = analyze_review_trust(reviews)
    assert trust.verified_known_count == len(GOOD)
    assert all(s.code != "mostly_unverified" for s in trust.signals)


def test_evidence_masks_pii():
    dup = {
        "rating": 5,
        "text": "Best product hai contact karo rahul.sharma@gmail.com ya 9876543210 par jaldi",
    }
    trust = analyze_review_trust([dup] * 5 + GOOD[:7])
    evidence = " ".join(excerpt for signal in trust.signals for excerpt in signal.evidence)
    assert "rahul.sharma@gmail.com" not in evidence
    assert "9876543210" not in evidence
    assert "r***@gmail.com" in evidence
    assert "XXXXXX3210" in evidence


def test_never_accuses_even_with_many_signals():
    dup = {
        "rating": 5,
        "text": "Super product hai sabko lena chahiye bilkul best hai",
        "date": "2026-12-01",
        "verified": False,
    }
    trust = analyze_review_trust([dup] * 10)
    spoken = trust.spoken_text.casefold()
    assert "nakli pakka" not in spoken
    assert "pakka nakli" not in spoken
    assert "sanket" in spoken
    assert trust.level == "kam_bharosa"
