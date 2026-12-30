"""Review Trust: reviews asli lagte hain ya sanket kuch aur kehte hain.

Sirf diye gaye reviews ke andar ke sanket gine jate hain: dohraaya hua
text, ek hi din ki asadharan bheed, rating-text bemel, aur verified na
hona (sirf jab page data me verified field asal me ho). Har signal ke
saath saboot (count/share/excerpt) jata hai aur certainty saaf rehti
hai: ``pakka_sanket`` sirf wahan jahan baat hisaab/text se pakki hai
(jaise ek hi text baar-baar), baaki sab ``shak`` hai. "Nakli pakka"
jaisa ilzaam ye module kabhi nahi lagata — sanket hai, faisla user ka.

Chhote sample (<5) par trust_score ``None`` rehta hai: score ka jhootha
bharosa nahi. Evidence excerpt bounded hai aur email/phone/Aadhaar
masked hai.
"""

import re
from collections import Counter
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from shopping_ai.form_saathi import mask_pii_text
from shopping_ai.models import Contract, ShortText

TrustLevel = Literal["accha_bharosa", "darmiyana_bharosa", "kam_bharosa", "data_kam"]
Certainty = Literal["shak", "pakka_sanket"]
Severity = Literal["low", "medium", "high"]

_MAX_REVIEWS = 500
_BANNED_CLAIMS = ("nakli pakka", "pakka nakli", "fake hai pakka", "pakka fake")


class TrustReviewInput(Contract):
    rating: Annotated[float, Field(ge=1, le=5)]
    text: Annotated[str, Field(default="", max_length=2000)] = ""
    verified: StrictBool | None = None
    review_date: date | None = None
    review_id: ShortText | None = None


class TrustSignal(Contract):
    code: ShortText
    label: ShortText  # Hinglish Roman, sunane ke liye
    severity: Severity
    certainty: Certainty
    count: int = Field(ge=1)
    share_percent: Annotated[float, Field(ge=0, le=100)]
    detail: ShortText
    evidence: tuple[Annotated[str, Field(min_length=1, max_length=220)], ...] = Field(
        default=(), max_length=2
    )


class ReviewTrust(Contract):
    total_received: int = Field(ge=0)
    dated_count: int = Field(ge=0)
    verified_known_count: int = Field(ge=0)
    trust_score: Annotated[int, Field(ge=0, le=100)] | None = None
    level: TrustLevel
    confidence: Literal["low", "medium", "high"]
    signals: tuple[TrustSignal, ...] = ()
    limitations: tuple[ShortText, ...] = ()
    spoken_text: Annotated[str, Field(min_length=1, max_length=1500)]

    @model_validator(mode="after")
    def honest_score(self):
        if (self.trust_score is None) != (self.level == "data_kam"):
            raise ValueError("Score None hoga tabhi level data_kam hoga, aur ulta bhi")
        if self.total_received < 5 and self.trust_score is not None:
            raise ValueError("Chhote sample par score ka jhootha bharosa nahi")
        spoken = self.spoken_text.casefold()
        if any(claim in spoken for claim in _BANNED_CLAIMS):
            raise ValueError("Ilzaam wali bhasha mana hai: sirf sanket bolo")
        return self


_NEGATIVE_CUES = (
    "bakwaas",
    "bakwas",
    "kharab",
    "poor",
    "worst",
    "bekar",
    "bekaar",
    "disappoint",
    "problem",
    "nahi chalta",
    "nahi chalti",
    "band ho gaya",
    "toot gaya",
    "ghatiya",
    "waste",
    "refund",
    "mat lo",
    "mat lena",
    "dhokha",
    "bekar hai",
    "faltu",
    "useless",
    "terrible",
    "horrible",
)
_POSITIVE_CUES = (
    "badhiya",
    "badiya",
    "zabardast",
    "mast",
    "paisa vasool",
    "worth",
    "mazboot",
    "comfortable",
    "superb",
    "amazing",
    "excellent",
    "great",
    "best",
    "khush",
    "pasand",
    "recommend",
    "accha hai",
    "achha hai",
    "perfect",
    "loved",
    "awesome",
)


def _fingerprint(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _tokens(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", text.casefold()))


def _excerpt(text: str) -> str:
    cleaned = mask_pii_text(" ".join(text.strip().split()))
    return cleaned[:180]


def _severity(share: float, *, high: float, medium: float) -> Severity:
    if share >= high:
        return "high"
    if share >= medium:
        return "medium"
    return "low"


def _parse_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _normalize(reviews) -> tuple[list[TrustReviewInput], int]:
    """(saaf reviews, chhode gaye kharab reviews ki ginati).

    Page se aaya ek kharab review (rating gayab/99, text number)
    poori jaanch nahi girayega; wo chhod diya jata hai aur ginati
    seema me boli jati hai.
    """
    normalized: list[TrustReviewInput] = []
    skipped = 0
    for item in list(reviews)[:_MAX_REVIEWS]:
        if isinstance(item, TrustReviewInput):
            normalized.append(item)
            continue
        try:
            data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            if "verified" not in data and "verified_purchase_observed" in data:
                data["verified"] = data.pop("verified_purchase_observed")
            raw_date = (
                data.get("review_date")
                or data.get("date")
                or data.get("posted_at")
                or data.get("created_at")
            )
            normalized.append(
                TrustReviewInput.model_validate(
                    {
                        "rating": data["rating"],
                        "text": data.get("text") or "",
                        "verified": data.get("verified"),
                        "review_date": _parse_date(raw_date),
                        "review_id": data.get("review_id"),
                    }
                )
            )
        except Exception:
            skipped += 1
    return normalized, skipped


def analyze_review_trust(reviews) -> ReviewTrust:
    """Diye gaye reviews ke bharose ke sanket ginno. Ilzaam kabhi nahi."""
    reviews = list(reviews)
    raw_count = len(reviews)
    items, skipped = _normalize(reviews)
    total = len(items)
    signals: list[TrustSignal] = []
    limitations: list[str] = [
        "Ye sirf diye gaye reviews ke andar ke sanket hain, poori sachchai nahi. "
        "Sanket ka matlab pakka ilzaam nahi hota."
    ]
    if skipped:
        limitations.append(
            f"{skipped} reviews me rating/text sahi nahi mila, wo jaanch se chhod diye gaye."
        )
    if raw_count > _MAX_REVIEWS:
        limitations.append(
            f"{raw_count} reviews mile the, pehle {_MAX_REVIEWS} par hi sanket gine gaye."
        )
    dated = [item for item in items if item.review_date is not None]
    verified_known = [item for item in items if item.verified is not None]

    def share(count: int, base: int) -> float:
        return round(100 * count / base, 1) if base else 0.0

    # 1. Ek hi text baar-baar (exact duplicate): baat text se pakki hai.
    fingerprints = [_fingerprint(item.text) for item in items]
    groups: dict[str, list[int]] = {}
    for index, fingerprint in enumerate(fingerprints):
        if len(fingerprint.split()) >= 3:
            groups.setdefault(fingerprint, []).append(index)
    duplicate_groups = [idxs for idxs in groups.values() if len(idxs) >= 2]
    duplicate_count = sum(len(idxs) for idxs in duplicate_groups)
    if duplicate_groups:
        pct = share(duplicate_count, total)
        evidence = tuple(
            _excerpt(items[idxs[0]].text)
            for idxs in sorted(duplicate_groups, key=len, reverse=True)[:2]
        )
        signals.append(
            TrustSignal(
                code="exact_duplicate_text",
                label="Ek jaisa review baar-baar dohraaya gaya",
                severity=_severity(pct, high=30, medium=15),
                certainty="pakka_sanket",
                count=duplicate_count,
                share_percent=pct,
                detail=(
                    f"{duplicate_count} reviews ({pct}%) ka text bilkul ek jaisa hai. "
                    "Text dohraana pakka sanket hai, lekin isse akela ye sabit nahi "
                    "hota ki review jhoothe hain."
                ),
                evidence=evidence,
            )
        )

    # 2. Lagbhag ek jaisa text (near-duplicate, Jaccard >= 0.80): shak.
    token_sets = [_tokens(item.text) for item in items]
    parent = list(range(total))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    exact_pairs = {
        (min(a, b), max(a, b)) for idxs in duplicate_groups for a in idxs for b in idxs if a != b
    }
    near_pairs = 0
    for i in range(total):
        if len(token_sets[i]) < 5:
            continue
        for j in range(i + 1, total):
            if len(token_sets[j]) < 5 or (i, j) in exact_pairs:
                continue
            union = token_sets[i] | token_sets[j]
            if union and len(token_sets[i] & token_sets[j]) / len(union) >= 0.80:
                near_pairs += 1
                parent[find(i)] = find(j)
    near_clusters: dict[int, list[int]] = {}
    for index in range(total):
        near_clusters.setdefault(find(index), []).append(index)
    near_members = [idx for idxs in near_clusters.values() if len(idxs) >= 2 for idx in idxs]
    if near_pairs and near_members:
        pct = share(len(near_members), total)
        signals.append(
            TrustSignal(
                code="near_duplicate_text",
                label="Lagbhag ek jaise shabd wale reviews",
                severity=_severity(pct, high=30, medium=15),
                certainty="shak",
                count=len(near_members),
                share_percent=pct,
                detail=(
                    f"{len(near_members)} reviews ({pct}%) ke shabd lagbhag ek jaise hain. "
                    "Ye shak ka sanket hai; kabhi-kabhi asal graahak bhi milti-julti "
                    "baat likhte hain."
                ),
                evidence=tuple(_excerpt(items[idx].text) for idx in near_members[:2]),
            )
        )

    # 3. Ek hi din asadharan bheed: shak, taareekh saboot ke saath.
    if len(dated) >= 10:
        per_day = Counter(item.review_date for item in dated)
        busiest_day, busiest_count = per_day.most_common(1)[0]
        pct = share(busiest_count, len(dated))
        daily_median = sorted(per_day.values())[len(per_day) // 2]
        if (
            busiest_count >= 6
            and pct >= 40
            and (len(per_day) == 1 or busiest_count >= 3 * max(1, daily_median))
        ):
            same_day = [i for i in dated if i.review_date == busiest_day]
            five_star = sum(1 for i in same_day if i.rating >= 5)
            signals.append(
                TrustSignal(
                    code="same_day_burst",
                    label="Ek hi din me reviews ki asadharan bheed",
                    severity=_severity(pct, high=60, medium=40),
                    certainty="shak",
                    count=busiest_count,
                    share_percent=pct,
                    detail=(
                        f"{busiest_day.isoformat()} ko ek hi din me {busiest_count} reviews "
                        f"aaye, jo taareekh wale reviews ka {pct}% hai. Us din ke "
                        f"{five_star} reviews 5 star ke the. Sale/offer ke din aisa ho "
                        "sakta hai, isliye ye sirf shak ka sanket hai."
                    ),
                    evidence=(
                        f"{busiest_day.isoformat()}: {busiest_count} reviews, "
                        f"{five_star} baar 5 star",
                    ),
                )
            )
    elif total >= 5 and not dated:
        limitations.append(
            "Reviews ki taareekh nahi mili, isliye ek-din-bheed wala sanket check nahi hua."
        )

    # 4. Rating aur text ka bemel: shak.
    mismatched: list[TrustReviewInput] = []
    for item in items:
        text = item.text.casefold()
        negative = any(cue in text for cue in _NEGATIVE_CUES)
        positive = any(cue in text for cue in _POSITIVE_CUES)
        if (item.rating >= 4 and negative and not positive) or (
            item.rating <= 2 and positive and not negative
        ):
            mismatched.append(item)
    if mismatched and total >= 5:
        pct = share(len(mismatched), total)
        if pct >= 10:
            signals.append(
                TrustSignal(
                    code="rating_text_mismatch",
                    label="Star rating aur likhi baat me bemel",
                    severity=_severity(pct, high=30, medium=20),
                    certainty="shak",
                    count=len(mismatched),
                    share_percent=pct,
                    detail=(
                        f"{len(mismatched)} reviews ({pct}%) me star kuch aur kehte hain "
                        "aur likhi baat kuch aur. Galti se bhi aisa ho sakta hai, "
                        "isliye ye shak ka sanket hai."
                    ),
                    evidence=tuple(
                        f"{item.rating:g} star: {_excerpt(item.text)}" for item in mismatched[:2]
                    ),
                )
            )

    # 5. Verified na hona: sirf jab verified field asal me data me ho.
    if verified_known:
        unverified = sum(1 for item in verified_known if item.verified is False)
        pct = share(unverified, len(verified_known))
        if len(verified_known) >= 5 and pct >= 70:
            signals.append(
                TrustSignal(
                    code="mostly_unverified",
                    label="Zyadaatar reviews verified kharid ke nahi",
                    severity="medium" if pct >= 90 else "low",
                    certainty="shak",
                    count=unverified,
                    share_percent=pct,
                    detail=(
                        f"Verified jaankari wale {len(verified_known)} reviews me se "
                        f"{unverified} ({pct}%) verified kharid ke nahi hain. "
                        "Bina kharide bhi review likha ja sakta hai, isliye ye sirf "
                        "shak ka sanket hai."
                    ),
                    evidence=(
                        f"verified jaankari: {len(verified_known)} reviews, "
                        f"unme unverified {unverified}",
                    ),
                )
            )
        if len(verified_known) < total:
            limitations.append(
                f"Verified jaankari sirf {len(verified_known)}/{total} reviews me thi, "
                "baaki par ye sanket nahi bana."
            )
    elif total:
        limitations.append(
            "Page data me verified field hi nahi tha, isliye verified par koi "
            "sanket nahi banaya gaya."
        )

    # Score: chhote sample par None, warna sanketon se katauti.
    if total < 5:
        limitations.append(
            f"Sirf {total} review mile; itne kam data par trust score nahi dunga, "
            "score ka jhootha bharosa theek nahi."
        )
        spoken = (
            f"Mujhe sirf {total} review mile, itne kam data par reviews ke bharose "
            "ka score nahi banta. "
            + (
                "Jo sanket mile: " + "; ".join(s.label for s in signals) + ". "
                if signals
                else "Koi khaas sanket bhi nahi mila, lekin data hi kam hai. "
            )
            + "Zyada reviews milne par sahi andaza lagega."
        )
        return ReviewTrust(
            total_received=total,
            dated_count=len(dated),
            verified_known_count=len(verified_known),
            trust_score=None,
            level="data_kam",
            confidence="low",
            signals=tuple(signals),
            limitations=tuple(limitations),
            spoken_text=spoken[:1500],
        )

    # Calibration (fix round): pehle exact-duplicate cap 35 tha, isliye
    # 88.9% duplicate (high) par bhi score 65 "darmiyana" rehta tha —
    # itna dohraaya text kam bharosa hai, darmiyana nahi. Cap share ke
    # saath badhta hai (neeche formula, 50% par rukta nahi), isliye
    # zyada duplicate = aur kam score: ~17% par ~76, 33% par ~50,
    # 50% par ~34, 88.9% par ~25 (kam bharosa).
    deductions = {
        "exact_duplicate_text": 65,
        "near_duplicate_text": 45,
        "same_day_burst": 30,
        "rating_text_mismatch": 25,
        "mostly_unverified": 15,
    }
    score = 100
    for signal in signals:
        cap = deductions.get(signal.code, 10)
        weight = {"low": 0.4, "medium": 0.7, "high": 1.0}[signal.severity]
        score -= round(cap * weight * min(1.15, signal.share_percent / 70 + 0.3))
    score = max(5, min(100, score))
    level: TrustLevel = (
        "accha_bharosa" if score >= 75 else "darmiyana_bharosa" if score >= 50 else "kam_bharosa"
    )
    confidence: Literal["low", "medium", "high"] = (
        "high" if total >= 30 else "medium" if total >= 12 else "low"
    )
    if total < 12:
        limitations.append(f"Sirf {total} reviews par score ek andaza hai, pakki baat nahi.")
    level_text = {
        "accha_bharosa": "accha",
        "darmiyana_bharosa": "darmiyana",
        "kam_bharosa": "kam",
    }[level]
    if signals:
        spoken = (
            f"{total} reviews dekhkar bharosa {level_text} hai, trust score "
            f"{score}/100. Sanket mile hain: "
            + "; ".join(f"{s.label} ({s.count} reviews, {s.share_percent}%)" for s in signals)
            + ". Ye sanket hain, pakka ilzaam nahi hai; faisla aapka hai."
        )
    else:
        spoken = (
            f"{total} reviews dekhkar bharosa {level_text} hai, trust score "
            f"{score}/100. Dohraaya text, ek-din-bheed ya rating-text bemel jaisa "
            "koi sanket nahi mila. Phir bhi ye sirf diye gaye reviews ki baat hai."
        )
    return ReviewTrust(
        total_received=total,
        dated_count=len(dated),
        verified_known_count=len(verified_known),
        trust_score=score,
        level=level,
        confidence=confidence,
        signals=tuple(signals),
        limitations=tuple(limitations),
        spoken_text=spoken[:1500],
    )
