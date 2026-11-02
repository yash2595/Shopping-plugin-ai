"""Small offline dialogue fallback; replace through Interpreter for richer NLU.

Rules cover explicit shopping phrases only. Unclear text stays unclear; this is
not a general language model, and inferred slots never authorize browser actions.
"""

import re
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import Field, field_validator, model_validator

from shopping_ai.models import Contract, Money, ShortText

SlotName = Literal["category", "budget"]

COLOUR_ALIASES = {
    "black": ("black", "ब्लैक", "काला", "काले", "काली"),
    "blue": ("blue", "ब्लू", "नीला", "नीले", "नीली"),
    "white": ("white", "व्हाइट", "सफेद"),
    "red": ("red", "रेड", "लाल"),
    "green": ("green", "ग्रीन", "हरा", "हरे", "हरी"),
}


def _words(text: str, *words: str) -> bool:
    # Include Devanagari combining marks in token boundaries.
    return bool(
        re.search(
            r"(?<![\w\u0900-\u097f])(?:"
            + "|".join(re.escape(word) for word in words)
            + r")(?![\w\u0900-\u097f])",
            text,
        )
    )


def has_explicit_negation(message: str) -> bool:
    """Do not confuse a literal product noun with Hindi's negative imperative."""
    text = re.sub(r"\byoga\s+mat\b", "yoga", message.casefold())
    return _words(text, "mat", "nahi", "nahin", "don't", "dont", "not", "मत", "नहीं", "नही", "ना")


def _cart_command(text: str) -> bool:
    return _words(text, "cart", "कार्ट") and _words(
        text, "add", "daal", "dal", "put", "rakho", "डाल", "डालो", "डालें", "जोड़", "जोड़ो", "जोड़ें", "ऐड"
    )


def _selection_command(text: str) -> bool:
    return _words(text, "select", "choose", "चुनो", "चुनें", "सेलेक्ट")


class Requirements(Contract):
    category: ShortText | None = None
    budget: Money | None = None
    use_case: ShortText | None = None
    colour: ShortText | None = None
    size: ShortText | None = None

    @model_validator(mode="after")
    def positive_budget(self):
        if self.budget is not None and self.budget <= 0:
            raise ValueError("Budget must be positive")
        return self


class Meaning(Contract):
    intent: Literal[
        "greeting",
        "help",
        "requirements",
        "product_question",
        "select_variant",
        "add_to_cart",
        "compare",
        "market_search",
        "market_refresh",
        "open_offer",
        "market_coverage",
        "market_exclusions",
        "market_costs",
        "market_savings",
        "market_availability",
        "reviews",
        "unknown",
    ] = "unknown"
    slots: Requirements = Field(default_factory=Requirements)
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    ordinal: int | None = Field(default=None, ge=1, le=10, strict=True)
    comparison_indices: (
        tuple[
            Annotated[int, Field(strict=True, ge=1, le=10)],
            Annotated[int, Field(strict=True, ge=1, le=10)],
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def reference_shape(self):
        if (self.reference == "ordinal") != (self.ordinal is not None):
            raise ValueError("Ordinal reference requires exactly one index")
        if self.comparison_indices is not None and (
            self.intent != "compare"
            or self.reference != "selected"
            or self.comparison_indices[0] == self.comparison_indices[1]
        ):
            raise ValueError("Comparison indices require two distinct explicit products")
        return self


class Interpreter(Protocol):
    async def interpret(self, message: str, awaiting: SlotName | None) -> Meaning: ...


def social_kind(message: str) -> str | None:
    """Only whole social utterances qualify; a greeting never hides a shopping request."""
    text = re.sub(r"\s+", " ", message.strip().casefold()).strip(" .,!?।")
    text = re.sub(r"^(?:saarthi|सारथी|सार्थी|bhai)[, ]+", "", text)
    patterns = {
        "greeting": r"(?:hi+|hello|hey|namaste|namaskar|नमस्ते|हेलो|हाय)(?:[, ]+(?:saarthi|bhai))?",
        "wellbeing_question": (
            r"(?:(?:hi|hello|hey|namaste)[, ]+)?(?:(?:aap|tum|tu) (?:kaise|kese) "
            r"(?:ho|hain|hai)|how are you(?: doing)?|(?:आप|तुम) कैसे (?:हो|हैं))"
        ),
        "wellbeing_answer": (
            r"(?:(?:main|mai|mein|i am|i'm|i’m) )?(?:theek|thik|badhiya|badiya|accha|achha|"
            r"fine|good|great)(?: (?:hoon|hun|hu))?(?:[, ]+(?:aap|tum|aur aap|aur tum|you|"
            r"what about you|aap batao|tum batao))?|(?:मैं )?(?:ठीक|बढ़िया|अच्छा)(?: हूँ)?"
            r"(?:[, ]+(?:आप बताओ|तुम बताओ|और आप))?"
        ),
        "identity": (
            r"(?:who are you|are you (?:a human|human|real)|tum kaun ho|aap kaun ho|"
            r"kya tum insaan ho|तुम कौन हो|आप कौन हैं|क्या तुम इंसान हो)"
        ),
        "help": (
            r"(?:help|madad|what can you do|how can you help|tum kya kar sakte ho|"
            r"aap kya kar sakte ho|तुम क्या कर सकते हो|आप क्या कर सकते हैं|मदद)"
        ),
        "thanks": (
            r"(?:thanks|thank you|thank you so much|shukriya|dhanyavad|शुक्रिया|धन्यवाद)"
            r"(?:[, ]+(?:saarthi|bhai))?"
        ),
    }
    return next((kind for kind, pattern in patterns.items() if re.fullmatch(pattern, text)), None)


class SocialReply(Contract):
    text: Annotated[str, Field(min_length=1, max_length=220)]

    @field_validator("text")
    @classmethod
    def conversational_only(cls, value):
        # Social generation has no tools or product evidence. Do not speak invented
        # offers, action receipts, prices or human identity from this narrow route.
        if not value.strip() or re.search(
            r"[\d\[\]<>₹$€]|https?://|\b(?:price|discount|offer|cart|checkout|"
            r"opened|searched|clicked|bought|purchased|found|verified|human|insaan|"
            r"khola|khol diya|kar diya)\b|कीमत|छूट|खोल दिया|इंसान|खरीद लिया",
            value,
            re.I,
        ):
            raise ValueError("Social reply cannot assert shopping facts or actions")
        return value.strip()


def social_fallback(message: str, language: str = "hi-Latn") -> SocialReply:
    kind = social_kind(message)
    replies = {
        "greeting": (
            "Hi! I'm Saarthi, your AI shopping companion. How can I help today?",
            "नमस्ते! मैं सार्थी हूँ, आपका AI shopping साथी। आज क्या ढूँढ रहे हैं?",
        ),
        "wellbeing_question": (
            "I'm here and ready to help. How are you doing?",
            "मैं तैयार हूँ, आपकी मदद के लिए! आप कैसे हैं?",
        ),
        "wellbeing_answer": (
            "Glad to hear that! Tell me what you'd like to look for today.",
            "अच्छा लगा सुनकर! बताइए, आज क्या देखना चाहेंगे?",
        ),
        "identity": (
            "I'm Saarthi, an AI shopping companion. We can talk while I help you browse.",
            "मैं सार्थी हूँ, एक AI shopping साथी। आप मुझसे बात करके shopping में मदद ले सकते हैं।",
        ),
        "help": (
            "I can help you browse supported stores and compare product details. "
            "What would you like to look for?",
            "मैं supported stores पर products ढूँढने और उनकी तुलना में मदद कर सकता हूँ। "
            "बताइए, क्या देखना चाहेंगे?",
        ),
        "thanks": ("You're welcome! What would you like to see next?", "ज़रूर! और किस चीज़ में मदद करूँ?"),
    }
    if kind is None:
        raise ValueError("Not a standalone social utterance")
    return SocialReply(text=replies[kind][0 if language == "en" else 1])


_BUDGET_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "bees": 20,
    "pachis": 25,
    "pachees": 25,
    "tees": 30,
    "chalis": 40,
    "chaalis": 40,
    "pachas": 50,
    "pachaas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "छह": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "दस": 10,
    "बीस": 20,
    "पच्चीस": 25,
    "तीस": 30,
    "चालीस": 40,
    "पचास": 50,
    "साठ": 60,
    "सत्तर": 70,
    "अस्सी": 80,
    "नब्बे": 90,
}
_BUDGET_SCALE = {
    "": 1,
    "k": 1000,
    "thousand": 1000,
    "thousands": 1000,
    "hazar": 1000,
    "hazaar": 1000,
    "हजार": 1000,
    "हज़ार": 1000,
    "lakh": 100000,
    "lac": 100000,
    "लाख": 100000,
    "lakhs": 100000,
    "crore": 10000000,
    "crores": 10000000,
    "करोड़": 10000000,
    "hundred": 100,
    "sau": 100,
    "सौ": 100,
}
_BUDGET_NUMERAL = (
    r"(?:\d+(?:\.\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?|"
    r"\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d+)?)"
)
_BUDGET_WORD_PATTERN = "|".join(sorted(_BUDGET_WORDS, key=len, reverse=True))
_BUDGET_NUMBER_PATTERN = (
    rf"(?:{_BUDGET_NUMERAL}|(?:{_BUDGET_WORD_PATTERN})"
    r"(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?)"
)
_BUDGET_SCALE_PATTERN = "|".join(sorted(filter(None, _BUDGET_SCALE), key=len, reverse=True))
_BUDGET_AMOUNT_PATTERN = (
    rf"(?<![\w.,\-])({_BUDGET_NUMBER_PATTERN})"
    rf"\s*({_BUDGET_SCALE_PATTERN})?(?![\w,\u0900-\u097f]|\.(?!\s|$))"
)
_BUDGET_CURRENCY_PATTERN = r"(?:inr|rs\.?|₹|rupees|रुपये|रुपए)"
BUDGET_SPAN_PATTERN = (
    r"(?<![\w\u0900-\u097f])(?:(?:under|below|budget\s*(?:is|hai|:)?|बजट\s*(?:है|:)?)"
    rf"\s*(?:{_BUDGET_CURRENCY_PATTERN})?\s*{_BUDGET_NUMBER_PATTERN}"
    rf"\s*(?:{_BUDGET_SCALE_PATTERN})?|{_BUDGET_NUMBER_PATTERN}"
    rf"\s*(?:{_BUDGET_SCALE_PATTERN})?\s*(?:{_BUDGET_CURRENCY_PATTERN})?"
    r"\s*(?:tak|(?:ke|kw|kay)\s+andar|se\s+kam|तक|के अंदर|के नीचे|से कम))"
    r"(?![\w,\u0900-\u097f]|\.(?!\s|$))"
)


def explicit_budget(message: str, awaiting: SlotName | None) -> Decimal | None:
    """Read one explicit INR ceiling without losing spoken thousand/lakh units."""
    text = " ".join(message.casefold().split()).rstrip(".!?।")
    if re.search(r"\b(usd|dollars|eur|euros|gbp|pounds|aud|cad)\b|[$€£]", text):
        return None
    budget_answer = awaiting == "budget" and re.fullmatch(
        rf"(?:{_BUDGET_CURRENCY_PATTERN})?\s*{_BUDGET_NUMBER_PATTERN}"
        rf"\s*(?:{_BUDGET_SCALE_PATTERN})?\s*(?:{_BUDGET_CURRENCY_PATTERN}|tak|तक)?",
        text,
    )
    if not budget_answer and not re.search(
        r"\b(budget|under|below|tak|rs|inr|rupees)\b|\b(?:ke|kw|kay)\s+andar\b|"
        r"\bse\s+kam\b|₹|बजट|रुपये|रुपए|तक|के अंदर|के नीचे|से कम",
        text,
    ):
        return None
    amounts = re.findall(_BUDGET_AMOUNT_PATTERN, text)
    if len(amounts) != 1:
        return None
    number, unit = amounts[0]
    if not re.fullmatch(_BUDGET_NUMERAL, number):
        # Spoken words need a bounded budget phrase or a direct answer, rather
        # than incidental words such as "do" in "budget badal do".
        if not budget_answer and not re.search(BUDGET_SPAN_PATTERN, text):
            return None
        parts = number.replace("-", " ").split()
        values = [_BUDGET_WORDS[part] for part in parts]
        if len(values) == 2 and not (values[0] >= 20 and values[0] % 10 == 0 and values[1] < 10):
            return None
        number = str(sum(values))
    amount = Decimal(number.replace(",", "")) * _BUDGET_SCALE[unit]
    if 0 < amount <= Decimal("999999999999.99") and amount.as_tuple().exponent >= -2:
        return amount
    return None


def requirements_supported(slots: Requirements, message: str, awaiting: SlotName | None) -> bool:
    """Conservative source check; model interpretation cannot invent user preferences."""
    patch = slots.model_dump(exclude_none=True)
    text = " ".join(message.casefold().split())
    if patch and has_explicit_negation(text):
        return False
    aliases = {
        "phone": ("phone", "mobile"),
        "earbuds": ("earbuds", "earphones"),
        "shoes": ("shoes", "jute"),
    }
    for key, value in patch.items():
        if key == "budget":
            if value != explicit_budget(message, awaiting):
                return False
        else:
            choices = aliases.get(value.casefold(), (value,)) if key == "category" else (value,)
            if key == "colour":
                choices = COLOUR_ALIASES.get(value.casefold(), (value,))
            if not any(_words(text, " ".join(item.casefold().split())) for item in choices):
                return False
    return True


def explicit_open_request(message: str) -> bool:
    text = " ".join(message.casefold().split())
    return bool(re.search(r"\b(open|kholo|khol)\b", text)) and not re.search(
        r"\b(mat|nahi|nahin|don't|dont|not|cart|buy|purchase|checkout|pay)\b",
        text,
    )


def explicit_mutation_request(
    message: str, intent: Literal["select_variant", "add_to_cart"]
) -> bool:
    text = " ".join(message.casefold().split())
    if re.search(
        r"\b(mat|nahi|nahin|don't|dont|not|never|without|avoid|how|kaise|why|what|meaning|matlab|"
        r"explain|tutorial|steps)\b|\b(can|should|may|could)\s+(i|we)\b",
        text,
    ):
        return False
    if _words(text, "मत", "नहीं", "नही", "ना", "बिना", "कैसे", "क्यों", "क्या", "मतलब", "समझाओ"):
        return False
    if unsupported_compound_request(message):
        return False
    if intent == "add_to_cart":
        return _cart_command(text)
    return _selection_command(text)


def unsupported_compound_request(message: str) -> bool:
    """Recognize explicit combined goals without pretending to parse all language."""
    text = " ".join(message.casefold().split())
    if not (
        _words(
            text,
            "and",
            "aur",
            "then",
            "phir",
            "also",
            "saath",
            "or",
            "ya",
            "और",
            "फिर",
            "साथ",
            "या",
        )
        or "&" in text
    ):
        return False
    families = (
        _words(
            text,
            "search",
            "find",
            "compare",
            "comparison",
            "refresh",
            "dhundo",
            "dhoondo",
            "खोजो",
            "ढूंढो",
            "ढूँढो",
            "तुलना",
            "रिफ्रेश",
        ),
        _words(text, "open", "kholo", "khol", "खोलो", "खोलें"),
        _selection_command(text),
        _cart_command(text),
        _words(text, "buy", "purchase", "checkout", "pay", "खरीदो", "भुगतान"),
        _words(text, "tell", "show", "bata", "batao", "explain", "बताओ", "दिखाओ", "समझाओ")
        and _words(
            text,
            "price",
            "cost",
            "battery",
            "stock",
            "specs",
            "shipping",
            "seller",
            "fees",
            "savings",
            "कीमत",
            "दाम",
            "बैटरी",
            "स्टॉक",
            "फीस",
            "बचत",
            "विक्रेता",
        ),
    )
    return sum(families) > 1


def explicit_refresh_request(message: str) -> bool:
    """Require an unambiguous standalone refresh; never discard compound goals."""
    text = " ".join(message.casefold().strip(" .!?").split())
    return text in {
        "refresh prices",
        "refresh cross-store prices",
        "refresh search",
        "search again",
        "retry search",
        "dobara search karo",
        "phir se search karo",
        "prices refresh karo",
        "price refresh karo",
    }


class BasicInterpreter:
    async def interpret(self, message: str, awaiting: SlotName | None) -> Meaning:
        text = " ".join(message.casefold().split())
        if unsupported_compound_request(message):
            return Meaning()
        if text in {"hi", "hello", "hey", "namaste", "namaskar", "नमस्ते"}:
            return Meaning(intent="greeting")
        if text in {"help", "madad", "kya kar sakte ho", "what can you do"}:
            return Meaning(intent="help")
        if explicit_refresh_request(message):
            return Meaning(intent="market_refresh")
        if (
            re.search(r"\b(why|kyu|kyun)\b", text)
            and re.search(r"\b(cheapest|sasta|incomplete|partial)\b", text)
            and not re.search(r"\b(open|kholo|cart|buy|pay)\b", text)
        ):
            return Meaning(intent="market_coverage")
        # An explicit negation must never become a cart or variant command.
        if has_explicit_negation(text):
            return Meaning()
        from shopping_ai.market_dialogue import is_shoe_shopping_request

        if is_shoe_shopping_request(message):
            return Meaning(intent="market_search")
        # Cross-store requests must not fall back to comparing saved products.
        if (
            re.search(r"\b(across|websites|website|stores|sites|amazon|flipkart|ecommerce)\b", text)
            and re.search(r"\b(compare|comparison|search|find|cheapest|sasta|sasti)\b", text)
            and not re.search(
                r"\b(open|kholo|khol)\b",
                text,
            )
        ):
            return Meaning(intent="market_search")
        slots = {}
        for words, category in [
            (("earbuds", "earphones"), "earbuds"),
            (("headphones",), "headphones"),
            (("shoes", "jute"), "shoes"),
            (("laptop",), "laptop"),
            (("phone", "mobile"), "phone"),
        ]:
            if any(re.search(rf"\b{word}\b", text) for word in words):
                if "category" in slots:
                    return Meaning()  # Multiple categories need clarification.
                slots["category"] = category
        if "gym" in text.split():
            slots["use_case"] = "gym"
        colours = [colour for colour, aliases in COLOUR_ALIASES.items() if _words(text, *aliases)]
        if len(colours) == 1:
            slots["colour"] = colours[0]
        # A budget is parsed only with explicit budget/currency language, or when
        # it answers the pending budget question. Never infer it from product specs.
        budget = explicit_budget(message, awaiting)
        if budget is not None:
            slots["budget"] = budget
        is_compare = bool(
            re.search(r"\b(compare|comparison|better|cheaper|cheapest|sasta|sasti)\b", text)
        )
        ordinal_words = {
            "first": 1,
            "pehla": 1,
            "pehle": 1,
            "1st": 1,
            "second": 2,
            "dusra": 2,
            "dusre": 2,
            "2nd": 2,
            "third": 3,
            "teesra": 3,
            "teesre": 3,
            "3rd": 3,
        }
        indices = list(
            dict.fromkeys(
                ordinal_words[m.group()]
                for m in re.finditer(r"\b(?:" + "|".join(ordinal_words) + r")\b", text)
            )
        )
        reference, ordinal, comparison_indices = "selected", None, None
        if len(indices) > 1:
            if (
                not is_compare
                or len(indices) != 2
                or re.search(
                    r"\b(cart|buy|purchase|checkout|pay|open|kholo|khol|select|choose)\b", text
                )
            ):
                return Meaning()
            comparison_indices = tuple(indices)
        elif indices:
            reference, ordinal = "ordinal", indices[0]
        if re.search(r"\b(previous|pichla|pichle)\b", text):
            if indices:
                return Meaning()
            reference = "previous"
        market_question = (
            "market_availability"
            if re.search(r"\b(seller|sellers|vendor)\b", text)
            or (
                re.search(r"\b(stock|availability|available)\b", text)
                and re.search(r"\b(offer|offers|store|stores|website|websites)\b", text)
            )
            else "market_savings"
            if re.search(r"\b(saving|savings|bachat|bachega|bachenge)\b", text)
            else "market_exclusions"
            if re.search(r"\b(excluded|exclude|exclusions|hata)\b", text)
            else "market_costs"
            if re.search(r"\b(shipping|delivery|fees|tax|breakdown)\b", text)
            or re.search(r"\b(offers?|discounts?|coupons?|cashback|deals?)\b|ऑफर|डिस्काउंट|कूपन", text)
            and not re.search(r"\b(open|kholo|cart|buy|pay|select)\b", text)
            else "market_coverage"
            if re.search(r"\b(coverage|incomplete|partial)\b", text)
            else None
        )
        if market_question:
            if comparison_indices or re.search(r"\b(open|kholo|cart|buy|pay|select)\b", text):
                return Meaning()
            intent = market_question
        elif re.search(r"\b(open|kholo|khol)\b", text):
            if comparison_indices or not explicit_open_request(message):
                return Meaning()
            if not (is_compare or reference == "ordinal" or re.search(r"\boffer\b", text)):
                return Meaning()
            intent = "open_offer"
        elif is_compare:
            intent = "compare"
        elif re.search(r"\b(review|reviews|complaints)\b", text):
            intent = "reviews"
        elif _cart_command(text):
            intent = "add_to_cart"
        elif _selection_command(text):
            intent = "select_variant"
        elif re.search(r"\b(price|cost|daam|battery|stock|specs|colour|color|naam|name)\b", text):
            intent = "product_question"
        elif slots:
            intent = "requirements"
        else:
            intent = "unknown"
        if intent in {"add_to_cart", "select_variant"} and (
            re.search(r"\b(price|battery|stock|specs)\b", text)
            and re.search(r"\b(bata|batao|tell|what|kitna|kitni)\b|\?", text)
        ):
            return Meaning()  # Do not silently discard part of a compound goal.
        if intent in {"add_to_cart", "select_variant"} and not explicit_mutation_request(
            message, intent
        ):
            return Meaning()
        return Meaning(
            intent=intent,
            slots=Requirements.model_validate(slots),
            reference=reference,
            ordinal=ordinal,
            comparison_indices=comparison_indices,
        )
