"""Cross-store search checkpoints and evidence ranking; never operates a browser.

The authenticated caller supplies supported stores, persists state with CAS, and
executes each search in the user's visible browser. Store content is data only.
"""

import re
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from urllib.parse import quote, urlencode, urlsplit

from pydantic import AwareDatetime, Field, StrictBool, field_validator, model_validator

from shopping_ai.config import AIConfig
from shopping_ai.models import Contract, Identifier, Money, ShortText

Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
ProductCategory = Literal[
    "fashion",
    "electronics",
    "home",
    "beauty",
    "grocery",
    "books",
    "sports",
    "toys",
    "automotive",
    "other",
]


def _normal(value: str) -> str:
    return " ".join(value.casefold().split())


class ProductIdentity(Contract):
    brand: ShortText
    model: ShortText
    # Include every relevant distinction: storage, RAM, colour, size, pack count,
    # region, etc. Caller must clarify missing required distinctions before search.
    attributes: dict[ShortText, ShortText] = Field(min_length=1, max_length=20)
    condition: Literal["new", "used", "refurbished"] = "new"

    @field_validator("attributes")
    @classmethod
    def unique_labels(cls, value):
        labels = [_normal(key) for key in value]
        if len(set(labels)) != len(labels):
            raise ValueError("Ambiguous identity attributes")
        return value

    def matches(self, other: "ProductIdentity") -> bool:
        return (
            _normal(self.brand) == _normal(other.brand)
            and _normal(self.model) == _normal(other.model)
            and self.condition == other.condition
            and {_normal(k): _normal(v) for k, v in self.attributes.items()}
            == {_normal(k): _normal(v) for k, v in other.attributes.items()}
        )


class Store(Contract):
    store_id: Identifier
    # Trusted adapter configuration, not LLM/source-provided navigation URLs.
    origin: Annotated[str, Field(max_length=200)]
    search_path: Annotated[str, Field(max_length=200, pattern=r"^/[^?#]*$")]
    query_parameter: Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,39}$")]
    categories: tuple[ProductCategory, ...] = ()
    brands: tuple[ShortText, ...] = Field(default=(), max_length=20)
    search_mode: Literal["query", "slug"] = "query"

    @field_validator("origin")
    @classmethod
    def valid_origin(cls, value):
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Store requires a plain HTTPS origin")
        return value.rstrip("/")


class DiscoveryRequest(Contract):
    query: ShortText
    category: ProductCategory = "other"
    brand: ShortText | None = None
    preferences: dict[ShortText, ShortText] = Field(default_factory=dict, max_length=20)


def relevant_stores(
    identity: ProductIdentity | None,
    stores: tuple[Store, ...],
    discovery: DiscoveryRequest | None = None,
    category: ProductCategory | None = None,
) -> tuple[Store, ...]:
    """Trusted catalogue selection; model/page text cannot invent stores or URLs."""
    brand = _normal(identity.brand if identity else discovery.brand or "")
    attributes = {_normal(key) for key in identity.attributes} if identity else set()
    fashion = {"puma", "nike", "adidas", "reebok", "skechers", "asics", "crocs", "bata"}
    electronics = {
        "apple",
        "samsung",
        "sony",
        "jbl",
        "boat",
        "oneplus",
        "xiaomi",
        "realme",
        "hp",
        "dell",
        "lenovo",
        "lg",
    }
    beauty = {"lakme", "loreal", "l'oreal", "maybelline", "nykaa", "plum"}
    category = (
        category
        or (discovery.category if discovery else None)
        or (
            "fashion"
            if brand in fashion or "size system" in attributes
            else "electronics"
            if brand in electronics or attributes & {"ram", "storage", "processor"}
            else "beauty"
            if brand in beauty
            else "home"
            if brand in {"ikea", "godrej", "nilkamal", "urban ladder"}
            else None
        )
    )
    return tuple(
        store
        for store in stores
        if (
            not store.brands
            or not brand
            and discovery is not None
            or brand in {_normal(value) for value in store.brands}
        )
        and (not store.categories or category is None or category in store.categories)
    )


def india_store_catalogue() -> tuple[Store, ...]:
    """Curated public search entry points, extendable through trusted server config.

    Inclusion is search coverage, not certification of any live retailer layout.
    """
    rows = (
        ("amazon_in", "https://www.amazon.in", "/s", "k", (), (), "query"),
        ("flipkart", "https://www.flipkart.com", "/search", "q", (), (), "query"),
        ("myntra", "https://www.myntra.com", "/", "rawQuery", ("fashion",), (), "slug"),
        ("ajio", "https://www.ajio.com", "/search/", "text", ("fashion",), (), "query"),
        (
            "nykaa_fashion",
            "https://www.nykaafashion.com",
            "/catalogsearch/result/",
            "q",
            ("fashion", "home"),
            (),
            "query",
        ),
        ("tatacliq", "https://www.tatacliq.com", "/search/", "text", ("fashion",), (), "query"),
        (
            "puma_official",
            "https://in.puma.com",
            "/in/en/search",
            "q",
            ("fashion",),
            ("puma",),
            "query",
        ),
        ("nike_official", "https://www.nike.com", "/in/w", "q", ("fashion",), ("nike",), "query"),
        (
            "adidas_official",
            "https://www.adidas.co.in",
            "/search",
            "q",
            ("fashion",),
            ("adidas",),
            "query",
        ),
        ("croma", "https://www.croma.com", "/searchB", "text", ("electronics",), (), "query"),
        (
            "reliance_digital",
            "https://www.reliancedigital.in",
            "/search",
            "q",
            ("electronics",),
            (),
            "query",
        ),
        ("nykaa", "https://www.nykaa.com", "/search/result/", "q", ("beauty",), (), "query"),
        ("ikea", "https://www.ikea.com", "/in/en/search/", "q", ("home",), ("ikea",), "query"),
        ("bigbasket", "https://www.bigbasket.com", "/ps/", "q", ("grocery",), (), "query"),
        ("crossword", "https://www.crossword.in", "/search", "q", ("books",), (), "query"),
        (
            "pepperfry",
            "https://www.pepperfry.com",
            "/site_product/search",
            "q",
            ("home",),
            (),
            "query",
        ),
        (
            "urban_ladder",
            "https://www.urbanladder.com",
            "/products",
            "q",
            ("home",),
            (),
            "query",
        ),
        ("hamleys", "https://hamleys.in", "/products", "q", ("toys",), (), "query"),
        (
            "decathlon",
            "https://www.decathlon.in",
            "/search",
            "query",
            ("sports", "fashion"),
            ("decathlon", "domyos", "kiprun", "artengo"),
            "query",
        ),
    )
    return tuple(
        Store(
            store_id=name,
            origin=origin,
            search_path=path,
            query_parameter=query,
            categories=categories,
            brands=brands,
            search_mode=mode,
        )
        for name, origin, path, query, categories, brands, mode in rows
    )


class SearchTask(Contract):
    deadline_at: AwareDatetime
    task_id: Identifier
    store: Store
    url: Annotated[str, Field(max_length=3000)]
    visible: Literal[True] = True


class Offer(Contract):
    offer_id: Identifier
    snapshot_id: Identifier
    identity: ProductIdentity
    url: Annotated[str, Field(max_length=3000)]
    seller: ShortText
    observed_at: AwareDatetime
    in_stock: StrictBool | None = None
    price: Money
    currency: Currency
    # Zero means observed free/included. None means unobserved, never zero.
    shipping: Money | None = None
    extra_tax_and_fees: Money | None = None
    conditional_discount_note: ShortText | None = None

    @property
    def total(self) -> Decimal | None:
        if self.shipping is None or self.extra_tax_and_fees is None:
            return None
        return self.price + self.shipping + self.extra_tax_and_fees


class ListingDetails(Contract):
    """Bounded facts actually read from this public product document."""

    document_id: Identifier
    specs: dict[
        Annotated[str, Field(min_length=1, max_length=80)],
        Annotated[str, Field(min_length=1, max_length=240)],
    ] = Field(default_factory=dict, max_length=20)
    review_snippets: tuple[Annotated[str, Field(min_length=1, max_length=360)], ...] = Field(
        default=(), max_length=3
    )
    offer_terms: tuple[ShortText, ...] = Field(default=(), max_length=4)
    list_price: Money | None = None
    in_stock: StrictBool | None = None

    @field_validator("specs")
    @classmethod
    def distinct_specs(cls, value):
        keys = [_normal(key) for key in value]
        if len(keys) != len(set(keys)) or any(
            not key or key in {"__proto__", "constructor", "prototype"} for key in keys
        ):
            raise ValueError("Ambiguous product facts")
        return value


class Listing(Contract):
    """Observed item price, never proof of the requested variant or final cost."""

    url: Annotated[str, Field(max_length=3000)]
    title: ShortText
    price: Money
    currency: Currency
    observed_at: AwareDatetime
    # Page JSON-LD aggregateRating se hi; na mile to None, invent nahi.
    rating: Annotated[Decimal, Field(gt=0, le=5)] | None = None
    rating_count: Annotated[int, Field(ge=0, le=100_000_000)] | None = None
    details: ListingDetails | None = None


class StoreListing(Contract):
    store_id: Identifier
    listing: Listing
    verification: Literal["identity_unverified"] = "identity_unverified"


class PersonalPick(Contract):
    option_number: Annotated[int, Field(ge=1, le=96)]
    source: StoreListing
    priority_evidence: tuple[ShortText, ...] = Field(max_length=6)
    tradeoffs: tuple[ShortText, ...] = Field(max_length=5)
    advertised_saving: Money | None = None
    assessment: Literal["captured_priority_match_not_quality_certification"] = (
        "captured_priority_match_not_quality_certification"
    )

    @model_validator(mode="after")
    def grounded_pick(self):
        details = self.source.listing.details
        if details is None:
            raise ValueError("A personal pick needs captured product facts")
        allowed = {f"{key}: {value}" for key, value in details.specs.items()} | {
            f"Review sample: {value}" for value in details.review_snippets
        }
        if any(value not in allowed for value in self.priority_evidence):
            raise ValueError("Personal reasons must quote captured evidence")
        if self.advertised_saving is not None and (
            details.list_price is None
            or details.list_price - self.source.listing.price != self.advertised_saving
            or self.advertised_saving <= 0
        ):
            raise ValueError(
                "Advertised saving requires the observed list/current price difference"
            )
        return self


class SearchReceipt(Contract):
    search_id: Identifier
    owner_id: Identifier
    session_id: Identifier
    task_id: Identifier
    delivery_context: ShortText
    status: Literal["complete", "failed", "blocked", "timed_out"]
    offers: tuple[Offer, ...] = Field(default_factory=tuple, max_length=20)
    listings: tuple[Listing, ...] = Field(default_factory=tuple, max_length=3)

    @model_validator(mode="after")
    def coherent(self):
        if self.status != "complete" and self.offers:
            raise ValueError("Failed searches cannot supply offers")
        if self.status not in {"complete", "blocked"} and self.listings:
            raise ValueError("Unread pages cannot supply listings")
        return self


class MarketSearch(Contract):
    search_id: Identifier
    owner_id: Identifier
    session_id: Identifier
    version: Annotated[int, Field(strict=True, ge=0)] = 0
    identity: ProductIdentity | None
    discovery: DiscoveryRequest | None = None
    category: ProductCategory | None = None
    currency: Currency
    max_total: Money | None = None
    delivery_context: ShortText  # e.g. delivery postcode; no full address needed
    created_at: AwareDatetime
    deadline_at: AwareDatetime
    tasks: tuple[SearchTask, ...] = Field(min_length=2, max_length=32)
    receipts: tuple[SearchReceipt, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def coherent_checkpoint(self):
        if (self.identity is None) == (self.discovery is None):
            raise ValueError("Choose exact identity or discovery requirements")
        if not 1 <= (self.deadline_at - self.created_at).total_seconds() <= 600:
            raise ValueError("Search deadline must be 1-600 seconds after creation")
        if any(task.deadline_at != self.deadline_at for task in self.tasks):
            raise ValueError("Task deadline must match its search checkpoint")
        tasks = {task.task_id: task for task in self.tasks}
        if len(tasks) != len(self.tasks):
            raise ValueError("Duplicate search tasks")
        if len({task.store.store_id for task in self.tasks}) != len(self.tasks):
            raise ValueError("Duplicate search stores")
        if len({task.store.origin for task in self.tasks}) != len(self.tasks):
            raise ValueError("Duplicate store origins")
        seen, offer_ids, snapshot_ids = set(), set(), set()
        for receipt in self.receipts:
            if receipt.task_id not in tasks or receipt.task_id in seen:
                raise ValueError("Invalid or duplicate checkpoint receipt")
            if (
                receipt.search_id,
                receipt.owner_id,
                receipt.session_id,
                receipt.delivery_context,
            ) != (
                self.search_id,
                self.owner_id,
                self.session_id,
                self.delivery_context,
            ):
                raise ValueError("Checkpoint receipt belongs to another search")
            seen.add(receipt.task_id)
            origin = urlsplit(tasks[receipt.task_id].store.origin)
            for listing in receipt.listings:
                url = urlsplit(listing.url)
                if (url.scheme, url.netloc) != (origin.scheme, origin.netloc) or url.fragment:
                    raise ValueError("Checkpoint listing origin mismatch")
            for offer in receipt.offers:
                url = urlsplit(offer.url)
                if (url.scheme, url.netloc) != (origin.scheme, origin.netloc) or url.fragment:
                    raise ValueError("Checkpoint offer origin mismatch")
                if offer.offer_id in offer_ids or offer.snapshot_id in snapshot_ids:
                    raise ValueError("Duplicate checkpoint offer evidence")
                offer_ids.add(offer.offer_id)
                snapshot_ids.add(offer.snapshot_id)
        return self


class RankedOffer(Contract):
    store_id: Identifier
    offer: Offer
    total: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]

    @model_validator(mode="after")
    def observed_total(self):
        if self.offer.total is None or self.total != self.offer.total:
            raise ValueError("Ranked total must equal observed price plus costs")
        return self


ExclusionReason = Literal[
    "identity_not_selected",
    "identity_mismatch",
    "currency_mismatch",
    "out_of_stock",
    "stock_unknown",
    "future_observation",
    "predates_search",
    "stale_observation",
    "unknown_total_cost",
    "over_budget",
]


class OfferExclusion(Contract):
    store_id: Identifier
    offer_id: Identifier
    reasons: tuple[ExclusionReason, ...] = Field(min_length=1, max_length=9)


class ObservedOffer(Contract):
    store_id: Identifier
    offer: Offer
    identity_match: bool
    reasons: tuple[ExclusionReason, ...] = ()


class StoreCoverage(Contract):
    store_id: Identifier
    url: str
    status: Literal["pending", "complete", "blocked", "failed", "timed_out"]
    observed_offer_count: int = Field(ge=0, le=20)
    unverified_listing_count: int = Field(default=0, ge=0, le=3)


class MarketResult(Contract):
    discovery: DiscoveryRequest | None = None
    recommendations: tuple[PersonalPick, ...] = Field(default=(), max_length=3)
    preference_summary: str | None = None
    unverified_listings: tuple[StoreListing, ...] = Field(default=(), max_length=96)
    requested_identity: ProductIdentity | None = None
    observed_offers: tuple[ObservedOffer, ...] = Field(default=(), max_length=640)
    store_coverage: tuple[StoreCoverage, ...] = Field(default=(), max_length=32)
    max_total: Money | None = None
    search_id: Identifier
    status: Literal["searching", "complete", "partial"]
    ranked: tuple[RankedOffer, ...]
    excluded_offer_ids: tuple[Identifier, ...]
    exclusions: tuple[OfferExclusion, ...] = Field(default_factory=tuple, max_length=640)
    unresolved_store_ids: tuple[Identifier, ...]
    # All tied cheapest offers; empty while unfinished or any possible competitor
    # has unobserved costs. Never a global internet-wide cheapest claim.
    cheapest_offer_ids: tuple[Identifier, ...]
    message: str
    speech_text: str

    @model_validator(mode="after")
    def evidence_partition(self):
        if self.discovery and (self.ranked or self.cheapest_offer_ids):
            raise ValueError("Discovery cannot certify an exact cheapest offer")
        for pick in self.recommendations:
            if (
                pick.option_number > len(self.unverified_listings)
                or self.unverified_listings[pick.option_number - 1] != pick.source
            ):
                raise ValueError("Personal pick must reference a displayed observed option")
            if self.max_total is not None and pick.source.listing.price > self.max_total:
                raise ValueError("Personal pick exceeds the requested item budget")
        if self.max_total is not None and any(item.total > self.max_total for item in self.ranked):
            raise ValueError("Ranked offers cannot exceed the observed total budget")
        rejected = tuple(item.offer_id for item in self.exclusions)
        ranked_ids = [item.offer.offer_id for item in self.ranked]
        if rejected != self.excluded_offer_ids or len(set(rejected)) != len(rejected):
            raise ValueError("Excluded offer IDs must match their reasons")
        if len(set(ranked_ids)) != len(ranked_ids) or set(ranked_ids) & set(rejected):
            raise ValueError("Ranked and excluded evidence must be distinct")
        if not set(self.cheapest_offer_ids) <= set(ranked_ids):
            raise ValueError("Cheapest offers must belong to ranked evidence")
        if self.status != "complete" and self.cheapest_offer_ids:
            raise ValueError("Incomplete coverage cannot have confirmed cheapest offers")
        if self.status == "complete":
            minimum = min((item.total for item in self.ranked), default=None)
            winners = tuple(item.offer.offer_id for item in self.ranked if item.total == minimum)
            if self.cheapest_offer_ids != winners:
                raise ValueError("Cheapest IDs must retain every observed minimum-price tie")
        return self


def plan_search(
    *,
    search_id: str,
    owner_id: str,
    session_id: str,
    identity: ProductIdentity | None,
    currency: str,
    delivery_context: str,
    stores: tuple[Store, ...],
    now: datetime,
    timeout_seconds: int = 120,
    max_total: Money | None = None,
    discovery: DiscoveryRequest | None = None,
    category: ProductCategory | None = None,
) -> MarketSearch:
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 600:
        raise ValueError("Search timeout must be an integer in 1-600 seconds")
    identity = ProductIdentity.model_validate(identity.model_dump()) if identity else None
    discovery = DiscoveryRequest.model_validate(discovery.model_dump()) if discovery else None
    if (identity is None) == (discovery is None):
        raise ValueError("Choose an exact product or discovery requirements")
    stores = tuple(Store.model_validate(store.model_dump()) for store in stores)
    if len({s.store_id for s in stores}) != len(stores):
        raise ValueError("Duplicate stores")
    if len({s.origin for s in stores}) != len(stores):
        raise ValueError("Duplicate store origins")
    stores = relevant_stores(identity, stores, discovery, category)
    query = (
        " ".join((identity.brand, identity.model, *identity.attributes.values()))
        if identity
        else discovery.query
    )
    if max_total is not None and discovery:
        query += f" under {currency} {max_total}"
    return MarketSearch(
        search_id=search_id,
        owner_id=owner_id,
        session_id=session_id,
        identity=identity,
        discovery=discovery,
        category=category,
        currency=currency,
        max_total=max_total,
        delivery_context=delivery_context,
        created_at=now,
        deadline_at=now + timedelta(seconds=timeout_seconds),
        tasks=tuple(
            SearchTask(
                deadline_at=now + timedelta(seconds=timeout_seconds),
                task_id="store:" + sha256(f"{search_id}:{index}".encode()).hexdigest(),
                store=store,
                url=store.origin
                + store.search_path
                + (
                    quote("-".join(query.casefold().split()), safe="")
                    if store.search_mode == "slug"
                    else ""
                )
                + "?"
                + urlencode({store.query_parameter: query}),
            )
            for index, store in enumerate(stores)
        ),
    )


def accept_search_receipt(
    state: MarketSearch,
    receipt: SearchReceipt,
    *,
    owner_id: str,
    session_id: str,
    expected_version: int,
    now: datetime,
) -> MarketSearch:
    state = MarketSearch.model_validate(state.model_dump())
    receipt = SearchReceipt.model_validate(receipt.model_dump())
    if (owner_id, session_id) != (state.owner_id, state.session_id):
        raise ValueError("SEARCH_OWNER_MISMATCH")
    if expected_version != state.version:
        raise ValueError("SEARCH_VERSION_CONFLICT")
    if now.tzinfo is None or now < state.created_at:
        raise ValueError("Invalid search clock")
    if now >= state.deadline_at:
        raise ValueError("SEARCH_EXPIRED")
    if receipt.status == "timed_out":
        raise ValueError("Timeout receipts are created only by expire_search")
    if (receipt.search_id, receipt.owner_id, receipt.session_id) != (
        state.search_id,
        owner_id,
        session_id,
    ):
        raise ValueError("RECEIPT_BINDING_MISMATCH")
    if receipt.delivery_context != state.delivery_context:
        raise ValueError("DELIVERY_CONTEXT_MISMATCH")
    tasks = {task.task_id: task for task in state.tasks}
    if receipt.task_id not in tasks:
        raise ValueError("UNKNOWN_SEARCH_TASK")
    if receipt.task_id in {r.task_id for r in state.receipts}:
        raise ValueError("DUPLICATE_SEARCH_RECEIPT")
    seen_offers = {o.offer_id for r in state.receipts for o in r.offers}
    seen_snapshots = {o.snapshot_id for r in state.receipts for o in r.offers}
    origin = urlsplit(tasks[receipt.task_id].store.origin)
    for listing in receipt.listings:
        url = urlsplit(listing.url)
        if (url.scheme, url.netloc) != (origin.scheme, origin.netloc) or url.fragment:
            raise ValueError("LISTING_ORIGIN_MISMATCH")
        if not state.created_at <= listing.observed_at <= now:
            raise ValueError("INVALID_LISTING_EVIDENCE_TIME")
    for offer in receipt.offers:
        if offer.observed_at > now:
            raise ValueError("FUTURE_OFFER_EVIDENCE")
        if offer.observed_at < state.created_at:
            raise ValueError("OFFER_PREDATES_SEARCH")
        url = urlsplit(offer.url)
        if (url.scheme, url.netloc) != (origin.scheme, origin.netloc) or url.fragment:
            raise ValueError("OFFER_ORIGIN_MISMATCH")
        if offer.offer_id in seen_offers or offer.snapshot_id in seen_snapshots:
            raise ValueError("DUPLICATE_OFFER_EVIDENCE")
        seen_offers.add(offer.offer_id)
        seen_snapshots.add(offer.snapshot_id)
    return MarketSearch.model_validate(
        state.model_dump()
        | {
            "version": state.version + 1,
            "receipts": (*state.receipts, receipt),
        }
    )


def expire_search(
    state: MarketSearch,
    *,
    owner_id: str,
    session_id: str,
    expected_version: int,
    now: datetime,
) -> MarketSearch:
    """Settle unreturned tasks after deadline; never retry browser work."""
    state = MarketSearch.model_validate(state.model_dump())
    if (owner_id, session_id) != (state.owner_id, state.session_id):
        raise ValueError("SEARCH_OWNER_MISMATCH")
    if expected_version != state.version:
        raise ValueError("SEARCH_VERSION_CONFLICT")
    if now.tzinfo is None or now < state.created_at:
        raise ValueError("Invalid search clock")
    if now < state.deadline_at:
        raise ValueError("SEARCH_NOT_EXPIRED")
    returned = {receipt.task_id for receipt in state.receipts}
    missing = tuple(
        SearchReceipt(
            search_id=state.search_id,
            owner_id=state.owner_id,
            session_id=state.session_id,
            task_id=task.task_id,
            delivery_context=state.delivery_context,
            status="timed_out",
        )
        for task in state.tasks
        if task.task_id not in returned
    )
    if not missing:
        return state
    return MarketSearch.model_validate(
        state.model_dump()
        | {
            "version": state.version + 1,
            "receipts": (*state.receipts, *missing),
        }
    )


def update_budget(
    state: MarketSearch,
    max_total: Money | None,
    *,
    owner_id: str,
    session_id: str,
    expected_version: int,
) -> MarketSearch:
    state = MarketSearch.model_validate(state.model_dump())
    if (state.owner_id, state.session_id) != (owner_id, session_id):
        raise ValueError("SEARCH_OWNER_MISMATCH")
    if state.version != expected_version:
        raise ValueError("SEARCH_VERSION_CONFLICT")
    updated = MarketSearch.model_validate(
        state.model_dump()
        | {
            "max_total": max_total,
            "version": state.version + 1,
        }
    )
    return state if updated.max_total == state.max_total else updated


def personal_picks(
    state: MarketSearch, listings: tuple[StoreListing, ...]
) -> tuple[PersonalPick, ...]:
    """Prioritize captured support for the user's needs, never invented quality scores."""
    if state.discovery is None:
        return ()
    patterns = {
        "camera": r"camera|sensor|\bOIS\b|stabili[sz]|कैमरा",
        "battery": r"battery|mAh|बैटरी",
        "gaming": r"processor|chipset|\bRAM\b|refresh|gaming|प्रोसेसर",
        "display": r"display|screen|OLED|AMOLED|refresh|डिस्प्ले",
        "comfort": r"comfort|fit|weight|आराम",
        "durability": r"durab|build|material|warranty|मजबूत",
        "camera_selfies": r"front.*camera|secondary.*camera|selfie|सेल्फी",
        "camera_video": r"video|recording|stabili[sz]|\bOIS\b|वीडियो",
        "camera_photos": r"camera|sensor|photo|night|कैमरा",
    }
    priorities = [
        key.removeprefix("priority_")
        for key in state.discovery.preferences
        if key.startswith("priority_") and key.removeprefix("priority_") in patterns
    ]
    candidates = []
    for index, source in enumerate(listings, 1):
        item, details = source.listing, source.listing.details
        if (
            details is None
            or details.in_stock is False
            or item.currency != state.currency
            or item.price <= 0
        ):
            continue
        if state.max_total is not None and item.price > state.max_total:
            continue
        facts = [f"{key}: {value}" for key, value in details.specs.items()]
        snippets = list(dict.fromkeys(details.review_snippets))
        matched, evidence, concerns = set(), [], []
        for snippet in snippets:
            if re.search(
                r"\b(?:not working|worst|overheating|broken|disappointing)\b|खराब", snippet, re.I
            ):
                concerns.append("Review sample: " + snippet)
        for topic in priorities:
            for fact in facts:
                if re.search(patterns[topic], fact, re.I):
                    matched.add(topic)
                    if fact not in evidence:
                        evidence.append(fact)
            for snippet in snippets:
                if re.search(patterns[topic], snippet, re.I):
                    matched.add(topic)
                    observation = "Review sample: " + snippet
                    negative = re.search(
                        r"\b(?:poor|bad|blurry|overheat|overheating|weak|disappointing|not good)\b"
                        r"|खराब|धुंध",
                        snippet,
                        re.I,
                    ) and not re.search(r"\bnot (?:bad|poor)\b", snippet, re.I)
                    target = concerns if negative else evidence
                    if observation not in target:
                        target.append(observation)
        if priorities and (not matched or not evidence):
            continue
        if not priorities:
            evidence = facts[:3]
        warnings = concerns[:2] + [
            "Delivery and fees are unverified; this is an observed item price.",
            "A small review sample is not review consensus or proof of overall quality.",
        ]
        if any(topic.startswith("camera") for topic in priorities):
            warnings.append(
                "Camera specifications alone do not establish real photo/video quality."
            )
        if details.in_stock is None:
            warnings.append("Current stock is unverified.")
        saving = (
            details.list_price - item.price
            if details.list_price is not None and details.list_price > item.price
            else None
        )
        pick = PersonalPick(
            option_number=index,
            source=source,
            priority_evidence=tuple(evidence[:6]),
            tradeoffs=tuple(warnings[:5]),
            advertised_saving=saving,
        )
        score = len(matched) * 10 + min(len(evidence), 3) - min(len(concerns), 3)
        candidates.append((score, details.in_stock is None, item.price, pick))
    candidates.sort(key=lambda value: (-value[0], value[1], value[2], value[3].option_number))
    selected, titles = [], set()
    for _, _, _, pick in candidates:
        title = _normal(pick.source.listing.title)
        if title not in titles:
            selected.append(pick)
            titles.add(title)
        if len(selected) == 3:
            break
    return tuple(selected)


def rank_offers(
    state: MarketSearch,
    *,
    now: datetime,
    config: AIConfig,
    language: Literal["en", "hi-Latn"] = "en",
) -> MarketResult:
    state = MarketSearch.model_validate(state.model_dump())
    if now.tzinfo is None or now < state.created_at:
        raise ValueError("Valid aware ranking time required")
    tasks = {task.task_id: task for task in state.tasks}
    completed = {r.task_id for r in state.receipts if r.status == "complete"}
    unresolved = tuple(t.store.store_id for t in state.tasks if t.task_id not in completed)
    ranked, excluded, exclusions = [], [], []
    uncertain = any(receipt.listings for receipt in state.receipts)
    for receipt in state.receipts:
        for offer in receipt.offers:
            age = (now - offer.observed_at).total_seconds()
            reasons = []
            matches = state.identity is not None and state.identity.matches(offer.identity)
            if not matches:
                reasons.append("identity_not_selected" if state.discovery else "identity_mismatch")
            if offer.currency != state.currency:
                reasons.append("currency_mismatch")
            if offer.in_stock is False:
                reasons.append("out_of_stock")
            elif offer.in_stock is None:
                reasons.append("stock_unknown")
            if age < 0:
                reasons.append("future_observation")
            elif age > config.max_snapshot_age_seconds:
                reasons.append("stale_observation")
            if offer.observed_at < state.created_at:
                reasons.append("predates_search")
            if offer.total is None:
                reasons.append("unknown_total_cost")
            # Unknown nonnegative fees cannot rescue a base price already above
            # the cap. Stale/cross-currency evidence cannot prove budget failure.
            over_budget = (
                state.max_total is not None
                and matches
                and offer.currency == state.currency
                and 0 <= age <= config.max_snapshot_age_seconds
                and offer.observed_at >= state.created_at
                and (
                    offer.price > state.max_total
                    or (offer.total is not None and offer.total > state.max_total)
                )
            )
            if over_budget:
                reasons.append("over_budget")
            if reasons:
                excluded.append(offer.offer_id)
                exclusions.append(
                    OfferExclusion(
                        store_id=tasks[receipt.task_id].store.store_id,
                        offer_id=offer.offer_id,
                        reasons=tuple(reasons),
                    )
                )
                # A mismatched variant or unavailable offer cannot win. Other
                # unknown evidence prevents a definitive cheapest claim.
                if matches and offer.in_stock is not False and not over_budget:
                    uncertain = True
                continue
            ranked.append(
                RankedOffer(
                    store_id=tasks[receipt.task_id].store.store_id,
                    offer=offer,
                    total=offer.total,
                )
            )
    ranked.sort(key=lambda item: (item.total, item.store_id, item.offer.offer_id))
    pending = len(state.receipts) < len(state.tasks) and now < state.deadline_at
    status = (
        "searching"
        if pending
        else "partial"
        if unresolved or uncertain or state.discovery
        else "complete"
    )
    cheapest = (
        tuple(item.offer.offer_id for item in ranked if item.total == ranked[0].total)
        if ranked and status == "complete"
        else ()
    )
    hi = language == "hi-Latn"
    if cheapest:
        # Only the selected catalogue stores, even with many tied offers.
        names = ", ".join(
            dict.fromkeys(
                item.store_id.replace("_", " ")
                for item in ranked
                if item.offer.offer_id in cheapest
            )
        )
        message = (
            f"Checked stores mein lowest verified total: {state.currency} {ranked[0].total:.2f}. "
            f"Stores: {names}."
            if hi
            else f"Checked stores: lowest verified total {state.currency} {ranked[0].total:.2f}. "
            f"Stores: {names}."
        )
        if len(cheapest) > 1:
            message += (
                f" {len(cheapest)} offers ka lowest total same hai."
                if hi
                else f" {len(cheapest)} offers share this lowest total."
            )
    elif ranked:
        message = (
            "Search incomplete hai: verified totals dikha raha hoon; cheapest confirm nahi hai."
            if hi
            else "Search incomplete: showing verified totals; cheapest offer is not confirmed."
        )
    else:
        message = (
            "Fresh exact-match offers ke verified total costs available nahi hain."
            if hi
            else "No fresh, exact-match offers with verified total costs are available."
        )
    if state.discovery:
        progress = (
            ("Store checks abhi pending hain." if hi else "Store checks are still pending.")
            if pending
            else (
                "Returned store observations neeche hain."
                if hi
                else "Returned store observations are shown below."
            )
        )
        message = (
            f"{state.discovery.query}. {progress} Exact model/variant abhi select nahi hua; "
            "listing prices final deals nahi hain."
            if hi
            else f"{state.discovery.query}. {progress} No exact model/variant is selected; "
            "listing prices are not verified final deals."
        )
    observed_prices = [
        (tasks[receipt.task_id].store.store_id, offer)
        for receipt in state.receipts
        for offer in receipt.offers
        if state.identity is not None
        and state.identity.matches(offer.identity)
        and offer.currency == state.currency
        and offer.in_stock is True
        and offer.observed_at >= state.created_at
        and 0 <= (now - offer.observed_at).total_seconds() <= config.max_snapshot_age_seconds
    ]
    if not ranked and observed_prices:
        prices = "; ".join(
            f"{store.replace('_', ' ')}: {offer.currency} {offer.price:.2f}"
            for store, offer in observed_prices[:3]
        )
        message += (
            f" Matching model/variant ke observed item prices: {prices}. "
            "Delivery, fees ya eligible discounts ke bina final cheapest confirm nahi hai."
            if hi
            else f" Observed item prices for the matching model/variant: {prices}. "
            "Missing delivery, fees or discount eligibility prevent a final cheapest claim."
        )
    if state.max_total is not None:
        if not ranked and any("over_budget" in item.reasons for item in exclusions):
            message = (
                "Returned observations mein budget ke andar verified eligible offer nahi mila."
                if hi
                else "No verified eligible offer within budget in the returned observations."
            )
        message += f" Single-offer total budget: {state.currency} {state.max_total:.2f}."
    disclaimer = (
        " Conditional discounts deduct nahi kiye. Prices diye gaye delivery context ke liye hain."
        if hi
        else " Conditional discounts are not deducted. Prices use the supplied delivery context."
    )
    speech = message + disclaimer
    if unresolved:
        speech += (
            f" {len(tasks)} stores mein se {len(unresolved)} ke complete results nahi mile."
            if hi
            else f" Of {len(tasks)} requested stores, {len(unresolved)} lack complete results."
        )
    message += disclaimer
    if unresolved:
        message += (
            (
                " In stores ke complete results nahi mile: "
                if hi
                else " Stores without complete results: "
            )
            + ", ".join(unresolved)
            + "."
        )
    for item in ranked[:5]:
        message += (
            f"\n{item.store_id}: {item.offer.currency} {item.total:.2f} "
            f"(price {item.offer.price:.2f} + delivery {item.offer.shipping:.2f} "
            f"+ extra tax/fees {item.offer.extra_tax_and_fees:.2f})."
        )
    if excluded:
        message += (
            f" {len(excluded)} offers exclude hue; reasons structured results mein hain."
            if hi
            else f" {len(excluded)} offers excluded; see structured evidence reasons."
        )
    if len(ranked) > 5:
        message += (
            " Baaki offers structured results mein hain."
            if hi
            else " Additional offers are available in the structured results."
        )
    fresh_listings = tuple(
        StoreListing(store_id=tasks[receipt.task_id].store.store_id, listing=listing)
        for receipt in state.receipts
        for listing in receipt.listings
        if 0 <= (now - listing.observed_at).total_seconds() <= config.max_snapshot_age_seconds
    )
    listing_count = len(fresh_listings)
    recommendations = personal_picks(state, fresh_listings)
    priorities = (
        [
            key.removeprefix("priority_")
            for key in state.discovery.preferences
            if key.startswith("priority_")
        ]
        if state.discovery
        else []
    )
    preference_summary = None
    if state.discovery:
        budget_note = (
            f"{state.currency} {state.max_total:.2f}"
            if state.max_total is not None
            else "budget fix nahi hai"
            if hi
            else "budget not specified"
        )
        preference_summary = (
            f"Tumhari need: {state.discovery.query}; {budget_note}. "
            f"Priorities: {', '.join(priorities) or 'fix nahi hain'}."
            if hi
            else f"Your need: {state.discovery.query}; {budget_note}. "
            f"Priorities: {', '.join(priorities) or 'not specified'}."
        )
    if listing_count:
        listing_note = (
            f" {listing_count} listing prices screen par hain; "
            "exact model/variant verify nahi hua, "
            "isliye best-price ranking mein shamil nahi hain."
            if hi
            else f" {listing_count} listing prices are shown separately; exact identity is "
            "unverified, so they are excluded from best-price ranking."
        )
        message += listing_note
        speech += listing_note
    if state.discovery and fresh_listings:
        options = "; ".join(
            f"Option {index}: {item.store_id.replace('_', ' ')}, "
            f"{' '.join(item.listing.title.split())[:80]}, "
            f"{item.listing.currency} {item.listing.price:.2f}"
            for index, item in enumerate(fresh_listings[:3], 1)
        )
        speech += (
            " "
            + options
            + ". "
            + (
                "Ye listing item prices hain; delivery aur availability abhi verify nahi hui. "
                "Kaunsa kholun? Jaise open option 1, ya refine search se pasand badal do."
                if hi
                else "These are listing item prices; delivery and availability are unverified. "
                "Which should I open? Say open option 1, or refine search with your preferences."
            )
        )
    if recommendations:
        lead = (
            f"Tumhare {state.max_total or 'abhi fix nahi'} rupees budget mein "
            f"{', '.join(priorities) or 'tumhari pasand'} ko dhyaan mein rakhkar "
            "ye options chune hain. "
            if hi
            else f"For your {state.currency} {state.max_total or 'unspecified'} budget and "
            f"{', '.join(priorities) or 'stated preferences'}, "
            "here are candidates supported by captured facts. "
        )
        spoken_options = []
        for pick in recommendations[:2]:
            item = pick.source.listing
            reason = next(
                (value for value in pick.priority_evidence if len(value) <= 200),
                "Relevant captured details are shown on screen.",
            )
            spoken_options.append(
                f"Option {pick.option_number}: {item.title[:70]}, "
                f"{item.currency} {item.price:.2f}. {reason}"
            )
            concern = next(
                (
                    value
                    for value in pick.tradeoffs
                    if value.startswith("Review sample:") and len(value) <= 180
                ),
                None,
            )
            if concern:
                spoken_options[-1] += (
                    " Ek review mein ye dikkat likhi hai: " if hi else " Caution from one review: "
                ) + concern.removeprefix("Review sample: ")
        conditions = (
            " Bank aur coupon offers ki eligibility aur delivery charges abhi verify nahi hain. "
            "Conditional discount price se nahi ghataya hai."
            if hi
            else " Bank/coupon eligibility and delivery costs are not verified; "
            "conditional offers are not deducted."
        )
        if any(topic.startswith("camera") for topic in priorities):
            conditions += (
                " Camera specs se asli photo aur video quality saabit nahi hoti."
                if hi
                else " Camera specifications alone do not prove photo/video quality."
            )
        terms = recommendations[0].source.listing.details.offer_terms
        if terms:
            conditions += " Observed offer: " + (
                terms[0]
                if len(terms[0]) <= 180
                else "Captured promotion wording is on screen; check full retailer conditions."
            )
        speech = (
            lead
            + " ".join(spoken_options)
            + conditions
            + (
                " Kaunsa kholun? Camera ke liye photos, selfies ya video mein "
                "kya zyada zaroori hai?"
                if hi and "camera" in priorities
                else " Kaunsa option kholun ya refine karun?"
                if hi
                else " Which option should I open or refine?"
            )
        )
        message += (
            "\n"
            + preference_summary
            + (
                " Candidates captured priority evidence se match karte hain; "
                "overall quality verify nahi hai."
                if hi
                else " Candidates match captured priority evidence; overall quality is unverified."
            )
        )
    elif state.discovery and priorities and not pending:
        note = (
            " Tumhari priority ka evidence returned pages se verify nahi hua; "
            "koi quality recommendation invent nahi ki."
            if hi
            else " Your priority evidence could not be verified from the returned pages; "
            "no quality recommendation was invented."
        )
        speech += note
        message += note
    return MarketResult(
        discovery=state.discovery,
        recommendations=recommendations,
        preference_summary=preference_summary,
        unverified_listings=fresh_listings,
        requested_identity=state.identity,
        observed_offers=tuple(
            ObservedOffer(
                store_id=tasks[receipt.task_id].store.store_id,
                offer=offer,
                identity_match=state.identity is not None
                and state.identity.matches(offer.identity),
                reasons=next(
                    (item.reasons for item in exclusions if item.offer_id == offer.offer_id), ()
                ),
            )
            for receipt in state.receipts
            for offer in receipt.offers
            if not state.discovery
            or offer.url
            not in {item.listing.url for item in fresh_listings if item.listing.details is not None}
        ),
        store_coverage=tuple(
            StoreCoverage(
                store_id=task.store.store_id,
                url=task.url,
                status=next(
                    (
                        receipt.status
                        for receipt in state.receipts
                        if receipt.task_id == task.task_id
                    ),
                    "pending" if now < state.deadline_at else "timed_out",
                ),
                observed_offer_count=sum(
                    len(receipt.offers)
                    for receipt in state.receipts
                    if receipt.task_id == task.task_id
                ),
                unverified_listing_count=sum(
                    len(receipt.listings)
                    for receipt in state.receipts
                    if receipt.task_id == task.task_id
                ),
            )
            for task in state.tasks
        ),
        search_id=state.search_id,
        max_total=state.max_total,
        status=status,
        ranked=tuple(ranked),
        excluded_offer_ids=tuple(excluded),
        exclusions=tuple(exclusions),
        unresolved_store_ids=unresolved,
        cheapest_offer_ids=cheapest,
        message=message,
        speech_text=speech,
    )
