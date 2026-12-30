"""Grocery/recipe saathi: samagri, matra hisaab, ghar-me-hai, cart gate.

Keemat invent kabhi nahi, kharidna kabhi nahi, emergency hamesha pehle.
"""

import asyncio

from shopping_ai.brain import rules_classify
from shopping_ai.grocery_saathi import (
    build_grocery_plan,
    match_page_offers,
    understand_grocery,
)
from shopping_ai.intents import BasicInterpreter


def test_biryani_4_logo_samagri_aur_matra():
    u = understand_grocery("biryani banani hai 4 logo ke liye")
    assert u is not None and u.dish == "veg_biryani" and u.servings == 4
    assert u.complete and not u.negated and u.clarification is None
    plan = build_grocery_plan(u.dish, u.servings)
    assert plan["ok"] and plan["dish_name"] == "Veg Biryani"
    names = [e["name"] for e in plan["shopping_list"]]
    assert "Basmati chawal" in names and "Pyaaz" in names
    chawal = next(e for e in plan["shopping_list"] if e["key"] == "basmati_chawal")
    assert chawal["qty"] == 500 and chawal["qty_label"] == "500 gram"
    # Optional cheezein alag, zabardasti list me nahi.
    assert {e["key"] for e in plan["optional_list"]} == {"hara_dhaniya", "kesar"}
    assert any("andaza" in line for line in plan["white_box"])
    # Keemat plan me kahin nahi — wo sirf page saboot se aati hai.
    assert "price" not in str(plan["shopping_list"])


def test_matra_logo_ke_hisaab_se_badhti_hai():
    plan8 = build_grocery_plan("veg_biryani", 8)
    chawal = next(e for e in plan8["shopping_list"] if e["key"] == "basmati_chawal")
    assert chawal["qty"] == 1000 and chawal["qty_label"] == "1 kg"
    plan2 = build_grocery_plan("veg_biryani", 2)
    chawal2 = next(e for e in plan2["shopping_list"] if e["key"] == "basmati_chawal")
    assert chawal2["qty"] == 250


def test_ghar_me_hai_to_list_se_hatta_hai():
    u = understand_grocery(
        "chicken biryani banana hai char logo ke liye, chawal aur pyaaz ghar me hai"
    )
    assert u is not None and u.dish == "chicken_biryani" and u.servings == 4
    # Dish ke naam wala chicken ghar-me-hai nahi gina gaya.
    assert set(u.have_at_home) == {"basmati_chawal", "pyaaz"}
    plan = build_grocery_plan(u.dish, u.servings, have_at_home=u.have_at_home)
    keys = {e["key"] for e in plan["shopping_list"]}
    assert "basmati_chawal" not in keys and "pyaaz" not in keys
    assert "chicken" in keys
    assert {e["key"] for e in plan["removed_have_at_home"]} == {
        "basmati_chawal",
        "pyaaz",
    }


def test_aadhi_matra_ghar_me_to_bachi_hui_hi_list_me():
    u = understand_grocery("khichdi banani hai 4 logo ke liye, 100 gram chawal ghar me hai")
    assert u is not None and u.slots.get("have_partial") == {"chawal": 100.0}
    plan = build_grocery_plan(
        u.dish,
        u.servings,
        have_at_home=u.have_at_home,
        have_partial=u.slots["have_partial"],
    )
    chawal = next(e for e in plan["shopping_list"] if e["key"] == "chawal")
    assert chawal["qty"] == 150  # 250 chahiye, 100 ghar me
    assert "bacha hua" in chawal["note"]
    # Kaafi matra ghar me ho to poora hat jata hai.
    plan_full = build_grocery_plan(
        "khichdi", 4, have_at_home=("chawal",), have_partial={"chawal": 500.0}
    )
    assert "chawal" not in {e["key"] for e in plan_full["shopping_list"]}


def test_nahi_hai_wala_ghar_me_hai_nahi_banta():
    u = understand_grocery("biryani banani hai 4 logo ke liye par chawal nahi hai ghar me")
    assert u is not None and "basmati_chawal" not in u.have_at_home


def test_allergy_wali_cheez_hatti_hai_wajah_ke_saath():
    u = understand_grocery("poha banana hai 2 logo ke liye, moongphali se allergy hai")
    assert u is not None and u.excluded == ("moongphali",)
    plan = build_grocery_plan(u.dish, u.servings, excluded=u.excluded)
    assert "moongphali" not in {e["key"] for e in plan["shopping_list"]}
    assert plan["removed_excluded"][0]["key"] == "moongphali"
    assert any("allergy" in line for line in plan["white_box"])


def test_adhura_ho_to_sawaal_guess_nahi():
    u = understand_grocery("dal tadka ki recipe batao")
    assert u is not None and u.dish == "dal_tadka" and u.servings is None
    assert u.clarification and "Kitne logo" in u.clarification
    assert not u.complete
    u2 = understand_grocery("recipe batao")
    assert u2 is not None and u2.dish is None and u2.clarification
    u3 = understand_grocery("biryani banani hai 100 logo ke liye")
    assert u3 is not None and u3.servings is None and u3.clarification


def test_negation_aur_cart_mana():
    u = understand_grocery("biryani mat banao")
    assert u is not None and u.negated and not u.complete and not u.cart_requested
    u2 = understand_grocery("khichdi banani hai 4 logo ke liye, cart me mat dalna")
    assert u2 is not None and not u2.negated and not u2.cart_requested


def test_cart_sirf_confirmation_gate_tak_kharidna_kabhi_nahi():
    u = understand_grocery("paneer butter masala 6 logo ke liye bana do aur cart me dal do")
    assert u is not None and u.cart_requested and u.complete
    plan = build_grocery_plan(u.dish, u.servings, cart_requested=True)
    proposal = plan["cart_proposal"]
    assert proposal["requires_confirmation"] is True
    assert proposal["executed"] is False
    assert "kharidna" in proposal["note"]
    # Order/kharidne ki baat par bhi purchase proposal nahi banta.
    intent = asyncio.run(rules_classify("biryani banani hai 4 logo ke liye, order kar do"))
    assert intent.intent == "grocery_recipe"
    assert intent.dangerous_action is None
    assert "kharidna main nahi" in intent.understood.casefold()


def test_page_saboot_bina_keemat_nahi():
    plan = build_grocery_plan("veg_biryani", 4)
    result = match_page_offers(
        plan,
        [
            {"title": "Basmati Rice 1kg", "price": 145, "source_url": "https://shop.example/rice"},
            {"title": "Basmati Rice 5kg", "price": 649, "source_url": "https://shop.example/rice5"},
            {"title": "Onion 1kg", "price": None, "source_url": "https://shop.example/onion"},
            {"title": "Tamatar 500g", "price": "40", "source_url": "https://shop.example/tamatar"},
            {"title": "Dahi 400g", "price": 35, "source_url": ""},
        ],
    )
    matched = {m["key"]: m for m in result["matched"]}
    # Sabse sasta saboot wala; bina keemat/source wala offer gina nahi.
    assert matched["basmati_chawal"]["price"] == 145
    assert matched["basmati_chawal"]["options_seen"] == 2
    assert "pyaaz" not in matched and "tamatar" not in matched
    assert "dahi" not in matched
    assert result["total_is_partial"] is True
    assert result["matched_total_inr"] == 145
    assert all("invent nahi" in m["note"] for m in result["missing"])
    assert result["cart_proposal"]["executed"] is False
    assert result["cart_proposal"]["requires_confirmation"] is True


def test_anjaani_dish_par_imaandaar_mana():
    plan = build_grocery_plan("pizza", 4)
    assert plan["ok"] is False and "galat samagri nahi" in plan["reason"]
    assert build_grocery_plan("veg_biryani", 0)["ok"] is False
    assert build_grocery_plan("veg_biryani", 51)["ok"] is False


def test_veg_bola_to_chicken_nahi():
    u = understand_grocery("chicken biryani banani hai 4 logo ke liye, hum veg hain")
    assert u is not None and u.dish == "veg_biryani"


def test_brain_routing_slots_aur_emergency_pehle():
    intent = asyncio.run(rules_classify("biryani banani hai 4 logo ke liye"))
    assert (intent.skill, intent.intent) == ("shopping", "grocery_recipe")
    assert intent.slots.dish == "veg_biryani" and intent.slots.servings == 4
    assert intent.dangerous_action is None and not intent.clarification_question

    cart = asyncio.run(
        rules_classify("paneer butter masala 6 logo ke liye bana do aur cart me dal do")
    )
    # Cart dusra (pending) kaam hai; uska dangerous primary grocery
    # par nahi chipakta (audit niyam), apni baari par proposal aayega.
    assert cart.dangerous_action is None
    assert cart.pending_tasks

    negated = asyncio.run(rules_classify("biryani mat banao"))
    assert negated.intent == "grocery_recipe" and negated.negated
    assert negated.dangerous_action is None

    emergency = asyncio.run(
        rules_classify("chest pain ho raha hai, biryani banani hai 4 logo ke liye")
    )
    assert emergency.intent == "emergency" and emergency.dangerous_action is None

    # Sirf dish ka naam recipe irada nahi hai; aam shopping bhi nahi tootta.
    assert understand_grocery("biryani") is None
    shopping = asyncio.run(rules_classify("jute chahiye 2000 ke andar"))
    assert shopping.intent == "requirements"


def test_basic_interpreter_bhi_grocery_pehchanta_hai():
    meaning = asyncio.run(BasicInterpreter().interpret("biryani banani hai 4 logo ke liye", None))
    assert meaning.intent == "grocery_recipe"


def test_banao_aur_cart_dal_grocery_nahi_bante():
    # "draft banao" email hai, "list banao" aam list hai — banane
    # wala shabd akela recipe nahi banta, dish ya pakka sanket chahiye.
    assert understand_grocery("sirf draft banao, bhejna mat abhi") is None
    assert understand_grocery("meri list banao") is None
    # "cart me dal do" ka dal kriya hai, dal tadka dish nahi —
    # earbuds cart me dalna aam shopping hi rahega.
    assert (
        understand_grocery(
            "agar daam 12000 se kam hai to hare earbuds cart me dal do, warna rehne do"
        )
        is None
    )
    # Asal dal ki baat ab bhi pakdi jati hai.
    assert understand_grocery("dal tadka banana hai 4 logo ke liye") is not None
    assert understand_grocery("khana banana hai, samagri batao") is not None
