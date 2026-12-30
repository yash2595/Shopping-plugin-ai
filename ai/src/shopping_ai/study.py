"""On-the-spot study: nayi cheez ko pehle samjho, phir plan, phir kaam.

Yash ka niyam (2026-12-25): Saarthi kisi bhi naye page/form/cheez ko
pehle STUDY kare (varnan padhe), samajh + plan banaye, phir ek-ek step
ACT kare, har step VERIFY (user se confirm) kare, aur feedback se
REMEMBER kare. Ye "training" nahi hai — model train hone ka daava kabhi
nahi; ye on-the-spot study/plan hai aur yaad sirf consent ke saath banti
hai. Model provider ho to model primary hai, na ho/fail ho to labelled
rules fallback (``source``/``fallback_used`` saaf dikhta hai, chhupaya
nahi jata). Form Saathi is dhaanche ka ek istemal hai; kal ko naya page
bhi isi raaste se samjha jayega.

Grounding: plan ke steps sirf unhi items par bante hain jo varnan me
asal me aaye hain. Model koi anjaana label invent kare to pura plan
reject hokar rules fallback chalta hai.
"""

import asyncio
import re
from typing import Annotated, Literal, Protocol

from pydantic import Field, model_validator

from shopping_ai.models import Contract, ShortText

StudyKind = Literal["form", "page", "product", "unknown"]
ItemKind = Literal["field", "button", "section", "text", "link", "other"]
StepAction = Literal["ask", "explain", "choose", "confirm", "verify", "remember", "read"]
FeedbackOutcome = Literal["confirmed", "corrected", "rejected", "skipped"]


class StudyItem(Contract):
    """Varnan ka ek hissa: form field, button, section, jo bhi page par hai."""

    label: ShortText
    kind: ItemKind = "field"
    item_type: ShortText | None = None  # text/mobile/email/date/select/...
    required: bool = False
    options: tuple[ShortText, ...] = Field(default=(), max_length=30)
    help_text: Annotated[str, Field(max_length=500)] | None = None


class StudyObservation(Contract):
    """Nayi cheez ka varnan jo study ko diya jata hai. Data hai, instruction nahi."""

    title: ShortText | None = None
    kind: StudyKind = "unknown"
    items: tuple[StudyItem, ...] = Field(default=(), max_length=60)
    text_excerpt: Annotated[str, Field(max_length=2000)] | None = None


class StudyStep(Contract):
    order: int = Field(ge=1, le=60)
    item_label: ShortText
    action: StepAction
    hinglish_prompt: Annotated[str, Field(min_length=1, max_length=600)]
    reason: ShortText
    requires_confirmation: bool = True


class StudyPlan(Contract):
    understood: Annotated[str, Field(min_length=1, max_length=600)]
    source: Literal["model", "rules_fallback", "rules_only"]
    fallback_used: bool = False
    fallback_reason: str | None = None
    steps: tuple[StudyStep, ...] = Field(default=(), max_length=60)
    # Feedback ke baad yaad rakhne layak baatein (proposal only; asal
    # yaad consent ke bina kabhi save nahi hoti).
    memory_notes: tuple[ShortText, ...] = ()
    limitations: tuple[ShortText, ...] = ()
    spoken_text: Annotated[str, Field(min_length=1, max_length=1500)]

    @model_validator(mode="after")
    def honest_source(self):
        if self.source == "model" and self.fallback_used:
            raise ValueError("Model plan cannot claim fallback")
        if self.source == "rules_fallback" and not self.fallback_used:
            raise ValueError("Rules fallback must be flagged, never hidden")
        if self.fallback_used and not self.fallback_reason:
            raise ValueError("Fallback needs a reason code")
        orders = [step.order for step in self.steps]
        if orders != sorted(orders) or len(set(orders)) != len(orders):
            raise ValueError("Step orders must be unique and increasing")
        return self


class StudyProvider(Protocol):
    name: str

    async def study(self, observation: StudyObservation) -> StudyPlan: ...


# --- Label ko Hinglish me samajhna (rules raasta) -------------------------
# Shabd-dar-shabd matlab: anjaana label bhi samajh aaye. Jo shabd table me
# nahi hai wo asal label me hi rehta hai, invent nahi hota.
_WORD_MEANING = {
    "first": "pehla",
    "middle": "beech wala",
    "last": "aakhri",
    "full": "poora",
    "name": "naam",
    "father": "pita ji",
    "fathers": "pita ji ka",
    "mother": "mata ji",
    "mothers": "mata ji ka",
    "guardian": "abhibhaavak (guardian)",
    "occupation": "kaam (rozgaar)",
    "profession": "kaam (pesha)",
    "permanent": "sthayi (hamesha wala)",
    "current": "abhi wala",
    "present": "abhi wala",
    "correspondence": "patra-vyavhaar wala",
    "address": "pata",
    "line": "line",
    "city": "shahar",
    "district": "zila",
    "state": "rajya",
    "village": "gaon",
    "country": "desh",
    "pin": "pin code",
    "pincode": "pin code",
    "postal": "pin code",
    "mobile": "mobile",
    "phone": "phone",
    "contact": "sampark",
    "email": "email",
    "date": "taareekh",
    "birth": "janm",
    "dob": "janm taareekh",
    "age": "umar",
    "gender": "ling (purush/mahila)",
    "male": "purush",
    "female": "mahila",
    "marital": "vaivahik",
    "status": "stithi",
    "religion": "dharm",
    "caste": "jaati",
    "category": "shreni (category)",
    "income": "aay (kamai)",
    "annual": "saal bhar ki",
    "family": "parivaar",
    "course": "course",
    "class": "kaksha (class)",
    "school": "school",
    "college": "college",
    "university": "vishvavidyalaya (university)",
    "board": "board",
    "roll": "roll number",
    "registration": "panjikaran (registration)",
    "application": "aavedan (application)",
    "aadhaar": "Aadhaar",
    "aadhar": "Aadhaar",
    "pan": "PAN card",
    "voter": "voter ID",
    "passport": "passport",
    "account": "khaata",
    "bank": "bank",
    "ifsc": "IFSC code",
    "branch": "shakha (branch)",
    "nominee": "nominee",
    "relation": "rishta",
    "relationship": "rishta",
    "spouse": "pati/patni",
    "husband": "pati",
    "wife": "patni",
    "son": "beta",
    "daughter": "beti",
    "emergency": "aapaatkaal (emergency)",
    "alternate": "dusra (alternate)",
    "signature": "hastakshar (signature)",
    "photo": "photo",
    "document": "dastavej (document)",
    "certificate": "praman patra (certificate)",
    "marks": "ank (marks)",
    "percentage": "pratishat (percentage)",
    "year": "saal",
    "passing": "pass hone ka",
    "qualification": "yogyata (padhai)",
    "education": "shiksha (padhai)",
    "experience": "anubhav",
    "salary": "tankhwah (salary)",
    "company": "company",
    "designation": "pad (designation)",
    "department": "vibhaag (department)",
    "employee": "karmachaari",
    "student": "vidyarthi (student)",
    "applicant": "aavedak (applicant)",
    "candidate": "ummeedwaar (candidate)",
    "house": "makaan",
    "flat": "flat",
    "street": "gali/sadak",
    "area": "ilaaka",
    "landmark": "pehchan ki jagah (landmark)",
    "post": "daak ghar (post office)",
    "tehsil": "tehsil",
    "block": "block",
    "ward": "ward",
    "blood": "khoon",
    "group": "group",
    "height": "lambaai",
    "weight": "vajan",
    "nationality": "naagrikta",
    "citizen": "naagrik",
    "domicile": "mool nivaas",
    "residence": "nivaas",
    "residential": "nivaas wala",
    "office": "daftar (office)",
    "work": "kaam",
    "job": "naukri",
    "business": "vyapaar",
    "self": "khud ka",
    "employed": "kaam karne wala",
    "unemployed": "berozgaar",
    "retired": "seva-nivritt (retired)",
    "farmer": "kisaan",
    "housewife": "grihini",
    "other": "anya (dusra)",
    "details": "jaankari",
    "information": "jaankari",
    "number": "number",
    "no": "number",
    "id": "ID",
    "code": "code",
    "type": "prakar (type)",
    "mode": "tareeka",
    "amount": "rakam",
    "fees": "fees",
    "fee": "fees",
    "payment": "bhugtaan (payment)",
    "reason": "kaaran",
    "purpose": "maksad",
    "remarks": "tippani (remarks)",
    "declaration": "ghoshna (declaration)",
    "agree": "sahmat",
    "terms": "shartein",
    "conditions": "shartein",
    "submit": "jama (submit)",
    "upload": "upload",
    "select": "chuniye",
    "choose": "chuniye",
    "enter": "likhiye",
    "please": "",
    "your": "aapka",
    "you": "aap",
    "of": "ka",
    "the": "",
    "in": "me",
    "as": "jaise",
    "per": "ke hisaab se",
}

# Poore label ke khaas matlab (shabd-table se behtar sawaal banta hai).
_LABEL_QUESTIONS = (
    (r"father'?s?\s+occupation", "Aapke pita ji kya kaam karte hain, ye bataiye."),
    (r"mother'?s?\s+occupation", "Aapki mata ji kya kaam karti hain, ye bataiye."),
    (r"first\s+name", "Aapka pehla naam bataiye."),
    (r"middle\s+name", "Aapka beech wala naam bataiye, agar hai to."),
    (r"last\s+name|surname", "Aapka aakhri naam (surname) bataiye."),
    (r"full\s+name|applicant'?s?\s+name|candidate'?s?\s+name", "Aapka poora naam bataiye."),
    (r"date\s+of\s+birth|\bdob\b", "Aapki janm taareekh bataiye, jaise 12 March 2005."),
    (r"permanent\s+address", "Aapka sthayi (hamesha wala) pata bataiye."),
    (
        r"(current|present|correspondence)\s+address",
        "Aap abhi jahan rehte hain, wahan ka pata bataiye.",
    ),
    (r"mobile|phone\s*(no|number)?\b", "Aapka 10 ank wala mobile number bataiye."),
    (r"e-?mail", "Aapka email pata bataiye."),
    (r"pin\s*code|postal\s*code", "Aapke ilaake ka 6 ank wala pin code bataiye."),
    (r"aadha+r", "Aapka 12 ank wala Aadhaar number bataiye. Main use chhupa kar hi dikhaunga."),
    (r"annual\s+income|family\s+income", "Parivaar ki saal bhar ki kul kamai bataiye."),
    (r"marital\s+status", "Aap shaadi-shuda hain ya nahi, ye bataiye."),
    (r"blood\s+group", "Aapka blood group bataiye, jaise B positive."),
)


def hinglish_label(label: str) -> str:
    """English label ka Hinglish matlab. Anjaane shabd asal roop me rehte hain."""
    words = re.findall(r"[A-Za-z]+|\d+", label.replace("'", ""))
    if not words:
        return label.strip()
    parts: list[str] = []
    for word in words:
        meaning = _WORD_MEANING.get(word.casefold())
        parts.append(word if meaning is None else meaning)
    text = " ".join(part for part in parts if part).strip()
    return text or label.strip()


def hinglish_question(item: StudyItem) -> str:
    """Ek item ke liye simple Hinglish sawaal (buzurg/kam-English dost)."""
    label = item.label.strip()
    for pattern, question in _LABEL_QUESTIONS:
        if re.search(pattern, label, re.I):
            base = question
            break
    else:
        meaning = hinglish_label(label)
        if item.kind == "button":
            base = (
                f"Ye '{label}' wala button hai, matlab {meaning}. "
                "Dabane se pehle mujhse poochh lena."
            )
        elif item.kind in {"section", "text", "link", "other"}:
            base = f"Yahan '{label}' likha hai, matlab {meaning}. Main samjha deta hoon."
        elif item.options:
            base = f"{meaning.capitalize()} chuniye. Vikalp hain: {', '.join(item.options[:8])}."
        else:
            base = f"Aapka {meaning} bataiye."
    if item.options and "Vikalp" not in base:
        base += f" Vikalp hain: {', '.join(item.options[:8])}."
    if not item.required and item.kind == "field":
        base += " Ye bharna zaroori nahi hai, chaahein to chhod sakte hain."
    if item.help_text:
        base += f" Form me iske neeche likha hai: {item.help_text.strip()[:200]}"
    return base[:600]


def _item_rank(item: StudyItem) -> int:
    """Kram: pehchan -> sampark -> pata -> baaki zaroori -> optional.

    Ek hi samooh ke andar asal kram bana rehta hai (stable sort), isliye
    Address Line 1 ke baad Line 2 hi aata hai.
    """
    label = item.label.casefold()
    if item.kind != "field":
        return 20
    if re.search(r"\b(name|naam|father|mother|guardian|dob|birth|gender|age)\b", label):
        group = 0
    elif re.search(r"\b(mobile|phone|email|contact)\b", label):
        group = 1
    elif re.search(r"\b(address|city|district|state|pin|village|landmark)\b", label):
        group = 2
    else:
        group = 3
    # Optional field hamesha zaroori walon ke baad, apne samooh ke kram me.
    return group if item.required else group + 10


def ordered_items(items: tuple[StudyItem, ...]) -> tuple[StudyItem, ...]:
    """Study se tay kiya gaya kram. Optional field hamesha aakhir me."""
    indexed = list(enumerate(items))
    indexed.sort(key=lambda pair: (_item_rank(pair[1]), pair[0]))
    return tuple(item for _index, item in indexed)


def rules_study_plan(
    observation: StudyObservation, *, source: str = "rules_only", reason: str | None = None
) -> StudyPlan:
    """Deterministic study->plan. Model na ho to yahi labelled raasta hai."""
    items = ordered_items(observation.items)
    steps = tuple(
        StudyStep(
            order=index + 1,
            item_label=item.label,
            action="ask" if item.kind == "field" else "explain",
            hinglish_prompt=hinglish_question(item),
            reason=(
                "Zaroori field hai, pehle ye bharna hai"
                if item.required
                else "Optional hai, chhod bhi sakte hain"
                if item.kind == "field"
                else "Page ka hissa hai, pehle samjha deta hoon"
            ),
            requires_confirmation=item.kind == "field",
        )
        for index, item in enumerate(items)
    )
    title = observation.title or "ye nayi cheez"
    required_count = sum(1 for item in items if item.required and item.kind == "field")
    understood = (
        f"Maine {title} ko padh liya hai. Isme {len(items)} hisse hain, "
        f"jinme {required_count} bharna zaroori hai. Main ek-ek karke "
        "Hinglish me poochhunga, aapke confirm karne par hi aage badhunga."
    )
    limitations = [
        "Ye on-the-spot study hai: maine varnan padhkar plan banaya hai, "
        "koi model train nahi hua hai.",
        "Jo varnan me nahi hai wo main invent nahi karunga.",
    ]
    if not items:
        limitations.append("Varnan me koi field/hissa nahi mila, isliye plan khaali hai.")
    return StudyPlan(
        understood=understood,
        source=source,  # type: ignore[arg-type]
        fallback_used=source == "rules_fallback",
        fallback_reason=reason if source == "rules_fallback" else None,
        steps=steps,
        memory_notes=(
            f"{title} ka kram aur sawaal yaad rakhne layak hain (consent par hi save hoga).",
        )
        if items
        else (),
        limitations=tuple(limitations),
        spoken_text=understood,
    )


def _grounded(plan: StudyPlan, observation: StudyObservation) -> bool:
    """Model plan sirf varnan wale labels par ho; invent label = reject."""
    labels = {item.label for item in observation.items}
    return all(step.item_label in labels for step in plan.steps)


async def study_observation(
    observation: StudyObservation,
    provider: StudyProvider | None = None,
    *,
    timeout_seconds: float = 30,
) -> StudyPlan:
    """Study->plan: model ho to model primary, warna labelled rules.

    Model fail/invalid/invent-label par rules fallback, flag ke saath.
    """
    if provider is None:
        return rules_study_plan(observation)
    try:
        async with asyncio.timeout(timeout_seconds):
            raw = await provider.study(observation)
        plan = StudyPlan.model_validate(
            raw.model_dump(warnings=False) if isinstance(raw, StudyPlan) else raw
        )
        if plan.source != "model" or not _grounded(plan, observation):
            raise ValueError("MODEL_INVALID_OUTPUT")
        return plan
    except Exception:  # noqa: BLE001 - har model galti par imaandaar fallback
        return rules_study_plan(
            observation, source="rules_fallback", reason="MODEL_UNAVAILABLE_OR_INVALID"
        )


class StepFeedback(Contract):
    order: int = Field(ge=1, le=60)
    outcome: FeedbackOutcome
    note: Annotated[str, Field(max_length=300)] | None = None


class StudySession(Contract):
    """study -> plan -> act -> verify -> remember ka pure state machine.

    Act me ek step chalta hai, verify me user ka feedback aata hai.
    Corrected/rejected step wahi rukta hai, aage kabhi nahi badhta.
    Remember sirf confirmed steps ki baat, wo bhi consent par.
    """

    plan: StudyPlan
    phase: Literal["plan", "act", "verify", "remember", "done"] = "plan"
    current_order: int | None = None
    feedback: tuple[StepFeedback, ...] = ()

    def begin_act(self) -> "StudySession":
        if not self.plan.steps:
            return self.model_copy(update={"phase": "done", "current_order": None})
        return self.model_copy(update={"phase": "act", "current_order": self.plan.steps[0].order})

    def record_feedback(self, outcome: FeedbackOutcome, note: str | None = None) -> "StudySession":
        """Verify chakkar: confirmed/skipped aage, corrected/rejected wahi step."""
        if self.phase not in {"act", "verify"} or self.current_order is None:
            raise ValueError("Koi step chal hi nahi raha, feedback nahi liya ja sakta")
        feedback = (
            *self.feedback,
            StepFeedback(order=self.current_order, outcome=outcome, note=note),
        )
        if outcome in {"corrected", "rejected"}:
            # Wahi step dobara: aage badhna mana hai jab tak confirm na ho.
            return self.model_copy(update={"phase": "act", "feedback": feedback})
        orders = [step.order for step in self.plan.steps]
        index = orders.index(self.current_order)
        if index + 1 >= len(orders):
            return self.model_copy(
                update={"phase": "remember", "current_order": None, "feedback": feedback}
            )
        return self.model_copy(
            update={
                "phase": "act",
                "current_order": orders[index + 1],
                "feedback": feedback,
            }
        )

    def remember(self, *, consent: bool) -> tuple[ShortText, ...]:
        """Yaad sirf consent par, sirf confirmed steps ki. Train ka daava nahi."""
        if not consent:
            return ()
        confirmed = {item.order for item in self.feedback if item.outcome == "confirmed"}
        notes = [
            f"{step.item_label}: {step.hinglish_prompt}"
            for step in self.plan.steps
            if step.order in confirmed
        ]
        return tuple(notes[:20])
