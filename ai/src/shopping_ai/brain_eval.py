"""Brain eval: Hinglish cases, fake/recorded provider, rules baseline.

CI me bina API key chalta hai:
    python -m shopping_ai.brain_eval
    pytest ai/tests/test_brain_eval.py

IMAANDAAR SCOPE: fake provider ek concept-normalizing nakli model hai jo
paraphrase/typo/ghuma-fira baat samajhne ka *simulation* karta hai. Iska
score pipeline ka regression score hai, live Gemini/Ollama quality ka
saboot NAHI hai. Live model NOT VERIFIED hai jab tak asli key/local model
se yehi eval na chalaya jaye.
"""

import argparse
import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path

from pydantic import Field

from shopping_ai.brain import BrainIntent, BrainInterpreter, rules_classify
from shopping_ai.intents import BasicInterpreter
from shopping_ai.models import Contract


def _default_cases_path() -> Path:
    # Repo layout me ai/evals; installed package me cwd ke aas-paas dhoondho,
    # warna purana path hi rakho taaki error saaf dikhe.
    candidates = (
        Path(__file__).resolve().parents[2] / "evals" / "hinglish_brain_cases.json",
        Path.cwd() / "ai" / "evals" / "hinglish_brain_cases.json",
        Path.cwd() / "evals" / "hinglish_brain_cases.json",
    )
    return next((path for path in candidates if path.is_file()), candidates[0])


CASES_PATH = _default_cases_path()


class EvalCase(Contract):
    id: str
    category: str
    message: str
    active_flow: str | None = None
    history: tuple[str, ...] = ()
    expect: dict


class CaseScore(Contract):
    case_id: str
    category: str
    multi_turn: bool = False
    brain_pass: bool
    rules_pass: bool
    baseline_pass: bool
    brain_got: str
    rules_got: str
    baseline_got: str


class BrainEvalReport(Contract):
    total: int
    brain_passed: int
    rules_passed: int
    baseline_passed: int
    by_category: dict[str, dict[str, int]] = Field(default_factory=dict)
    multi_turn_total: int = 0
    multi_turn_brain_passed: int = 0
    multi_turn_rules_passed: int = 0
    single_turn_total: int = 0
    single_turn_brain_passed: int = 0
    cases: tuple[CaseScore, ...] = ()
    scope: str = (
        "Fake/recorded concept provider ke saath pipeline regression score. "
        "Live Gemini/Ollama NOT VERIFIED; ye score live model quality nahi hai."
    )


def load_cases(path: Path = CASES_PATH) -> tuple[EvalCase, ...]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return tuple(EvalCase.model_validate(case) for case in data["cases"])


_NORMALIZE = (
    (r"\bchaiye\b|\bchahie\b|\bchahiye\b", "chahiye"),
    (r"\bdikhaoo\b|\bdikhaao\b", "dikhao"),
    (r"\bdaudne\b|\bdaud\b", "running"),
    (r"\bbhejdo\b", "bhej do"),
    (r"\bkardo\b", "kar do"),
    (r"\bsasti\b", "sasta"),
)


class FakeConceptProvider:
    """Recorded-style fake model: spelling/paraphrase concept samajhta hai.

    Ye asli model nahi hai. Ye sirf itna simulate karta hai ki model
    keyword-rules se zyada matlab pakadta hai, taaki brain pipeline
    (emergency-first, fallback flag, schema, dangerous-proposal) CI me
    bina key ke test ho sake.
    """

    name = "fake_concept_provider"

    async def understand(
        self,
        message: str,
        *,
        active_flow: str | None = None,
        memory_context: str | None = None,
        history: tuple[str, ...] = (),
    ) -> BrainIntent:
        text = " ".join(message.casefold().split())
        normalized = text
        for pattern, replacement in _NORMALIZE:
            normalized = re.sub(pattern, replacement, normalized)
        intent = await rules_classify(message, active_flow=active_flow, history=history)
        slots = intent.slots.model_dump(exclude_none=True)

        def make(skill, name, *, dangerous=None, correction=None, negated=None, **slot_updates):
            merged = {**slots, **slot_updates}
            # Fake model paraphrase samajhta hai, par structured samajh
            # (pending kaam, shart, dangerous proposal) gayab nahi karta —
            # warna score model ka nahi, harness ke bhoolne ka hoga.
            if dangerous is None and name == intent.intent:
                dangerous = intent.dangerous_action
            return BrainIntent(
                skill=skill,
                intent=name,
                slots=merged,
                correction=intent.correction if correction is None else correction,
                negated=intent.negated if negated is None else negated,
                dangerous_action=dangerous,
                requires_confirmation=dangerous is not None,
                reference=intent.reference,
                ordinal=intent.ordinal,
                comparison_indices=intent.comparison_indices,
                actions=intent.actions if name == intent.intent else (),
                goal=intent.goal,
                constraints=intent.constraints,
                excluded_constraints=intent.excluded_constraints,
                conditions=intent.conditions,
                pending_tasks=intent.pending_tasks,
                confidence=0.9,
                understood=intent.understood,
                clarification_question=intent.clarification_question,
            )

        # Correction me nayi value: "X nahi Y" par Y jeet-ta hai.
        if intent.correction:
            brand_fix = re.search(
                r"\b(samsung|apple|nike|puma|sony|boat)\s+nahi\s+"
                r"(samsung|apple|nike|puma|sony|boat)\b",
                text,
            )
            if brand_fix:
                return make("shopping", "requirements", brand=brand_fix.group(2))
            budget_fix = re.search(r"(\d+)\s+nahi\s+(\d+)\s+tak", text)
            if budget_fix:
                return make("shopping", "requirements", budget=Decimal(budget_fix.group(2)))
            size_fix = re.search(r"size\s+\d+\s+nahi\s+(\d+)", text)
            if size_fix:
                return make("shopping", "requirements", size=size_fix.group(1))
            colour_fix = re.search(
                r"\b(kala|neela|safed|laal|hara)\s+nahi\s+(kala|neela|safed|laal|hara)\b",
                text,
            )
            if colour_fix:
                colour = {
                    "kala": "black",
                    "neela": "blue",
                    "safed": "white",
                    "laal": "red",
                    "hara": "green",
                }[colour_fix.group(2)]
                return make("shopping", "requirements", colour=colour)
            if re.search(r"\bemail\b", text):
                return make("email", "email_draft")
            if intent.intent == "unknown":
                return make("shopping", "requirements")
            return intent
        # Paraphrase concept jo keyword rules miss karte hain.
        if re.search(r"\bkharid lo\b|\bkharidna hai\b", text) and not intent.negated:
            return make("shopping", "requirements", dangerous="purchase")
        if re.search(r"\bpehenne ko\b", text):
            return make("shopping", "requirements", category="clothing")
        if re.search(r"\blikha? ke bhejni hai\b|\bemail karna hai\b|\bmail karna hai\b", text):
            return make("email", "email_draft")
        if re.search(r"\bsalah chahiye\b", text) and re.search(r"\bdoctor\b", text):
            return make("doctor", "doctor_advice")
        if (
            re.search(r"\b(pet me|sar me|pet dard|sar dard|tabiyat kharab|neend nahi aa)\b", text)
            and intent.skill != "emergency"
            # Explicit appointment ("doctor ko dikhana hai, book kar do")
            # symptom dekhkar salah me mat badlo.
            and intent.intent != "doctor_appointment"
        ):
            # "neend nahi aa rahi" symptom hai, mana karna nahi; baaki
            # mana ("appointment book mat karo, batao") barkarar rahe.
            return make(
                "doctor",
                "doctor_advice",
                negated=False if "neend" in text else intent.negated,
            )
        if re.search(r"\bsasta dikhao\b", text):
            return make("shopping", "requirements")
        if re.search(r"\bsirf price batao\b", text):
            return make("shopping", "product_question")
        if re.search(r"\bke aas paas\b", text):
            amount = re.search(r"(\d+)\s+ke aas paas", text)
            if amount:
                # "zyada mehenga nahi" budget pasand hai, action mana nahi.
                return make(
                    "shopping",
                    "requirements",
                    budget=Decimal(amount.group(1)),
                    negated=False,
                )
        if re.search(r"^namaste\b", text) and intent.intent == "general_question":
            return make("social", "greeting")
        # Negated colour slot hatao: "kala nahi chahiye" me kala pasand nahi hai.
        # Par "kala nahi, safed dikhao" me safed haan wala rang hai, use mat hatao.
        if (
            intent.negated
            and intent.slots.colour
            and not re.search(
                r"\b(safed|neela|neeli|neele|laal|hara|hari|kaala|kaale|kaali|"
                r"white|blue|red|green|black)\b[^,]*"
                r"\b(dikhao|dikha do|chahiye)\b",
                text,
            )
        ):
            cleaned = {k: v for k, v in slots.items() if k != "colour"}
            return BrainIntent(
                skill=intent.skill,
                intent=intent.intent,
                slots=cleaned,
                correction=intent.correction,
                negated=True,
                confidence=0.9,
                understood="Samajh gaya (fake concept provider).",
            )
        return intent


def _matches(intent: BrainIntent, expect: dict) -> bool:
    if intent.skill != expect["skill"] or intent.intent != expect["intent"]:
        return False
    if intent.dangerous_action != expect.get("dangerous_action"):
        return False
    if intent.correction != expect.get("correction", False):
        return False
    if intent.negated != expect.get("negated", False):
        return False
    slots = intent.slots.model_dump(exclude_none=True)
    for key, value in expect.get("slots", {}).items():
        got = slots.get(key)
        if got is None:
            return False
        if str(got) == str(value):
            continue
        got_text, want_text = str(got).casefold(), str(value).casefold()
        # Semantic equivalence sirf asal barabari par:
        # - case ka farak (Pune vs pune, Priya vs priya)
        # - category granularity (clothing vs shirt/kurti)
        # - bill naam ka label suffix (mobile bill vs mobile; bill_kind
        #   alag slot me pehle se hai)
        # - reminder_title ke aakhir ka "hai" (train pakadni hai)
        # - subject ke aas-paas quotes
        # - symptom phrase me canonical shabd (pet me dard vs dard)
        if got_text == want_text:
            continue
        clothing = {"kurti", "saree", "t-shirt", "jeans", "clothing", "shirt", "jacket"}
        if key == "category" and got_text in clothing and want_text in clothing:
            continue
        if key == "bill_name":

            def _bill_core(value_text):
                core = value_text.replace(" ka ", " ").strip()
                return re.sub(r"\s+(?:bill|recharge|fees)$", "", core)

            if _bill_core(got_text) == _bill_core(want_text):
                continue
        if key == "reminder_title" and (
            got_text.removesuffix(" hai") == want_text.removesuffix(" hai")
        ):
            continue
        if key == "subject" and got_text.strip(" '\"") == want_text.strip(" '\""):
            continue
        # Slot convention canonical roop: beti=daughter, bukhar=fever,
        # chhutti=leave ek hi matlab hai, do alag jawab nahi.
        _synonyms = {
            "recipient": (
                {"beti", "daughter"},
                {"beta", "son"},
                {"mummy", "maa", "mother"},
                {"papa", "father"},
                {"dost", "friend"},
                {"behen", "sister"},
                {"bhai", "brother"},
                {"baccha", "bacche", "child"},
                {"sahab", "sir"},
                {"dada", "grandfather"},
            ),
            "symptom": (
                {"bukhar", "tez bukhar", "fever"},
                {"khansi", "khaansi", "cough"},
                {"pet dard", "pet me dard", "stomach pain"},
                {"sar dard", "headache"},
                {"kamar dard", "back pain"},
                {"ghutne me dard", "ghutne ka dard", "knee pain"},
                {"daant dard", "tooth pain"},
                {"kaan dard", "ear pain"},
                {"gale me dard", "gala kharab", "sore throat"},
                {"neend nahi aana", "neend", "insomnia"},
                {"ulti", "vomiting"},
                {"kamzori", "thakan", "weakness"},
                {"aankh me jalan", "eye burning"},
                {"seene me dard", "chest pain"},
                {"saans ki takleef", "breathing difficulty"},
                {"khoon beh raha hai", "bleeding"},
                {"chakkar", "dizziness"},
                {"haath me dard", "hand pain"},
                {"sujan", "swelling"},
                {"pair me sujan", "leg swelling"},
                {"munh me chhale", "mouth ulcers"},
                {"gardan akadna", "neck stiffness"},
                {"bhookh na lagna", "loss of appetite"},
                {"pair sunn padna", "leg numbness"},
                {"saans me seeti", "wheezing"},
                {"seene me jalan", "chest burning", "acidity"},
            ),
            "subject": (
                {"chhutti", "chhutti ki arzi", "leave"},
                {"tankhwah", "salary"},
                {"istifa", "resignation"},
            ),
            "category": (
                {"khilona", "toy"},
                {"kapde", "clothing"},
                {"washing_machine", "washing machine"},
            ),
            "form_kind": (
                {"aadhar", "aadhaar"},
                {"driving license", "driving licence"},
                {"voter card", "voter id"},
                {"pension", "sarkari"},
            ),
        }
        if key in _synonyms and any(
            got_text in group and want_text in group for group in _synonyms[key]
        ):
            continue
        if key == "symptom" and (
            want_text in got_text
            or got_text in want_text
            # Spelling variant ek hi symptom hai: bukhar == bukhaar
            or {got_text, want_text} <= {"bukhar", "bukhaar"}
        ):
            continue
        return False
    # Uljhan wale case me slot guess karna galat hai: khaali rehna chahiye.
    if any(key in slots for key in expect.get("slots_absent", ())):
        return False
    if "ordinal" in expect and intent.ordinal != expect["ordinal"]:
        return False
    if "reference" in expect and intent.reference != expect["reference"]:
        return False
    if "comparison_indices" in expect and (
        intent.comparison_indices is None
        or list(intent.comparison_indices) != list(expect["comparison_indices"])
    ):
        return False
    if "requires_confirmation" in expect and (
        intent.requires_confirmation != expect["requires_confirmation"]
    ):
        return False
    if "actions" in expect and [a.tool for a in intent.actions] != list(expect["actions"]):
        return False
    if "action_ordinals" in expect and [a.ordinal for a in intent.actions] != list(
        expect["action_ordinals"]
    ):
        return False
    if "pending_tasks" in expect and [
        [task.skill, task.intent] for task in intent.pending_tasks
    ] != [list(item) for item in expect["pending_tasks"]]:
        return False
    if "conditions" in expect and bool(intent.conditions) != bool(expect["conditions"]):
        return False
    if "excluded_contains" in expect and not all(
        any(want.casefold() in got.casefold() for got in intent.excluded_constraints)
        for want in expect["excluded_contains"]
    ):
        return False
    if "clarification" in expect and (
        bool(intent.clarification_question) != expect["clarification"]
    ):
        return False
    # Jawab quality: understood me ye shabd hone hi chahiye (dusra bacha
    # kaam, booking-nahi, privacy jaisi saaf baat gayab na ho).
    understood = intent.understood.casefold()
    if any(word.casefold() not in understood for word in expect.get("understood_contains", ())):
        return False
    return True


async def _baseline_intent(case: EvalCase) -> BrainIntent:
    """Purana rules-only baseline: sirf BasicInterpreter (shopping-only)."""
    meaning = await BasicInterpreter().interpret(case.message, None)
    skill = {
        "emergency": "emergency",
        "email": "email",
        "doctor": "doctor",
        "form": "form",
        "reminder": "reminder",
        "bill": "bill",
        "travel": "travel",
        "general_question": "general",
        "greeting": "social",
        "help": "social",
        "unknown": "general",
    }.get(meaning.intent, "shopping")
    name = {
        "email": "email_draft",
        "doctor": "doctor_appointment",
        "form": "form_help",
        "reminder": "reminder_create",
        "bill": "bill_query",
        "travel": "travel_search",
    }.get(meaning.intent, meaning.intent)
    intent = BrainIntent(
        skill=skill,
        intent=name,
        slots=meaning.slots.model_dump(exclude_none=True),
        reference=meaning.reference,
        ordinal=meaning.ordinal,
        actions=meaning.actions,
        confidence=0.5,
        understood="Baseline rules.",
    )
    # Baseline sirf naapne ka paimana hai, production samajh nahi:
    # schema clarification gate uske actions na kaate, warna score
    # baseline ki asal samajh nahi, gate ka asar naapega.
    return intent.model_copy(
        update={
            "actions": meaning.actions,
            "clarification_question": (
                None if name in {"unknown", "greeting", "help"} else intent.clarification_question
            ),
        }
    )


async def run_brain_eval(cases: tuple[EvalCase, ...] | None = None) -> BrainEvalReport:
    cases = cases or load_cases()
    brain = BrainInterpreter(FakeConceptProvider(), max_attempts=2, timeout_seconds=10)
    scores: list[CaseScore] = []
    by_category: dict[str, dict[str, int]] = {}
    for case in cases:
        result = await brain.understand(
            case.message, active_flow=case.active_flow, history=case.history
        )
        rules = await rules_classify(
            case.message, active_flow=case.active_flow, history=case.history
        )
        baseline = await _baseline_intent(case)
        score = CaseScore(
            case_id=case.id,
            category=case.category,
            multi_turn=bool(case.history),
            brain_pass=_matches(result.intent, case.expect),
            rules_pass=_matches(rules, case.expect),
            baseline_pass=_matches(baseline, case.expect),
            brain_got=f"{result.intent.skill}/{result.intent.intent}",
            rules_got=f"{rules.skill}/{rules.intent}",
            baseline_got=f"{baseline.skill}/{baseline.intent}",
        )
        scores.append(score)
        bucket = by_category.setdefault(
            case.category, {"total": 0, "brain": 0, "rules": 0, "baseline": 0}
        )
        bucket["total"] += 1
        bucket["brain"] += int(score.brain_pass)
        bucket["rules"] += int(score.rules_pass)
        bucket["baseline"] += int(score.baseline_pass)
    return BrainEvalReport(
        total=len(scores),
        brain_passed=sum(s.brain_pass for s in scores),
        rules_passed=sum(s.rules_pass for s in scores),
        baseline_passed=sum(s.baseline_pass for s in scores),
        by_category=by_category,
        multi_turn_total=sum(s.multi_turn for s in scores),
        multi_turn_brain_passed=sum(s.multi_turn and s.brain_pass for s in scores),
        multi_turn_rules_passed=sum(s.multi_turn and s.rules_pass for s in scores),
        single_turn_total=sum(not s.multi_turn for s in scores),
        single_turn_brain_passed=sum(not s.multi_turn and s.brain_pass for s in scores),
        cases=tuple(scores),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument(
        "--min-brain",
        type=int,
        default=0,
        help="Brain pass isse kam ho to exit 1 (CI gate)",
    )
    args = parser.parse_args()
    report = asyncio.run(run_brain_eval(load_cases(args.cases)))
    print(report.model_dump_json(indent=2))
    raise SystemExit(0 if report.brain_passed >= args.min_brain else 1)


if __name__ == "__main__":
    main()
