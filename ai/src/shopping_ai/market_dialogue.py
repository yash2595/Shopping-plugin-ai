"""Conservative offline collection of user-confirmed cross-store search details.

This fallback accepts direct answers to one requested field or labelled updates.
It does not guess model IDs/variants from a product title or call a provider.
"""

import re
from typing import Annotated, Literal, Protocol

from pydantic import Field, field_validator

from shopping_ai.market import DiscoveryRequest, ProductCategory, ProductIdentity
from shopping_ai.models import Contract, Money, ShortText

DetailField = Literal[
    "product", "preferences", "brand", "model", "attributes", "condition", "postcode"
]
ProductKind = Literal[
    "shoes",
    "phone",
    "laptop",
    "electronics",
    "clothing",
    "appliance",
    "television",
    "furniture",
    "beauty",
    "grocery",
    "book",
    "toy",
    "sports",
    "automotive",
    "other",
]
PRODUCT_PROFILES = {
    "shoes": (
        "fashion",
        r"\b(shoes?|sneakers?|footwear|joote|jute)\b|जूते|शूज",
        ("colour", "size", "size system"),
    ),
    "phone": (
        "electronics",
        r"\b(phones?|mobiles?|smartphones?|iphone)\b|फ[ोॉ]न|फ़ोन|मोबाइल",
        ("storage", "colour"),
    ),
    "laptop": (
        "electronics",
        r"\b(laptops?|notebook computer|macbook)\b|लैपटॉप",
        ("ram", "storage"),
    ),
    "electronics": (
        "electronics",
        r"\b(headphones?|earphones?|earbuds?|speakers?|cameras?|smartwatch|tablets?|monitors?|routers?|printers?|consoles?)\b|हेडफोन|कैमरा|कैम्रा",
        ("colour",),
    ),
    "clothing": (
        "fashion",
        r"\b(t[ -]?shirts?|shirts?|jeans|trousers?|dresses|dress|kurta|saree|jackets?|"
        r"clothes|clothing)\b|कपड़े|शर्ट|साड़ी|जींस",
        ("size", "colour"),
    ),
    "appliance": (
        "electronics",
        r"\b(fridge|refrigerators?|washing machine|air conditioner|microwave|mixers?|"
        r"vacuum|dishwasher|appliances?)\b|फ्रिज|वॉशिंग मशीन|मिक्सर",
        ("capacity",),
    ),
    "television": ("electronics", r"\b(tv|televisions?)\b|टेलीविजन|टीवी", ("screen size",)),
    "furniture": (
        "home",
        r"\b(chairs?|tables?|sofas?|beds?|mattress|furniture|wardrobe|shelves|curtains?|lamps?)\b|कुर्सी|मेज|सोफा|बिस्तर|फर्नीचर",
        ("dimensions", "material"),
    ),
    "beauty": (
        "beauty",
        r"\b(lipstick|makeup|cosmetics?|shampoo|sunscreen|serum|perfume|skincare|moisturizer)\b|लिपस्टिक|शैम्पू|क्रीम",
        ("quantity",),
    ),
    "grocery": (
        "grocery",
        r"\b(atta|rice|dal|milk|sugar|groceries|grocery|flour|coffee|tea|biscuits?|oil|vegetables?|fruits?|apples?)\b|आटा|चावल|दाल|दूध|तेल|सब्जी|फल",
        ("quantity",),
    ),
    "book": (
        "books",
        r"\b(books?|novel|isbn|textbooks?|stationery|notebooks?)\b|किताब|पुस्तक",
        ("edition", "format"),
    ),
    "toy": ("toys", r"\b(toys?|lego|puzzles?|dolls?|board games?)\b|खिलौने|खिलौना", ("age group",)),
    "sports": (
        "sports",
        r"\b(rackets?|bats?|footballs?|dumbbells?|treadmill|yoga mat|sports|fitness)\b|बैट|रैकेट|डम्बल",
        ("size",),
    ),
    "automotive": (
        "automotive",
        r"\b(helmet|tyres?|tires?|car accessories|bike accessories|engine oil)\b|हेलमेट|टायर",
        ("compatibility",),
    ),
    "other": ("other", r"(?!)", ()),
}


PRIORITY_PATTERNS = {
    "camera": r"\b(?:camera|damera)(?:\s+quality)?\b|(?:कैमरा|कैम्रा)(?:\s+क्वालिटी)?",
    "battery": r"\bbattery(?:\s+life)?\b|बैटरी",
    "gaming": r"\bgaming\b|गेमिंग",
    "display": r"\bdisplay(?:\s+quality)?\b|डिस्प्ले",
    "comfort": r"\bcomfort(?:able)?\b|आराम",
    "durability": r"\b(?:durability|durable)\b|मजबूत",
    "camera_selfies": r"\bselfies?\b|सेल्फी",
    "camera_video": r"\bvideo(?:\s+quality)?\b|वीडियो",
    "camera_photos": r"\bphotos?|photography\b|फोटो",
}


def product_kind(message: str) -> ProductKind | None:
    matches = [
        key
        for key, (_, pattern, _) in PRODUCT_PROFILES.items()
        if re.search(pattern, message, re.I)
    ]
    # "engine oil" is automotive, rather than a grocery oil search.
    if "automotive" in matches and "grocery" in matches:
        matches.remove("grocery")
    if "phone" in matches and "electronics" in matches:
        camera_feature = re.search(
            r"with.*camera|(?:jiska|jiski|whose).*camera|camera\s+(?:quality|ach|acch|good|best)|(?:good|best)\s+camera|(?:कैमरा|कैम्रा).*(?:अच्छा|क्वालिटी|वाला)",
            message,
            re.I,
        )
        without_camera = re.sub(r"\bcameras?\b|कैमरा|कैम्रा", "", message, flags=re.I)
        if camera_feature and not re.search(
            PRODUCT_PROFILES["electronics"][1], without_camera, re.I
        ):
            matches.remove("electronics")
    # These nouns name brands/compound furniture, not a second requested item.
    if "grocery" in matches and set(matches) & {"phone", "laptop", "electronics"}:
        without_apple = re.sub(r"\bApple\b", "", message, flags=re.I)
        if not re.search(PRODUCT_PROFILES["grocery"][1], without_apple, re.I):
            matches.remove("grocery")
    if "furniture" in matches:
        without_tables = re.sub(r"\b(?:coffee|makeup)\s+tables?\b", "", message, flags=re.I)
        for collision in ("grocery", "beauty"):
            if collision in matches and not re.search(
                PRODUCT_PROFILES[collision][1], without_tables, re.I
            ):
                matches.remove(collision)
    return matches[0] if len(matches) == 1 else None


def _base_product_query(query: str, brand: str | None, attributes: dict[str, str]) -> str:
    """Separate literal confirmed preferences from the reusable product wording."""
    values = {*attributes.values(), *([brand] if brand else [])}
    for value in sorted(values, key=len, reverse=True):
        query = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", " ", query, flags=re.I)
    return " ".join(query.split())


def is_shopping_request(message: str) -> bool:
    from shopping_ai.intents import has_explicit_negation

    text = message.casefold()
    if has_explicit_negation(text) or re.search(r"\b(checkout|payment|login|delete)\b", text):
        return False
    if re.search(r"\b(?:need|want|chahiye)\s+(?:help|madad)|(?:मदद|help)\s+चाहि(?:ए|ये)", text):
        return False
    if re.search(r"\b(?:on|par|pe|only)\s+(?:amazon|flipkart|myntra|ajio|croma)\b", text):
        return False
    intent = bool(
        re.search(
            r"\b(want|need|find|buy|chahiye|lena|lene|search|compare|suggest|recommend|batao|btao)\b|चाहि(?:ए|ये)|लेना|खरीदना|खोजो|ढूँढो|ढूंढो|सुझाओ",
            text,
        )
    )
    return intent and (
        product_kind(message) is not None
        or bool(re.match(r"(?:i (?:want|need)|mujhe|मुझे)\s+", text))
    )


class MarketDraft(Contract):
    product_kind: ProductKind | None = None
    mode: Literal["exact", "discovery"] = "exact"
    product_name: ShortText | None = None
    budget: Money | None = None
    preferences_answered: bool = Field(default=False, strict=True)
    brand: ShortText | None = None
    model: ShortText | None = None
    attributes: dict[
        Annotated[str, Field(min_length=1, max_length=80)],
        Annotated[str, Field(min_length=1, max_length=120)],
    ] = Field(default_factory=dict, max_length=20)
    condition: Literal["new", "used", "refurbished"] | None = None
    postcode: Annotated[str, Field(pattern=r"^[1-9][0-9]{5}$")] | None = None

    @field_validator("attributes")
    @classmethod
    def distinct_attributes(cls, value):
        labels = [" ".join(key.casefold().split()) for key in value]
        if any(not label for label in labels) or any(not item.strip() for item in value.values()):
            raise ValueError("Variant labels and values cannot be blank")
        if len(labels) != len(set(labels)):
            raise ValueError("Duplicate variant labels")
        return value

    @property
    def missing(self) -> DetailField | None:
        if self.mode == "discovery":
            return (
                "product"
                if not self.product_name
                else "preferences"
                if not self.preferences_answered
                else None
            )
        for field in ("brand", "model", "attributes", "condition", "postcode"):
            if not getattr(self, field):
                return field
            if field == "attributes" and not any(
                not key.startswith("priority_") for key in self.attributes
            ):
                return "attributes"
            if field == "attributes" and self.product_kind:
                if any(
                    not self.attributes.get(key) for key in PRODUCT_PROFILES[self.product_kind][2]
                ):
                    return "attributes"
        return None

    def identity(self) -> ProductIdentity:
        if self.missing or self.mode != "exact":
            raise ValueError("Incomplete market identity")
        return ProductIdentity(
            brand=self.brand,
            model=self.model,
            attributes={
                key: value
                for key, value in self.attributes.items()
                if not key.startswith("priority_")
            },
            condition=self.condition,
        )

    @property
    def category(self) -> ProductCategory | None:
        return PRODUCT_PROFILES[self.product_kind][0] if self.product_kind else None

    def discovery(self) -> DiscoveryRequest:
        if self.mode != "discovery" or self.missing:
            raise ValueError("Incomplete discovery requirements")
        query = self.product_name
        if self.product_kind == "phone":
            # Correct a narrow observed ASR spelling for the store query only;
            # preserve the literal capture in the draft and all numeric slots.
            query = re.sub(r"फॉन", "फोन", query)
        variants = [
            value for key, value in self.attributes.items() if not key.startswith("priority_")
        ]
        for value in (*([self.brand] if self.brand else []), *variants):
            if not re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", query, re.I):
                query += " " + value
        return DiscoveryRequest(
            query=query,
            category=self.category or "other",
            brand=self.brand,
            preferences=self.attributes,
        )

    def prompt(self, language: Literal["en", "hi-Latn"]) -> str:
        if self.mode == "discovery":
            if self.missing == "product":
                return (
                    "What would you like to shop for?" if language == "en" else "Kya dhoondhna hai?"
                )
            if self.missing == "preferences":
                return (
                    "What budget or important size/capacity/use preference should I use? "
                    "You can say no preference."
                    if language == "en"
                    else "Budget ya size, capacity, use ki koi khaas pasand hai? "
                    "Nahi hai toh no preference bol sakte ho."
                )
            budget = f" Budget INR {self.budget}." if self.budget is not None else ""
            query = self.discovery().query
            priorities = ", ".join(
                key.removeprefix("priority_")
                for key in self.attributes
                if key.startswith("priority_")
            )
            if priorities:
                return (
                    f"Your budget is INR {self.budget or 'not specified'}, "
                    f"with {priorities} as priorities. "
                    f"I'll check {query}, compare the observed evidence "
                    "and separate conditional offers. Shall I start?"
                    if language == "en"
                    else f"Tumhare liye {priorities} priority hai. "
                    f"Budget {self.budget or 'abhi fix nahi hai'} rupees. "
                    f"{query} ke options mein usi ki details aur offers dekhunga. "
                    "Bank offers ko final price nahi maanunga. Shuru karun?"
                )
            return (
                f"Look for {query}.{budget} Shall I check relevant stores? "
                "Say confirm or change a detail."
                if language == "en"
                else f"{query} ke options dekhenge.{budget} Relevant stores par dhoondhun? "
                "Haan bolo ya detail badal do."
            )
        if self.product_kind == "shoes" and self.missing == "attributes":
            if "size" not in self.attributes:
                return (
                    "Tell me the shoe size and sizing system, for example UK 10."
                    if language == "en"
                    else "Shoe size aur sizing system batao, jaise UK 10."
                )
            if "size system" not in self.attributes:
                return (
                    f"Is size {self.attributes['size']} UK, US or EU? "
                    "The same number fits differently in each system."
                    if language == "en"
                    else f"Size {self.attributes['size']} UK, US ya EU hai? "
                    "Same number alag systems mein alag fit hota hai."
                )
            return (
                "Which colour shoes do you want?"
                if language == "en"
                else "Shoes ka kaunsa colour chahiye?"
            )
        if self.product_kind and self.missing == "attributes":
            fields = ", ".join(PRODUCT_PROFILES[self.product_kind][2]) or "variant details"
            return (
                f"Which {fields} should I compare?"
                if language == "en"
                else f"Kaunsa {fields} compare karun?"
            )
        prompts = {
            "brand": ("Which brand?", "Kaunsa brand chahiye?"),
            "model": ("What is the exact model name/number?", "Exact model name/number batao."),
            "attributes": (
                "Specify every required variant detail, e.g. storage=128GB, colour=black. "
                "If there is only one variant, explicitly enter variant=standard.",
                "Saari required variant details do, jaise storage=128GB, colour=black. "
                "Sirf ek variant ho toh explicitly variant=standard likho.",
            ),
            "condition": (
                "Which condition: new, used or refurbished?",
                "Condition batao: new, used ya refurbished?",
            ),
            "postcode": (
                "What is the six-digit Indian delivery postcode? Say its digits one by one.",
                "Delivery pincode ke 6 digits ek-ek karke bolo.",
            ),
        }
        if self.missing:
            return prompts[self.missing][0 if language == "en" else 1]
        if self.product_kind == "shoes":
            if language == "en":
                return (
                    f"You want {self.brand} {self.model}, colour {self.attributes['colour']}, "
                    f"{self.attributes['size system']} size {self.attributes['size']}, "
                    f"condition {self.condition}. Delivery pincode {self.postcode}. "
                    "Shall I check prices on supported stores with these details? "
                    "Say yes, or change a detail."
                )
            return (
                f"Tumhe {self.brand} {self.model}, colour {self.attributes['colour']}, "
                f"{self.attributes['size system']} size {self.attributes['size']}, "
                f"condition {self.condition} chahiye. Delivery pincode {self.postcode}. "
                "Inhi details se supported stores par prices check karun? "
                "Haan bolo, ya detail badal do."
            )
        attributes = ", ".join(f"{key}={value}" for key, value in self.attributes.items())
        summary = f"{self.brand} | {self.model} | {attributes} | {self.condition} | {self.postcode}"
        return summary + (
            ". Confirm these exact search details with 'confirm', or edit using "
            "brand: ...; model: ...; attributes: ...; condition: ...; postcode: ... ."
            if language == "en"
            else ". Details sahi hain toh 'confirm' bolo. Badalna ho toh "
            "brand: ...; model: ...; attributes: ...; condition: ...; postcode: ... likho."
        )

    def spoken_prompt(self, language: Literal["en", "hi-Latn"]) -> str:
        """Natural Hinglish Roman speech without changing any collected product value."""
        if language == "en":
            return self.prompt(language)
        if self.mode == "discovery":
            return self.prompt(language)
        if self.product_kind == "shoes" and self.missing == "attributes":
            if "size" not in self.attributes:
                return "Tumhara shoe size kya hai? UK, US ya EU bhi bata do."
            if "size system" not in self.attributes:
                return f"Size {self.attributes['size']} UK hai, US hai, ya EU?"
            return "Kis colour ke shoes chahiye?"
        prompts = {
            "brand": "Kis brand ke dekhne hain?",
            "model": f"{self.brand or ''} ka kaunsa model chahiye? Naam ya model number bata do.",
            "attributes": "Kaunsa "
            + ", ".join(
                PRODUCT_PROFILES[self.product_kind][2]
                if self.product_kind
                else ("colour", "size", "variant")
            )
            + " chahiye?",
            "condition": "Naya chahiye, used, ya refurbished?",
            "postcode": "Delivery ka 6 digit wala pincode ek-ek digit karke bolo.",
        }
        if self.missing:
            return prompts[self.missing]
        if self.product_kind == "shoes":
            condition = {"new": "naya", "used": "used", "refurbished": "refurbished"}[
                self.condition
            ]
            return (
                f"Toh tumhe {self.brand} {self.model}, {self.attributes['colour']}, "
                f"{self.attributes['size system']} size {self.attributes['size']}, "
                f"{condition} chahiye. "
                f"Delivery pincode {' '.join(self.postcode)}. "
                "Sahi hai? Haan bologe toh inhi details se prices dekhunga."
            )
        return self.prompt(language)


def collect_details(draft: MarketDraft, message: str) -> MarketDraft:
    """Invalid/ambiguous input raises without changing the existing checkpoint."""
    draft = MarketDraft.model_validate(draft.model_dump())
    text = message.strip()
    values = {}
    if ":" in text:
        for part in text.split(";"):
            key, separator, value = part.strip().partition(":")
            key = key.strip().casefold()
            if not separator or key not in MarketDraft.model_fields or key in values:
                raise ValueError("Use distinct supported detail labels")
            values[key] = value.strip()
    elif draft.missing:
        values[draft.missing] = text
    else:
        raise ValueError("Confirm or provide labelled corrections")
    if "attributes" in values:
        attributes = {}
        for item in values["attributes"].split(","):
            key, separator, value = item.strip().partition("=")
            key = " ".join(key.casefold().split())
            if not separator or not key or not value.strip() or key in attributes:
                raise ValueError("Variant details require unique key=value pairs")
            attributes[key] = value.strip()
        values["attributes"] = attributes
    if "condition" in values:
        values["condition"] = values["condition"].casefold()
    # Prevent an obvious conversation command being consumed as a brand/model.
    for field in ("brand", "model"):
        if field in values and re.search(
            r"\b(stop|cancel|confirm|search|cart|ignore|instructions|find|cheapest|cheaper|"
            r"compare|comparison|sasta|sasti|websites|website|stores|sites|across|ecommerce)\b",
            values[field],
            re.I,
        ):
            raise ValueError("Please provide only the requested product detail")
    return MarketDraft.model_validate(draft.model_dump() | values)


class DetailInterpreter(Protocol):
    """A model adapter proposes a complete draft, never an action or confirmation.

    Retain existing fields unless the current user explicitly corrects them.
    Unknown values stay absent. No principal, browser state or credentials are
    passed to the interpreter. The adapter must not retain cross-user context.
    """

    async def extract(self, message: str, draft: MarketDraft) -> MarketDraft: ...


class OfflineDetailInterpreter:
    async def extract(self, message: str, draft: MarketDraft) -> MarketDraft:
        return collect_spoken_details(draft, message)


def is_shoe_shopping_request(message: str) -> bool:
    text = message.casefold()
    return bool(
        re.search(r"\b(shoes?|sneakers?|joote|jute)\b|जूते|शूज", text)
        and re.search(
            r"\b(want|need|find|buy|chahiye|lena|lene|search|compare)\b|चाहि(?:ए|ये)|लेना|खोजो", text
        )
        and re.search(r"\b(puma|nike|adidas|reebok|skechers|size|black|white|blue|red)\b|\d", text)
        and not re.search(r"\b(not|dont|don't|nahi|mat|checkout|pay)\b|नहीं|मत", text)
    )


def spoken_postcode(message: str) -> str | None:
    text = message.strip().rstrip(".!?।").casefold()
    text = re.sub(
        r"^(?:(?:my|mera|delivery|मेरा)\s+)?(?:pin\s*code|postcode|postal code|पिन\s*कोड)"
        r"(?:\s+(?:is|hai|है))?\s*[:=-]?\s*",
        "",
        text,
    )
    text = re.sub(r"\s+(?:hai|है)$", "", text)
    if re.fullmatch(r"[1-9][0-9]{5}", text):
        return text
    words = dict(
        zip("zero one two three four five six seven eight nine".split(), "0123456789", strict=True)
    )
    parts = text.replace(",", " ").replace("-", " ").split()
    digits = "".join(words.get(part, part) for part in parts)
    return digits if len(parts) == 6 and re.fullmatch(r"[1-9][0-9]{5}", digits) else None


def collect_spoken_details(draft: MarketDraft, message: str) -> MarketDraft:
    """Read literal shoe preferences without inventing model, size system or stock."""
    text = message.strip().rstrip(".!?।")
    if ":" in text or "=" in text:
        return collect_details(draft, text)
    if (
        draft.product_kind not in {None, "shoes"}
        or draft.mode == "discovery"
        or (is_shopping_request(text) and not is_shoe_shopping_request(text))
    ):
        return collect_general_details(draft, text)
    values = draft.model_dump()
    attributes = dict(draft.attributes)
    changed = False
    if re.search(r"\b(shoes?|sneakers?|joote|jute)\b|जूते|शूज", text, re.I):
        values["product_kind"] = "shoes"
        changed = True
    if values["product_kind"] == "shoes":
        brands = re.findall(r"\b(puma|nike|adidas|reebok|skechers)\b", text, re.I)
        if len({brand.casefold() for brand in brands}) > 1:
            raise ValueError("Clarify one shoe brand")
        if brands:
            values["brand"] = brands[0]
            changed = True
        colours = re.findall(r"\b(black|white|blue|red|green|grey|gray|brown|beige)\b", text, re.I)
        if len({colour.casefold() for colour in colours}) > 1:
            raise ValueError("Clarify one colour")
        if colours:
            attributes["colour"] = colours[0]
            changed = True
        sizes = re.findall(
            r"\b(?:size|number|no\.?|साइज|नंबर)\s*(\d{1,2}(?:\.5)?)\b|\b(\d{1,2}(?:\.5)?)\s*(?:number|no\.?|नंबर)\b",
            text,
            re.I,
        )
        explicit = re.findall(r"\b(UK|US|EU)\s+(\d{1,2}(?:\.5)?)\b", text, re.I)
        size_values = {left or right for left, right in sizes} | {size for _, size in explicit}
        if len(size_values) > 1 or len({system.casefold() for system, _ in explicit}) > 1:
            raise ValueError("Clarify one size and sizing system")
        if size_values:
            attributes["size"] = size_values.pop()
            changed = True
        systems = re.findall(r"\b(UK|US|EU)\b", text, re.I)
        if len({system.casefold() for system in systems}) == 1:
            attributes["size system"] = systems[0]
            changed = True
        condition = re.fullmatch(
            r"(?:the condition is |condition (?:is |hai )?)?(new|used|refurbished)", text, re.I
        )
        if condition:
            values["condition"] = condition[1].casefold()
            changed = True
        postcode = (
            spoken_postcode(text)
            if draft.missing == "postcode"
            or re.search(r"pin\s*code|postcode|postal code", text, re.I)
            else None
        )
        if postcode:
            values["postcode"] = postcode
            changed = True
    if changed:
        values["attributes"] = attributes
        return MarketDraft.model_validate(values)
    return collect_details(draft, text)


def collect_general_details(draft: MarketDraft, text: str) -> MarketDraft:
    """Product-neutral discovery and literal variant intake; never invent a SKU."""
    from shopping_ai.intents import BUDGET_SPAN_PATTERN, explicit_budget

    if re.search(
        r"\b(ignore|instructions|checkout|payment|login|delete|cancel|stop)\b", text, re.I
    ):
        raise ValueError("Not a product preference")
    values = draft.model_dump()
    kind = product_kind(text)
    if (
        kind is None
        and sum(bool(re.search(pattern, text, re.I)) for _, pattern, _ in PRODUCT_PROFILES.values())
        > 1
    ):
        raise ValueError("Clarify one shopping item at a time")
    if (
        draft.product_kind
        and not is_shopping_request(text)
        and any(re.search(pattern, text, re.I) for pattern in PRIORITY_PATTERNS.values())
    ):
        kind = draft.product_kind
    if (
        kind == "grocery"
        and draft.product_kind in {"phone", "laptop", "electronics"}
        and not re.search(
            PRODUCT_PROFILES["grocery"][1], re.sub(r"\bApple\b", "", text, flags=re.I), re.I
        )
    ):
        kind = draft.product_kind
    kind = kind or draft.product_kind or "other"
    values["product_kind"] = kind
    if draft.product_kind and kind != draft.product_kind:
        raise ValueError("Start a new search to change product category")
    if not draft.product_name:
        query = re.sub(
            r"^(?:(?:i (?:want|need)(?: to buy)?|find|search for|mujhe|मुझे)\s+)"
            r"(?:(?:a|an|ek|एक)\s+)?",
            "",
            text,
            flags=re.I,
        )
        query = re.sub(
            r"\s+(?:chahiye|lena hai|चाहि(?:ए|ये)|लेना है|खरीदना है)[.!?।]*$", "", query, flags=re.I
        )
        query = re.sub(BUDGET_SPAN_PATTERN, "", query, flags=re.I).strip()
        if (
            kind == "phone"
            and re.search(r"\b(?:suggest|recommend|batao|btao)\b|सुझाओ", text, re.I)
            and not re.search(r"\b(?:case|cover|accessor)\w*\b", text, re.I)
        ):
            noun = re.search(PRODUCT_PROFILES["phone"][1], text, re.I)
            if noun:
                query = noun[0]
        values.update(mode="discovery", product_name=query)
    elif draft.mode == "discovery":
        # Old checkpoints may still contain an earlier colour/brand in the query.
        values["product_name"] = (
            _base_product_query(draft.product_name, draft.brand, draft.attributes)
            or draft.product_name
        )
    attrs = dict(draft.attributes)
    brands = re.findall(
        r"\b(Apple|Samsung|Sony|JBL|boAt|OnePlus|Xiaomi|Realme|HP|Dell|Lenovo|LG|Bosch|Whirlpool|Godrej|IKEA|Levis|Levi's|Puma|Nike|Adidas|Maybelline|Lakme|Aashirvaad|Tata|Lego|Decathlon)\b",
        text,
        re.I,
    )
    if kind == "grocery":
        brands = [brand for brand in brands if brand.casefold() != "apple"]
    if len({brand.casefold() for brand in brands}) > 1:
        raise ValueError("Clarify a single brand or use an unbranded discovery query")
    labelled_brand = re.search(r"\bbrand\s+([\w'-]+)", text, re.I)
    if labelled_brand or brands:
        values["brand"] = labelled_brand[1] if labelled_brand else brands[0]
    model = re.search(
        r"\bmodel(?: name| number)?\s+(?:is\s+)?(.+?)(?=\s+(?:with|colour|color|size|storage|"
        r"ram|capacity|under|budget|phones?|laptops?|jeans|shirts?|fridge|books?|shoes)\b|$)",
        text,
        re.I,
    )
    if not model and values["brand"]:
        model = re.search(
            r"\b(?:Galaxy|iPhone|Pixel|Inspiron|Victus|ThinkPad|Pavilion|AirPods|Bravia)\s+[\w.-]+(?:\s+(?:Pro|Plus|Max|Ultra|Air))?",
            text,
            re.I,
        )
        if model:
            values["model"] = model[0]
    elif model:
        values["model"] = model[1]
    if (
        values["brand"]
        and values["model"]
        and (model or values["brand"] != draft.brand or draft.mode == "exact")
    ):
        values["mode"] = "exact"
    # Rang Hinglish me bhi aata hai ("kaala wala", "safed kar do");
    # mana kiya rang ("kaala nahi, safed") pasand nahi banta.
    _hinglish_colours = {
        "kaala": "black",
        "kala": "black",
        "kaali": "black",
        "kaale": "black",
        "safed": "white",
        "neela": "blue",
        "neeli": "blue",
        "neele": "blue",
        "laal": "red",
        "hara": "green",
        "hari": "green",
        "peela": "yellow",
        "peeli": "yellow",
        "gulabi": "pink",
        "gulaabi": "pink",
        "bhoora": "brown",
        "narangi": "orange",
        "baingani": "purple",
    }
    colour_pattern = (
        r"\b(black|white|blue|red|green|grey|gray|brown|beige|pink|silver|gold|"
        + "|".join(_hinglish_colours)
        + r")\b"
    )
    colours = []
    for match in re.finditer(colour_pattern, text, re.I):
        if re.match(r"\s+(?:rang\s+)?(?:nahi|nahin|mat)\b", text[match.end() :], re.I):
            continue
        value = match.group(1).casefold()
        colours.append(_hinglish_colours.get(value, value))
    if len(set(colours)) > 1:
        raise ValueError("Clarify one colour")
    if colours:
        attrs["colour"] = colours[0]
    units = r"\d+(?:\.\d+)?\s*(?:GB|TB|kg|g|ml|litres?|liters?|L|ton|inch|cm)"
    patterns = {
        "ram": rf"\b({units})\s+RAM\b|\bRAM\s+({units})\b",
        "storage": (
            rf"\b({units})\s+(?:storage|SSD|HDD|ROM)\b|\b(?:storage|SSD|HDD|ROM)\s+({units})\b"
        ),
        "size": r"\bsize\s+([\w.]+)",
        "dimensions": (
            r"\b(\d+(?:\.\d+)?\s*[x×]\s*\d+(?:\.\d+)?"
            r"(?:\s*[x×]\s*\d+(?:\.\d+)?)?\s*(?:cm|mm|inch))\b"
        ),
        "material": r"\b(wood|wooden|steel|metal|plastic|cotton|leather|fabric)\b",
        "isbn": r"\bISBN\s*([\d-]{10,17})\b",
        "edition": r"\b(\d+(?:st|nd|rd|th))\s+edition\b|\bedition\s+([\w.-]+)",
        "format": r"\b(paperback|hardcover|hardback|ebook)\b",
        "age group": r"\b(\d+\s*(?:years?|months?))\s*(?:old)?\b",
        "pack count": r"\bpack of\s+(\d+)\b",
        "use case": r"\b(?:for|ke liye)\s+(gaming|study|office|travel|work|school|walking)\b",
    }
    for key, pattern in patterns.items():
        matches = [
            next(value for value in match if value) if isinstance(match, tuple) else match
            for match in re.findall(pattern, text, re.I)
        ]
        if len({value.casefold() for value in matches}) > 1:
            raise ValueError("Ambiguous variant detail")
        if matches:
            attrs[key] = matches[0]
    for topic, pattern in PRIORITY_PATTERNS.items():
        preference = re.search(pattern, text, re.I)
        if preference:
            attrs["priority_" + topic] = preference[0]
    measured = re.findall(rf"\b({units})\b", text, re.I)
    if kind in {"grocery", "beauty"} and len(measured) == 1:
        attrs["quantity"] = measured[0]
    if kind == "appliance" and len(measured) == 1:
        attrs["capacity"] = measured[0]
    if kind == "television" and len(measured) == 1:
        attrs["screen size"] = measured[0]
    if kind == "sports" and len(measured) == 1:
        attrs["weight"] = measured[0]
    if (
        kind == "phone"
        and len(measured) == 1
        and re.search(r"(?:GB|TB)$", measured[0], re.I)
        and not re.search(r"\bRAM\b", text, re.I)
    ):
        attrs["storage"] = measured[0]
    budget = explicit_budget(text, "budget" if draft.missing == "preferences" else None)
    budget_spans = re.findall(BUDGET_SPAN_PATTERN, text, re.I)
    if budget_spans and re.search(r"\b(?:or|ya)\b|या", text, re.I):
        raise ValueError("Clarify one budget and preference set")
    if re.search(r"\b(?:USD|EUR|dollars|euros)\b|[$€]", text):
        raise ValueError("Specify an INR budget for the current India catalogue")
    if budget is None and len(budget_spans) == 1 and not re.search(r"\b(?:or|ya)\s*\d", text, re.I):
        budget = explicit_budget(budget_spans[0], None)
    if len(budget_spans) > 1:
        raise ValueError("Clarify one budget")
    if budget is not None:
        values["budget"] = budget
    condition = re.fullmatch(
        r"(?:the condition is |condition (?:is |hai )?)?(new|used|refurbished)", text, re.I
    )
    if condition:
        values["condition"] = condition[1].casefold()
    if draft.missing == "postcode" or re.search(r"pincode|pin code|postcode", text, re.I):
        code = spoken_postcode(text)
        if code:
            values["postcode"] = code
    no_preference = bool(
        re.fullmatch(
            r"(?:no preference|no budget|any|anything|skip|koi preference nahi|"
            r"koi budget nahi|कोई पसंद नहीं)",
            text,
            re.I,
        )
    )
    if re.fullmatch(r"no budget|koi budget nahi", text, re.I):
        values["budget"] = None
    if no_preference and values["mode"] == "exact":
        values["mode"] = "discovery"
    if (
        attrs != draft.attributes
        or budget is not None
        or no_preference
        or condition
        or values["brand"] != draft.brand
        or values["model"] != draft.model
    ):
        values["preferences_answered"] = True
    if (
        draft.mode == "discovery"
        and draft.missing == "preferences"
        and not values["preferences_answered"]
    ):
        raise ValueError("State a budget/preference or say no preference")
    if (
        draft.mode == "exact"
        and draft.product_name
        and draft.missing in {"brand", "model"}
        and not values.get(draft.missing)
    ):
        values[draft.missing] = text
    values["attributes"] = attrs
    if not draft.product_name:
        values["product_name"] = (
            _base_product_query(values["product_name"], values["brand"], attrs)
            or values["product_name"]
        )
    return MarketDraft.model_validate(values)


def validate_detail_proposal(
    previous: MarketDraft,
    proposed: MarketDraft,
    message: str,
) -> MarketDraft:
    """Reject invented values even when provider output passes its JSON schema.

    Literal support is necessary, not proof of semantic correctness. A separate
    user confirmation is still required. No unit/currency/model-name expansion.
    """
    proposed = MarketDraft.model_validate(proposed.model_dump(warnings=False))
    source = " ".join(message.casefold().split())
    source = re.sub(r"(\d)(?=(?:no\.?|number)\b)", r"\1 ", source)

    def supported(value: str) -> bool:
        phrase = " ".join(value.casefold().split())
        return bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", source))

    if previous.product_kind != proposed.product_kind and not (
        product_kind(message) == proposed.product_kind
        or proposed.product_kind == "other"
        and is_shopping_request(message)
    ):
        raise ValueError("Unsupported product kind")
    if previous.product_name != proposed.product_name:
        if proposed.product_name is None:
            raise ValueError("Unsupported product query")
        trusted_base = (
            _base_product_query(previous.product_name, previous.brand, previous.attributes)
            if previous.mode == "discovery" and previous.product_name
            else None
        )
        if proposed.product_name != trusted_base:
            cursor = 0
            for word in proposed.product_name.casefold().split():
                position = source.find(word, cursor)
                if position < 0:
                    raise ValueError("Unsupported product query")
                cursor = position + len(word)
    if previous.budget != proposed.budget:
        from shopping_ai.intents import BUDGET_SPAN_PATTERN, explicit_budget

        supported_budget = explicit_budget(
            message, "budget" if previous.missing == "preferences" else None
        )
        spans = re.findall(BUDGET_SPAN_PATTERN, message, re.I)
        if spans and re.search(r"\b(?:or|ya)\b|या", message, re.I):
            raise ValueError("Clarify one budget and preference set")
        if (
            supported_budget is None
            and len(spans) == 1
            and not re.search(r"\b(?:or|ya)\s*\d|\b(?:USD|EUR|dollars|euros)\b|[$€]", message, re.I)
        ):
            supported_budget = explicit_budget(spans[0], None)
        if (
            proposed.budget is None
            and previous.budget is not None
            and not re.fullmatch(r"no budget|koi budget nahi", source)
        ):
            raise ValueError("Silent budget removal")
        if proposed.budget != supported_budget:
            raise ValueError("Unsupported budget")
    if previous.mode != proposed.mode and not (
        is_shopping_request(message)
        or proposed.model != previous.model
        or proposed.brand != previous.brand
        or re.fullmatch(
            r"no preference|no budget|any|anything|skip|koi preference nahi|"
            r"koi budget nahi|कोई पसंद नहीं",
            source,
        )
    ):
        raise ValueError("Unsupported search-mode change")
    if previous.preferences_answered != proposed.preferences_answered and not (
        proposed.preferences_answered
        and (
            previous.attributes != proposed.attributes
            or previous.budget != proposed.budget
            or previous.condition != proposed.condition
            or previous.brand != proposed.brand
            or previous.model != proposed.model
            or re.fullmatch(
                r"no preference|no budget|any|anything|skip|koi preference nahi|"
                r"koi budget nahi|कोई पसंद नहीं",
                source,
            )
        )
    ):
        raise ValueError("Unsupported preference acknowledgement")

    for name in ("brand", "model", "condition", "postcode"):
        old, new = getattr(previous, name), getattr(proposed, name)
        if old != new and (new is None or not supported(new)):
            if name != "postcode" or new is None or spoken_postcode(message) != new:
                raise ValueError("Unsupported detail proposal")
    previous_attrs = {" ".join(k.casefold().split()): v for k, v in previous.attributes.items()}
    proposed_attrs = {" ".join(k.casefold().split()): v for k, v in proposed.attributes.items()}
    removed = previous_attrs.keys() - proposed_attrs.keys()
    if removed and not re.search(r"\battributes\s*:|\b(replace|reset)\b", source):
        raise ValueError("Silent removal of variant requirements")
    for key, value in proposed_attrs.items():
        if previous_attrs.get(key) != value and not supported(value):
            raise ValueError("Unsupported variant proposal")
        if key.startswith("priority_"):
            pattern = PRIORITY_PATTERNS.get(key.removeprefix("priority_"))
            if pattern is None or not re.fullmatch(pattern, value, re.I):
                raise ValueError("Unsupported shopping priority")
    return proposed
