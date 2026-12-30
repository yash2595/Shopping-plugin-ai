import asyncio

from shopping_ai.brain_eval import load_cases, run_brain_eval


def test_eval_set_has_at_least_100_hinglish_cases_across_categories():
    cases = load_cases()
    assert len(cases) >= 100
    categories = {case.category for case in cases}
    assert {
        "shopping",
        "correction",
        "negation",
        "budget_brand_colour",
        "gift_use_case",
        "email",
        "doctor_emergency",
        "general",
        "incomplete",
        "code_switch",
        "ordinal_comparison",
        "dangerous_stop",
        "referential",
        "review_trust",
        "price_guardian",
        "form_help",
        "calendar_reminder",
        "calendar_bill",
        "travel",
        "topic_switch",
        "compound_two_tasks",
        "reference_old",
        "emotion_urgency",
        "privacy_knowledge",
    } <= categories
    assert len({case.id for case in cases}) == len(cases)


def test_brain_eval_exact_scores_without_api_key():
    report = asyncio.run(run_brain_eval())
    # Exact numbers: fake concept provider pipeline score hai, live model
    # quality nahi. Rules fallback ab in cases par fake provider ke barabar
    # hai, isliye ye eval model-vs-rules ka fark nahi dikhata; asli model
    # ka fayda sirf live eval se pata chalega (NOT VERIFIED).
    # Score badle to ye test jaan-boojh kar update karna hoga.
    # Unique round me 14 case jude (trust 4, price 4, form 6): 155 -> 169.
    # Calendar round me 18 case jude (reminder 9, bill 8, emergency 1):
    # 169 -> 187.
    # Yatra round me 16 travel case jude: 187 -> 203. Baseline sirf
    # emergency wala travel case pakadta hai: 56 -> 57.
    # Hardening round me 74 mushkil case jude (topic-switch, do-kaam,
    # purani-baat hawala, bhavna/urgency, privacy/knowledge, ghumavdaar
    # sab domain): 203 -> 277. Pehle chalane par brain 243/277, rules
    # 244/277 the; root-cause fix ke baad dono 277/277, baseline 67.
    # Convention round (2026-12-26): 5 purane case nayi pakki convention
    # se takrate hain (adhura proposal record, submit-mana partial
    # negation, draft-dikhao haan kaam) — score 277 -> 272 imaandaari
    # se, convention user ke liye hai score ke liye nahi.
    # Slot round (2026-12-27): aur 5 purane case slot-sheet convention
    # se takrate hain — ambiguous samay par reminder proposal record +
    # sawaal (3 case, pehle dangerous None tha), form submit-mana
    # partial negation negated=true (1), form_kind saaf ho to
    # clarification gate nahi, pehla field form flow poochhta hai (1).
    # Score 272 -> 267, chhupaya nahi gaya.
    # Material/greeting/live-convention round (2026-12-28 raat):
    # brain/rules 267 -> 266. Ek purana case nayi convention se
    # takrata hai; score chhupaya nahi gaya, convention user ke
    # liye hai.
    # Parity hissa 3 (2026-12-28 raat): grocery_recipe ke 10 case
    # jude (dish/servings/ghar-me-hai/allergy/cart-gate/kharidna-
    # kabhi-nahi/adhura-sawaal): 277 -> 287, brain/rules 266 ->
    # 276 (10/10 naye pass), baseline 70 -> 71 (sirf adhura
    # "recipe batao" wala pakadta hai).
    # Audit defect round (2026-12-29): shart/compound dangerous
    # null aur uljhan clarification se ek purana case ab pass hai:
    # brain/rules 276 -> 277.
    assert report.total == 287
    assert report.brain_passed == 277
    assert report.rules_passed == 277
    assert report.baseline_passed == 71
    assert report.brain_passed >= report.rules_passed > report.baseline_passed
    assert "NOT VERIFIED" in report.scope
