"""Bounded multi-step planner: goal -> steps -> har step verification.

- Steps ki seema hai (max_steps), galti par retry ki seema hai.
- Khatarnak action (cart/purchase/send/book) bina explicit confirmation
  kabhi execute nahi hota; planner use sirf proposal ki tarah rakhta hai
  aur executor ko bulata hi nahi.
- Har step ka white-box record banta hai: suna/samjha/kar raha/ho gaya/
  nahi ho paya. Executor bahar se inject hota hai; planner khud koi
  browser/cart/mail/booking action nahi karta.
"""

from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import Field, model_validator

from shopping_ai.brain import BrainIntent, DangerousAction, WhiteBoxRecord
from shopping_ai.models import Contract, Identifier, ShortText
from shopping_ai.referential import REFERENTIAL_TOOLS, TOOL_STAGE, ReferentialAction

StepKind = Literal[
    "understand",
    "ask",
    "search",
    "compare",
    "propose",
    "verify",
    "dangerous_proposal",
    # Referential UI tool step (open_offer/scroll/analyze/verdict);
    # asal tool naam PlanStep.tool me hai, frontend/backend wahi wire kare.
    "tool",
]
StepStatus = Literal[
    "pending",
    "running",
    "done",
    "failed",
    "awaiting_confirmation",
    "waiting_external",
    "skipped",
]


class PlanStep(Contract):
    step_id: Identifier
    title: ShortText
    kind: StepKind
    verification: ShortText
    dangerous_action: DangerousAction | None = None
    # Referential tool wiring: tool naam + ordinal/reference, taaki
    # frontend/backend bina guess kiye sahi product/page par action kare.
    tool: str | None = None
    ordinal: int | None = Field(default=None, ge=1, le=10, strict=True)
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    requires_confirmation: bool = False
    status: StepStatus = "pending"
    attempts: int = Field(default=0, ge=0, le=10)

    @model_validator(mode="after")
    def dangerous_is_proposal_only(self):
        if self.dangerous_action is not None:
            if self.kind != "dangerous_proposal" or not self.requires_confirmation:
                raise ValueError("Dangerous action must be a confirmation-gated proposal step")
        if self.kind == "dangerous_proposal" and self.dangerous_action is None:
            raise ValueError("dangerous_proposal step needs a dangerous_action")
        if self.kind == "tool" and self.tool not in REFERENTIAL_TOOLS:
            raise ValueError("tool step needs a known referential tool name")
        if self.tool is not None and self.kind != "tool":
            raise ValueError("tool name belongs only to a tool step")
        if (self.reference == "ordinal") != (self.ordinal is not None):
            raise ValueError("Ordinal reference requires exactly one index")
        return self


class StepOutcome(Contract):
    """Ek koshish ka imaandaar result.

    ``verified=True`` matlab kaam asal me ho gaya aur saboot hai.
    ``waiting_external=True`` matlab command bahar (frontend/browser
    executor) ko diya gaya hai aur uske report ka intezaar hai — kaam
    abhi hua NAHI hai, isliye verified hamesha False rahega aur step
    done nahi, waiting_external dikhega. Dono ek saath kabhi nahi.
    """

    verified: bool
    detail: ShortText
    waiting_external: bool = False

    @model_validator(mode="after")
    def waiting_is_not_verified(self):
        if self.waiting_external and self.verified:
            raise ValueError(
                "waiting_external outcome cannot claim verified: bahar ka report abhi aaya hi nahi"
            )
        return self


class Plan(Contract):
    goal: ShortText
    skill: str
    steps: tuple[PlanStep, ...] = Field(min_length=1, max_length=30)
    white_box: tuple[WhiteBoxRecord, ...] = ()
    status: Literal[
        "ready", "running", "done", "failed", "awaiting_confirmation", "waiting_external"
    ] = "ready"

    @model_validator(mode="after")
    def unique_steps(self):
        ids = [s.step_id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate step ids")
        return self


class PlanProposal(Contract):
    """Model se aaya plan proposal. Validate hone ke baad hi Plan banta hai."""

    goal: ShortText
    steps: tuple[PlanStep, ...] = Field(min_length=1, max_length=30)


def validate_plan_proposal(proposal: PlanProposal, *, skill: str, max_steps: int = 8) -> Plan:
    """Model plan ko seema me rakho: zyada steps kaato nahi, reject karo;
    dangerous step confirmation-gated proposal hi reh sakta hai (schema)."""
    if len(proposal.steps) > max_steps:
        raise ValueError(f"Plan has {len(proposal.steps)} steps, limit is {max_steps}")
    return Plan(goal=proposal.goal, skill=skill, steps=proposal.steps)


def build_plan(intent: BrainIntent, *, goal: str, max_steps: int = 8) -> Plan:
    """BrainIntent se deterministic bounded plan. Emergency ka plan ek hi
    step hai: turant madad ki jaankari, baaki sab ruka hua."""
    if intent.intent == "emergency":
        steps = (
            PlanStep(
                step_id="emergency_help",
                title="112 (ambulance 108) par call karne ko kehna",
                kind="propose",
                verification="User ko 112 aur ambulance 108 ka number saaf dikha/suna",
            ),
        )
        return Plan(goal=goal, skill="emergency", steps=steps)
    steps: list[PlanStep] = [
        PlanStep(
            step_id="understand",
            title="User ki baat samajhna",
            kind="understand",
            verification="Skill/intent/slots structured roop me mile",
        )
    ]
    # Clarification gate plan par bhi: sawaal baaki ho, alternatives
    # hon, confidence kam ho ya user ne mana kiya ho to plan me sirf
    # sawaal/rukna hai — search/tool/dangerous proposal step nahi
    # banega. Galat kaam se sawaal behtar hai.
    gate_question = bool(
        # Form ka pehla-field sawaal flow ka hissa hai, uljhan nahi:
        # form_saathi step hi wo sawaal poochhta hai.
        (intent.clarification_question and intent.intent != "form_help")
        or intent.intent == "unknown"
        or intent.alternatives
        or (intent.confidence < 0.55 and intent.intent not in {"greeting", "help"})
        or (intent.conditions and intent.dangerous_action is not None)
    )
    if gate_question:
        steps.append(
            PlanStep(
                step_id="ask_clarification",
                title="Ek chhota sawaal poochhna",
                kind="ask",
                verification="User ne jawab diya ya mana kiya",
            )
        )
    elif intent.negated and intent.dangerous_action is None and not intent.actions:
        # Primary kaam mana hai: koi step nahi. Aadhi mana aadhi haan me
        # negated ke saath haan wala proposal/actions aata hai — wo
        # neeche confirmation gate ke saath banta hai, mana wala hissa
        # excluded_constraints me rehta hai.
        steps.append(
            PlanStep(
                step_id="no_action",
                title="Mana kiya gaya action nahi karna",
                kind="propose",
                verification="Koi tool/search/dangerous step nahi chala, user ko saaf bataya",
            )
        )
    elif intent.actions or intent.intent in REFERENTIAL_TOOLS:
        # Referential flow sahi kram me: open -> reviews tak scroll ->
        # analyze -> verdict. User ne ulta bola ho tab bhi execution
        # kram yahi rahega; scroll_up/down apni jagah (stable) rehta hai.
        # Negated intent me actions khaali hote hain: koi tool step nahi.
        actions = list(intent.actions)
        tools = [a.tool for a in actions]
        if "analyze_reviews" in tools and "scroll_to_reviews" not in tools:
            analyze = next(a for a in actions if a.tool == "analyze_reviews")
            actions.append(
                ReferentialAction(
                    tool="scroll_to_reviews",
                    reference=analyze.reference,
                    ordinal=analyze.ordinal,
                )
            )
        if "review_verdict" in tools and "analyze_reviews" not in tools:
            verdict = next(a for a in actions if a.tool == "review_verdict")
            if "scroll_to_reviews" not in tools:
                actions.append(
                    ReferentialAction(
                        tool="scroll_to_reviews",
                        reference=verdict.reference,
                        ordinal=verdict.ordinal,
                    )
                )
            actions.append(
                ReferentialAction(
                    tool="analyze_reviews",
                    reference=verdict.reference,
                    ordinal=verdict.ordinal,
                )
            )
        ordered = sorted(actions, key=lambda a: TOOL_STAGE[a.tool])
        titles = {
            "open_offer": "Wala product kholna",
            "scroll_to_reviews": "Reviews wale hisse tak scroll karna",
            "scroll_up": "Page wapas upar le jana",
            "scroll_down": "Page neeche le jana",
            "analyze_reviews": "Reviews padhke summary banana",
            "review_verdict": "Lena chahiye ya nahi ka verdict batana",
        }
        verifications = {
            "open_offer": "Sahi ordinal wala product page khula, dusra nahi",
            "scroll_to_reviews": "Reviews wala hissa screen par dikha",
            "scroll_up": "Page upar gaya, user ko dikha",
            "scroll_down": "Page neeche gaya, user ko dikha",
            "analyze_reviews": "Summary sirf asal captured reviews par hai, invent nahi",
            "review_verdict": "Verdict reviews ke evidence ke saath bataya, kharida nahi",
        }
        seen: dict[str, int] = {}
        for action in ordered:
            seen[action.tool] = seen.get(action.tool, 0) + 1
            suffix = "" if seen[action.tool] == 1 else f"_{seen[action.tool]}"
            steps.append(
                PlanStep(
                    step_id=f"{action.tool}{suffix}",
                    title=titles[action.tool]
                    + (f" (number {action.ordinal})" if action.ordinal else ""),
                    kind="tool",
                    tool=action.tool,
                    ordinal=action.ordinal,
                    reference=action.reference,
                    verification=verifications[action.tool],
                )
            )
        if not ordered:
            steps.append(
                PlanStep(
                    step_id="no_action",
                    title="Mana kiya gaya action nahi karna",
                    kind="propose",
                    verification="Koi tool step nahi chala, user ko saaf bataya",
                )
            )
    elif intent.intent == "review_trust":
        steps.append(
            PlanStep(
                step_id="review_trust",
                title="Reviews ke bharose ke sanket check karna",
                kind="propose",
                verification="Sanket saboot ke saath bataye, ilzaam nahi lagaya",
            )
        )
    elif intent.intent == "price_guardian":
        steps.append(
            PlanStep(
                step_id="price_guardian",
                title="Daam history dekhkar sahi samay ki salah dena",
                kind="propose",
                verification="Salah daam saboot ke saath di, bhavishya ka daava nahi",
            )
        )
    elif intent.skill == "reminder":
        steps.append(
            PlanStep(
                step_id="reminder_proposal",
                title="Reminder ka samay confirm karke lagana",
                kind="propose",
                verification="User ne suna hua samay confirm kiya, tabhi reminder bana",
            )
        )
    elif intent.skill == "bill":
        steps.append(
            PlanStep(
                step_id="bill_record",
                title="Bill/recharge record aur due yaad-dihani",
                kind="propose",
                verification="Rakam/tareekh record se hai, payment yahan se nahi hua",
            )
        )
    elif intent.skill == "travel":
        steps.append(
            PlanStep(
                step_id="travel_plan",
                title="Yatra options dhoondhkar tulna batana",
                kind="search",
                verification="Options asal source se aaye, booking/payment nahi hua",
            )
        )
    elif intent.skill == "form":
        steps.append(
            PlanStep(
                step_id="form_saathi",
                title="Form study karke ek-ek field Hinglish me poochhna",
                kind="ask",
                verification="Har field suna-confirm ke baad bhara, submit user ke kehne par hi",
            )
        )
    elif intent.skill == "shopping":
        steps.append(
            PlanStep(
                step_id="search",
                title="Supported stores par dhoondhna",
                kind="search",
                verification="Har offer ka price/stock evidence ke saath mila",
            )
        )
        steps.append(
            PlanStep(
                step_id="compare",
                title="Options compare karke dikhana",
                kind="compare",
                verification="Compare sirf verified facts par hai, invent nahi",
            )
        )
    elif intent.skill == "email":
        steps.append(
            PlanStep(
                step_id="draft",
                title="Email draft banana",
                kind="propose",
                verification="Draft user ko dikha, bheja nahi gaya",
            )
        )
    elif intent.skill == "doctor":
        steps.append(
            PlanStep(
                step_id="find_doctor",
                title="Doctor/slot ke options dhoondhna",
                kind="search",
                verification="Options asal source se aaye, invent nahi",
            )
        )
    elif intent.skill == "shortcut":
        steps.append(
            PlanStep(
                step_id="shortcut_proposal",
                title="Shortcut ka kaam aur bol confirm karna",
                kind="propose",
                verification="User ne kaam/bol confirm kiya, tabhi shortcut bana/chala",
            )
        )
    elif intent.skill == "scheduled":
        steps.append(
            PlanStep(
                step_id="scheduled_proposal",
                title="Scheduled task ka kaam aur samay confirm karna",
                kind="propose",
                verification="User ne kaam/samay confirm kiya, tabhi schedule bana",
            )
        )
    elif intent.skill == "buyer_guide":
        steps.append(
            PlanStep(
                step_id="buyer_guide",
                title="Saboot wale options se buyer guide banana",
                kind="compare",
                verification="Salah sirf asal keemat/rating saboot par hai, invent nahi",
            )
        )
    else:
        steps.append(
            PlanStep(
                step_id="answer",
                title="Sawaal ka jawab dena",
                kind="propose",
                verification="Jawab me invent ki hui baat nahi hai",
            )
        )
    if intent.dangerous_action is not None and not gate_question:
        titles = {
            "add_to_cart": "Cart me daalna (proposal)",
            "purchase": "Kharidna/order (proposal)",
            "send_email": "Email bhejna (proposal)",
            "book_appointment": "Appointment book karna (proposal)",
            "create_reminder": "Reminder lagana (proposal)",
            "create_bill": "Bill/recharge record banana (proposal)",
            "mark_bill_paid": "Bill paid mark karna (proposal)",
            "create_travel_plan": "Yatra plan banana (proposal, booking nahi)",
            "create_shortcut": "Shortcut banana (proposal)",
            "run_shortcut": "Saved shortcut chalana (proposal)",
            "create_scheduled_task": "Scheduled task banana (proposal)",
        }
        steps.append(
            PlanStep(
                step_id="dangerous",
                title=titles[intent.dangerous_action],
                kind="dangerous_proposal",
                dangerous_action=intent.dangerous_action,
                requires_confirmation=True,
                verification="User ne explicit haan kaha aur receipt/evidence mila",
            )
        )
    steps.append(
        PlanStep(
            step_id="verify_result",
            title="Result verify karke batana",
            kind="verify",
            verification="Jo hua wahi bataya, jo nahi hua wo bhi saaf bataya",
        )
    )
    if len(steps) > max_steps:
        raise ValueError(f"Plan has {len(steps)} steps, limit is {max_steps}")
    return Plan(goal=goal, skill=intent.skill, steps=tuple(steps))


class BoundedPlanner:
    def __init__(self, *, max_steps: int = 8, max_retries_per_step: int = 2):
        if not 1 <= max_steps <= 30:
            raise ValueError("max_steps out of bounds")
        if not 0 <= max_retries_per_step <= 5:
            raise ValueError("max_retries_per_step out of bounds")
        self.max_steps = max_steps
        self.max_retries_per_step = max_retries_per_step

    def plan_for(self, intent: BrainIntent, *, goal: str) -> Plan:
        return build_plan(intent, goal=goal, max_steps=self.max_steps)

    def propose(self, intent: BrainIntent, *, goal: str) -> Plan:
        """Goal -> plan proposal, bina kuch execute kiye (brain routing ke liye).

        Khatarnak step ``awaiting_confirmation`` par rukta hai aur plan ka
        status bhi wahi dikhta hai, taaki user ko saaf pata chale ki bina
        uski explicit haan ke wo action nahi hoga. White-box record me
        suna/samjha/kar raha saaf likha jata hai.
        """
        plan = self.plan_for(intent, goal=goal[:500])
        steps = tuple(
            step.model_copy(update={"status": "awaiting_confirmation"})
            if step.kind == "dangerous_proposal"
            else step
            for step in plan.steps
        )
        dangerous = any(step.kind == "dangerous_proposal" for step in steps)
        record = WhiteBoxRecord(
            heard=goal[:2000],
            understood=intent.understood,
            doing=(
                "Plan banaya hai; khatarnak step tumhari haan ke bina nahi hoga."
                if dangerous
                else "Plan banaya hai; abhi koi action execute nahi hua."
            ),
            done=f"{len(steps)} step ka plan taiyaar hai ({plan.skill}).",
            failed=(
                "Confirmation nahi mila, isliye khatarnak action nahi kiya." if dangerous else None
            ),
        )
        return Plan(
            goal=plan.goal,
            skill=plan.skill,
            steps=steps,
            white_box=(record,),
            status="awaiting_confirmation" if dangerous else "ready",
        )

    async def execute(
        self,
        plan: Plan,
        executor: Callable[[PlanStep], Awaitable[StepOutcome]],
        *,
        confirmed_step_ids: frozenset[str] = frozenset(),
        heard: str = "",
        understood: str = "",
    ) -> Plan:
        """Steps ek-ek karke chalao, har step verify karo.

        Dangerous step bina confirmed_step_ids me hue executor ko kabhi
        nahi jata; plan wahi ruk jata hai (awaiting_confirmation).
        Verification fail par bounded retry, phir plan failed aur baaki
        steps skipped — white-box me saaf record ke saath. Executor
        waiting_external de (command bahar gaya, report baaki hai) to
        retry bilkul nahi: step waiting_external, plan bhi wahi, baaki
        steps pending hi rehte hain — done ka jhooth kabhi nahi.
        """
        if len(plan.steps) > self.max_steps:
            raise ValueError(f"Plan has {len(plan.steps)} steps, limit is {self.max_steps}")
        steps = list(plan.steps)
        records: list[WhiteBoxRecord] = list(plan.white_box)
        final_status: str = "done"
        for index, step in enumerate(steps):
            if step.kind == "dangerous_proposal" and step.step_id not in confirmed_step_ids:
                steps[index] = step.model_copy(update={"status": "awaiting_confirmation"})
                records.append(
                    WhiteBoxRecord(
                        heard=heard or plan.goal,
                        understood=understood or plan.goal,
                        doing=f"{step.title}: tumhari haan ka intezaar kar raha hoon.",
                        failed="Confirmation nahi mila, isliye ye action nahi kiya.",
                    )
                )
                final_status = "awaiting_confirmation"
                break
            attempts = 0
            outcome: StepOutcome | None = None
            while attempts <= self.max_retries_per_step:
                attempts += 1
                try:
                    outcome = StepOutcome.model_validate(await executor(step))
                except Exception as exc:  # executor galti = step fail, chhupana nahi
                    outcome = StepOutcome(
                        verified=False, detail=f"Executor error: {type(exc).__name__}"
                    )
                if outcome.verified or outcome.waiting_external:
                    break
            assert outcome is not None
            if outcome.waiting_external:
                steps[index] = step.model_copy(
                    update={"status": "waiting_external", "attempts": attempts}
                )
                records.append(
                    WhiteBoxRecord(
                        heard=heard or plan.goal,
                        understood=understood or plan.goal,
                        doing=(
                            f"{step.title}: command bahar diya gaya hai, "
                            f"report ka intezaar hai. {outcome.detail}"
                        )[:500],
                    )
                )
                final_status = "waiting_external"
                break
            if outcome.verified:
                steps[index] = step.model_copy(update={"status": "done", "attempts": attempts})
                records.append(
                    WhiteBoxRecord(
                        heard=heard or plan.goal,
                        understood=understood or plan.goal,
                        doing=step.title,
                        done=outcome.detail,
                    )
                )
            else:
                steps[index] = step.model_copy(update={"status": "failed", "attempts": attempts})
                records.append(
                    WhiteBoxRecord(
                        heard=heard or plan.goal,
                        understood=understood or plan.goal,
                        doing=step.title,
                        failed=(
                            f"{attempts} koshish ke baad bhi verify nahi hua: {outcome.detail}"
                        ),
                    )
                )
                for rest in range(index + 1, len(steps)):
                    steps[rest] = steps[rest].model_copy(update={"status": "skipped"})
                final_status = "failed"
                break
        return Plan(
            goal=plan.goal,
            skill=plan.skill,
            steps=tuple(steps),
            white_box=tuple(records),
            status=final_status,  # type: ignore[arg-type]
        )
