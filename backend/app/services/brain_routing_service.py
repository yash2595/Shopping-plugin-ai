"""Brain routing: user message -> skill route (white-box).

Order hamesha ye hai:
1. Emergency sabse pehle, active flow ke beech me bhi. Ye check backend
   ke apne deterministic rules se hota hai, kisi model/brain ka intezaar
   nahi hota.
2. Asli endpoint (POST /v1/brain/route) model-first hai:
   ``app.ai.brain_route.ModelBrainRouter`` asli provider ko primary
   rakhta hai. Ye module uske liye emergency detector + bina-model
   backend-rules fallback deta hai.
3. ``AiBrainRouter`` purana bina-model adapter hai (provider=None):
   jawab me ``fallback_reason=MODEL_NOT_CONFIGURED`` saaf dikhta hai,
   rules ko model kabhi nahi bola jata. Naya kaam ModelBrainRouter
   se hi jayega.
"""

import re
from typing import Optional, Protocol

from app.schemas.brain import brain_intent_contract, empty_brain_contract

# Emergency shabdon ki list: Hinglish + English + Devanagari.
# "emergency nahi hai" jaisi saaf naa ho aur koi symptom na ho to
# emergency nahi manenge; symptom hamesha jeetega.
_EMERGENCY_SYMPTOMS = (
    r"chest pain|seene me dard|seena dard|छाती में दर्द|सीने में दर्द",
    r"saans (?:nahi|nhi) aa|saans phool|breathing (?:problem|difficulty)|सांस नहीं",
    # Aam bol-chaal ke lakshan (layman): saans rukna, muh tedha/bol na
    # pana (stroke), daura padna, saap kaatna, sikka nigalna, dil tez
    # + dard/paseena.
    r"saans (?:ruk|band|atak)|saans lene me (?:takleef|dikkat|pareshani)"
    r"|सांस (?:रुक|बंद|अटक)|साँस (?:रुक|बंद)",
    r"(?:muh|munh|mooh) (?:tedha|tedhi|terha|teda)|मुंह टेढ़ा|मुँह टेढ़ा"
    r"|bol (?:nahi|nhi) pa (?:raha|rahi|rahe)|बोल नहीं पा",
    r"daura (?:pad|pada|aaya|aa gaya|aa raha)|mirgi (?:ka daura|aa|pad)"
    r"|seizure|jhatke aa rahe|दौरा (?:पड़|पड़ा|आया)|मिर्गी (?:का दौरा|आ)",
    r"(?:saap|saanp|naag) (?:ne )?(?:kaat|kata|das)|snake ?bite"
    r"|bichhoo (?:ne )?(?:kaat|kata)|सांप (?:ने )?(?:काट|काटा)|साँप ने काटा",
    # Dawai ki goli nigalna roz ka kaam hai, emergency nahi; sikka/
    # button/battery nigalna ya gale me atakna hi lakshan hai.
    r"(?:sikka|coin|button|battery) nigal"
    r"|gale me (?:kuch )?atak gaya|सिक्का निगल",
    r"dil (?:bahut )?tez.{0,40}(?:dard|paseena)"
    r"|(?:dard|paseena).{0,40}dil (?:bahut )?tez"
    r"|seene me (?:tez )?dard.{0,40}paseena"
    r"|paseena.{0,40}seene me dard"
    r"|दिल तेज़.{0,40}(?:दर्द|पसीना)|सीने में दर्द.{0,40}पसीना",
    r"behosh|unconscious|faint ho|बेहोश",
    r"khoon (?:beh|nikal|aa)|bleeding|खून",
    r"heart attack|dil ka daura|हार्ट अटैक",
    r"accident ho|takkar ho|एक्सीडेंट|दुर्घटना",
    r"aag lag|jal gaya|jal gayi|burn ho|आग लग|जल गया",
    r"zeher|poison|ज़हर|जहर",
    r"ambulance|एम्बुलेंस|एंबुलेंस",
    r"khud ko nuksan|suicide|marna chahta|marna chahti|आत्महत्या",
    r"bachao|बचाओ|madad karo.*(?:jaldi|turant|abhi)",
)
# Aam girna: "main gir gaya" lakshan hai, par cheez giri ho
# ("phone gir gaya") to nahi. Isiliye ye pattern strong symptoms
# se alag hai — pehle asal lakshan jeetega, phir cheez-girne ka
# veto, phir aam girna.
_GENERIC_FALL = r"gir gaya|gir gayi|gir gaye|गिर गया|गिर गई"
# Cheez giri/tooti hai, banda nahi: "phone gir gaya, toot gaya"
# emergency nahi hai — jab tak koi asal lakshan saath na ho.
# Veto sirf aam girne/ai detector par lagta hai, lakshan par kabhi
# nahi: "phone gir gaya aur daura pad raha hai" emergency hi hai.
_OBJECT_FALL = re.compile(
    r"\b(?:phone|mobile|screen|glass|sheesha|shisha|botal|bottle|"
    r"ghadi|watch|laptop|tablet|tv|remote|charger|chashma|bartan|"
    r"plate|katora|khilona|toy)\b[^.!?]{0,30}"
    r"(?:gir|toot|toota|tooti|phoot|phata)"
    r"|(?:gir|toot) (?:gaya|gayi)[^.!?]{0,30}"
    r"\b(?:phone|mobile|screen|glass|sheesha|botal|ghadi|laptop)\b"
    r"|फ़ोन गिर|फोन गिर|मोबाइल गिर"
)
_INJURY_WORDS = re.compile(
    r"chot|khoon|behosh|dard|hospital|ambulance|haddi|fracture|"
    r"saans|seene|dil|bachao|चोट|खून|बेहोश|दर्द|अस्पताल"
)
_EMERGENCY_WORD = r"\bemergency\b|इमरजेंसी|आपातकाल"
_EMERGENCY_NEGATED = r"emergency (?:nahi|nahin|nhi)|koi emergency nahi|इमरजेंसी नहीं"

_EMAIL_WORDS = (
    r"\b(?:email|mail|gmail)\b|ईमेल|मेल (?:bhejo|bhej|likho|kar)",
    r"(?:mail|email) (?:bhejo|bhej do|likh do|draft)",
)
_DOCTOR_WORDS = (
    r"\b(?:doctor|hospital|clinic|appointment|dawai|medicine)\b|डॉक्टर|अस्पताल|दवाई",
    r"bukhar|khansi|sardi|pet dard|sir dard|dard ho raha|बुखार|खांसी|दर्द",
    r"checkup|ilaaj|treatment|इलाज",
)
_SHOPPING_WORDS = (
    r"\b(?:kharidna|kharid|shopping|cart|order|price|budget|discount|offer)\b",
    r"खरीद|कार्ट|ऑर्डर|कीमत|दाम",
    r"\b(?:amazon|flipkart|myntra|meesho)\b",
    r"(?:dikhao|dikha do|chahiye).{0,40}(?:phone|mobile|shoes|jute|kapde|watch|ghadi|laptop|tv|fridge)",
    r"(?:phone|mobile|shoes|jute|kapde|watch|ghadi|laptop) (?:chahiye|dikhao|lena hai|le na hai)",
    r"sasta|mehenga|compare karo|तुलना",
)
_CONTINUATION = (
    r"^(?:haan|ha|yes|nahi|nahin|no|theek hai|thik hai|ok|okay|aage|"
    r"wahi|ye wala|yeh wala|pehla|dusra|teesra|first|second|third|"
    r"\d{1,2})(?:[, ]+(?:ye wala|yeh wala|wahi|theek hai|thik hai))?[.! ]*$"
)


def detect_emergency(message: str) -> bool:
    """Emergency hai ya nahi. Symptom hamesha jeetega; sirf shabd
    'emergency' ke saath saaf naa ho to emergency nahi."""
    text = " ".join(message.casefold().split())
    # Asal lakshan hamesha pehle: cheez girne ke saath daura/saap/
    # sikka/muh-tedha ho to veto use kabhi nahi rokega.
    if any(re.search(pattern, text) for pattern in _EMERGENCY_SYMPTOMS):
        return True
    if re.search(_EMERGENCY_WORD, text) and not re.search(
        _EMERGENCY_NEGATED, text
    ):
        return True
    # Cheez giri/tooti, banda theek: "phone gir gaya toot gaya" par
    # emergency ka jhootha alarm nahi — chot ka koi shabd ho to ye
    # veto nahi lagega.
    if _OBJECT_FALL.search(text) and not _INJURY_WORDS.search(text):
        return False
    if re.search(_GENERIC_FALL, text):
        return True
    # ai/ ke maujooda intents ka detector bhi istemal karo agar mile.
    try:
        from shopping_ai.intents import detect_emergency as _ai_detect

        if _ai_detect(message):
            return True
    except Exception:
        pass
    if re.search(_EMERGENCY_WORD, text):
        return not re.search(_EMERGENCY_NEGATED, text)
    return False


class BrainRouter(Protocol):
    """Routing ka interface. Naya brain jude to bas ye implement karo."""

    def route(self, message: str, active_flow: Optional[str]) -> dict: ...


def _result(
    message: str,
    route: str,
    intent: str,
    understood: str,
    reason: str,
    confidence: float,
    brain_source: str,
    active_flow: Optional[str],
    contract: Optional[dict] = None,
) -> dict:
    # Structured action contract har raaste par: asal BrainIntent wala
    # raasta apna deta hai, backend-rules/continuation/emergency par
    # imaandaar khaali (jo pata nahi wo null/khaali, invent nahi).
    if contract is None:
        contract = empty_brain_contract()
    return {
        "heard": message,
        "understood": understood,
        "route": route,
        "intent": intent,
        "reason": reason,
        "slots": contract["slots"],
        "actions": contract["actions"],
        "negated": contract["negated"],
        "correction": contract["correction"],
        "clarification_question": contract["clarification_question"],
        "emergency": route == "emergency",
        "active_flow_overridden": bool(
            active_flow and route != active_flow and route == "emergency"
        ),
        "confidence": confidence,
        "brain_source": brain_source,
        # Bina-model raaston par imaandaar wajah; emergency par None
        # (emergency bypass suraksha hai, model ki kami nahi).
        "fallback_reason": (
            None if route == "emergency" else "MODEL_NOT_CONFIGURED"
        ),
        "fallback_used": False,
    }


def _emergency_result(message: str, active_flow: Optional[str]) -> dict:
    reason = "Emergency ke shabd mile, isliye sabse pehle emergency route."
    if active_flow and active_flow != "emergency":
        reason += f" Chal raha {active_flow} flow rok diya gaya hai."
    return _result(
        message,
        "emergency",
        "emergency",
        "Ye emergency lagti hai. Turant 112 par call karo; "
        "ambulance ke liye 108 par bhi call kar sakte ho.",
        reason,
        0.95,
        "backend_rules",
        active_flow,
    )


class BackendRuleRouter:
    """Backend ke apne saaf rules. ai/ brain na mile to ye chalta hai."""

    def route(self, message: str, active_flow: Optional[str] = None) -> dict:
        if detect_emergency(message):
            return _emergency_result(message, active_flow)
        text = " ".join(message.casefold().split())

        # Chhota continuation jawab ("haan", "ye wala") chal rahe flow me
        # hi rahega; naya skill shabd aaye to wahi jeetega.
        explicit = self._explicit_route(text)
        if explicit is None and active_flow and re.fullmatch(_CONTINUATION, text):
            return _result(
                message,
                active_flow,
                "continuation",
                f"Chal rahe {active_flow} flow ka hi jawab lagta hai.",
                "Koi naya kaam nahi bola gaya, isliye wahi flow jaari rakha.",
                0.7,
                "backend_rules",
                active_flow,
            )
        if explicit is not None:
            route, intent, understood, reason = explicit
            return _result(
                message, route, intent, understood, reason, 0.85,
                "backend_rules", active_flow,
            )
        # Namaste/jai jaise social shabd shopping_ai intents se pehchano.
        try:
            from shopping_ai.intents import social_kind

            if social_kind(message):
                return _result(
                    message,
                    "general",
                    "greeting",
                    "Namaste! Batao, kya karna hai?",
                    "Ye sirf greeting/social baat hai, koi kaam nahi bola gaya.",
                    0.9,
                    "backend_rules",
                    active_flow,
                )
        except Exception:
            pass
        return _result(
            message,
            "general",
            "general_question",
            "Samajh gaya, ye aam baat/sawaal lagta hai.",
            "Shopping, email, doctor ya emergency ke saaf shabd nahi mile.",
            0.5,
            "backend_rules",
            active_flow,
        )

    @staticmethod
    def _explicit_route(text: str):
        # Parity pehle: shortcut/schedule/buyer-guide apni route
        # hai — "mera subah wala kaam chalao" reminder nahi,
        # "schedule karo" reminder_create nahi. Slots yahan nahi
        # bante; asal slots ai brain ke deterministic raaste se
        # aate hain, ye sirf brain na mile tab ka labelled fallback hai.
        if re.search(
            r"\bschedule\s+(?:karo|kar\s+do|karna|banao|set\s+karo|lagao)\b"
            r"|\bscheduled\s+task\b",
            text,
        ):
            return (
                "scheduled",
                "scheduled_create",
                "Scheduled task banane ki baat lagti hai.",
                "Message me schedule karne ke shabd mile.",
            )
        if re.search(r"\bbuyer\s+guide\b|\bbuying\s+guide\b", text):
            return (
                "buyer_guide",
                "buyer_guide",
                "Buyer guide ki baat lagti hai.",
                "Message me buyer guide ke shabd mile.",
            )
        if re.search(r"\bshortcut\b", text) or re.search(
            r"\b\w+\s+(?:wala|wali|wale)\s+kaam\s+(?:mat\s+)?(?:chalao|chala\s+do)\b",
            text,
        ):
            run = bool(
                re.search(r"\b(?:chalao|chala\s+do|run\s+karo|shuru\s+karo)\b", text)
            )
            return (
                "shortcut",
                "shortcut_run" if run else "shortcut_create",
                "Saved shortcut ki baat lagti hai.",
                "Message me shortcut/saved kaam ke shabd mile.",
            )
        # Calendar pehle: "doctor ki yaad dila" reminder hai, doctor
        # appointment nahi; "bill kitna hai" shopping price nahi.
        # Slots yahan nahi bante (backend-rules contract khaali hai);
        # asal slots ai brain ke deterministic raaste se aate hain.
        if re.search(
            r"\b(yaad\s+dila\w*|reminder)\b", text
        ):
            return (
                "reminder",
                "reminder_create",
                "Reminder lagane ki baat lagti hai.",
                "Message me yaad-dilane/reminder ke shabd mile.",
            )
        if re.search(r"\b(bill|recharge)\b", text):
            return (
                "bill",
                "bill_query",
                "Bill/recharge ki baat lagti hai.",
                "Message me bill/recharge ke shabd mile.",
            )
        if any(re.search(p, text) for p in _EMAIL_WORDS):
            return (
                "email",
                "email_draft",
                "Email likhne/bhejne ka kaam lagta hai.",
                "Message me email/mail ke shabd mile.",
            )
        if any(re.search(p, text) for p in _DOCTOR_WORDS):
            return (
                "doctor",
                "doctor_appointment",
                "Doctor/appointment se juda kaam lagta hai.",
                "Message me doctor/bimari ke shabd mile, par emergency nahi hai.",
            )
        # Yatra shopping se pehle: "5000 budget me Delhi se Jaipur
        # train" shopping nahi hai. Reminder/bill upar pehle hi jeet
        # chuke hain ("train ki yaad dila" reminder hi rahega). Slots
        # yahan nahi bante; asal slots ai brain ke deterministic
        # raaste se aate hain.
        if re.search(r"\b(train|flight|hotel|yatra)\b", text):
            return (
                "travel",
                "travel_search",
                "Yatra (train/flight/hotel) ki baat lagti hai.",
                "Message me train/flight/hotel/yatra ke shabd mile.",
            )
        if any(re.search(p, text) for p in _SHOPPING_WORDS):
            return (
                "shopping",
                "requirements",
                "Shopping ka kaam lagta hai.",
                "Message me kharidari/price/product ke shabd mile.",
            )
        return None


class AiBrainRouter:
    """Bina-model ai/ brain adapter (purana raasta, demo/rules only).

    Asli model wala raasta ModelBrainRouter hai; ye adapter provider
    kabhi nahi chalata aur jawab me MODEL_NOT_CONFIGURED saaf deta
    hai. Brain uplabdh na ho to backend rules, wahi label ke saath.
    Emergency is adapter se pehle hi check hoti hai.
    """

    def __init__(self, fallback: Optional[BackendRuleRouter] = None):
        self.fallback = fallback or BackendRuleRouter()

    def route(self, message: str, active_flow: Optional[str] = None) -> dict:
        if detect_emergency(message):
            return _emergency_result(message, active_flow)
        # Bina-model mode me chhota continuation jawab chal rahe flow
        # me hi rahega. Asli model laga ho to ye adapter istemal hi
        # nahi hota — ModelBrainRouter model ko hi poochhta hai.
        text = " ".join(message.casefold().split())
        if (
            active_flow
            and active_flow != "emergency"
            and re.fullmatch(_CONTINUATION, text)
        ):
            return _result(
                message,
                active_flow,
                "continuation",
                f"Chal rahe {active_flow} flow ka hi jawab lagta hai.",
                "Koi naya kaam nahi bola gaya, isliye wahi flow jaari rakha.",
                0.7,
                "backend_rules",
                active_flow,
            )
        try:
            import asyncio

            from shopping_ai.brain import BrainInterpreter

            brain = BrainInterpreter(provider=None)
            result = asyncio.run(
                brain.understand(message, active_flow=active_flow)
            )
            intent = result.intent
            route = intent.skill
            if route == "social":
                route = "general"
            if route not in (
                "shopping", "email", "doctor", "form", "reminder", "bill", "travel",
                "emergency", "general", "shortcut", "scheduled", "buyer_guide",
            ):
                raise ValueError(f"unknown brain route: {route}")
            return _result(
                message,
                route,
                intent.intent,
                intent.understood,
                "Asli AI model laga nahi hai; ai/ brain ke taiyaar rules "
                "ne ye route chuna, model ka daava nahi.",
                float(intent.confidence),
                result.source,
                active_flow,
                contract=brain_intent_contract(intent),
            )
        except Exception:
            return self.fallback.route(message, active_flow)


def get_brain_router() -> BrainRouter:
    return AiBrainRouter()
