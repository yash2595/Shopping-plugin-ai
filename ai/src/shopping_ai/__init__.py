"""Public interface for the future backend adapter."""

from shopping_ai.brain import (
    BrainIntent,
    BrainInterpreter,
    BrainResult,
    brain_reply_text,
)
from shopping_ai.browser_agent_policy import (
    PolicyDecision,
    SitePermissions,
    decide_site_access,
    screen_page_text,
)
from shopping_ai.config import AIConfig
from shopping_ai.conversation import (
    Conversation,
    ConversationContext,
    ConversationReply,
    ConversationState,
    ConversationTurn,
)
from shopping_ai.coupon_saathi import (
    CouponApplyProposal,
    CouponEvaluation,
    CouponReport,
    CouponSignal,
    analyze_coupons,
    coupon_saathi,
)
from shopping_ai.engine import ShoppingAI, create_ai
from shopping_ai.form_saathi import (
    FormField,
    FormState,
    FormTurn,
    form_reply,
    mask_pii_text,
    normalize_form_fields,
    start_form,
    template_fields,
)
from shopping_ai.learning import (
    EvalCandidate,
    FeedbackInput,
    LearningSignal,
    MemoryPreferenceProposal,
    feedback_eval_export,
    learning_signal,
)
from shopping_ai.models import AIRequest, AIResponse
from shopping_ai.orchestrator import Orchestrator, Principal, RunState
from shopping_ai.planner import BoundedPlanner, Plan, PlanStep
from shopping_ai.price_guardian import (
    DiscountSignal,
    PriceGuardian,
    PricePoint,
    analyze_price_guardian,
)
from shopping_ai.referential import ReferentialAction, ReferentialParse, parse_referential
from shopping_ai.review_trust import ReviewTrust, TrustSignal, analyze_review_trust
from shopping_ai.review_verdict import ReviewInput, ReviewVerdict, build_review_verdict
from shopping_ai.study import (
    StudyItem,
    StudyObservation,
    StudyPlan,
    StudySession,
    rules_study_plan,
    study_observation,
)
from shopping_ai.voice import AudioClip, VoiceConversation, VoiceReply, VoiceTurn

__all__ = [
    "AIConfig",
    "BrainIntent",
    "BrainInterpreter",
    "BrainResult",
    "brain_reply_text",
    "FeedbackInput",
    "LearningSignal",
    "EvalCandidate",
    "MemoryPreferenceProposal",
    "learning_signal",
    "feedback_eval_export",
    "BoundedPlanner",
    "ReferentialAction",
    "ReferentialParse",
    "parse_referential",
    "ReviewInput",
    "ReviewVerdict",
    "build_review_verdict",
    "ReviewTrust",
    "TrustSignal",
    "analyze_review_trust",
    "screen_page_text",
    "decide_site_access",
    "SitePermissions",
    "PolicyDecision",
    "PricePoint",
    "PriceGuardian",
    "DiscountSignal",
    "analyze_price_guardian",
    "CouponApplyProposal",
    "CouponEvaluation",
    "CouponReport",
    "CouponSignal",
    "analyze_coupons",
    "coupon_saathi",
    "FormField",
    "FormState",
    "FormTurn",
    "start_form",
    "form_reply",
    "normalize_form_fields",
    "template_fields",
    "mask_pii_text",
    "StudyItem",
    "StudyObservation",
    "StudyPlan",
    "StudySession",
    "rules_study_plan",
    "study_observation",
    "Plan",
    "PlanStep",
    "AIRequest",
    "AIResponse",
    "ShoppingAI",
    "create_ai",
    "Orchestrator",
    "Principal",
    "RunState",
    "AudioClip",
    "VoiceConversation",
    "VoiceReply",
    "VoiceTurn",
    "ConversationContext",
    "Conversation",
    "ConversationState",
    "ConversationTurn",
    "ConversationReply",
]
