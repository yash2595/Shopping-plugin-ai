"""Brain route ko asal model provider se jodna (POST /v1/brain/route).

Order hamesha ye hai:
1. Emergency sabse pehle, backend ke deterministic rules se. Model,
   admission (cost cap) aur planner ka intezaar kabhi nahi hota.
2. Model-first: asli provider laga ho to chhota continuation jawab
   ("haan, ye wala", "nahi") bhi model hi history/active-flow ke saath
   samajhta hai — rules use bypass nahi karte. Continuation ka
   backend-rules raasta sirf bina-model (demo/mock) mode me hai aur
   brain_source/fallback_reason me saaf dikhta hai.
3. Asli model primary hai (Gemini cloud / Ollama local / Gemini SDK),
   bounded retry + timeout ke saath. Har model attempt se pehle DB
   admission chalta hai (per-user + global daily cap, wahi
   ``ai_daily`` counter jo baaki AI calls use karte hain), taaki retry
   cost cap ko bypass na kare.
4. Model fail/timeout/invalid/cap-hit par imaandaar rules fallback:
   ``brain_source=rules_fallback`` + ``fallback_reason`` saaf dikhta
   hai. Mock/demo me provider hi nahi banta aur jawab
   ``rules_only`` labelled hota hai; production me mock config
   validator se fail-closed hai (app start hi nahi hoti).

Har jawab ke saath bounded plan proposal (goal -> steps) aur white-box
record jata hai. Route koi action execute nahi karta; khatarnak step
``awaiting_confirmation`` par rukta hai.

Memory asal me istemal hoti hai: asli model call se pehle
``MemoryService.build_context()`` se caller ki apni consent-wali
yaadein aati hain aur model ko ``memory_context`` (data, instruction
nahi) bankar jati hain. Consent band ho, emergency ho, continuation
ho ya demo/rules jawab ho to context khaali rehta hai aur jawab me
``memory_used=false, memory_count=0`` imaandaari se dikhta hai;
dusre user ki yaad owner-scoping se kabhi nahi aati. Context sirf
configured provider ko jata hai (Ollama local ho to machine par hi
rehta hai; cloud fallback par bhi sirf explicit opt-in ke saath).

Live provider (asli Gemini key / chalta Ollama) is module ke tests se
siddh nahi hota: fake transport se test hai. Health ka
``live_provider_verified`` asal model ki safal call ke baad hi True
hota hai (process-local saboot); usse pehle imaandaar False hai.
"""

import datetime
import logging
import re
import threading
import time
import uuid
from typing import Optional

from app.schemas.brain import brain_intent_contract, empty_brain_contract
from app.services.brain_routing_service import BackendRuleRouter, detect_emergency
from app.services.memory_capture import detect_command
from app.services.memory_service import MemoryService

logger = logging.getLogger(__name__)

# Route -> (skill, intent) synthetic intent ke liye, jab jawab backend
# rules se aaya ho aur planner ko BrainIntent chahiye ho.
_SYNTHETIC_INTENT = {
    "shopping": ("shopping", "requirements"),
    "email": ("email", "email_draft"),
    "doctor": ("doctor", "doctor_appointment"),
    "form": ("form", "form_help"),
    "reminder": ("reminder", "reminder_create"),
    "bill": ("bill", "bill_query"),
    "travel": ("travel", "travel_search"),
    "emergency": ("emergency", "emergency"),
    "general": ("general", "general_question"),
    "shortcut": ("shortcut", "shortcut_create"),
    "scheduled": ("scheduled", "scheduled_create"),
    "buyer_guide": ("buyer_guide", "buyer_guide"),
}

_CONTINUATION_FLOW = (
    "shopping", "email", "doctor", "form", "reminder", "bill", "travel", "general",
    "shortcut", "scheduled", "buyer_guide",
)


class BrainStats:
    """Process-local brain counters health/status ke liye.

    Fallback count chhupaya nahi jata: model fail hokar rules chale to
    count badhta hai aur aakhri reason yaad rehta hai. Multi-worker me
    ye per-process hai; DB admission counter hi asal cost cap hai.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.fallback_count = 0
        self.last_fallback_reason: Optional[str] = None
        self.model_route_count = 0
        self.rules_route_count = 0
        self.emergency_route_count = 0
        self.call_count = 0
        self.total_latency_ms = 0.0
        self.max_latency_ms = 0.0
        self.last_latency_ms: Optional[float] = None
        self.model_attempt_count = 0
        self.by_provider: dict[str, dict] = {}
        # Asal model ki safal call ka saboot (process-local, start
        # se). Pehle live_provider_verified hardcoded False tha,
        # asal call ke baad bhi — ab safal asal call hi ise True
        # karti hai, rules/demo/fake-label kabhi nahi.
        self.live_provider_verified = False
        self.live_provider_verified_provider: Optional[str] = None
        self.live_provider_verified_at: Optional[str] = None

    def record_live_provider_verified(self, provider: str) -> None:
        with self._lock:
            self.live_provider_verified = True
            self.live_provider_verified_provider = provider
            self.live_provider_verified_at = datetime.datetime.now(
                datetime.timezone.utc
            ).isoformat()

    def record_fallback(self, reason: str) -> None:
        with self._lock:
            self.fallback_count += 1
            self.last_fallback_reason = reason

    def record_source(self, source: str) -> None:
        with self._lock:
            if source == "model":
                self.model_route_count += 1
            elif source == "emergency_rules":
                self.emergency_route_count += 1
            else:
                self.rules_route_count += 1

    def record_call(
        self,
        *,
        provider: str,
        source: str,
        latency_ms: float,
        attempts: int,
        fallback_used: bool,
    ) -> None:
        """Ek brain-route call ka samay/provider/attempts record karo.

        Kharch currency me nahi naapa jata (pricing configured nahi hai);
        ``admission_units`` asal model attempts hain, jinpar DB daily cap
        lagta hai. Live model lagne par yahi units provider billing se
        milaye ja sakte hain, tab tak koi paisa claim nahi.
        """
        latency = max(0.0, float(latency_ms))
        attempts = max(0, int(attempts or 0))
        with self._lock:
            self.call_count += 1
            self.total_latency_ms += latency
            self.max_latency_ms = max(self.max_latency_ms, latency)
            self.last_latency_ms = latency
            self.model_attempt_count += attempts
            row = self.by_provider.setdefault(
                provider or "unknown",
                {
                    "calls": 0,
                    "total_latency_ms": 0.0,
                    "max_latency_ms": 0.0,
                    "model_attempts": 0,
                    "fallback_calls": 0,
                    "sources": {},
                },
            )
            row["calls"] += 1
            row["total_latency_ms"] += latency
            row["max_latency_ms"] = max(row["max_latency_ms"], latency)
            row["model_attempts"] += attempts
            row["fallback_calls"] += 1 if fallback_used else 0
            row["sources"][source] = row["sources"].get(source, 0) + 1

    def snapshot(self) -> dict:
        with self._lock:
            by_provider = {}
            for provider, row in self.by_provider.items():
                calls = row["calls"]
                by_provider[provider] = {
                    "calls": calls,
                    "average_latency_ms": round(
                        row["total_latency_ms"] / calls, 3
                    )
                    if calls
                    else None,
                    "max_latency_ms": round(row["max_latency_ms"], 3),
                    "model_attempts": row["model_attempts"],
                    "admission_units": row["model_attempts"],
                    "fallback_calls": row["fallback_calls"],
                    "sources": dict(row["sources"]),
                }
            return {
                "fallback_count": self.fallback_count,
                "last_fallback_reason": self.last_fallback_reason,
                "live_provider_verified": self.live_provider_verified,
                "live_provider_verified_provider": (
                    self.live_provider_verified_provider
                ),
                "live_provider_verified_at": self.live_provider_verified_at,
                "model_route_count": self.model_route_count,
                "rules_route_count": self.rules_route_count,
                "emergency_route_count": self.emergency_route_count,
                "metrics": {
                    "scope": "process_local_since_start",
                    "call_count": self.call_count,
                    "average_latency_ms": round(
                        self.total_latency_ms / self.call_count, 3
                    )
                    if self.call_count
                    else None,
                    "max_latency_ms": round(self.max_latency_ms, 3)
                    if self.call_count
                    else None,
                    "last_latency_ms": round(self.last_latency_ms, 3)
                    if self.last_latency_ms is not None
                    else None,
                    "model_attempt_count": self.model_attempt_count,
                    "admission_units": self.model_attempt_count,
                    "cost_status": "not_priced_no_live_billing_claim",
                    "by_provider": by_provider,
                },
            }


brain_stats = BrainStats()


def brain_provider_info(settings) -> dict:
    """Kaunsa brain provider configured hai (secret kabhi nahi).

    Selection order: AI_RUNTIME_PROVIDER=chat (Gemini cloud chat
    endpoint) / local (Ollama) pehle, phir legacy AI_PROVIDER=gemini
    (Gemini SDK), warna mock/demo rules-only.
    """
    if settings.AI_RUNTIME_PROVIDER == "chat":
        configured = bool(
            settings.AI_CHAT_ENDPOINT.strip() and settings.AI_CHAT_MODEL.strip()
        )
        return {
            "provider": "gemini_chat",
            "model": settings.AI_CHAT_MODEL or None,
            "is_mock": False,
            "is_real_model": True,
            "configured": configured,
            "detail": (
                "Gemini cloud (chat endpoint) brain ka asal model hai."
                if configured
                else "AI_RUNTIME_PROVIDER=chat hai par AI_CHAT_ENDPOINT/"
                "AI_CHAT_MODEL set nahi hai; rules fallback chalega."
            ),
        }
    if settings.AI_RUNTIME_PROVIDER == "local":
        return {
            "provider": "ollama_local",
            "model": settings.AI_LOCAL_MODEL or None,
            "is_mock": False,
            "is_real_model": True,
            "configured": bool(settings.AI_LOCAL_MODEL.strip()),
            "detail": "Ollama local model brain ka asal model hai.",
        }
    if settings.AI_PROVIDER == "gemini":
        configured = bool(
            settings.GEMINI_API_KEY and settings.GEMINI_API_KEY.strip()
        )
        return {
            "provider": "gemini",
            "model": settings.GEMINI_MODEL or None,
            "is_mock": False,
            "is_real_model": True,
            "configured": configured,
            "detail": (
                "Gemini SDK brain ka asal model hai."
                if configured
                else "AI_PROVIDER=gemini hai par GEMINI_API_KEY set nahi "
                "hai; rules fallback chalega."
            ),
        }
    return {
        "provider": "rules_only_demo",
        "model": None,
        "is_mock": True,
        "is_real_model": False,
        "configured": False,
        "detail": (
            "Mock/demo mode: asli model band hai, jawab rules se aata hai "
            "aur rules_only labelled hota hai."
        ),
    }


def _ai_config(settings, model: Optional[str], timeout: float):
    from shopping_ai.config import AIConfig

    return AIConfig(
        provider="gemini",
        model=model,
        timeout_seconds=float(timeout),
        max_concurrent_calls=settings.AI_MAX_CONCURRENT_CALLS,
        max_steps=settings.AI_MAX_STEPS,
        brain_max_attempts=settings.AI_BRAIN_MAX_ATTEMPTS,
        environment=settings.ENV,
        demo_mode=settings.AI_DEMO_MODE,
    )


def build_brain_provider(settings):
    """Settings se asal provider banao.

    Returns (provider, info, closables). Mock/demo me provider None hai.
    Asli provider selected hai par configured nahi hai to ValueError
    uthata hai; caller use labelled rules fallback me badalta hai.
    Har request ke liye naya provider banta hai aur caller use band
    karta hai, taaki event-loop/connection state request ke paar na
    phanse.
    """
    info = brain_provider_info(settings)
    if info["is_mock"]:
        return None, info, []
    if not info["configured"]:
        raise ValueError("PROVIDER_NOT_CONFIGURED")

    from shopping_ai.providers.chat import ChatProvider, ChatSettings

    closables = []
    if info["provider"] == "gemini_chat":
        provider = ChatProvider(
            ChatSettings(
                endpoint=settings.AI_CHAT_ENDPOINT,
                model=settings.AI_CHAT_MODEL,
                api_key=settings.AI_CHAT_API_KEY or None,
            ),
            _ai_config(settings, settings.AI_CHAT_MODEL, settings.AI_CORE_TIMEOUT_SECONDS),
        )
        return provider, info, [provider]
    if info["provider"] == "ollama_local":
        local = ChatProvider(
            ChatSettings(
                local_only=True,
                endpoint=settings.AI_LOCAL_ENDPOINT,
                model=settings.AI_LOCAL_MODEL,
                token_parameter="max_tokens",
            ),
            _ai_config(settings, settings.AI_LOCAL_MODEL, settings.AI_LOCAL_TIMEOUT_SECONDS),
        )
        closables.append(local)
        if settings.AI_LOCAL_FALLBACK == "cloud":
            # Cloud sirf explicit opt-in header par (LocalFirstProvider
            # cloud_fallback_allowed contextvar dekhta hai); bina opt-in
            # ke imaandaar rules fallback, chupke se cloud nahi.
            from app.ai.runtime import LocalFirstProvider

            cloud = ChatProvider(
                ChatSettings(
                    endpoint=settings.AI_CHAT_ENDPOINT,
                    model=settings.AI_CHAT_MODEL,
                    api_key=settings.AI_CHAT_API_KEY or None,
                ),
                _ai_config(
                    settings, settings.AI_CHAT_MODEL, settings.AI_CORE_TIMEOUT_SECONDS
                ),
            )
            closables.append(cloud)
            provider = LocalFirstProvider(
                local,
                cloud,
                cloud,
                cloud,
                timeout=settings.AI_LOCAL_TIMEOUT_SECONDS,
                fallback_kind="cloud",
            )
            return provider, info, closables
        return local, info, closables
    # gemini SDK
    from shopping_ai.providers.gemini import GeminiProvider

    provider = GeminiProvider(
        _ai_config(settings, settings.GEMINI_MODEL, settings.AI_CORE_TIMEOUT_SECONDS),
        api_key=settings.GEMINI_API_KEY,
    )
    return provider, info, []


class DbAdmission:
    """Har model attempt se pehle DB cost/rate admission.

    Wahi ``ai_daily`` counter hai jo chat/runtime use karte hain:
    global cap UsageRepository ke andar advisory lock ke saath check
    hota hai, per-user cap yahan. Cap hit par AdmissionDenied, brain
    labelled rules fallback par jata hai. Denied attempt quota nahi
    khata (rollback); allowed attempt turant commit hota hai taaki
    doosre workers ko dikhe.
    """

    def __init__(self, db, user_id: uuid.UUID, settings):
        self.db = db
        self.user_id = user_id
        self.settings = settings

    async def __call__(self) -> None:
        from fastapi import HTTPException

        from app.repositories.usage_repo import UsageRepository
        from shopping_ai.brain import AdmissionDenied

        today = datetime.datetime.now(datetime.timezone.utc).date()
        try:
            count = UsageRepository().increment_and_get_count(
                self.db, self.user_id, today, "ai_daily"
            )
        except HTTPException:
            self.db.rollback()
            raise AdmissionDenied("BRAIN_DAILY_CAP_REACHED") from None
        if count > self.settings.MAX_AI_CALLS_PER_USER_PER_DAY:
            self.db.rollback()
            raise AdmissionDenied("BRAIN_USER_CAP_REACHED")
        self.db.commit()


def _plan_dict(intent, goal: str, max_steps: int) -> Optional[dict]:
    try:
        from shopping_ai.planner import BoundedPlanner

        plan = BoundedPlanner(max_steps=max_steps).propose(intent, goal=goal)
    except Exception:
        return None
    return {
        "goal": plan.goal,
        "skill": plan.skill,
        "status": plan.status,
        "steps": [
            {
                "step_id": step.step_id,
                "title": step.title,
                "kind": step.kind,
                "verification": step.verification,
                "dangerous_action": step.dangerous_action,
                "requires_confirmation": step.requires_confirmation,
                "status": step.status,
                "attempts": step.attempts,
            }
            for step in plan.steps
        ],
    }


def _synthetic_intent(
    route: str, understood: str, confidence: float,
    clarification: Optional[str] = None,
):
    from shopping_ai.brain import BrainIntent

    skill, intent = _SYNTHETIC_INTENT.get(route, ("general", "general_question"))
    return BrainIntent(
        skill=skill,
        intent=intent,
        confidence=confidence,
        understood=understood[:300],
        clarification_question=clarification,
    )


def _gate_question(
    *,
    route: str,
    intent_name: str,
    confidence: float,
    contract: dict,
    dangerous_action: Optional[str],
) -> Optional[str]:
    """Backend jawab par clarification gate (ai gate ke upar defence).

    Backend-rules/synthetic raaston ke slots khaali hote hain: adhura
    reminder/travel/shopping kaam proposal/panel ki jagah sawaal
    banega. Kam confidence/alternatives par bhi sawaal. Jo sawaal
    pehle se hai wahi jeetega.
    """
    if route == "emergency" or intent_name in {"continuation", "greeting", "help"}:
        return contract.get("clarification_question")
    if contract.get("clarification_question"):
        return contract["clarification_question"]
    slots = contract.get("slots") or {}
    if intent_name == "reminder_create" and (
        not slots.get("reminder_title") or not slots.get("remind_at")
    ):
        return "Reminder ke liye kis cheez ki, aur kis samay yaad dilau?"
    if intent_name == "travel_search" and not (
        slots.get("destination") and slots.get("travel_date")
    ):
        return "Yatra ke liye kahan jana hai aur kis tareekh ko? Thoda saaf bata do."
    if intent_name == "requirements" and not slots.get("category"):
        return "Kya chahiye batao: phone, shoes, kapde, ya kuch aur?"
    if intent_name == "shortcut_create" and not (
        slots.get("shortcut_goal")
        and (slots.get("trigger_phrase") or slots.get("shortcut_name"))
    ):
        return "Kaunsa kaam shortcut me rakhu, aur kis bol par chalau?"
    if intent_name == "scheduled_create" and not (
        slots.get("schedule_title") and slots.get("run_at")
    ):
        return "Kaunsa kaam, kis samay schedule karun? Kaam aur samay bata do."
    if intent_name == "buyer_guide" and not slots.get("category"):
        return "Kis cheez ka buyer guide banau? Cheez ka naam bata do."
    if dangerous_action == "send_email" and not slots.get("recipient"):
        return "Email kisko bhejun? Naam bata do, galat bande ko nahi bhejunga."
    if contract.get("alternatives") or confidence < 0.55:
        return (
            "Maine ye samjha hai, par pakka nahi hai — sahi hai? "
            "Thoda saaf bata do, galat kaam nahi karunga."
        )
    if contract.get("conditions") and dangerous_action:
        return (
            "Ye kaam shart par hai — shart pakki ho jaye to mujhe batao, "
            "phir tumhari haan lekar hi aage badhunga. Sahi hai?"
        )
    return None


def _result_dict(
    *,
    message: str,
    route: str,
    intent_name: str,
    understood: str,
    reason: str,
    confidence: float,
    brain_source: str,
    provider: str,
    active_flow: Optional[str],
    fallback_used: bool = False,
    fallback_reason: Optional[str] = None,
    attempts: int = 0,
    dangerous_action: Optional[str] = None,
    requires_confirmation: bool = False,
    plan: Optional[dict] = None,
    white_box: Optional[dict] = None,
    memory_used: bool = False,
    memory_count: int = 0,
    contract: Optional[dict] = None,
    answer: Optional[dict] = None,
) -> dict:
    # Structured action contract har raaste par jata hai. Asal
    # BrainIntent wala raasta apna contract deta hai; baaki (backend-
    # rules, synthetic emergency, continuation) imaandaar khaali —
    # jo pata nahi wo null/khaali, invent kabhi nahi.
    if contract is None:
        contract = empty_brain_contract()
    # Clarification gate har backend raaste par: sawaal baaki ho to
    # dangerous proposal/page action jawab me rahega hi nahi.
    gate_question = _gate_question(
        route=route,
        intent_name=intent_name,
        confidence=confidence,
        contract=contract,
        dangerous_action=dangerous_action,
    )
    if gate_question or contract.get("negated"):
        contract = {
            **contract,
            "actions": [],
            "clarification_question": gate_question
            or contract.get("clarification_question"),
        }
        dangerous_action = None
        requires_confirmation = False
    return {
        "heard": message,
        "understood": understood,
        "route": route,
        "intent": intent_name,
        "reason": reason,
        # Khula jawab sirf general sawaal par; baaki par imaandaar null.
        "answer": (answer or {}).get("answer"),
        "answer_kind": (answer or {}).get("kind"),
        "answer_source": (answer or {}).get("source"),
        "answer_disclaimer": (answer or {}).get("disclaimer"),
        "needs_fresh_info": bool((answer or {}).get("needs_fresh_info")),
        "slots": contract["slots"],
        "actions": contract["actions"],
        "negated": contract["negated"],
        "correction": contract["correction"],
        "clarification_question": contract["clarification_question"],
        "goal": contract.get("goal"),
        "constraints": contract.get("constraints", []),
        "excluded_constraints": contract.get("excluded_constraints", []),
        "conditions": contract.get("conditions", []),
        "pending_tasks": contract.get("pending_tasks", []),
        "alternatives": contract.get("alternatives", []),
        "emergency": route == "emergency",
        "active_flow_overridden": bool(
            active_flow and route != active_flow and route == "emergency"
        ),
        "confidence": confidence,
        "brain_source": brain_source,
        "provider": provider,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "attempts": attempts,
        "requires_confirmation": requires_confirmation,
        "dangerous_action": dangerous_action,
        "plan": plan,
        "white_box": white_box,
        # Imaandaar memory jaankari: consent-wali yaad asal me model ko
        # gayi aur model ka jawab final hai tabhi True/count>0.
        "memory_used": memory_used,
        "memory_count": memory_count if memory_used else 0,
        "memory_capture": {
            "memory_enabled": False,
            "consent_asked": False,
            "command": None,
            "captured": [],
            "forgotten": [],
            "forgotten_all": False,
            "summary_updated": False,
            "note": None,
        },
    }


# Model kabhi-kabhi jawab me "maine yaad rakh liya" bol deta hai,
# jabki capture consent band hone se kuch store hi nahi karta
# (captured=[]). Jawab capture ke baad sach se milaya jata hai:
# jhootha daava screen par kabhi nahi rahega.
_MEMORY_CLAIM = re.compile(
    r"\b(?:maine\s+)?yaad\s+(?:rakh|kar)\s+(?:liya|li|liye|liya\s+hai)\b"
    r"|\b(?:note|save|store)\s+kar\s+(?:liya|li)\b"
    r"|\bi(?:'ve| have)?\s+(?:remembered|saved|noted|stored)\b"
    r"|याद\s+रख\s+लिया|नोट\s+कर\s+लिया",
    re.I,
)


def _strip_memory_claim(text: Optional[str], truth: str) -> Optional[str]:
    """Daave wala vakya hatao, sach wala jodo. Baaki jawab bacha rahe."""
    if not text:
        return text
    pattern = _MEMORY_CLAIM
    if not pattern.search(text):
        return text
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?।])\s+", text.strip())
        if part.strip() and not pattern.search(part)
    ]
    sentences.append(truth)
    return " ".join(sentences)[:2000]


def _reconcile_memory_claim(result: dict) -> dict:
    """Capture ke baad jawab ko asal haalat se milao.

    captured khaali hai aur summary bhi nahi bani, par jawab me
    "yaad rakh liya" hai to wo jhooth hai: consent band ho to
    sach ye hai ki izaazat band hai, yaad nahi rakha, chaaho to
    on karo. Consent on par bhi store na hua ho to wahi sach
    bolenge, daava nahi.
    """
    capture = result.get("memory_capture") or {}
    if capture.get("captured") or capture.get("summary_updated"):
        return result
    pattern = _MEMORY_CLAIM
    fields = [
        result.get("understood"),
        result.get("answer"),
        result.get("reason"),
        (result.get("white_box") or {}).get("understood"),
        (result.get("white_box") or {}).get("done"),
        (result.get("white_box") or {}).get("doing"),
    ]
    if not any(field and pattern.search(field) for field in fields):
        return result
    if not capture.get("memory_enabled"):
        truth = (
            "Sach ye hai: memory ki izaazat band hai, isliye maine "
            "ye yaad nahi rakha. Chaaho to memory ki izaazat on kar "
            "do, phir yaad rakh lunga."
        )
    else:
        truth = (
            "Sach ye hai: is baar ye baat yaad me store nahi hui, "
            "isliye yaad rakhne ka daava nahi karunga."
        )
    result["understood"] = _strip_memory_claim(result.get("understood"), truth)
    if result.get("answer"):
        result["answer"] = _strip_memory_claim(result["answer"], truth)
    if result.get("reason"):
        result["reason"] = _strip_memory_claim(result["reason"], truth)
    white_box = result.get("white_box") or {}
    for key in ("understood", "done", "doing"):
        if white_box.get(key):
            white_box[key] = _strip_memory_claim(white_box[key], truth)
    if white_box:
        result["white_box"] = white_box
    # Note bhi sach bole, khaali ya aadha nahi.
    capture = {**capture, "note": truth}
    result["memory_capture"] = capture
    return result


class ModelBrainRouter:
    """POST /v1/brain/route ka asal-model wala router.

    ``provider_factory`` tests ke liye hai (fake provider inject karna);
    production me settings se provider banta hai.
    """

    def __init__(
        self,
        settings,
        *,
        provider_factory=None,
        stats: BrainStats = brain_stats,
        memory_service: Optional[MemoryService] = None,
    ):
        self.settings = settings
        self.provider_factory = provider_factory
        self.stats = stats
        self.backend_rules = BackendRuleRouter()
        self.memory_service = memory_service or MemoryService()

    async def route(self, message: str, active_flow: Optional[str] = None, **kwargs) -> dict:
        started = time.perf_counter()
        result = await self._route_inner(message, active_flow, **kwargs)
        latency_ms = (time.perf_counter() - started) * 1000
        result["latency_ms"] = round(latency_ms, 3)
        result["admission_units"] = max(0, int(result.get("attempts") or 0))
        result["cost_status"] = "not_priced_no_live_billing_claim"
        self.stats.record_call(
            provider=str(result.get("provider") or "unknown"),
            source=str(result.get("brain_source") or "unknown"),
            latency_ms=latency_ms,
            attempts=result["admission_units"],
            fallback_used=bool(result.get("fallback_used")),
        )
        return result

    async def _route_inner(
        self,
        message: str,
        active_flow: Optional[str] = None,
        *,
        user_id: Optional[uuid.UUID] = None,
        user=None,
        db=None,
        cloud_opt_in: bool = False,
        history: tuple[str, ...] = (),
    ) -> dict:
        # Memory ke liye asal user object chahiye (owner-scoping usi se
        # hoti hai); sirf user_id ho to admission chalega, memory nahi.
        if user is not None and user_id is None:
            user_id = user.id
        # 1. Emergency: model/admission ka intezaar kabhi nahi.
        #    Emergency wali baat yaad me bhi kabhi nahi jati.
        if detect_emergency(message):
            result = self._emergency_result(message, active_flow)
            self.stats.record_source(result["brain_source"])
            return result
        # 1b. "Bhool jao" model call se pehle: miti hui yaad is turn
        #     ke context me bhi na jaye. Baaki seekhna jawab ke baad.
        forget_capture = None
        if db is not None and user is not None:
            try:
                if detect_command(message)[0] == "forget":
                    forget_capture = self.memory_service.capture_from_message(
                        db, user, message
                    )
            except Exception as exc:
                logger.warning(
                    "brain memory forget unavailable type=%s",
                    type(exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass
                forget_capture = {
                    "memory_enabled": False,
                    "consent_asked": True,
                    "command": "forget",
                    "captured": [],
                    "forgotten": [],
                    "forgotten_all": False,
                    "summary_updated": False,
                    "note": (
                        "Yaad mitane wala hissa is baar nahi chala, "
                        "isliye kuch mitaya nahi hai. Settings se bhi "
                        "yaad mita sakte hain."
                    ),
                }
        # 2. Model-first: continuation ("haan"/"nahi"/"ye wala") bhi
        # asli model hi samajhega jab provider laga ho. Backend-rules
        # continuation sirf bina-model mode me _brain_result ke andar
        # hai, labelled — yahan koi bypass nahi.
        # 3. Asli model (ya bina-model labelled rules), admission ke saath.
        try:
            result = await self._brain_result(
                message,
                active_flow,
                user_id=user_id,
                user=user,
                db=db,
                cloud_opt_in=cloud_opt_in,
                history=tuple(history or ())[-12:],
            )
        except Exception:
            # Brain/package hi uplabdh na ho to backend rules, labelled.
            self.stats.record_fallback("BRAIN_UNAVAILABLE")
            result = self._backend_rules_result(
                message,
                self.backend_rules.route(message, active_flow),
                active_flow,
                fallback_reason="BRAIN_UNAVAILABLE",
            )
        # 4. Baat-cheet se khud seekhna: naam/pasand/kaam/saar consent
        #    ke saath store, "yaad rakho" asal me yaad. Capture fail
        #    ho jaye to turn nahi rukta, par note imaandaar rehta hai.
        if forget_capture is not None:
            result["memory_capture"] = forget_capture
        elif db is not None and user is not None:
            try:
                result["memory_capture"] = (
                    self.memory_service.capture_from_message(db, user, message)
                )
            except Exception as exc:
                logger.warning(
                    "brain memory capture unavailable type=%s",
                    type(exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass
                result["memory_capture"] = {
                    "memory_enabled": False,
                    "consent_asked": True,
                    "command": None,
                    "captured": [],
                    "forgotten": [],
                    "forgotten_all": False,
                    "summary_updated": False,
                    "note": (
                        "Yaad wala hissa is baar nahi chala, isliye is "
                        "baat se kuch store nahi kiya."
                    ),
                }
        # Jawab capture se pehle banta hai; capture ke baad use
        # asal haalat se milao taaki "yaad rakh liya" jhootha
        # daava consent band par screen par na rahe.
        result = _reconcile_memory_claim(result)
        self.stats.record_source(result["brain_source"])
        return result

    def _emergency_result(self, message: str, active_flow: Optional[str]) -> dict:
        understood = (
            "Ye emergency lagti hai. Turant 112 par call karo; "
            "ambulance ke liye 108 par bhi call kar sakte ho."
        )
        reason = "Emergency ke shabd mile, isliye sabse pehle emergency route."
        if active_flow and active_flow != "emergency":
            reason += f" Chal raha {active_flow} flow rok diya gaya hai."
        plan = None
        try:
            plan = _plan_dict(
                _synthetic_intent("emergency", understood, 0.95),
                message,
                self.settings.AI_MAX_STEPS,
            )
        except Exception:
            plan = None
        return _result_dict(
            message=message,
            route="emergency",
            intent_name="emergency",
            understood=understood,
            reason=reason,
            confidence=0.95,
            brain_source="emergency_rules",
            provider="emergency_rules",
            active_flow=active_flow,
            plan=plan,
            # Synthetic intent sirf plan ke liye hai; slots/actions ka
            # koi daava nahi — imaandaar khaali contract.
            contract=empty_brain_contract(),
            white_box={
                "heard": message,
                "understood": understood,
                "doing": "Baaki flow rok kar emergency madad ki jaankari de raha hoon.",
                "done": "112 (aur ambulance ke liye 108) par call karne ko kaha.",
                "failed": None,
            },
        )

    def _backend_rules_result(
        self,
        message: str,
        ruled: dict,
        active_flow: Optional[str],
        *,
        fallback_reason: Optional[str] = None,
        fallback_used: Optional[bool] = None,
    ) -> dict:
        if fallback_used is None:
            fallback_used = bool(fallback_reason)
        route = ruled["route"]
        # Bina-model raaste par bhi general sawaal ka imaandaar jawab:
        # hisaab rules se asal me hota hai, baaki par saaf label.
        answer = None
        if route == "general" and ruled["intent"] == "general_question":
            try:
                from shopping_ai.open_answer import rules_open_answer

                answer = {
                    **rules_open_answer(message).model_dump(),
                    "source": "rules",
                }
            except Exception:
                answer = None
        plan = None
        try:
            plan = _plan_dict(
                _synthetic_intent(
                    route, ruled["understood"], ruled["confidence"],
                    clarification=_gate_question(
                        route=route,
                        intent_name=ruled["intent"],
                        confidence=ruled["confidence"],
                        contract=empty_brain_contract(),
                        dangerous_action=None,
                    ),
                ),
                message,
                self.settings.AI_MAX_STEPS,
            )
        except Exception:
            plan = None
        return _result_dict(
            message=message,
            route=route,
            intent_name=ruled["intent"],
            understood=ruled["understood"],
            reason=ruled["reason"],
            confidence=ruled["confidence"],
            brain_source="rules_fallback" if fallback_used else "backend_rules",
            provider="backend_rules",
            active_flow=active_flow,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            plan=plan,
            # Backend rules/continuation ko slots/actions pata nahi:
            # imaandaar khaali contract, invent kabhi nahi.
            contract=empty_brain_contract(),
            white_box={
                "heard": message,
                "understood": ruled["understood"],
                "doing": "Rules se samjha; koi action execute nahi hua.",
                "done": f"{route}/{ruled['intent']} pehchana (rules).",
                "failed": (
                    f"Model nahi chala: {fallback_reason}"
                    if fallback_reason and fallback_used
                    else (
                        "Asli AI model laga nahi hai: MODEL_NOT_CONFIGURED"
                        if fallback_reason == "MODEL_NOT_CONFIGURED"
                        else None
                    )
                ),
            },
            answer=answer,
        )

    def _memory_context(self, db, user, message: str) -> tuple[str, int]:
        """Caller ki apni consent-wali yaad ka context (ya khaali).

        build_context khud fail-closed hai: consent band ya emergency
        query par items/context_text khaali, aur owner-scoping se dusre
        user ki yaad kabhi nahi aati. Retrieval fail ho jaye to routing
        nahi rukti — bina yaad ke imaandaar jawab jata hai.
        """
        if db is None or user is None:
            return "", 0
        try:
            context = self.memory_service.build_context(
                db, user, query=message, limit=8
            )
        except Exception as exc:  # yaad na mile to bhi jawab mile
            logger.warning(
                "brain memory context unavailable type=%s", type(exc).__name__
            )
            try:
                db.rollback()
            except Exception:
                pass
            return "", 0
        text = (context.get("context_text") or "").strip()
        if not text:
            return "", 0
        return text, len(context.get("items") or [])

    async def _brain_result(
        self, message, active_flow, *, user_id, user, db, cloud_opt_in,
        history: tuple[str, ...] = (),
    ) -> dict:
        from shopping_ai.brain import BrainInterpreter

        closables = []
        unconfigured = False
        if self.provider_factory is not None:
            provider, info = self.provider_factory()
        else:
            try:
                provider, info, closables = build_brain_provider(self.settings)
            except Exception:
                # Asli provider selected hai par configured nahi / ban
                # nahi paya: demo bolkar mat chhupao. Fallback ai/
                # brain ke rules hain (slots/history/gate ke saath),
                # backend keyword rules nahi; label rules_fallback +
                # PROVIDER_NOT_CONFIGURED saaf dikhega.
                provider = None
                info = brain_provider_info(self.settings)
                unconfigured = True
                self.stats.record_fallback("PROVIDER_NOT_CONFIGURED")
        if provider is None and active_flow in _CONTINUATION_FLOW:
            # Bina-model mode me hi continuation backend-rules se:
            # chal raha flow jaari, slots invent nahi, label imaandaar.
            # Asli model laga ho to ye raasta kabhi nahi chalta.
            import re

            from app.services.brain_routing_service import _CONTINUATION

            text = " ".join(message.casefold().split())
            if re.fullmatch(_CONTINUATION, text):
                return self._backend_rules_result(
                    message,
                    {
                        "route": active_flow,
                        "intent": "continuation",
                        "understood": f"Chal rahe {active_flow} flow ka hi jawab lagta hai.",
                        "reason": (
                            "Asli AI model laga nahi hai, isliye chal raha "
                            "flow rules se jaari rakha."
                        ),
                        "confidence": 0.7,
                    },
                    active_flow,
                    fallback_reason=(
                        "PROVIDER_NOT_CONFIGURED"
                        if unconfigured
                        else "MODEL_NOT_CONFIGURED"
                    ),
                    fallback_used=unconfigured,
                )
        # Memory sirf asli model ke liye: demo/rules-only me context
        # fetch hi nahi hota, taaki last_used jhootha na badhe.
        memory_text, memory_count = "", 0
        if provider is not None:
            memory_text, memory_count = self._memory_context(db, user, message)
        admission = None
        if provider is not None and db is not None and user_id is not None:
            admission = DbAdmission(db, user_id, self.settings)
        brain = BrainInterpreter(
            provider,
            max_attempts=self.settings.AI_BRAIN_MAX_ATTEMPTS,
            timeout_seconds=float(self.settings.AI_CORE_TIMEOUT_SECONDS),
            admission=admission,
            on_fallback=self.stats.record_fallback,
        )
        marker = None
        try:
            if cloud_opt_in:
                from app.ai.runtime import cloud_fallback_allowed

                marker = cloud_fallback_allowed.set(True)
            result = await brain.understand(
                message,
                active_flow=active_flow,
                memory_context=memory_text or None,
                history=tuple(history or ())[-12:],
            )
            # Khula jawab sirf general sawaal par, provider band hone
            # se pehle. Kaam wala intent (shopping/email/form/reminder/
            # emergency) is raaste ko kabhi nahi chhoota.
            answer, answer_attempts = await self._open_answer(
                message,
                result.intent,
                active_flow=active_flow,
                provider=provider,
                admission=admission,
                memory_text=memory_text,
                history=tuple(history or ())[-12:],
            )
        finally:
            if marker is not None:
                from app.ai.runtime import cloud_fallback_allowed

                cloud_fallback_allowed.reset(marker)
            for closable in closables:
                close = getattr(closable, "aclose", None)
                if close is not None:
                    try:
                        await close()
                    except Exception:
                        pass
        intent = result.intent
        route = "general" if intent.skill == "social" else intent.skill
        if route not in (
            "shopping", "email", "doctor", "form", "reminder", "bill", "travel",
            "emergency", "general", "shortcut", "scheduled", "buyer_guide",
        ):
            raise ValueError(f"unknown brain route: {route}")
        # Asal model ki safal call ka saboot health ke liye: sirf
        # tab jab provider asal ho aur jawab model se aaya ho
        # (brain ya khula jawab). Rules/demo/fallback par kabhi nahi.
        if info.get("is_real_model") and not info.get("is_mock") and (
            result.source == "model"
            or (answer or {}).get("source") == "model"
        ):
            self.stats.record_live_provider_verified(info["provider"])
        if unconfigured:
            reason = (
                "Asli model configured nahi hai (PROVIDER_NOT_CONFIGURED), "
                "isliye imaandaar rules fallback chala — model ka daava nahi."
            )
            provider_label = info["provider"]
        elif result.source == "model":
            reason = f"Asli model ({info['provider']}) ne ye route chuna."
            provider_label = info["provider"]
        elif result.source == "rules_fallback":
            reason = (
                f"Model nahi chala ({result.fallback_reason}), isliye "
                "imaandaar rules fallback chala."
            )
            provider_label = info["provider"]
        elif result.source == "rules_only":
            reason = "Asli AI model laga nahi hai; demo rules se samjha, model ka daava nahi."
            provider_label = "rules_only_demo"
        elif result.source == "deterministic_route":
            reason = (
                "Asli AI model laga nahi hai; ye seedha command taiyaar "
                "validated raaste se samjha, model ka daava nahi."
            )
            provider_label = "deterministic_route"
        else:  # emergency_rules (brain ke apne detector se)
            reason = "Emergency ke shabd mile, isliye sabse pehle emergency route."
            provider_label = "emergency_rules"
        memory_used = bool(getattr(result, "memory_used", False) and memory_text)
        if memory_used:
            reason += (
                f" Tumhari consent-wali yaad ({memory_count}) bhi "
                "samajhne me istemal hui."
            )
        return _result_dict(
            message=message,
            route=route,
            intent_name=intent.intent,
            understood=intent.understood,
            reason=reason,
            confidence=float(intent.confidence),
            brain_source="rules_fallback" if unconfigured else result.source,
            provider=provider_label,
            active_flow=active_flow,
            fallback_used=True if unconfigured else result.fallback_used,
            fallback_reason=(
                "PROVIDER_NOT_CONFIGURED" if unconfigured else result.fallback_reason
            ),
            attempts=result.attempts + answer_attempts,
            dangerous_action=intent.dangerous_action,
            requires_confirmation=bool(intent.requires_confirmation),
            plan=_plan_dict(intent, message, self.settings.AI_MAX_STEPS),
            contract=brain_intent_contract(intent),
            white_box={
                "heard": result.white_box.heard,
                "understood": result.white_box.understood,
                "doing": (
                    "Sawaal ka samjhaya hua jawab de raha hoon."
                    if answer
                    else result.white_box.doing
                ),
                "done": (
                    "Jawab screen par de diya ("
                    + (
                        "model se"
                        if answer["source"] == "model"
                        else "rules se, model ka daava nahi"
                    )
                    + ")."
                    if answer
                    else result.white_box.done
                ),
                "failed": result.white_box.failed,
            },
            memory_used=memory_used,
            memory_count=memory_count,
            answer=answer,
        )

    async def _open_answer(
        self,
        message,
        intent,
        *,
        active_flow,
        provider,
        admission,
        memory_text,
        history,
    ) -> tuple[Optional[dict], int]:
        """General sawaal ka khula jawab; baaki intent par (None, 0).

        Shartein pakki hain: skill=general + intent=general_question,
        clarification/negation/pending kaam na ho, aur koi kaam wala
        flow chal na raha ho — khula jawab kaam ko kabhi nahi khata.
        Taaza jaankari/medical-legal seema guard model se pehle rukta
        hai. Model fail ho to imaandaar rules jawab, label ke saath.
        """
        if (
            intent.skill != "general"
            or intent.intent != "general_question"
            or intent.clarification_question
            or intent.negated
            or intent.dangerous_action
            or getattr(intent, "pending_tasks", ())
            or active_flow not in (None, "general")
        ):
            return None, 0
        try:
            from shopping_ai.open_answer import (
                finalize_model_answer,
                guard_answer,
                rules_open_answer,
            )
        except Exception:
            return None, 0
        guarded = guard_answer(message)
        if guarded is not None:
            return {**guarded.model_dump(), "source": "rules"}, 0
        answer_open = getattr(provider, "answer_open", None)
        if provider is not None and callable(answer_open):
            try:
                if admission is not None:
                    await admission()
                model_answer = await answer_open(
                    message,
                    memory_context=memory_text or None,
                    history=tuple(history or ())[-12:],
                )
                final = finalize_model_answer(message, model_answer)
                return {**final.model_dump(), "source": "model"}, 1
            except Exception as exc:
                # Model jawab nahi de paya: nakli jawab nahi, imaandaar
                # rules jawab label ke saath. Wajah stats me bhi jati hai.
                code = getattr(exc, "code", type(exc).__name__)
                self.stats.record_fallback(f"OPEN_ANSWER_{code}")
                rules = rules_open_answer(message)
                return {**rules.model_dump(), "source": "rules_fallback"}, 1
        rules = rules_open_answer(message)
        return {**rules.model_dump(), "source": "rules"}, 0


# -- brain eval score (uplabdh ho to) -----------------------------------
# Eval fake/recorded provider ke saath pipeline regression score hai,
# live model quality ka saboot nahi. Cases/eval uplabdh na ho ya fail
# ho to imaandaari se None; health kabhi iski wajah se fail nahi hoti.
_eval_cache: dict = {"score": None, "checked_at": 0.0}
_eval_lock = threading.Lock()
_EVAL_RETRY_SECONDS = 300.0


def brain_eval_score() -> Optional[dict]:
    now = time.monotonic()
    with _eval_lock:
        if _eval_cache["score"] is not None:
            return _eval_cache["score"]
        if now - _eval_cache["checked_at"] < _EVAL_RETRY_SECONDS and _eval_cache["checked_at"]:
            return None
        _eval_cache["checked_at"] = now
    try:
        import asyncio

        from shopping_ai.brain_eval import run_brain_eval

        report = asyncio.run(run_brain_eval())
        score = {
            "total": report.total,
            "brain_passed": report.brain_passed,
            "rules_passed": report.rules_passed,
            "baseline_passed": report.baseline_passed,
            "scope": report.scope,
            "live_provider_verified": False,
        }
    except Exception:
        return None
    with _eval_lock:
        _eval_cache["score"] = score
    return score


def brain_health(settings, stats: BrainStats = brain_stats) -> dict:
    """GET /health ke liye brain status: provider, mock/asli, fallback
    count, eval score (uplabdh ho to). Secret kabhi nahi.

    ``live_provider_verified`` hardcoded nahi hai: asal model ki
    safal call ke baad hi True hota hai, aur sirf usi provider ke
    liye jiski call safal hui thi — provider badal jaye to purana
    saboot naye provider ka daava nahi banta. Eval score ka apna
    ``live_provider_verified`` False hi rehta hai, kyunki eval
    fake/recorded provider par chalta hai.
    """
    info = brain_provider_info(settings)
    snapshot = stats.snapshot()
    verified = bool(
        snapshot["live_provider_verified"]
        and info["is_real_model"]
        and not info["is_mock"]
        and snapshot["live_provider_verified_provider"] == info["provider"]
    )
    return {
        "provider": info["provider"],
        "model": info["model"],
        "is_mock": info["is_mock"],
        "is_real_model": info["is_real_model"],
        "configured": info["configured"],
        "detail": info["detail"],
        "demo_mode": settings.AI_DEMO_MODE,
        "environment": settings.ENV,
        "max_attempts": settings.AI_BRAIN_MAX_ATTEMPTS,
        "timeout_seconds": settings.AI_CORE_TIMEOUT_SECONDS,
        **snapshot,
        "eval": brain_eval_score(),
        "live_provider_verified": verified,
    }
