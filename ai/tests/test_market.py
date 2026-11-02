import asyncio
from datetime import timedelta
from decimal import Decimal

import pytest

from shopping_ai.config import AIConfig
from shopping_ai.intents import BasicInterpreter
from shopping_ai.market import (
    DiscoveryRequest,
    Listing,
    Offer,
    ProductIdentity,
    SearchReceipt,
    Store,
    accept_search_receipt,
    india_store_catalogue,
    plan_search,
    rank_offers,
)


@pytest.mark.parametrize(
    "brand,attributes,expected",
    [
        (
            "Puma",
            {"colour": "black", "size": "10", "size system": "UK"},
            {
                "amazon_in",
                "flipkart",
                "myntra",
                "ajio",
                "nykaa_fashion",
                "tatacliq",
                "puma_official",
            },
        ),
        ("Sony", {"colour": "black"}, {"amazon_in", "flipkart", "croma", "reliance_digital"}),
        ("Maybelline", {"shade": "red"}, {"amazon_in", "flipkart", "nykaa"}),
    ],
)
def test_relevant_catalogue_selects_category_and_matching_official_brand(
    now, brand, attributes, expected
):
    state = plan_search(
        search_id="coverage",
        owner_id="owner",
        session_id="session",
        identity=ProductIdentity(brand=brand, model="Exact Model", attributes=attributes),
        currency="INR",
        delivery_context="201001",
        stores=india_store_catalogue(),
        now=now,
        timeout_seconds=600,
    )
    assert {task.store.store_id for task in state.tasks} == expected
    assert all(task.visible and task.deadline_at == state.deadline_at for task in state.tasks)
    myntra = next((task for task in state.tasks if task.store.store_id == "myntra"), None)
    if myntra:
        assert "/puma-exact-model-black-10-uk?rawQuery=" in myntra.url


def test_unverified_listing_is_visible_but_cannot_win_a_price_comparison(now):
    state = plan(now)
    first = receipt(state, 0, now)
    state = accept(state, first)
    observed = SearchReceipt(
        search_id=state.search_id,
        owner_id=state.owner_id,
        session_id=state.session_id,
        task_id=state.tasks[1].task_id,
        delivery_context=state.delivery_context,
        status="blocked",
        listings=(
            Listing(
                url="https://b.example/product/2",
                title="Phone listing, size not established",
                price="1.00",
                currency="INR",
                observed_at=now,
            ),
        ),
    )
    result = rank_offers(accept(state, observed), now=now, config=AIConfig())
    assert len(result.unverified_listings) == 1
    assert result.unverified_listings[0].verification == "identity_unverified"
    assert not result.cheapest_offer_ids and result.status == "partial"
    assert all(item.offer.price != Decimal("1") for item in result.ranked)


def test_discovery_never_turns_a_fully_described_option_into_a_selected_exact_product(now):
    state = plan_search(
        search_id="discovery",
        owner_id="owner1",
        session_id="session1",
        identity=None,
        discovery=DiscoveryRequest(query="phone", category="electronics"),
        currency="INR",
        delivery_context="delivery not specified",
        stores=tuple(task.store for task in plan(now).tasks),
        now=now,
    )
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.requested_identity is None and result.discovery.query == "phone"
    assert not result.ranked and not result.cheapest_offer_ids
    assert all("identity_not_selected" in item.reasons for item in result.observed_offers)


@pytest.mark.parametrize(
    "patch", [{"url": "https://evil.test/item"}, {"observed_at": "2099-01-01T00:00:00Z"}]
)
def test_listing_receipts_reject_foreign_origin_or_future_evidence(now, patch):
    state = plan(now)
    listing = Listing.model_validate(
        dict(
            url="https://a.example/product/1",
            title="Observed listing",
            price="100",
            currency="INR",
            observed_at=now,
        )
        | patch
    )
    item = SearchReceipt(
        search_id=state.search_id,
        owner_id=state.owner_id,
        session_id=state.session_id,
        task_id=state.tasks[0].task_id,
        delivery_context=state.delivery_context,
        status="blocked",
        listings=(listing,),
    )
    with pytest.raises(ValueError):
        accept(state, item)


def identity(**updates):
    return ProductIdentity.model_validate(
        dict(brand="Example", model="Phone 1", attributes={"storage": "128GB", "colour": "black"})
        | updates
    )


def plan(now):
    return plan_search(
        search_id="search1",
        owner_id="owner1",
        session_id="session1",
        identity=identity(),
        currency="INR",
        delivery_context="201001",
        now=now,
        stores=tuple(
            Store(
                store_id=name,
                origin=f"https://{name}.example",
                search_path="/search",
                query_parameter="q",
            )
            for name in ("a", "b")
        ),
    )


def receipt(state, index, now, **updates):
    data = dict(
        offer_id=f"offer{index}",
        snapshot_id=f"snap{index}",
        identity=identity(),
        url=f"https://{'a' if index == 0 else 'b'}.example/product/1",
        seller="Seller",
        observed_at=now,
        in_stock=True,
        price="100.00",
        currency="INR",
        shipping="0",
        extra_tax_and_fees="0",
    )
    return SearchReceipt(
        search_id=state.search_id,
        owner_id=state.owner_id,
        session_id=state.session_id,
        task_id=state.tasks[index].task_id,
        delivery_context=state.delivery_context,
        status="complete",
        offers=(Offer.model_validate(data | updates),),
    )


def test_search_task_ids_do_not_collide_between_searches(now):
    first = plan(now)
    second = plan_search(
        search_id="x" * 100,
        owner_id=first.owner_id,
        session_id=first.session_id,
        identity=first.identity,
        currency=first.currency,
        delivery_context=first.delivery_context,
        stores=tuple(task.store for task in first.tasks),
        now=now,
    )
    assert not {task.task_id for task in first.tasks} & {task.task_id for task in second.tasks}
    assert all(len(task.task_id) <= 100 for task in second.tasks)


def test_observed_prices_and_discount_terms_remain_visible_without_inventing_totals(now):
    state = plan(now)
    state = accept(
        state,
        receipt(
            state,
            0,
            now,
            price="2499",
            shipping=None,
            conditional_discount_note="10% with eligible bank card",
        ),
    )
    state = accept(state, receipt(state, 1, now, price="2299", shipping=None))
    result = rank_offers(state, now=now, config=AIConfig())
    assert not result.cheapest_offer_ids and not result.ranked
    assert result.status == "partial"
    assert [row.offer.price for row in result.observed_offers] == [Decimal("2499"), Decimal("2299")]
    assert all(
        row.identity_match and "unknown_total_cost" in row.reasons for row in result.observed_offers
    )
    assert (
        result.observed_offers[0].offer.conditional_discount_note == "10% with eligible bank card"
    )
    assert [(row.store_id, row.status) for row in result.store_coverage] == [
        ("a", "complete"),
        ("b", "complete"),
    ]
    assert "2499.00" in result.speech_text and "2299.00" in result.speech_text
    assert result.requested_identity == state.identity


def accept(state, item, **updates):
    return accept_search_receipt(
        state,
        item,
        **(
            dict(
                owner_id=state.owner_id,
                session_id=state.session_id,
                expected_version=state.version,
                now=state.created_at,
            )
            | updates
        ),
    )


def test_rank_total_not_advertised_price_and_keep_ties(now):
    state = plan(now)
    state = accept(state, receipt(state, 0, now, price="80", shipping="30"))
    assert not rank_offers(state, now=now, config=AIConfig()).cheapest_offer_ids
    state = accept(state, receipt(state, 1, now, price="100"))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "complete"
    assert result.cheapest_offer_ids == ("offer1",)
    assert result.ranked[0].total == Decimal("100")
    assert result.ranked[0].offer.url.endswith("/product/1")
    assert "+ delivery" not in result.speech_text.lower()
    assert "verified total" in result.speech_text


@pytest.mark.parametrize(
    "updates",
    [
        {"shipping": None},
        {"extra_tax_and_fees": None},
        {"in_stock": None},
        {"currency": "USD"},
    ],
)
def test_unknown_competitor_prevents_cheapest_claim(now, updates):
    state = plan(now)
    state = accept(state, receipt(state, 0, now, **updates))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "partial"
    assert not result.cheapest_offer_ids


def test_wrong_variant_and_out_of_stock_do_not_win(now):
    for updates in (
        {"identity": identity(attributes={"storage": "256GB", "colour": "black"})},
        {"in_stock": False},
    ):
        state = plan(now)
        state = accept(state, receipt(state, 0, now, price="1", **updates))
        state = accept(state, receipt(state, 1, now))
        result = rank_offers(state, now=now, config=AIConfig())
        assert result.cheapest_offer_ids == ("offer1",)
        assert result.excluded_offer_ids == ("offer0",)


def test_equal_totals_keep_both_and_ignore_conditional_coupon(now):
    state = plan(now)
    state = accept(state, receipt(state, 0, now, conditional_discount_note="Bank card 20 off"))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.cheapest_offer_ids == ("offer0", "offer1")
    assert result.ranked[0].total == 100


def test_failed_store_is_explicit_partial(now):
    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    state = accept(
        state,
        SearchReceipt(
            search_id=state.search_id,
            owner_id=state.owner_id,
            session_id=state.session_id,
            task_id=state.tasks[1].task_id,
            delivery_context=state.delivery_context,
            status="blocked",
        ),
    )
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "partial"
    assert result.unresolved_store_ids == ("b",)
    assert not result.cheapest_offer_ids


def test_receipt_binding_replay_and_version(now):
    state = plan(now)
    item = receipt(state, 0, now)
    for updates in ({"owner_id": "other"}, {"session_id": "other"}, {"expected_version": 1}):
        with pytest.raises(ValueError):
            accept(state, item, **updates)
    for updates in ({"search_id": "other"}, {"task_id": "other"}, {"delivery_context": "other"}):
        with pytest.raises(ValueError):
            accept(state, SearchReceipt.model_validate(item.model_dump() | updates))
    state = accept(state, item)
    with pytest.raises(ValueError, match="DUPLICATE_SEARCH_RECEIPT"):
        accept(state, item)


@pytest.mark.parametrize(
    "url",
    [
        "https://a.example.evil.test/item",
        "https://a.example@evil.test/item",
        "http://a.example/item",
        "javascript:alert(1)",
    ],
)
def test_offer_links_cannot_escape_store(now, url):
    state = plan(now)
    with pytest.raises(ValueError, match="OFFER_ORIGIN_MISMATCH"):
        accept(state, receipt(state, 0, now, url=url))


def test_future_prices_and_expired_prices_do_not_win(now):
    state = plan(now)
    with pytest.raises(ValueError, match="FUTURE_OFFER_EVIDENCE"):
        accept(state, receipt(state, 0, now + timedelta(seconds=5)))
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    assert not rank_offers(state, now=now + timedelta(days=1), config=AIConfig()).ranked


def test_search_encodes_query_and_does_not_mutate_caller_identity(now):
    state = plan(now)
    assert state.tasks[0].visible is True
    assert state.tasks[0].deadline_at == state.deadline_at
    assert state.tasks[0].url == "https://a.example/search?q=Example+Phone+1+128GB+black"
    assert identity(brand=" EXAMPLE ").matches(identity())
    assert not identity(attributes={"storage": "128GB"}).matches(identity())


@pytest.mark.parametrize(
    "message",
    [
        "find cheapest across websites",
        "amazon flipkart compare",
        "websites par sasta search kro",
    ],
)
def test_cross_store_requests_are_not_saved_product_comparison(message):
    result = asyncio.run(BasicInterpreter().interpret(message, None))
    assert result.intent == "market_search"


def dialogue(now):
    from shopping_ai import Conversation, Orchestrator, Principal, ShoppingAI
    from shopping_ai.providers import MockProvider

    conversation = Conversation(Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)))
    principal = Principal(owner_id="owner1", session_id="session1")
    return conversation, principal, conversation.start(principal, language="en").state


def begin(conversation, principal, state, now):
    return conversation.begin_market_search(
        state,
        principal,
        identity=identity(),
        delivery_context="201001",
        stores=tuple(task.store for task in plan(now).tasks),
        expected_version=state.version,
    )


def test_dialogue_search_plan_to_final_offer_reply(now):
    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    assert reply.status == "ready_for_search" and len(reply.search_tasks) == 2
    assert reply.action is None and reply.market_result is None
    first = receipt(reply.state.active_market, 0, now, shipping="50")
    progress = conversation.accept_market_receipt(
        reply.state,
        principal,
        first,
        expected_version=reply.state.version,
    )
    assert progress.status == "working" and not progress.search_tasks
    assert not progress.market_result.cheapest_offer_ids
    second = receipt(progress.state.active_market, 1, now)
    final = conversation.accept_market_receipt(
        progress.state,
        principal,
        second,
        expected_version=progress.state.version,
    )
    assert final.status == "complete" and not final.search_tasks
    assert final.market_result.cheapest_offer_ids == ("offer1",)
    assert final.speech_text == final.market_result.speech_text
    assert final.speech_text != final.message
    assert len(final.state.history) <= 12


def test_dialogue_market_cannot_be_overwritten_or_replayed(now):
    from shopping_ai import ConversationTurn, Principal
    from shopping_ai.conversation import ConversationError

    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    with pytest.raises(ConversationError, match="ACTIVE_MARKET_SEARCH"):
        begin(conversation, principal, reply.state, now)
    with pytest.raises(ConversationError, match="STALE_CONVERSATION_VERSION"):
        conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, 0, now),
            expected_version=state.version,
        )
    with pytest.raises(ConversationError, match="ACCESS_DENIED"):
        conversation.accept_market_receipt(
            reply.state,
            Principal(owner_id="other", session_id="session1"),
            receipt(reply.state.active_market, 0, now),
            expected_version=reply.state.version,
        )
    paused = asyncio.run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(request_id="turn1", message="add to cart"),
            expected_version=reply.state.version,
        )
    )
    assert paused.status == "paused" and paused.state.active_market == reply.state.active_market
    assert not paused.search_tasks and paused.action is None
    stopped = asyncio.run(
        conversation.respond(
            paused.state,
            principal,
            ConversationTurn(request_id="turn2", message="stop"),
            expected_version=paused.state.version,
        )
    )
    assert stopped.status == "cancelled" and stopped.state.active_market is None
    with pytest.raises(ConversationError, match="NO_ACTIVE_MARKET_SEARCH"):
        conversation.accept_market_receipt(
            stopped.state,
            principal,
            receipt(reply.state.active_market, 0, now),
            expected_version=stopped.state.version,
        )


def test_new_search_rejects_late_receipt_from_completed_search(now):
    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    old_receipt = receipt(reply.state.active_market, 0, now)
    for index in range(2):
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, index, now),
            expected_version=reply.state.version,
        )
    restarted = begin(conversation, principal, reply.state, now)
    with pytest.raises(ValueError, match="RECEIPT_BINDING_MISMATCH"):
        conversation.accept_market_receipt(
            restarted.state,
            principal,
            old_receipt,
            expected_version=restarted.state.version,
        )


def test_cheapest_followup_refreshes_market_evidence_without_redispatch(now):
    from shopping_ai import ConversationTurn

    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    for index in range(2):
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, index, now),
            expected_version=reply.state.version,
        )
    followup = asyncio.run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(request_id="followup", message="kaunsa sasta hai"),
            expected_version=reply.state.version,
        )
    )
    assert followup.market_result.cheapest_offer_ids == ("offer0", "offer1")
    assert followup.comparison is None and not followup.search_tasks and followup.action is None
    conversation.orchestrator.ai.clock = lambda: now + timedelta(days=1)
    expired = asyncio.run(
        conversation.respond(
            followup.state,
            principal,
            ConversationTurn(request_id="expired", message="cheapest"),
            expected_version=followup.state.version,
        )
    )
    assert not expired.market_result.cheapest_offer_ids
    assert not expired.market_result.ranked and not expired.search_tasks


def test_deadline_settlement_preserves_received_offers_and_rejects_late_results(now):
    from shopping_ai.market import expire_search

    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    with pytest.raises(ValueError, match="SEARCH_NOT_EXPIRED"):
        expire_search(
            state,
            owner_id=state.owner_id,
            session_id=state.session_id,
            expected_version=state.version,
            now=state.deadline_at - timedelta(microseconds=1),
        )
    with pytest.raises(ValueError, match="SEARCH_EXPIRED"):
        accept(state, receipt(state, 1, now), now=state.deadline_at)
    # Ranking alone must never call an overdue search still 'searching'.
    overdue = rank_offers(state, now=state.deadline_at, config=AIConfig())
    assert overdue.status == "partial" and overdue.unresolved_store_ids == ("b",)
    settled = expire_search(
        state,
        owner_id=state.owner_id,
        session_id=state.session_id,
        expected_version=state.version,
        now=state.deadline_at,
    )
    assert settled.receipts[0] == state.receipts[0]
    assert settled.receipts[1].status == "timed_out"
    assert settled.version == state.version + 1
    result = rank_offers(settled, now=state.deadline_at, config=AIConfig())
    assert result.ranked[0].offer.offer_id == "offer0"
    assert not result.cheapest_offer_ids and "b" in result.message
    repeated = expire_search(
        settled,
        owner_id=state.owner_id,
        session_id=state.session_id,
        expected_version=settled.version,
        now=state.deadline_at,
    )
    assert repeated == settled


def test_expiration_checks_owner_version_and_clock(now):
    from shopping_ai.market import expire_search

    state = plan(now)
    kwargs = dict(
        owner_id=state.owner_id,
        session_id=state.session_id,
        expected_version=state.version,
        now=state.deadline_at,
    )
    for updates, code in (
        ({"owner_id": "other"}, "SEARCH_OWNER_MISMATCH"),
        ({"session_id": "other"}, "SEARCH_OWNER_MISMATCH"),
        ({"expected_version": 1}, "SEARCH_VERSION_CONFLICT"),
        ({"now": now.replace(tzinfo=None)}, "Invalid search clock"),
    ):
        with pytest.raises(ValueError, match=code):
            expire_search(state, **(kwargs | updates))


def test_conversation_settles_expired_search_and_can_start_again(now):
    from shopping_ai import ConversationTurn

    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    conversation.orchestrator.ai.clock = lambda: reply.state.active_market.deadline_at
    expired = conversation.expire_market_search(
        reply.state, principal, expected_version=reply.state.version
    )
    assert expired.status == "complete" and expired.market_result.status == "partial"
    assert all(r.status == "timed_out" for r in expired.state.active_market.receipts)
    assert not expired.search_tasks and expired.action is None
    # A normal turn also settles the expired checkpoint without a timer callback.
    followup = asyncio.run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(
                request_id="overdue",
                message="cheapest",
            ),
            expected_version=reply.state.version,
        )
    )
    assert followup.market_result.status == "partial"
    assert len(followup.state.active_market.receipts) == 2
    old_id = followup.state.active_market.search_id
    restarted = begin(conversation, principal, followup.state, now)
    assert restarted.state.active_market.search_id != old_id
    assert len(restarted.search_tasks) == 2


def test_timeout_config_and_checkpoint_binding_are_validated(now):
    from shopping_ai.market import MarketSearch

    state = plan(now)
    for update in (
        {"deadline_at": now},
        {"deadline_at": now + timedelta(seconds=601)},
        {"tasks": (state.tasks[0], state.tasks[0])},
        {
            "receipts": (
                SearchReceipt.model_validate(
                    receipt(state, 0, now).model_dump()
                    | {
                        "owner_id": "other",
                    }
                ),
            )
        },
        {"receipts": (receipt(state, 0, now), receipt(state, 0, now))},
    ):
        with pytest.raises(ValueError):
            MarketSearch.model_validate(state.model_dump() | update)
    for value in (0, 601, True, 1.5):
        with pytest.raises(ValueError):
            AIConfig(search_timeout_seconds=value)


def test_timeout_status_cannot_be_injected_as_browser_receipt(now):
    state = plan(now)
    item = SearchReceipt.model_validate(
        receipt(state, 0, now).model_dump()
        | {
            "status": "timed_out",
            "offers": (),
        }
    )
    with pytest.raises(ValueError, match="only by expire_search"):
        accept(state, item)


def test_hinglish_speech_keeps_partial_coverage_and_discount_limits(now):
    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    result = rank_offers(state, now=now, config=AIConfig(), language="hi-Latn")
    assert "cheapest confirm nahi hai" in result.speech_text
    assert "discounts deduct nahi kiye" in result.speech_text
    assert "complete results nahi mile" in result.speech_text
    assert not result.cheapest_offer_ids
    assert "+ delivery" in result.message and "+ delivery" not in result.speech_text


def test_many_ties_have_bounded_display_and_speech_without_losing_offers(now):
    state = plan_search(
        search_id="many",
        owner_id="owner1",
        session_id="session1",
        identity=identity(),
        currency="INR",
        delivery_context="201001",
        now=now,
        stores=tuple(
            Store(
                store_id=f"store{i}" + "x" * 94,
                origin=f"https://s{i}.example",
                search_path="/search",
                query_parameter="q",
            )
            for i in range(6)
        ),
    )
    base = receipt(plan(now), 0, now).offers[0]
    for site, task in enumerate(state.tasks):
        offers = tuple(
            Offer.model_validate(
                base.model_dump()
                | {
                    "offer_id": f"o{site}_{i}",
                    "snapshot_id": f"s{site}_{i}",
                    "url": task.store.origin + f"/product/{i}",
                }
            )
            for i in range(20)
        )
        state = accept(
            state,
            SearchReceipt(
                search_id=state.search_id,
                owner_id=state.owner_id,
                session_id=state.session_id,
                task_id=task.task_id,
                delivery_context=state.delivery_context,
                status="complete",
                offers=offers,
            ),
        )
    result = rank_offers(state, now=now, config=AIConfig())
    assert len(result.ranked) == len(result.cheapest_offer_ids) == 120
    assert len(result.speech_text) < 1500 and len(result.message) < 4096
    assert "120 offers" in result.speech_text
    for task in state.tasks:
        assert result.speech_text.count(task.store.store_id) == 1


def test_market_summary_is_the_text_sent_to_speech_adapter(now):
    from shopping_ai.voice import AudioClip, VoiceConversation

    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    for index in range(2):
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, index, now),
            expected_version=reply.state.version,
        )
    spoken = []

    class Speech:
        async def transcribe(self, clip, *, language):
            pytest.fail("Speaking an existing reply must not run STT")

        async def synthesize(self, text, *, language):
            spoken.append(text)
            return AudioClip(format="wav", data=b"fake")

    speech = Speech()
    result = asyncio.run(VoiceConversation(conversation, speech, speech).speak(reply, principal))
    assert result.status == "complete"
    assert spoken == [reply.market_result.speech_text]
    assert spoken[0] != reply.message and "https://" not in spoken[0]
    assert reply.market_result.ranked[0].offer.url.startswith("https://")


@pytest.mark.parametrize(
    "updates,reasons",
    [
        ({"shipping": None}, {"unknown_total_cost"}),
        ({"extra_tax_and_fees": None}, {"unknown_total_cost"}),
        ({"currency": "USD"}, {"currency_mismatch"}),
        ({"in_stock": None}, {"stock_unknown"}),
        ({"in_stock": False}, {"out_of_stock"}),
        ({"identity": identity(condition="used")}, {"identity_mismatch"}),
    ],
)
def test_exclusions_explain_each_unranked_offer(now, updates, reasons):
    state = plan(now)
    state = accept(state, receipt(state, 0, now, **updates))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.excluded_offer_ids == ("offer0",)
    assert result.exclusions[0].store_id == "a"
    assert result.exclusions[0].offer_id == "offer0"
    assert set(result.exclusions[0].reasons) == reasons
    assert result.ranked[0].offer.offer_id == "offer1"


def test_stale_evidence_reports_reasons_without_reviving_prices(now):
    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    later = now + timedelta(seconds=AIConfig().max_snapshot_age_seconds + 1)
    result = rank_offers(state, now=later, config=AIConfig())
    assert not result.ranked and not result.cheapest_offer_ids
    assert len(result.exclusions) == 2
    assert all(item.reasons == ("stale_observation",) for item in result.exclusions)


def test_presearch_and_future_timestamps_are_rejected_without_consuming_task(now):
    state = plan(now)
    for observed, code in (
        (now - timedelta(microseconds=1), "OFFER_PREDATES_SEARCH"),
        (now + timedelta(microseconds=1), "FUTURE_OFFER_EVIDENCE"),
    ):
        with pytest.raises(ValueError, match=code):
            accept(state, receipt(state, 0, observed))
    assert state.version == 0 and not state.receipts
    corrected = accept(state, receipt(state, 0, now))
    assert corrected.version == 1 and len(corrected.receipts) == 1


def test_restored_checkpoint_rejects_duplicate_or_foreign_offer_evidence(now):
    from shopping_ai.market import MarketSearch

    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    for changes in (
        {"offer_id": "offer0"},
        {"snapshot_id": "snap0"},
        {"url": "https://evil.example/p"},
    ):
        data = state.model_dump()
        second = state.receipts[1]
        offer = Offer.model_validate(second.offers[0].model_dump() | changes)
        second = SearchReceipt.model_validate(second.model_dump() | {"offers": (offer,)})
        data["receipts"] = (state.receipts[0], second)
        with pytest.raises(ValueError):
            MarketSearch.model_validate(data)


def test_derived_ranking_contract_cannot_invent_totals_or_drop_ties(now):
    from shopping_ai.market import MarketResult, RankedOffer

    state = plan(now)
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    with pytest.raises(ValueError, match="observed price plus costs"):
        RankedOffer.model_validate(result.ranked[0].model_dump() | {"total": "1"})
    with pytest.raises(ValueError, match="retain every observed"):
        MarketResult.model_validate(result.model_dump() | {"cheapest_offer_ids": ("offer0",)})
    with pytest.raises(ValueError, match="match their reasons"):
        MarketResult.model_validate(result.model_dump() | {"excluded_offer_ids": ("unknown",)})


def set_budget(state, amount):
    from shopping_ai.market import update_budget

    return update_budget(
        state,
        amount,
        owner_id=state.owner_id,
        session_id=state.session_id,
        expected_version=state.version,
    )


def test_budget_uses_total_including_shipping_and_accepts_exact_boundary(now):
    state = set_budget(plan(now), "100")
    state = accept(state, receipt(state, 0, now, price="90", shipping="20"))
    state = accept(state, receipt(state, 1, now, price="95", shipping="5"))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.max_total == Decimal("100")
    assert result.cheapest_offer_ids == ("offer1",)
    assert result.ranked[0].total == Decimal("100")
    assert result.exclusions[0].reasons == ("over_budget",)
    assert "INR 100.00" in result.speech_text


def test_all_over_budget_offers_produce_no_recommendation(now):
    state = set_budget(plan(now), "99")
    state = accept(state, receipt(state, 0, now))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "complete"
    assert not result.ranked and not result.cheapest_offer_ids
    assert "within budget" in result.message and "lowest verified" not in result.speech_text
    assert all("over_budget" in item.reasons for item in result.exclusions)


def test_unknown_fees_do_not_rescue_an_over_budget_base_price(now):
    state = set_budget(plan(now), "200")
    state = accept(state, receipt(state, 0, now, price="300", shipping=None))
    state = accept(state, receipt(state, 1, now, price="100"))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "complete" and result.cheapest_offer_ids == ("offer1",)
    assert set(result.exclusions[0].reasons) == {"unknown_total_cost", "over_budget"}


def test_unknown_fees_below_budget_remain_unresolved(now):
    state = set_budget(plan(now), "200")
    state = accept(state, receipt(state, 0, now, price="100", shipping=None))
    state = accept(state, receipt(state, 1, now, price="150"))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.status == "partial" and not result.cheapest_offer_ids
    assert "over_budget" not in result.exclusions[0].reasons


def test_conditional_coupon_never_makes_an_offer_fit_budget(now):
    state = set_budget(plan(now), "200")
    state = accept(
        state, receipt(state, 0, now, price="210", conditional_discount_note="Bank card 30 off")
    )
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.cheapest_offer_ids == ("offer1",)
    assert result.exclusions[0].reasons == ("over_budget",)


def test_stale_and_foreign_currency_values_cannot_prove_budget_failure(now):
    state = set_budget(plan(now), "50")
    state = accept(state, receipt(state, 0, now, currency="USD"))
    state = accept(state, receipt(state, 1, now))
    result = rank_offers(state, now=now, config=AIConfig())
    assert result.exclusions[0].reasons == ("currency_mismatch",)
    stale = rank_offers(state, now=now + timedelta(days=1), config=AIConfig())
    assert all("over_budget" not in item.reasons for item in stale.exclusions)
    assert stale.status == "partial" and not stale.cheapest_offer_ids


def test_budget_change_requires_owner_and_current_market_version(now):
    from shopping_ai.market import update_budget

    state = plan(now)
    for changes in ({"owner_id": "other"}, {"session_id": "other"}, {"expected_version": 1}):
        with pytest.raises(ValueError):
            update_budget(
                state,
                "100",
                **(
                    dict(
                        owner_id=state.owner_id,
                        session_id=state.session_id,
                        expected_version=state.version,
                    )
                    | changes
                ),
            )
    with pytest.raises(ValueError):
        set_budget(state, "-1")
    updated = set_budget(state, "100")
    assert updated.version == state.version + 1 and state.max_total is None
    assert set_budget(updated, "100") == updated


def test_dialogue_budget_changes_rerank_same_evidence_without_new_search(now):
    from shopping_ai import ConversationTurn
    from shopping_ai.checkpoint import dump_checkpoint, load_checkpoint

    conversation, principal, state = dialogue(now)
    reply = begin(conversation, principal, state, now)
    for index in range(2):
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, index, now, price=str(100 + index * 50)),
            expected_version=reply.state.version,
        )
    original = reply.state.active_market
    for index, (budget, expected) in enumerate((("90", ()), ("120", ("offer0",)))):
        reply = asyncio.run(
            conversation.respond(
                reply.state,
                principal,
                ConversationTurn(
                    request_id=f"budget{index}",
                    message=f"budget {budget}",
                ),
                expected_version=reply.state.version,
            )
        )
        assert reply.market_result.cheapest_offer_ids == expected
        assert reply.state.active_market.max_total == Decimal(budget)
        assert reply.state.active_market.search_id == original.search_id
        assert reply.state.active_market.deadline_at == original.deadline_at
        assert reply.state.active_market.receipts == original.receipts
        assert not reply.search_tasks and reply.action is None and reply.navigation is None
    restored = load_checkpoint(
        dump_checkpoint(reply.state, principal),
        principal,
        conversation_id=reply.state.conversation_id,
        expected_version=reply.state.version,
    )
    assert restored.active_market.max_total == Decimal("120")


def test_new_search_inherits_budget_but_pending_search_cannot_be_overwritten(now):
    from shopping_ai import ConversationTurn

    conversation, principal, state = dialogue(now)
    saved = asyncio.run(
        conversation.respond(
            state,
            principal,
            ConversationTurn(request_id="budget", message="budget 100"),
            expected_version=state.version,
        )
    )
    reply = begin(conversation, principal, saved.state, now)
    assert reply.state.active_market.max_total == Decimal("100")
    pending = asyncio.run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(request_id="changed", message="budget 200"),
            expected_version=reply.state.version,
        )
    )
    assert pending.status == "paused"
    assert pending.state.requirements.budget == Decimal("100")
    assert pending.state.active_market == reply.state.active_market


@pytest.mark.parametrize("message", ["refresh prices", "dobara search karo", "search again"])
def test_refresh_creates_new_evidence_cycle_and_rejects_old_receipts(now, message):
    from shopping_ai import ConversationTurn

    conversation, principal, state = dialogue(now)
    conversation.stores = tuple(task.store for task in plan(now).tasks)
    reply = begin(conversation, principal, state, now)
    for index in range(2):
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            receipt(reply.state.active_market, index, now),
            expected_version=reply.state.version,
        )
    old = reply.state.active_market
    conversation.orchestrator.ai.clock = lambda: now + timedelta(days=1)
    refreshed = asyncio.run(
        conversation.respond(
            reply.state,
            principal,
            ConversationTurn(request_id="refresh", message=message),
            expected_version=reply.state.version,
        )
    )
    new = refreshed.state.active_market
    assert refreshed.status == "ready_for_search"
    assert len(refreshed.search_tasks) == 2 and not new.receipts
    assert new.identity == old.identity and new.delivery_context == old.delivery_context
    assert new.max_total == old.max_total
    assert new.search_id != old.search_id
    assert {(new.search_id, t.task_id) for t in new.tasks}.isdisjoint(
        (old.search_id, t.task_id) for t in old.tasks
    )
    assert new.created_at == now + timedelta(days=1)
    assert new.deadline_at > new.created_at
    assert not refreshed.state.market_display_ids
    assert refreshed.navigation is None and refreshed.action is None
    with pytest.raises(ValueError):
        conversation.accept_market_receipt(
            refreshed.state,
            principal,
            receipt(old, 0, now),
            expected_version=refreshed.state.version,
        )
    duplicate = asyncio.run(
        conversation.respond(
            refreshed.state,
            principal,
            ConversationTurn(request_id="again", message=message),
            expected_version=refreshed.state.version,
        )
    )
    assert duplicate.status == "paused" and not duplicate.search_tasks
    assert duplicate.state.active_market == new


def test_refresh_requires_saved_search_and_does_not_accept_negated_or_compound_requests(now):
    from shopping_ai import ConversationTurn

    conversation, principal, state = dialogue(now)
    result = asyncio.run(
        conversation.respond(
            state,
            principal,
            ConversationTurn(request_id="refresh", message="refresh prices"),
            expected_version=state.version,
        )
    )
    assert result.status == "needs_input" and not result.search_tasks
    for message in (
        "don't refresh prices",
        "refresh prices and add to cart",
        "refresh prices under 50",
    ):
        meaning = asyncio.run(BasicInterpreter().interpret(message, None))
        assert meaning.intent != "market_refresh"


def test_refresh_settles_overdue_search_and_preserves_budget(now):
    from shopping_ai import ConversationTurn
    from shopping_ai.intents import Requirements

    conversation, principal, state = dialogue(now)
    conversation.stores = tuple(task.store for task in plan(now).tasks)
    state = state.model_copy(update={"requirements": Requirements(budget="125")})
    pending = begin(conversation, principal, state, now)
    old = pending.state.active_market
    conversation.orchestrator.ai.clock = lambda: old.deadline_at
    refreshed = asyncio.run(
        conversation.respond(
            pending.state,
            principal,
            ConversationTurn(request_id="refresh", message="refresh prices"),
            expected_version=pending.state.version,
        )
    )
    assert refreshed.status == "ready_for_search"
    assert refreshed.state.active_market.max_total == Decimal("125")
    assert refreshed.state.active_market.search_id != old.search_id
    assert not refreshed.state.active_market.receipts


def test_model_cannot_refresh_from_an_unrelated_or_negated_message(now):
    from shopping_ai import ConversationTurn
    from shopping_ai.intents import Meaning

    class WrongInterpreter:
        async def interpret(self, message, awaiting):
            return Meaning(intent="market_refresh")

    conversation, principal, state = dialogue(now)
    conversation.stores = tuple(task.store for task in plan(now).tasks)
    conversation.interpreter = WrongInterpreter()
    pending = begin(conversation, principal, state, now)
    conversation.orchestrator.ai.clock = lambda: pending.state.active_market.deadline_at
    rejected = asyncio.run(
        conversation.respond(
            pending.state,
            principal,
            ConversationTurn(request_id="no-refresh", message="don't refresh prices"),
            expected_version=pending.state.version,
        )
    )
    assert rejected.status == "needs_input" and not rejected.search_tasks
    assert rejected.state.active_market.search_id == pending.state.active_market.search_id


def personal_search(
    now, *, details=True, price="18999", stock=True, currency="INR", observed_at=None
):
    from shopping_ai.market import ListingDetails

    state = plan_search(
        search_id="personal",
        owner_id="owner1",
        session_id="session1",
        identity=None,
        discovery=DiscoveryRequest(
            query="phone", category="electronics", preferences={"priority_camera": "camera quality"}
        ),
        max_total="20000",
        currency="INR",
        delivery_context="delivery not specified",
        stores=tuple(task.store for task in plan(now).tasks),
        now=now,
    )
    facts = (
        ListingDetails(
            document_id="observed-document",
            specs={"Primary Camera": "50MP with OIS", "Battery": "5000 mAh"},
            review_snippets=("Camera is good in daylight but blurry at night.",),
            offer_terms=(
                "10% cashback on eligible ABC credit cards, maximum INR 1000; "
                "minimum purchase INR 15000.",
            ),
            list_price="21999",
            in_stock=stock,
        )
        if details
        else None
    )
    listing = Listing(
        url="https://a.example/product/camera-phone",
        title="Captured camera phone",
        price=price,
        currency=currency,
        observed_at=observed_at or now,
        details=facts,
    )
    item = SearchReceipt(
        search_id=state.search_id,
        owner_id=state.owner_id,
        session_id=state.session_id,
        task_id=state.tasks[0].task_id,
        delivery_context=state.delivery_context,
        status="complete",
        listings=(listing,),
    )
    return accept(state, item)


def test_personal_camera_pick_quotes_facts_budget_tradeoffs_and_observed_list_difference(now):
    result = rank_offers(personal_search(now), now=now, config=AIConfig(), language="hi-Latn")
    assert not result.cheapest_offer_ids and not result.ranked
    assert len(result.recommendations) == 1
    pick = result.recommendations[0]
    assert pick.option_number == 1 and pick.source == result.unverified_listings[0]
    assert pick.priority_evidence == ("Primary Camera: 50MP with OIS",)
    assert any("blurry at night" in warning for warning in pick.tradeoffs)
    assert pick.advertised_saving == 3000
    assert pick.source.listing.price == 18999
    assert "camera" in result.preference_summary and "20000" in result.preference_summary
    assert "10% cashback" in result.speech_text
    assert "eligibility" in result.speech_text and "verify" in result.speech_text
    with pytest.raises(ValueError):
        pick.model_copy(
            update={"priority_evidence": ("Best camera in India",)}
        ).__class__.model_validate(
            pick.model_dump() | {"priority_evidence": ("Best camera in India",)}
        )
    with pytest.raises(ValueError):
        type(pick).model_validate(pick.model_dump() | {"advertised_saving": "4000"})


@pytest.mark.parametrize(
    "changes",
    [
        {"price": "20001"},
        {"price": "0"},
        {"stock": False},
        {"currency": "USD"},
        {"details": False},
    ],
)
def test_personal_picks_never_promote_unobserved_unavailable_overbudget_or_wrong_currency(
    now, changes
):
    result = rank_offers(personal_search(now, **changes), now=now, config=AIConfig())
    assert not result.recommendations and not result.cheapest_offer_ids


def test_expired_personal_facts_and_discounts_are_not_reused(now):
    state = personal_search(now)
    result = rank_offers(state, now=now + timedelta(seconds=601), config=AIConfig())
    assert not result.recommendations and not result.unverified_listings


def test_discovery_offer_question_uses_observed_conditions_without_deducting_discount(now):
    from shopping_ai.market_answers import answer_market

    state = personal_search(now)
    _, answer = answer_market(state, "costs", now=now, config=AIConfig(), language="en")
    assert answer.status == "answered" and answer.savings_amount is None
    assert len(answer.source_listings) == 1 and not answer.source_offers
    assert "10% cashback" in answer.message and "maximum INR 1000" in answer.message
    assert "18999" in answer.message and "17999" not in answer.message
    assert "not deducted" in answer.speech_text
    _, expired = answer_market(
        state, "costs", now=now + timedelta(seconds=601), config=AIConfig(), language="en"
    )
    assert expired.status == "needs_input" and not expired.source_listings
