import re
import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import Field, field_validator

from app.schemas.common import BaseSchema

MemoryKind = Literal["preference", "conversation_summary"]
MemorySource = Literal["user", "assistant", "system"]

_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.\-]{0,119}$")


def _clean_key(value: str) -> str:
    key = value.strip().lower().replace(" ", "_")
    if not _KEY_PATTERN.fullmatch(key):
        raise ValueError(
            "key sirf chhote akshar, number, '_' '-' '.' me ho sakti hai"
        )
    return key


class ConsentUpdate(BaseSchema):
    memory_enabled: bool
    # Consent band karte waqt purani yaadein bhi mita dein ya nahi.
    delete_existing: bool = False


class ConsentRead(BaseSchema):
    memory_enabled: bool
    # Onboarding par izaazat poochhi gayi hai ya nahi: row hi na ho to
    # False — frontend tabhi pehli baar poochhta hai, baar-baar nahi.
    consent_asked: bool = False
    consented_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted_memories: int = 0


class MemoryCreate(BaseSchema):
    kind: MemoryKind
    key: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=2000)
    source: MemorySource = "user"
    # Retention: kitne din baad yaad expire ho. Na do to preference kabhi
    # expire nahi hoti aur conversation_summary 90 din me expire hoti hai.
    ttl_days: Optional[int] = Field(default=None, ge=1, le=3650)

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        return _clean_key(value)

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value khaali nahi ho sakti")
        return value.strip()


class MemoryUpdate(BaseSchema):
    key: Optional[str] = Field(default=None, min_length=1, max_length=120)
    value: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    # ttl_days do to expiry ab se utne din; clear_expiry=true ho to expiry
    # hat jayegi. Dono ek saath aayein to clear_expiry jeetega.
    ttl_days: Optional[int] = Field(default=None, ge=1, le=3650)
    clear_expiry: bool = False

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: Optional[str]) -> Optional[str]:
        return _clean_key(value) if value is not None else None

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("value khaali nahi ho sakti")
        return value.strip() if value is not None else None


class MemoryRead(BaseSchema):
    id: uuid.UUID
    kind: MemoryKind
    key: str
    value: str
    source: MemorySource
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    # Is write me kaunsi PII mask hui (khaali = kuch mask nahi hua).
    pii_masked: List[str] = Field(default_factory=list)
    # Contradiction par purani jin keys ki yaad is nayi se badli/miti.
    replaced_keys: List[str] = Field(default_factory=list)


class ConversationMessage(BaseSchema):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text khaali nahi ho sakta")
        return value.strip()


class SummarizeRequest(BaseSchema):
    """Baaton se summary khud banakar store karo (consent zaroori).

    Summary local extractive hai — user ki khaas baatein chun kar jodi
    jati hain, koi model/LLM summary hone ka daava nahi.
    """

    messages: List[ConversationMessage] = Field(min_length=1, max_length=50)
    key: str = Field(default="auto_summary", min_length=1, max_length=120)
    ttl_days: Optional[int] = Field(default=None, ge=1, le=3650)

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        return _clean_key(value)


class SummarizeRead(BaseSchema):
    memory: MemoryRead
    created: bool
    # Imaandaar label: ye extractive local summary hai, model ki nahi.
    summary_method: Literal["extractive_local"] = "extractive_local"
    messages_considered: int
    statements_kept: int


class MemoryContextItem(BaseSchema):
    id: uuid.UUID
    kind: MemoryKind
    key: str
    value: str
    updated_at: datetime
    expires_at: Optional[datetime] = None
    # Query se kitna milan (0 = sirf preference/recent hone par aaya).
    relevance: float = 0.0
    # Kyun chuna gaya: matched_words / preference / recent_summary.
    why: str


class MemoryContextRead(BaseSchema):
    """Jawab/routing me istemal ke liye taiyaar memory context.

    Consent band ho to memory_enabled=False aur context khaali milega —
    yaadein store padi hon tab bhi istemal nahi hongi. Emergency query
    par bhi context khaali aur emergency=True, taaki madad me deri na ho.
    """

    memory_enabled: bool
    emergency: bool = False
    guidance: Optional[str] = None
    items: List[MemoryContextItem] = Field(default_factory=list)
    # Prompt/jawab me seedha rakhne layak labelled lines.
    context_text: str = ""
    expired_purged: int = 0


class MemoryGreetingRead(BaseSchema):
    recognized: bool
    memory_enabled: bool
    consent_asked: bool = False
    greeting: str
    based_on: List[str] = Field(default_factory=list)
