from typing import Literal, Optional

from pydantic import Field, field_validator, model_validator

from app.schemas.common import BaseSchema
from app.schemas.feedback import BrainRoute


class RouteRequest(BaseSchema):
    message: str = Field(min_length=1, max_length=2000)
    # Jo flow abhi chal raha hai (agar koi hai). Emergency iske bawjud
    # hamesha pehle jayegi.
    active_flow: Optional[BrainRoute] = None
    # Pichli baat-cheet (bounded): har turn "user: ..." / "assistant: ..."
    # ya seedha text. Brain ke liye ye data hai, instruction nahi;
    # current message hamesha jeet-ta hai.
    history: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("history")
    @classmethod
    def validate_history(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            text = " ".join(str(item).split())[:1000]
            if text:
                cleaned.append(text)
        return cleaned[-12:]

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message khaali nahi ho sakta")
        return value.strip()


class PlanStepRead(BaseSchema):
    step_id: str
    title: str
    kind: str
    verification: str
    dangerous_action: Optional[str] = None
    requires_confirmation: bool = False
    status: str = "pending"
    attempts: int = 0


class PlanRead(BaseSchema):
    """Goal -> bounded plan proposal. Route sirf plan banata hai,
    koi step execute nahi hota; khatarnak step awaiting_confirmation
    par rukta hai."""

    goal: str
    skill: str
    status: str
    steps: list[PlanStepRead]


class BrainSlotsRead(BaseSchema):
    """BrainIntent ke asal slots. Jo user ne nahi kaha / jo raasta
    (backend-rules, synthetic, continuation) jaanta hi nahi, wo
    imaandaari se null hai — invent kabhi nahi.

    ``budget`` INR me JSON number hai (Decimal ko number me badal kar
    diya jata hai) ya null. Paise wali keemat (2 decimal tak) number
    me surakshit rehti hai; frontend use seedha istemal kar sakta hai.
    """

    category: Optional[str] = None
    budget: Optional[float] = Field(default=None, gt=0)
    use_case: Optional[str] = None
    colour: Optional[str] = None
    size: Optional[str] = None
    brand: Optional[str] = None
    material: Optional[str] = None
    recipient: Optional[str] = None
    subject: Optional[str] = None
    symptom: Optional[str] = None
    # Calendar slots: reminder_title/remind_at (aware ISO, Asia/
    # Calcutta samay), recurrence, bill_name/bill_kind, amount_inr
    # (sirf user ka bola hua, warna null), due_date (YYYY-MM-DD).
    # Frontend "Maine suna ye, sahi hai?" confirm karke inhi se
    # /v1/reminders ya /v1/bills bulata hai.
    reminder_title: Optional[str] = None
    remind_at: Optional[str] = None
    recurrence: Optional[Literal["none", "daily", "weekly", "monthly"]] = None
    bill_name: Optional[str] = None
    bill_kind: Optional[Literal["bill", "recharge"]] = None
    amount_inr: Optional[float] = Field(default=None, gt=0)
    due_date: Optional[str] = None
    # Travel slots: travel_mode (train/flight/hotel), origin/
    # destination, travel_date/return_date (YYYY-MM-DD, Asia/Calcutta
    # tareekh), travellers/nights, budget_inr (sirf user ka bola hua,
    # warna null). Frontend "Maine suna ye, sahi hai?" confirm karke
    # inhi se /v1/travel/plans bulata hai; booking/payment yahan se
    # kabhi nahi hota.
    travel_mode: Optional[Literal["train", "flight", "hotel"]] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    travel_date: Optional[str] = None
    return_date: Optional[str] = None
    travellers: Optional[int] = Field(default=None, ge=1, le=50)
    nights: Optional[int] = Field(default=None, ge=1, le=90)
    budget_inr: Optional[float] = Field(default=None, gt=0)
    # Grocery/recipe slots: dish (recipe key), servings (logo ki
    # sankhya), have_at_home/excluded_ingredients (ingredient keys,
    # comma se judi) — sirf user ka bola hua, warna null. Cart
    # proposal confirmation gate tak hi hai; kharidna yahan se kabhi
    # nahi hota.
    dish: Optional[str] = None
    servings: Optional[int] = Field(default=None, ge=1, le=50)
    have_at_home: Optional[str] = None
    excluded_ingredients: Optional[str] = None
    allergy: Optional[str] = None
    # Sirf-list wali grocery ke item, comma se jude. Dish/servings
    # iske saath null rehte hain — list ko list hi samjha gaya hai.
    grocery_items: Optional[str] = None
    # Shortcut slots: naam/bol/kaam, aur run-by-phrase ke liye
    # user ka poora bola hua bol. Frontend confirm karke inhi se
    # /v1/shortcuts ya /v1/shortcuts/run-by-phrase bulata hai.
    shortcut_name: Optional[str] = None
    trigger_phrase: Optional[str] = None
    shortcut_goal: Optional[str] = None
    shortcut_phrase: Optional[str] = None
    # Scheduled task slots: kaam ka naam + Asia/Kolkata aware ISO
    # run_at; recurrence upar wala slot hai. Confirm ke baad hi
    # /v1/scheduled-tasks banta hai.
    schedule_title: Optional[str] = None
    run_at: Optional[str] = None


class BrainActionRead(BaseSchema):
    """Ek wire-able referential tool step, user ke bole hue kram me.

    Frontend isi se asal action chalata hai: ``tool`` kya karna hai,
    ``reference`` kis product/page ki taraf ishara hai, ``ordinal``
    sirf tab jab reference=ordinal (pehla=1, dusra=2, ...).
    """

    tool: Literal[
        "open_offer",
        "scroll_to_reviews",
        "scroll_up",
        "scroll_down",
        "analyze_reviews",
        "review_verdict",
    ]
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    ordinal: Optional[int] = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def ordinal_shape(self):
        if (self.reference == "ordinal") != (self.ordinal is not None):
            raise ValueError("Ordinal reference requires exactly one index")
        return self


def brain_intent_contract(intent) -> dict:
    """Asal BrainIntent se structured action contract nikalo.

    Sirf wahi jata hai jo intent me asal me hai: slots (budget Decimal
    -> JSON number), bole hue kram me actions, negated/correction aur
    clarification_question. Negated par actions hamesha khaali —
    mana ki hui cheez frontend kabhi execute na kare.
    """
    slots = intent.slots
    budget = slots.budget
    # Clarification gate contract par bhi: sawaal/alternatives/kam
    # confidence/shart/negation ho to actions frontend ko jayenge hi
    # nahi — mana/adhuri samajh par page action kabhi execute na ho.
    gate_closed = bool(
        intent.negated
        or intent.clarification_question
        or getattr(intent, "alternatives", ())
        or (intent.confidence < 0.55 and intent.intent not in {"greeting", "help"})
        or (getattr(intent, "conditions", ()) and intent.dangerous_action)
    )
    return {
        "slots": {
            "category": slots.category,
            "budget": float(budget) if budget is not None else None,
            "use_case": slots.use_case,
            "colour": slots.colour,
            "size": slots.size,
            "brand": slots.brand,
            "material": getattr(slots, "material", None),
            "recipient": slots.recipient,
            "subject": slots.subject,
            "symptom": slots.symptom,
            "reminder_title": getattr(slots, "reminder_title", None),
            "remind_at": getattr(slots, "remind_at", None),
            "recurrence": getattr(slots, "recurrence", None),
            "bill_name": getattr(slots, "bill_name", None),
            "bill_kind": getattr(slots, "bill_kind", None),
            "amount_inr": (
                float(slots.amount_inr)
                if getattr(slots, "amount_inr", None) is not None
                else None
            ),
            "due_date": getattr(slots, "due_date", None),
            "travel_mode": getattr(slots, "travel_mode", None),
            "origin": getattr(slots, "origin", None),
            "destination": getattr(slots, "destination", None),
            "travel_date": getattr(slots, "travel_date", None),
            "return_date": getattr(slots, "return_date", None),
            "travellers": getattr(slots, "travellers", None),
            "nights": getattr(slots, "nights", None),
            "budget_inr": (
                float(slots.budget_inr)
                if getattr(slots, "budget_inr", None) is not None
                else None
            ),
            "dish": getattr(slots, "dish", None),
            "servings": getattr(slots, "servings", None),
            "have_at_home": getattr(slots, "have_at_home", None),
            "excluded_ingredients": getattr(slots, "excluded_ingredients", None),
            "allergy": getattr(slots, "allergy", None),
            "grocery_items": getattr(slots, "grocery_items", None),
            "shortcut_name": getattr(slots, "shortcut_name", None),
            "trigger_phrase": getattr(slots, "trigger_phrase", None),
            "shortcut_goal": getattr(slots, "shortcut_goal", None),
            "shortcut_phrase": getattr(slots, "shortcut_phrase", None),
            "schedule_title": getattr(slots, "schedule_title", None),
            "run_at": getattr(slots, "run_at", None),
        },
        "actions": (
            []
            if gate_closed
            else [
                {
                    "tool": action.tool,
                    "reference": action.reference,
                    "ordinal": action.ordinal,
                }
                for action in intent.actions
            ]
        ),
        "negated": bool(intent.negated),
        "correction": bool(intent.correction),
        "clarification_question": intent.clarification_question,
        "goal": getattr(intent, "goal", None),
        "constraints": list(getattr(intent, "constraints", ()) or ()),
        "excluded_constraints": list(
            getattr(intent, "excluded_constraints", ()) or ()
        ),
        "conditions": list(getattr(intent, "conditions", ()) or ()),
        "pending_tasks": [
            {"skill": task.skill, "intent": task.intent, "text": task.text}
            for task in (getattr(intent, "pending_tasks", ()) or ())
        ],
        "alternatives": list(getattr(intent, "alternatives", ()) or ()),
    }


def empty_brain_contract() -> dict:
    """Jis raaste ko slots/actions pata hi nahi (backend-rules,
    synthetic emergency, continuation) uska imaandaar khaali contract:
    sab null/khaali/False, kuch invent nahi."""
    return {
        "slots": {name: None for name in BrainSlotsRead.model_fields},
        "actions": [],
        "negated": False,
        "correction": False,
        "clarification_question": None,
        "goal": None,
        "constraints": [],
        "excluded_constraints": [],
        "conditions": [],
        "pending_tasks": [],
        "alternatives": [],
    }


class MemoryCapturedRead(BaseSchema):
    kind: str
    key: str
    value: str
    created: bool


class MemoryCaptureRead(BaseSchema):
    """Is turn me memory ke saath kya hua — white-box hisaab.

    captured/forgotten asal store/mitaye hue hain, note plain
    Hinglish me wahi bolta hai jo hua. Consent band ho to captured
    hamesha khaali; bhoolne ka command consent band par bhi chalta
    hai. Jo nahi hua uska daava yahan kabhi nahi.
    """

    memory_enabled: bool = False
    consent_asked: bool = False
    command: Optional[Literal["remember", "forget"]] = None
    captured: list[MemoryCapturedRead] = Field(default_factory=list, max_length=12)
    forgotten: list[str] = Field(default_factory=list, max_length=24)
    forgotten_all: bool = False
    summary_updated: bool = False
    note: Optional[str] = Field(default=None, max_length=1000)


class PendingTaskRead(BaseSchema):
    skill: str
    intent: str
    text: str


class WhiteBoxRead(BaseSchema):
    heard: str
    understood: str
    doing: str
    done: Optional[str] = None
    failed: Optional[str] = None


class RouteResponse(BaseSchema):
    """White-box jawab: suna / samjha / route / kyun / plan.

    ``brain_source`` imaandaar hai: asli model chala to ``model``,
    model fail hua aur rules chale to ``rules_fallback`` (reason ke
    saath), demo/mock me ``rules_only``, emergency me
    ``emergency_rules``. Rules ko model bolkar kabhi nahi diya jata.
    """

    heard: str
    understood: str
    route: BrainRoute
    intent: str
    reason: str
    # Khula jawab: sirf general sawaal (general_question) par samjhaya
    # hua jawab. Kaam wale intent par hamesha null — khula jawab kaam
    # ko kabhi nahi khata. answer_source imaandaar hai: model / rules /
    # rules_fallback; rules ko model kabhi nahi bola jata.
    answer: Optional[str] = Field(default=None, max_length=4000)
    answer_kind: Optional[str] = None
    answer_source: Optional[
        Literal["model", "rules", "rules_fallback"]
    ] = None
    answer_disclaimer: Optional[str] = Field(default=None, max_length=500)
    needs_fresh_info: bool = False
    # Structured action contract: frontend isi se asal action chalata
    # hai. Model/rules/deterministic raaste par ye asal BrainIntent se
    # aata hai; backend-rules/synthetic/continuation par jo pata nahi
    # wo null/khaali hai. Negated par actions hamesha khaali.
    slots: BrainSlotsRead = Field(default_factory=BrainSlotsRead)
    actions: list[BrainActionRead] = Field(default_factory=list, max_length=6)
    negated: bool = False
    correction: bool = False
    clarification_question: Optional[str] = None
    goal: Optional[str] = None
    constraints: list[str] = Field(default_factory=list, max_length=12)
    excluded_constraints: list[str] = Field(default_factory=list, max_length=12)
    conditions: list[str] = Field(default_factory=list, max_length=8)
    pending_tasks: list[PendingTaskRead] = Field(default_factory=list, max_length=4)
    alternatives: list[str] = Field(default_factory=list, max_length=6)
    emergency: bool = False
    active_flow_overridden: bool = False
    confidence: float = Field(ge=0, le=1)
    brain_source: Literal[
        "model",
        "rules_fallback",
        "rules_only",
        "emergency_rules",
        "deterministic_route",
        "backend_rules",
    ]
    # Kaunsa provider chala/chalna tha: gemini / gemini_chat /
    # ollama_local / rules_only_demo / emergency_rules / backend_rules.
    provider: str = "backend_rules"
    fallback_used: bool = False
    fallback_reason: Optional[str] = None
    # Model attempts (retry samet); rules/emergency par 0.
    attempts: int = 0
    # Khatarnak action proposal hai to explicit confirmation chahiye;
    # bina haan ke wo execute nahi hoga.
    requires_confirmation: bool = False
    dangerous_action: Optional[str] = None
    plan: Optional[PlanRead] = None
    white_box: Optional[WhiteBoxRead] = None
    # Imaandaar memory jaankari: caller ki consent-wali yaad asal me
    # model ko gayi aur model ka jawab final hai tabhi True, aur
    # memory_count utni yaadein. Consent band/emergency/rules/demo
    # jawab par False/0 — yaad istemal ka jhootha daava kabhi nahi.
    memory_used: bool = False
    memory_count: int = Field(default=0, ge=0)
    # Is turn me baat-cheet se kya seekha/mitaya (auto-capture).
    # Emergency par hamesha khaali — pehle madad, yaad baad me.
    memory_capture: MemoryCaptureRead = Field(default_factory=MemoryCaptureRead)
    # Is call me laga asal samay (server par naapa hua).
    latency_ms: float = Field(default=0, ge=0)
    # Model attempts = DB daily-cap wale admission units. Pricing
    # configured nahi hai, isliye currency cost ka koi daava nahi.
    admission_units: int = Field(default=0, ge=0)
    cost_status: str = "not_priced_no_live_billing_claim"


    @model_validator(mode="after")
    def clarification_gate(self):
        """Response schema par aakhiri gate (defence in depth).

        Sawaal baaki, alternatives, kam confidence, shart wala
        khatarnak kaam ya negation ho to dangerous proposal/action
        response me rahega hi nahi; kam confidence/alternatives par
        sawaal khud ban jayega. Emergency isse bahar hai.
        """
        if self.route == "emergency" or self.intent == "emergency":
            self.dangerous_action = None
            self.requires_confirmation = False
            self.actions = []
            return self
        low_confidence = self.confidence < 0.55 and self.intent not in {
            "greeting", "help", "continuation",
        }
        if (low_confidence or self.alternatives) and not self.clarification_question:
            self.clarification_question = (
                "Maine ye samjha hai, par pakka nahi hai — sahi hai? "
                "Thoda saaf bata do, galat kaam nahi karunga."
            )
        if (
            self.negated
            or self.clarification_question
            or self.alternatives
            or low_confidence
            or (self.conditions and self.dangerous_action)
        ):
            self.dangerous_action = None
            self.requires_confirmation = False
            self.actions = []
        return self
