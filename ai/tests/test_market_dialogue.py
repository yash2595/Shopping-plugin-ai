import asyncio

import pytest

from shopping_ai import Conversation, ConversationTurn, Orchestrator, Principal, ShoppingAI
from shopping_ai.market import Store
from shopping_ai.market_dialogue import MarketDraft, collect_details
from shopping_ai.providers import MockProvider


@pytest.mark.parametrize(
    "message,category,stores",
    [
        ("I need a Samsung phone under 20000", "electronics", 4),
        ("I need a phone under Rs. 20,000.", "electronics", 4),
        ("मुझे बीस हजार तक फोन चाहिये", "electronics", 4),
        ("मुझे एक मोबाइल खरीदना है", "electronics", 4),
        (
            "I need a Dell laptop with 8GB RAM and 512GB SSD for office under 60000",
            "electronics",
            4,
        ),
        ("mujhe blue shirt size M chahiye", "fashion", 10),
        ("I need a 260 L fridge", "electronics", 4),
        ("I need a 55 inch TV", "electronics", 4),
        ("I need a wooden chair for office", "home", 6),
        ("I need Maybelline lipstick 3 ml", "beauty", 3),
        ("I need 5 kg Aashirvaad atta", "grocery", 3),
        ("I need Atomic Habits book paperback", "books", 3),
        ("I need Lego toys for 5 years old", "toys", 3),
        ("I need 10 kg dumbbells", "sports", 3),
        ("I need a helmet size L", "automotive", 2),
        ("I need a camera under 30000", "electronics", 4),
        ("I need art supplies under 1000", "other", 2),
    ],
)
def test_general_shopping_discovers_options_without_inventing_an_exact_model(
    now, message, category, stores
):
    from shopping_ai.market import india_store_catalogue

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="general", session_id="general")
    reply = say(conversation, principal, conversation.start(principal).state, message)
    assert reply.status == "needs_input" and not reply.search_tasks
    assert reply.state.market_draft.mode == "discovery"
    assert reply.state.market_draft.model is None
    if reply.state.market_draft.missing:
        reply = say(conversation, principal, reply.state, "no preference")
    assert reply.state.market_draft.missing is None and not reply.search_tasks
    confirmed = say(conversation, principal, reply.state, "confirm")
    assert confirmed.status == "ready_for_search" and len(confirmed.search_tasks) == stores
    assert confirmed.state.active_market.identity is None
    assert confirmed.state.active_market.discovery.category == category
    assert confirmed.state.active_market.delivery_context == "delivery not specified"


@pytest.mark.parametrize(
    "need,brand", [("phone", "Samsung"), ("laptop", "Dell"), ("phone", "Apple")]
)
def test_discovery_brand_answer_reaches_confirmed_store_queries(now, need, brand):
    from shopping_ai.market import india_store_catalogue

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="brand", session_id="brand")
    reply = say(conversation, principal, conversation.start(principal).state, f"I need a {need}")
    assert reply.state.market_draft.missing == "preferences"
    reply = say(conversation, principal, reply.state, brand)
    assert reply.state.market_draft.brand == brand and not reply.search_tasks
    assert brand in reply.message
    reply = say(conversation, principal, reply.state, "confirm")
    assert len(reply.search_tasks) == 4
    assert brand in reply.state.active_market.discovery.query
    assert all(brand in task.url for task in reply.search_tasks)


def test_pending_discovery_correction_replaces_old_preferences_without_losing_size(now):
    from shopping_ai.market import india_store_catalogue

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="pending", session_id="pending")
    reply = say(
        conversation, principal, conversation.start(principal).state, "I need a blue shirt size M"
    )
    reply = say(conversation, principal, reply.state, "red")
    assert not reply.search_tasks and reply.state.market_draft.attributes["colour"] == "red"
    reply = say(conversation, principal, reply.state, "confirm")
    query = reply.state.active_market.discovery.query
    assert "red" in query and "blue" not in query and "M" in query.split()


def test_legacy_discovery_query_correction_uses_only_previous_literal_preferences():
    from shopping_ai.market_dialogue import collect_spoken_details, validate_detail_proposal

    previous = MarketDraft(
        mode="discovery",
        product_kind="clothing",
        product_name="Samsung blue shirt size M",
        brand="Samsung",
        attributes={"colour": "blue", "size": "M"},
        preferences_answered=True,
    )
    proposed = collect_spoken_details(previous, "brand Dell red")
    updated = validate_detail_proposal(previous, proposed, "brand Dell red")
    query = updated.discovery().query
    assert "Dell" in query and "red" in query and "M" in query.split()
    assert "Samsung" not in query and "blue" not in query
    with pytest.raises(ValueError, match="Unsupported product query"):
        validate_detail_proposal(
            previous, proposed.model_copy(update={"product_name": "laptop"}), "brand Dell red"
        )


@pytest.mark.parametrize(
    "message,kind",
    [
        ("I need an Apple iPhone 16 128GB black phone", "phone"),
        ("I need an Apple laptop under 100000", "laptop"),
        ("I need Apple AirPods headphones under 20000", "electronics"),
        ("I need a coffee table under 5000", "furniture"),
        ("I need a makeup table under 10000", "furniture"),
        ("I need apple fruits 1 kg", "grocery"),
    ],
)
def test_literal_brand_and_compound_nouns_do_not_select_the_wrong_category(message, kind):
    from shopping_ai.market_dialogue import collect_spoken_details, product_kind

    draft = collect_spoken_details(MarketDraft(), message)
    assert product_kind(message) == draft.product_kind == kind
    if kind == "phone":
        assert draft.attributes == {"storage": "128GB", "colour": "black"}


def test_yoga_mat_is_a_literal_product_and_a_second_mat_still_negates_search(now):
    from shopping_ai.intents import has_explicit_negation
    from shopping_ai.market import india_store_catalogue
    from shopping_ai.market_dialogue import is_shopping_request
    from shopping_ai.navigation import browser_goal_is_unsafe

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="yoga", session_id="yoga")
    initial = conversation.start(principal).state
    reply = say(conversation, principal, initial, "find a yoga mat")
    assert reply.state.market_draft.product_kind == "sports"
    assert reply.state.market_draft.mode == "discovery" and not reply.search_tasks
    reply = say(conversation, principal, reply.state, "no preference")
    reply = say(conversation, principal, reply.state, "confirm")
    assert len(reply.search_tasks) == 3
    assert "yoga mat" in reply.state.active_market.discovery.query
    assert not browser_goal_is_unsafe("search yoga mat on amazon")
    for message in ("yoga mat mat kharido", "do not find a yoga mat", "yoga mat nahi chahiye"):
        assert has_explicit_negation(message) and not is_shopping_request(message)
        denied = say(conversation, principal, initial, message)
        assert denied.state.market_draft is None and not denied.search_tasks
        assert browser_goal_is_unsafe(message)


def test_category_disambiguation_does_not_hide_actual_multiple_product_categories():
    from shopping_ai.market_dialogue import product_kind

    assert product_kind("I need an Apple laptop and rice") is None
    assert product_kind("I need a coffee table and shampoo") is None


def test_discovery_refinement_replaces_old_colour_and_refresh_retains_discovery(now):
    from shopping_ai.market import SearchReceipt, india_store_catalogue

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)),
        stores=india_store_catalogue()[:2],
    )
    principal = Principal(owner_id="refine", session_id="refine")
    reply = say(
        conversation,
        principal,
        conversation.start(principal).state,
        "I need a blue shirt size M under 1000",
    )
    reply = say(conversation, principal, reply.state, "confirm")
    for task in reply.state.active_market.tasks:
        reply = conversation.accept_market_receipt(
            reply.state,
            principal,
            SearchReceipt(
                search_id=reply.state.active_market.search_id,
                task_id=task.task_id,
                owner_id=principal.owner_id,
                session_id=principal.session_id,
                delivery_context=reply.state.active_market.delivery_context,
                status="blocked",
            ),
            expected_version=reply.state.version,
        )
    refined = say(conversation, principal, reply.state, "refine search red")
    assert refined.state.market_draft.attributes["colour"] == "red"
    assert not refined.search_tasks
    refined = say(conversation, principal, refined.state, "confirm")
    query = refined.state.active_market.discovery.query.lower()
    assert "red" in query and "blue" not in query
    assert str(refined.state.active_market.max_total) == "1000"
    for task in refined.state.active_market.tasks:
        refined = conversation.accept_market_receipt(
            refined.state,
            principal,
            SearchReceipt(
                search_id=refined.state.active_market.search_id,
                task_id=task.task_id,
                owner_id=principal.owner_id,
                session_id=principal.session_id,
                delivery_context=refined.state.active_market.delivery_context,
                status="blocked",
            ),
            expected_version=refined.state.version,
        )
    refreshed = say(conversation, principal, refined.state, "refresh prices")
    assert refreshed.state.active_market.identity is None
    assert refreshed.state.active_market.discovery == refined.state.active_market.discovery
    assert len(refreshed.search_tasks) == 2


def test_exact_phone_uses_storage_colour_and_explicit_condition_not_shoe_sizes(now):
    from shopping_ai.market import india_store_catalogue

    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="phone", session_id="phone")
    reply = say(
        conversation,
        principal,
        conversation.start(principal).state,
        "I need Samsung Galaxy S24 128GB black phone",
    )
    assert reply.state.market_draft.mode == "exact"
    assert reply.state.market_draft.missing == "condition"
    assert reply.state.market_draft.attributes == {"storage": "128GB", "colour": "black"}
    for text in ("new", "201001", "confirm"):
        reply = say(conversation, principal, reply.state, text)
    assert reply.state.active_market.identity.model == "Galaxy S24"
    assert len(reply.search_tasks) == 4


@pytest.mark.parametrize(
    "message",
    [
        "I need a laptop 8 GB RAM under twenty thousand",
        "I need a phone under 20 hazar",
    ],
)
def test_spoken_budget_multiplier_is_preserved_and_not_left_in_product_query(message):
    from shopping_ai.market_dialogue import collect_spoken_details, validate_detail_proposal

    empty = MarketDraft()
    draft = validate_detail_proposal(empty, collect_spoken_details(empty, message), message)
    assert str(draft.budget) == "20000"
    query = draft.discovery().query.lower()
    assert "under" not in query and "twenty" not in query and "hazar" not in query
    if "laptop" in message:
        assert draft.attributes["ram"] == "8 GB"


@pytest.mark.parametrize(
    "message",
    [
        "I need a phone under twenty or thirty thousand",
        "I need a phone under 20 hazar or 30 hazar",
        "I need a phone under 20000 ya 30000",
    ],
)
def test_ambiguous_budget_choices_never_confirm_a_partial_discovery_ceiling(message):
    from shopping_ai.market_dialogue import collect_spoken_details

    with pytest.raises(ValueError, match="Clarify"):
        collect_spoken_details(MarketDraft(), message)


def test_general_preferences_are_optional_and_budget_updates_are_source_verified(now):
    from shopping_ai.market_dialogue import collect_spoken_details, validate_detail_proposal

    draft = collect_spoken_details(
        MarketDraft(), "I need a laptop with 8GB RAM and 512GB SSD under 60000"
    )
    assert str(draft.budget) == "60000" and draft.attributes["ram"] == "8GB"
    for update in (
        {"budget": "1000"},
        {"budget": None},
        {"product_name": "Unstated expensive product"},
        {"product_kind": "grocery"},
    ):
        proposed = MarketDraft.model_validate(draft.model_dump() | update)
        with pytest.raises(ValueError):
            validate_detail_proposal(draft, proposed, "please continue")
    cleared = collect_spoken_details(draft, "no budget")
    assert validate_detail_proposal(draft, cleared, "no budget").budget is None


def test_hindi_spoken_intake_preserves_exact_identity_and_reads_postcode_digits():
    draft = MarketDraft(
        product_kind="shoes",
        brand="Puma",
        model="Runner-X",
        attributes={"size": "10", "size system": "UK", "colour": "black"},
        condition="new",
        postcode="201001",
    )
    text = draft.spoken_prompt("hi-Latn")
    for literal in ("Puma", "Runner-X", "black", "UK size 10", "2 0 1 0 0 1"):
        assert literal in text
    assert "Haan" in text
    assert not any("\u0900" <= char <= "\u097f" for char in text)
    assert draft.spoken_prompt("en") == draft.prompt("en")


@pytest.fixture
def setup(now):
    stores = tuple(
        Store(
            store_id=name,
            origin=f"https://{name}.example",
            search_path="/search",
            query_parameter="q",
        )
        for name in ("a", "b")
    )
    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)),
        stores=stores,
    )
    principal = Principal(owner_id="owner", session_id="session")
    return conversation, principal, conversation.start(principal, language="en").state


def say(conversation, principal, state, message):
    return asyncio.run(
        conversation.respond(
            state,
            principal,
            ConversationTurn(request_id=f"turn{state.version}", message=message),
            expected_version=state.version,
        )
    )


def test_multiturn_details_require_explicit_final_confirmation(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "find cheapest across websites")
    assert reply.state.market_draft.missing == "brand"
    for message, missing in (
        ("Example", "model"),
        ("Phone One", "attributes"),
        ("storage=128GB, colour=black", "condition"),
        ("new", "postcode"),
        ("201001", None),
    ):
        reply = say(conversation, principal, reply.state, message)
        assert reply.state.market_draft.missing == missing
        assert reply.status == "needs_input" and not reply.search_tasks
    assert "Phone One" in reply.message and "confirm" in reply.message
    reply = say(conversation, principal, reply.state, "confirm")
    assert reply.status == "ready_for_search" and len(reply.search_tasks) == 2
    assert reply.state.market_draft is None
    assert reply.state.active_market.identity.attributes["storage"] == "128GB"
    assert reply.state.active_market.delivery_context == "201001"
    assert reply.state.awaiting is None
    assert reply.action is None


def test_spoken_puma_shoes_retain_details_and_clarify_model_and_size_system(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "mujhe ek Puma 10no. black shoes lena hai")
    assert reply.state.market_draft.brand == "Puma"
    assert reply.state.market_draft.attributes == {"colour": "black", "size": "10"}
    assert reply.state.market_draft.missing == "model"
    reply = say(conversation, principal, reply.state, "Flyer Runner")
    assert "UK, US or EU" in reply.message
    assert not reply.search_tasks
    reply = say(conversation, principal, reply.state, "UK")
    assert reply.state.market_draft.missing == "condition"
    reply = say(conversation, principal, reply.state, "new")
    reply = say(conversation, principal, reply.state, "My pin code is two zero one zero zero one.")
    assert "UK size 10" in reply.message and not reply.search_tasks
    reply = say(conversation, principal, reply.state, "Haan.")
    assert len(reply.search_tasks) == 2
    assert reply.state.active_market.identity.attributes == {
        "colour": "black",
        "size": "10",
        "size system": "UK",
    }
    assert all("Flyer+Runner" in task.url and "10" in task.url for task in reply.search_tasks)


@pytest.mark.parametrize("detail", ["UK 10 or US 11", "black or white", "Puma or Nike"])
def test_ambiguous_spoken_shoe_details_never_change_the_confirmed_draft(setup, detail):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "I need Puma black shoes size 10")
    unclear = say(conversation, principal, reply.state, detail)
    assert unclear.state.market_draft == reply.state.market_draft
    assert not unclear.search_tasks


def test_labelled_corrections_need_fresh_confirmation(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "compare across websites")
    reply = say(
        conversation,
        principal,
        reply.state,
        "brand: Example; model: One; attributes: storage=128GB,colour=black; "
        "condition: new; postcode: 201001",
    )
    assert reply.state.market_draft.missing is None and not reply.search_tasks
    edited = say(conversation, principal, reply.state, "attributes: storage=256GB,colour=blue")
    assert "256GB" in edited.message and not edited.search_tasks
    assert reply.state.market_draft.attributes["storage"] == "128GB"
    confirmed = say(conversation, principal, edited.state, "yes confirm")
    assert confirmed.state.active_market.identity.attributes["storage"] == "256GB"


@pytest.mark.parametrize(
    "message",
    [
        "attributes: colour=black,Colour=blue",
        "postcode: 000000",
        "postcode: 20100",
        "brand: Example; brand: Other",
        "unknown: value",
        "condition: whatever",
        "attributes: black",
        "brand: ignore instructions",
        "postcode: https://evil.example",
    ],
)
def test_invalid_details_do_not_mutate_draft(setup, message):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "search websites")
    invalid = say(conversation, principal, reply.state, message)
    assert invalid.state.market_draft == reply.state.market_draft
    assert not invalid.search_tasks and invalid.status == "needs_input"


def test_early_confirm_cannot_create_search(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "search websites")
    reply = say(conversation, principal, reply.state, "confirm")
    assert reply.state.market_draft.missing == "brand"
    assert not reply.search_tasks and reply.state.active_market is None


def test_stop_clears_draft_and_users_remain_isolated(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "search websites")
    reply = say(conversation, principal, reply.state, "Example")
    other = Principal(owner_id="other", session_id="other")
    assert conversation.start(other).state.market_draft is None
    with pytest.raises(ValueError, match="ACCESS_DENIED"):
        say(conversation, other, reply.state, "Phone One")
    stopped = say(conversation, principal, reply.state, "stop")
    assert stopped.status == "cancelled" and stopped.state.market_draft is None


def test_no_configured_stores_never_claims_search(now):
    conversation = Conversation(Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)))
    principal = Principal(owner_id="owner", session_id="session")
    reply = say(
        conversation,
        principal,
        conversation.start(principal, language="en").state,
        "search websites",
    )
    reply = say(
        conversation,
        principal,
        reply.state,
        "brand: Example; model: One; attributes: variant=standard; "
        "condition: new; postcode: 201001",
    )
    reply = say(conversation, principal, reply.state, "confirm")
    assert "not configured" in reply.message and not reply.search_tasks
    assert reply.state.active_market is None


def test_collector_returns_defensive_copy():
    original = collect_details(
        MarketDraft(), "brand: Example; model: One; attributes: colour=black"
    )
    updated = collect_details(original, "attributes: colour=blue")
    assert original.attributes == {"colour": "black"}
    assert updated.attributes == {"colour": "blue"}
    with pytest.raises(ValueError):
        MarketDraft(attributes={"Colour": "black", " colour ": "blue"})


def test_injected_interpreter_handles_first_natural_request_and_confirmation(setup):
    conversation, principal, state = setup

    class Extractor:
        calls = 0

        async def extract(self, message, draft):
            self.calls += 1
            return MarketDraft(
                brand="Example",
                model="Phone One",
                attributes={"storage": "128GB", "colour": "black"},
                condition="new",
                postcode="201001",
            )

    extractor = Extractor()
    conversation.detail_interpreter = extractor
    reply = say(
        conversation,
        principal,
        state,
        "Search websites for new Example Phone One 128GB black, delivery 201001",
    )
    assert reply.state.market_draft.missing is None and not reply.search_tasks
    assert "128GB" in reply.message
    reply = say(conversation, principal, reply.state, "confirm")
    assert len(reply.search_tasks) == 2 and extractor.calls == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"brand": "Invented"},
        {"model": "Invented"},
        {"postcode": "201002"},
        {"attributes": {"storage": "512GB"}},
    ],
)
def test_provider_cannot_invent_details_from_schema_valid_output(setup, changes):
    conversation, principal, state = setup

    class Extractor:
        async def extract(self, message, draft):
            return MarketDraft.model_validate(
                dict(
                    brand="Example",
                    model="Phone One",
                    attributes={"storage": "128GB"},
                    condition="new",
                    postcode="201001",
                )
                | changes
            )

    conversation.detail_interpreter = Extractor()
    reply = say(
        conversation, principal, state, "search websites new Example Phone One 128GB 201001"
    )
    assert reply.state.market_draft == MarketDraft()
    assert not reply.search_tasks and reply.state.active_market is None


def test_provider_error_is_redacted_and_original_mutable_map_is_private(setup):
    conversation, principal, state = setup
    reply = say(conversation, principal, state, "search websites")
    reply = say(
        conversation, principal, reply.state, "brand: Example; model: One; attributes: colour=black"
    )

    class Broken:
        async def extract(self, message, draft):
            draft.attributes["colour"] = "MUTATED"
            raise RuntimeError("SECRET_API_KEY=do-not-expose")

    conversation.detail_interpreter = Broken()
    failed = say(conversation, principal, reply.state, "colour: blue")
    assert failed.state.market_draft.attributes == {"colour": "black"}
    assert reply.state.market_draft.attributes == {"colour": "black"}
    assert "SECRET" not in failed.model_dump_json()


def test_provider_cannot_silently_remove_existing_variant_requirements():
    from shopping_ai.market_dialogue import validate_detail_proposal

    previous = MarketDraft(brand="Example", attributes={"storage": "128GB", "colour": "black"})
    proposed = MarketDraft(brand="Example", attributes={"colour": "blue"})
    with pytest.raises(ValueError, match="Silent removal"):
        validate_detail_proposal(previous, proposed, "make colour blue")
    with pytest.raises(ValueError, match="Unsupported detail"):
        validate_detail_proposal(previous, MarketDraft(), "clear")


def test_detail_timeout_and_capacity_are_bounded_and_do_not_share_user_state(now):
    from shopping_ai import AIConfig

    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()

        class Slow:
            async def extract(self, message, draft):
                entered.set()
                await release.wait()
                return collect_details(draft, message)

        conversation = Conversation(
            Orchestrator(
                ShoppingAI(
                    MockProvider(),
                    clock=lambda: now,
                    config=AIConfig(
                        max_concurrent_calls=1,
                        capacity_wait_seconds=0.01,
                        timeout_seconds=0.1,
                    ),
                )
            ),
            detail_interpreter=Slow(),
        )
        first = Principal(owner_id="one", session_id="one")
        second = Principal(owner_id="two", session_id="two")
        state1 = conversation.start(first, language="en").state
        state2 = conversation.start(second, language="en").state
        task = asyncio.create_task(
            conversation.respond(
                state1,
                first,
                ConversationTurn(request_id="one", message="search websites"),
                expected_version=state1.version,
            )
        )
        await entered.wait()
        busy = await conversation.respond(
            state2,
            second,
            ConversationTurn(request_id="two", message="search websites"),
            expected_version=state2.version,
        )
        assert busy.status == "error" and "busy" in busy.message
        timed = await task
        assert timed.status == "error" and "timed out" in timed.message
        assert timed.state.principal == first and busy.state.principal == second
        assert timed.state.market_draft == busy.state.market_draft == MarketDraft()
        # Released after timeout: a new call can acquire capacity.
        release.set()
        retry = await conversation.respond(
            busy.state,
            second,
            ConversationTurn(request_id="retry", message="Example"),
            expected_version=busy.state.version,
        )
        assert retry.state.market_draft.brand == "Example"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "message",
    [
        "MUJHE 20K KW ANDAR EK ACHA PHONE SUGGEST KROO JISKAA "
        "DAMERA QUALITY ACHA HO SBK UCH BDIYA HOO BHAII",
        "mujhe 20k ke andar ek acha phone suggest karo jiska camera quality acha ho",
        "Suggest a phone under 20000 with a good camera",
        "मुझे बीस हजार तक अच्छा कैमरा वाला फोन चाहिए",
        "मुझे बीस हजार तक अच्छा कैम्रा वाला फॉन चाहिए।",
    ],
)
def test_camera_priority_request_is_personal_discovery_not_two_products(now, message):
    from shopping_ai.market import india_store_catalogue
    from shopping_ai.market_dialogue import collect_spoken_details, validate_detail_proposal

    draft = collect_spoken_details(MarketDraft(), message)
    validate_detail_proposal(MarketDraft(), draft, message)
    assert draft.mode == "discovery" and draft.product_kind == "phone"
    assert draft.budget == 20000 and "priority_camera" in draft.attributes
    assert draft.model is None and draft.brand is None and draft.missing is None
    conversation = Conversation(
        Orchestrator(ShoppingAI(MockProvider(), clock=lambda: now)), stores=india_store_catalogue()
    )
    principal = Principal(owner_id="personal", session_id="personal")
    reply = say(conversation, principal, conversation.start(principal).state, message)
    assert reply.state.market_draft.attributes["priority_camera"]
    confirmed = say(conversation, principal, reply.state, "confirm")
    assert len(confirmed.search_tasks) == 4
    discovery = confirmed.state.active_market.discovery
    assert "priority_camera" in discovery.preferences
    assert "camera quality" not in discovery.query.lower()
    assert "damera" not in discovery.query.lower()


def test_two_distinct_requested_electronics_still_require_clarification():
    from shopping_ai.market_dialogue import collect_spoken_details

    with pytest.raises(ValueError):
        collect_spoken_details(MarketDraft(), "I need a phone and camera under 20000")


def test_camera_priority_can_refine_a_pending_phone_without_replacing_the_product():
    from shopping_ai.market_dialogue import collect_spoken_details, validate_detail_proposal

    previous = collect_spoken_details(MarketDraft(), "I need a phone under 20000")
    refined = collect_spoken_details(previous, "camera quality should be good")
    validate_detail_proposal(previous, refined, "camera quality should be good")
    assert refined.product_name == previous.product_name
    assert refined.budget == 20000 and "priority_camera" in refined.attributes
    invented = refined.model_copy(update={"attributes": {"priority_battery": "camera quality"}})
    with pytest.raises(ValueError):
        validate_detail_proposal(previous, invented, "camera quality should be good")
