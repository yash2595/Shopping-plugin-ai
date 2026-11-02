import asyncio
import json
from decimal import Decimal

import pytest

from shopping_ai import Conversation, ConversationTurn, Orchestrator, Principal, ShoppingAI
from shopping_ai.browser import BrowserTarget
from shopping_ai.market import Offer, ProductIdentity, SearchReceipt, Store
from shopping_ai.models import ProductSnapshot
from shopping_ai.navigation import NavigationReceipt
from shopping_ai.page_evidence import CapturedPage, PageEvidenceError, build_navigation_result
from shopping_ai.providers import MockProvider


def test_myntra_product_read_url_does_not_authorize_purchase_or_private_pages():
    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal, public_browser_url

    url = "https://www.myntra.com/shoes/puma/runner/16470850/buy"
    assert public_browser_url(url)
    assert plan_browser_goal(BrowserPlanRequest(message="open " + url)).status == "ready"
    assert plan_browser_goal(BrowserPlanRequest(message="buy " + url)).status != "ready"
    assert not public_browser_url("https://evil.test/shoes/16470850/buy")
    assert not public_browser_url("https://www.myntra.com/account/16470850/buy")


@pytest.fixture
def setup(now):
    dialogue = Conversation(Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)))
    principal = Principal(owner_id="owner", session_id="session")
    identity = ProductIdentity(brand="Example", model="One", attributes={"colour": "black"})
    state = dialogue.start(principal, language="en").state
    reply = dialogue.begin_market_search(
        state,
        principal,
        identity=identity,
        delivery_context="201001",
        stores=tuple(
            Store(
                store_id=name,
                origin=f"https://{name}.example",
                search_path="/search",
                query_parameter="q",
            )
            for name in ("a", "b")
        ),
        expected_version=state.version,
    )
    for index, task in enumerate(reply.search_tasks):
        receipt = SearchReceipt(
            search_id=reply.state.active_market.search_id,
            owner_id=principal.owner_id,
            session_id=principal.session_id,
            task_id=task.task_id,
            delivery_context="201001",
            status="complete",
            offers=(
                Offer(
                    offer_id=f"offer{index}",
                    snapshot_id=f"snap{index}",
                    identity=identity,
                    url=task.store.origin + "/product/one",
                    seller="seller",
                    observed_at=now,
                    in_stock=True,
                    price=str(100 + index),
                    currency="INR",
                    shipping="0",
                    extra_tax_and_fees="0",
                ),
            ),
        )
        reply = dialogue.accept_market_receipt(
            reply.state, principal, receipt, expected_version=reply.state.version
        )
    target = BrowserTarget(tab_id=7, document_id="source", active=True, window_focused=True)
    return dialogue, principal, reply.state, target


def say(dialogue, principal, state, target, message="open cheapest"):
    return asyncio.run(
        dialogue.respond(
            state,
            principal,
            ConversationTurn(
                request_id=f"turn{state.version}",
                message=message,
                target=target,
            ),
            expected_version=state.version,
        )
    )


def receipt(action, now, **updates):
    product = ProductSnapshot(
        snapshot_id="opened",
        product_id="one",
        document_id="newdoc",
        title="Example One",
        observed_at=now,
        price="100",
        currency="INR",
        in_stock=True,
    )
    return NavigationReceipt.model_validate(
        dict(
            action_id=action.action_id,
            search_id=action.search_id,
            owner_id=action.owner_id,
            session_id=action.session_id,
            status="opened",
            observed_at=now,
            url=action.offer.url,
            target=BrowserTarget(tab_id=7, document_id="newdoc", active=True, window_focused=True),
            identity=action.offer.identity,
            product=product,
        )
        | updates
    )


def captured_page(action, now, *, price="100", stock=True):
    metadata = {
        "@type": "Product",
        "name": "Example One",
        "url": action.offer.url,
        "brand": {"@type": "Brand", "name": "Example"},
        "model": "One",
        "color": "black",
        "offers": {
            "@type": "Offer",
            "seller": {"@type": "Organization", "name": action.offer.seller},
            "price": price or "100",
            "priceCurrency": "INR",
            "itemCondition": "https://schema.org/NewCondition",
            "availability": "https://schema.org/InStock"
            if stock
            else "https://schema.org/OutOfStock",
        },
    }
    return CapturedPage(
        target=BrowserTarget(
            tab_id=action.source.tab_id,
            document_id="captured-page",
            active=True,
            window_focused=True,
        ),
        url=action.offer.url,
        observed_at=now,
        html='<script type="application/ld+json">' + json.dumps(metadata) + "</script>",
        visible_title="Example One",
        visible_price=price,
        visible_currency="INR" if price is not None else None,
        visible_stock=stock,
    )


@pytest.mark.parametrize(
    "price,stock,changed",
    [("100", True, False), ("200", True, True), (None, True, True), ("100", False, True)],
)
def test_captured_navigation_page_reaches_selection_and_change_explanation(
    setup, now, price, stock, changed
):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    page = captured_page(pending.navigation, now, price=price, stock=stock)
    normalized = build_navigation_result(
        pending.navigation,
        principal,
        page,
        pending.navigation.offer.identity,
        snapshot_id="page",
        product_id="one",
        now=now,
    )
    verified = accept(dialogue, principal, pending, normalized)
    assert verified.state.selected_id == "one"
    assert verified.offer_verification.changed is changed
    assert verified.state.products[-1].price == (Decimal(price) if price is not None else None)
    assert verified.state.products[-1].document_id == page.target.document_id
    assert verified.state.products[-1].selected_variant_id is None
    assert verified.action is None and verified.navigation is None


@pytest.mark.parametrize(
    "change,code",
    [
        ("owner", "NAVIGATION_CAPTURE_ACCESS_DENIED"),
        ("tab", "NAVIGATION_CAPTURE_TARGET_MISMATCH"),
        ("url", "NAVIGATION_CAPTURE_TARGET_MISMATCH"),
        ("expired", "NAVIGATION_CAPTURE_OUTSIDE_WINDOW"),
        ("variant", "NAVIGATION_OBSERVED_IDENTITY_MISMATCH"),
    ],
)
def test_navigation_normalizer_rejects_wrong_scope_without_consuming_pending_goal(
    setup, now, change, code
):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    action = pending.navigation
    page = captured_page(action, now)
    identity = action.offer.identity
    current = now
    if change == "owner":
        principal = principal.model_copy(update={"owner_id": "other"})
    elif change == "tab":
        page = page.model_copy(update={"target": page.target.model_copy(update={"tab_id": 99})})
    elif change == "url":
        page = page.model_copy(update={"url": action.offer.url + "?different=1"})
    elif change == "expired":
        current = action.expires_at
    else:
        identity = identity.model_copy(update={"attributes": {"colour": "blue"}})
    with pytest.raises(PageEvidenceError, match=code):
        build_navigation_result(
            action, principal, page, identity, snapshot_id="page", product_id="one", now=current
        )
    assert pending.state.pending_navigation == action


@pytest.mark.parametrize(
    "before,after,code",
    [
        ('"color": "black"', '"color": "blue"', "OBSERVED_VARIANT_UNVERIFIED"),
        ('"name": "seller"', '"name": "different seller"', "NAVIGATION_SELLER_UNVERIFIED"),
    ],
)
def test_navigation_metadata_cannot_hide_different_variant_or_seller(
    setup, now, before, after, code
):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    page = captured_page(pending.navigation, now)
    assert before in page.html
    page = page.model_copy(update={"html": page.html.replace(before, after)})
    with pytest.raises(PageEvidenceError, match=code):
        build_navigation_result(
            pending.navigation,
            principal,
            page,
            pending.navigation.offer.identity,
            snapshot_id="page",
            product_id="one",
            now=now,
        )


def accept(dialogue, principal, pending, item):
    return dialogue.accept_navigation_receipt(
        pending.state, principal, item, expected_version=pending.state.version
    )


def test_cheapest_open_proposal_to_verified_selected_product(setup, now):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    assert pending.status == "ready_to_navigate"
    assert pending.navigation.offer.offer_id == "offer0"
    assert not pending.search_tasks and pending.action is None
    assert pending.state.selected_id is None
    verified = accept(dialogue, principal, pending, receipt(pending.navigation, now))
    assert verified.status == "complete" and verified.state.selected_id == "one"
    assert verified.state.products[-1].price == Decimal("100")
    assert verified.state.pending_navigation is None and verified.navigation is None
    assert verified.facts
    with pytest.raises(ValueError, match="NO_PENDING_NAVIGATION"):
        dialogue.accept_navigation_receipt(
            verified.state,
            principal,
            receipt(pending.navigation, now),
            expected_version=verified.state.version,
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"owner_id": "other"},
        {"action_id": "other"},
        {"search_id": "other"},
        {"url": "https://evil.example/product"},
        {"target": BrowserTarget(tab_id=8, document_id="newdoc", active=True, window_focused=True)},
        {
            "target": BrowserTarget(
                tab_id=7, document_id="newdoc", active=False, window_focused=True
            )
        },
        {"identity": ProductIdentity(brand="Example", model="One", attributes={"colour": "blue"})},
    ],
)
def test_wrong_navigation_receipts_never_select_product(setup, now, updates):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    with pytest.raises(ValueError):
        accept(dialogue, principal, pending, receipt(pending.navigation, now, **updates))
    assert pending.state.selected_id is None


def test_changed_price_invalidates_cached_store_ranking(setup, now):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    item = receipt(pending.navigation, now)
    product = ProductSnapshot.model_validate(item.product.model_dump() | {"price": "200"})
    verified = accept(
        dialogue,
        principal,
        pending,
        NavigationReceipt.model_validate(item.model_dump() | {"product": product}),
    )
    assert verified.state.products[-1].price == 200
    assert verified.offer_verification.base_price_difference == Decimal("100")
    assert "Previous base price INR 100.00; current INR 200.00" in verified.message
    assert "increased: INR 100.00" in verified.speech_text
    assert verified.state.active_market.receipts[0].status == "failed"
    assert not verified.state.market_display_ids
    followup = say(dialogue, principal, verified.state, target, "cheapest")
    assert followup.market_result.status == "partial"
    assert not followup.market_result.cheapest_offer_ids


@pytest.mark.parametrize(
    "changes,delta,expected",
    [
        ({"price": "80"}, Decimal("-20"), "decreased: INR 20.00"),
        ({"currency": "USD"}, None, "current USD 100.00"),
        ({"price": None, "currency": None}, None, "current unknown"),
        ({"in_stock": False}, Decimal("0"), "current out of stock"),
        ({"in_stock": None}, Decimal("0"), "current unknown"),
    ],
)
def test_page_change_explanations_preserve_unknowns_and_do_not_convert_currency(
    setup, now, changes, delta, expected
):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    item = receipt(pending.navigation, now)
    product = ProductSnapshot.model_validate(item.product.model_dump() | changes)
    verified = accept(
        dialogue,
        principal,
        pending,
        NavigationReceipt.model_validate(item.model_dump() | {"product": product}),
    )
    report = verified.offer_verification
    assert report.changed and report.base_price_difference == delta
    assert report.proposal == pending.navigation and report.product == product
    assert expected in verified.speech_text
    assert "fresh delivered total is not verified" in verified.speech_text
    assert not verified.search_tasks and verified.action is None
    assert verified.state.active_market.receipts[0].status == "failed"
    if changes.get("currency") == "USD":
        assert "increased" not in verified.message and "decreased" not in verified.message


def test_unchanged_page_report_roundtrips_and_rejects_unowned_snapshot(setup, now):
    from shopping_ai.conversation import ConversationReply

    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target)
    verified = accept(dialogue, principal, pending, receipt(pending.navigation, now))
    report = verified.offer_verification
    assert not report.changed and report.base_price_difference == 0
    assert report.explanation("en") == ""
    assert ConversationReply.model_validate_json(verified.model_dump_json()) == verified
    fake = report.model_dump()
    fake["product"]["snapshot_id"] = "unobserved"
    with pytest.raises(ValueError, match="owned search and selected page"):
        ConversationReply.model_validate(verified.model_dump() | {"offer_verification": fake})


def test_expired_hidden_and_cancelled_navigation_do_not_complete(setup, now):
    dialogue, principal, state, target = setup
    hidden = target.model_copy(update={"active": False})
    assert say(dialogue, principal, state, hidden).navigation is None
    pending = say(dialogue, principal, state, target)
    stopped = say(dialogue, principal, pending.state, target, "stop")
    assert stopped.state.pending_navigation is None
    with pytest.raises(ValueError, match="NO_PENDING_NAVIGATION"):
        accept(dialogue, principal, stopped, receipt(pending.navigation, now))
    dialogue.orchestrator.ai.clock = lambda: pending.navigation.expires_at
    with pytest.raises(ValueError, match="NAVIGATION_EXPIRED"):
        accept(dialogue, principal, pending, receipt(pending.navigation, now))
    retry = say(dialogue, principal, pending.state, target)
    assert retry.navigation.action_id != pending.navigation.action_id


def test_explicit_ordinal_uses_displayed_offer_ids(setup):
    dialogue, principal, state, target = setup
    pending = say(dialogue, principal, state, target, "open second offer")
    assert pending.navigation.offer.offer_id == state.market_display_ids[1] == "offer1"
    ambiguous = say(dialogue, principal, state, target, "open first and second offers")
    assert ambiguous.navigation is None
    compound = say(dialogue, principal, state, target, "open cheapest and add to cart")
    assert compound.navigation is None and compound.action is None


def test_model_intent_cannot_invent_an_open_request(setup):
    from shopping_ai.intents import Meaning

    dialogue, principal, state, target = setup

    class IncorrectInterpreter:
        async def interpret(self, message, awaiting):
            return Meaning(intent="open_offer")

    dialogue.interpreter = IncorrectInterpreter()
    reply = say(dialogue, principal, state, target, "tell me the cheapest price")
    assert reply.status == "needs_input" and reply.navigation is None
    assert reply.state.pending_navigation is None


def test_browser_goal_planner_orders_complete_plan_without_executing():
    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal

    plan = plan_browser_goal(
        BrowserPlanRequest(message="open amazon then search headphones then open first result")
    )
    assert plan.status == "ready"
    assert [step.kind for step in plan.steps] == ["navigate", "navigate", "open_result"]
    assert plan.steps[1].url == "https://www.amazon.in/s?k=headphones"
    assert plan.processing == "rules"


@pytest.mark.parametrize(
    "message",
    [
        "open amazon then checkout",
        "do not open amazon",
        "amazon mat kholo",
        "open amazon then execute arbitrary script",
        "open amazon then",
        "open amazon;" * 9,
    ],
)
def test_browser_goal_has_no_partial_plan_for_unsafe_or_ambiguous_request(message):
    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal

    plan = plan_browser_goal(BrowserPlanRequest(message=message))
    assert plan.status != "ready" and not plan.steps


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://example.test",
        "https://user:pass@example.test/",
        "https://127.0.0.1/",
        "https://localhost./",
        "https://192.168.1.1/",
        "https://example.test/checkout",
    ],
)
def test_browser_goal_url_policy_blocks_privileged_or_internal_targets(url):
    from shopping_ai.navigation import public_browser_url

    assert not public_browser_url(url)


def test_navigation_model_cannot_invent_url_query_tab_or_extra_skill():
    from shopping_ai.navigation import (
        BrowserModelPlan,
        BrowserPlanRequest,
        BrowserPlanStep,
        validate_browser_plan,
    )

    request = BrowserPlanRequest(message="search headphones on amazon", allowed_tab_ids=("tab-1",))
    for step in (
        BrowserPlanStep(kind="navigate", url="https://attacker.test/"),
        BrowserPlanStep(kind="search", site="flipkart", query="headphones"),
        BrowserPlanStep(kind="search", site="amazon", query="password dump"),
        BrowserPlanStep(kind="switch", tab_id="foreign-tab"),
        BrowserPlanStep(kind="open_result", index=1),
    ):
        plan = validate_browser_plan(
            request, BrowserModelPlan(status="ready", steps=(step,)), processing="model"
        )
        assert plan.status == "needs_input" and not plan.steps
    with pytest.raises(ValueError):
        BrowserPlanStep.model_validate(
            {"kind": "navigate", "url": "https://www.amazon.in/", "script": "injected"}
        )


def test_model_search_is_user_grounded_and_compiled_to_data_only_url():
    from shopping_ai.navigation import (
        BrowserModelPlan,
        BrowserPlanRequest,
        BrowserPlanStep,
        validate_browser_plan,
    )

    request = BrowserPlanRequest(message="search headphones on amazon")
    result = validate_browser_plan(
        request,
        BrowserModelPlan(
            status="ready",
            steps=(BrowserPlanStep(kind="search", site="amazon", query="headphones"),),
        ),
        processing="model",
    )
    assert result.status == "ready" and result.processing == "model"
    assert result.steps[0].url == "https://www.amazon.in/s?k=headphones"


def test_overlong_navigation_query_clarifies_instead_of_raising():
    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal

    result = plan_browser_goal(BrowserPlanRequest(message="search " + "x" * 300 + " on amazon"))
    assert result.status == "needs_input" and not result.steps


@pytest.mark.parametrize(
    "message", ["Flipkart per headphone search", "Flipkart par headphone search karo."]
)
def test_asr_store_prefix_and_sentence_punctuation_do_not_pollute_the_search_query(message):
    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal

    result = plan_browser_goal(BrowserPlanRequest(message=message))
    assert result.status == "ready"
    assert [step.url for step in result.steps] == ["https://www.flipkart.com/search?q=headphone"]


@pytest.mark.parametrize(
    "message,query",
    [
        ("open flipkart and search headphones", "headphones"),
        ("Open Flipkart, and search headphones.", "headphones"),
        ("Flipkart kholo aur headphones talasho", "headphones"),
        ("open flipkart then search black and white headphones", "black and white headphones"),
    ],
)
def test_conjoined_store_search_keeps_the_entire_request(message, query):
    from urllib.parse import quote

    from shopping_ai.navigation import BrowserPlanRequest, plan_browser_goal

    result = plan_browser_goal(BrowserPlanRequest(message=message))
    assert result.status == "ready"
    assert [step.url for step in result.steps] == [
        "https://www.flipkart.com/",
        "https://www.flipkart.com/search?q=" + quote(query, safe=""),
    ]


@pytest.mark.parametrize(
    "message",
    ["open flipkart and search headphones", "Flipkart kholo aur headphones talasho"],
)
def test_model_cannot_report_a_homepage_prefix_as_a_complete_search(message):
    from shopping_ai.navigation import (
        BrowserModelPlan,
        BrowserPlanRequest,
        BrowserPlanStep,
        validate_browser_plan,
    )

    result = validate_browser_plan(
        BrowserPlanRequest(message=message),
        BrowserModelPlan(
            status="ready",
            steps=(BrowserPlanStep(kind="navigate", url="https://www.flipkart.com/"),),
        ),
        processing="model",
    )
    assert result.status == "needs_input" and not result.steps
