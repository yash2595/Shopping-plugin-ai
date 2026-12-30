"""Lambi yaad ka service layer.

Rules (fail-closed):
- Consent nahi hai to write reject (403 memory_consent_required).
  Consent row hi na ho to bhi OFF mana jayega. Consent band ho to
  context retrieval bhi khaali milegi — padi hui yaadein istemal nahi
  hongi, sirf user khud list/delete kar sakega.
- Value me phone/email/Aadhaar/card plain store nahi hota, mask hota hai.
- Key me PII ho to write reject (key chhoti pehchan hai, mask ka matlab nahi).
- Har read/write owner-scoped hai; dusre user ki yaad 404 degi.
- Contradiction: wahi kind+key dobara aaye to purani value badal jati
  hai. Pasand ke alias keys ek samooh, nafrat ke alag: nayi pasand
  purani pasand-alias mitati hai par nafrat ko nahi chhuti (aur
  ulta bhi nahi); sirf ek hi rang par ulta bol purani ulta yaad
  mitata hai. Mit ti keys ``replaced_keys`` me dikhti hain.
- Retention: conversation_summary default 90 din me expire hoti hai,
  preference tab tak rehti hai jab tak user na mitaye; ttl_days se dono
  badle ja sakte hain. Expired yaad list/context me nahi aati aur lazy
  purge se mit jati hai.
- Baaton ka summary khud banta hai (POST /v1/memory/summarize), par ye
  local extractive summary hai — model/LLM summary ka daava nahi.
  Emergency wali baat memory me store nahi hoti; pehle 112.
- Memory sirf store nahi hoti: GET /v1/memory/context jawab/routing ke
  liye relevant yaadein + taiyaar context_text deta hai, aur istemal par
  last_used_at taaza hota hai. Brain routing (POST /v1/brain/route)
  asal model call se pehle build_context() bulakar yahi context model
  ko deta hai; consent band/emergency par context khaali rehta hai.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.brain import MemoryConsent, UserMemory
from app.models.user import User
from app.repositories.memory_repo import MemoryRepository
from app.repositories.privacy_repo import PrivacyRepository
from app.schemas.memory import MemoryCreate, MemoryUpdate, SummarizeRequest
from app.services.emergency_text import EMERGENCY_GUIDANCE, looks_like_emergency
from app.services.memory_capture import (
    FORGET_TOPICS,
    detect_command,
    extract_facts,
    is_question,
    is_third_person,
    normalize_colour_name,
    remembered_fact_key,
)
from app.services.review_service import content_words
from app.services.text_safety import contains_pii, mask_pii

MAX_MEMORIES_PER_USER = 500
SUMMARY_DEFAULT_TTL_DAYS = 90
_MAX_SUMMARY_CHARS = 1200
_MAX_SUMMARY_STATEMENTS = 8

# Ek hi vishay ke alias preference keys. Nayi yaad aane par inme se purani
# doosri keys mit jati hain (contradiction ka saaf badlaav).
# Pasand aur nafrat ALAG samooh hain: "neela pasand, kala nafrat"
# dono saath rahenge, ek dusre ko nahi mitayenge. Sirf ek hi rang
# par ulta bol aaye ("kala pasand" ke baad "kala nafrat") to purani
# ulta yaad mit ti hai.
_PASAND_RANG_KEYS = {
    "pasand_rang", "pasandida_rang", "favourite_colour",
    "favorite_color", "rang", "colour", "color",
}
_NAFRAT_RANG_KEYS = {"nafrat_rang", "disliked_colour"}
_PREFERENCE_ALIAS_GROUPS = (
    _PASAND_RANG_KEYS,
    _NAFRAT_RANG_KEYS,
    {"budget", "budget_max", "max_budget", "budget_limit", "kharcha_limit"},
    {"shoe_size", "jute_size", "footwear_size"},
    {"pasand_brand", "favourite_brand", "favorite_brand", "brand"},
    {"bhasha", "pasand_bhasha", "language", "preferred_language"},
    {"sheher", "city", "current_city"},
    {"pasand_khana", "favourite_food", "favorite_food", "khana"},
    {"delivery_speed", "delivery_pasand", "pasand_delivery"},
)


def _alias_siblings(key: str) -> List[str]:
    for group in _PREFERENCE_ALIAS_GROUPS:
        if key in group:
            return sorted(group - {key})
    return []


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _expiry_for(kind: str, ttl_days: Optional[int]) -> Optional[datetime]:
    if ttl_days is not None:
        return _utc_now() + timedelta(days=ttl_days)
    if kind == "conversation_summary":
        return _utc_now() + timedelta(days=SUMMARY_DEFAULT_TTL_DAYS)
    return None


# Summary me rakhne layak baaton ke sanket shabd (Hinglish + English).
_SALIENT_WORDS = {
    "pasand", "napasand", "chahiye", "budget", "size", "rang", "brand",
    "mera", "meri", "mujhe", "yaad", "kal", "aaj", "appointment",
    "doctor", "email", "mail", "shoes", "jute", "phone", "laptop",
    "ghar", "sheher", "bhasha", "khana", "delivery", "sasta", "mehenga",
    "prefer", "like", "dislike", "want", "need", "remember", "naam",
    "kaam", "ghadi", "watch", "office", "company", "pasandida",
}
_ASSISTANT_SALIENT_WORDS = {
    "draft", "book", "bheja", "nahi", "taiyaar", "ready", "mil", "gaya",
    "summary", "options", "dikhaya",
}


def extract_summary_statements(
    messages: Sequence, max_statements: int = _MAX_SUMMARY_STATEMENTS
) -> List[str]:
    """Baaton se khaas kathan chuno (extractive, koi model nahi).

    User ki baatein pehle, Vaani ki sirf kaam ki baatein (draft/book
    jaisi). Duplicate aur bahut chhoti baatein chhod di jati hain.
    """
    kept: List[str] = []
    seen = set()
    assistant_kept = 0
    for message in messages:
        sentences = re.split(r"(?<=[.!?])\s+|\n+", message.text.strip())
        for sentence in sentences:
            clean = " ".join(sentence.split()).strip(" .")
            if len(clean.split()) < 4:
                continue
            normalized = clean.casefold()
            if normalized in seen:
                continue
            words = set(re.findall(r"[a-z]+", normalized))
            if message.role == "user":
                if not (words & _SALIENT_WORDS):
                    continue
                line = f"User: {clean}"
            else:
                if assistant_kept >= 3 or not (words & _ASSISTANT_SALIENT_WORDS):
                    continue
                line = f"Vaani: {clean}"
                assistant_kept += 1
            seen.add(normalized)
            kept.append(line)
            if len(kept) >= max_statements:
                return kept
    return kept


class MemoryService:
    def __init__(self, repo: Optional[MemoryRepository] = None):
        self.repo = repo or MemoryRepository()

    # -- consent ---------------------------------------------------------
    def get_consent(self, db: Session, user: User) -> dict:
        row = self.repo.get_consent(db, user.id)
        if row is None:
            return {
                "memory_enabled": False,
                "consent_asked": False,
                "consented_at": None,
                "updated_at": None,
                "deleted_memories": 0,
            }
        return {
            "memory_enabled": row.memory_enabled,
            "consent_asked": True,
            "consented_at": row.consented_at,
            "updated_at": row.updated_at,
            "deleted_memories": 0,
        }

    def set_consent(
        self,
        db: Session,
        user: User,
        memory_enabled: bool,
        delete_existing: bool = False,
    ) -> dict:
        row = self.repo.get_consent(db, user.id)
        previous_enabled = bool(row and row.memory_enabled)
        now = _utc_now()
        if row is None:
            row = MemoryConsent(user_id=user.id)
            db.add(row)
        row.memory_enabled = memory_enabled
        row.updated_at = now
        if memory_enabled:
            row.consented_at = now
        deleted = 0
        cleanup = bool(not memory_enabled and delete_existing)
        if cleanup:
            deleted = self.repo.delete_all_memories(db, user.id)
        # Append-only consent record: badlaav aur uska saboot ek hi
        # transaction me — consent badal jaye aur record na bane,
        # aisa aadha kaam kabhi save nahi hoga.
        PrivacyRepository().record_event(
            db,
            user.id,
            consent_type="memory",
            previous_enabled=previous_enabled,
            new_enabled=memory_enabled,
            delete_existing=cleanup,
            deleted_count=deleted if cleanup else None,
            source="api",
            created_at=now,
        )
        db.commit()
        db.refresh(row)
        return {
            "memory_enabled": row.memory_enabled,
            "consent_asked": True,
            "consented_at": row.consented_at,
            "updated_at": row.updated_at,
            "deleted_memories": deleted,
        }

    def _consent_enabled(self, db: Session, user: User) -> bool:
        row = self.repo.get_consent(db, user.id)
        return bool(row and row.memory_enabled)

    def _require_consent(self, db: Session, user: User) -> None:
        if not self._consent_enabled(db, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "memory_consent_required",
                    "message": (
                        "Memory store karne ke liye pehle user ki explicit "
                        "consent chahiye (POST /v1/memory/consent)."
                    ),
                },
            )

    # -- memories --------------------------------------------------------
    def list_memories(
        self, db: Session, user: User, kind: Optional[str] = None
    ) -> List[UserMemory]:
        if self.repo.purge_expired(db, user.id):
            db.commit()
        return self.repo.list_memories(db, user.id, kind=kind)

    def get_memory(
        self, db: Session, user: User, memory_id: uuid.UUID
    ) -> Optional[UserMemory]:
        return self.repo.get_memory(db, user.id, memory_id)

    def _replace_alias_siblings(
        self,
        db: Session,
        user: User,
        kind: str,
        key: str,
        value: Optional[str] = None,
    ) -> List[str]:
        if kind != "preference":
            return []
        replaced = self.repo.delete_by_keys(
            db, user.id, kind, _alias_siblings(key)
        )
        # Ek hi rang par ulta bol: purani ulta yaad mite, doosre rang
        # ki pasand/nafrat bilkul na chhue.
        if value and key in _PASAND_RANG_KEYS | _NAFRAT_RANG_KEYS:
            opposite = (
                _NAFRAT_RANG_KEYS
                if key in _PASAND_RANG_KEYS
                else _PASAND_RANG_KEYS
            )
            clash = []
            for other_key in sorted(opposite):
                row = self.repo.get_by_key(db, user.id, kind, other_key)
                # black = kala, blue = neela: paryay shabd par bhi
                # wahi rang ka takraav hai.
                if row is not None and normalize_colour_name(
                    row.value
                ) == normalize_colour_name(value):
                    clash.append(other_key)
            if clash:
                replaced += self.repo.delete_by_keys(
                    db, user.id, kind, clash
                )
        return replaced

    def upsert_memory(
        self, db: Session, user: User, payload: MemoryCreate
    ) -> tuple[UserMemory, bool, list[str], list[str]]:
        """(memory, created?, pii_masked_kinds, replaced_keys) wapas."""
        self._require_consent(db, user)
        if contains_pii(payload.key):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "pii_not_allowed_in_key",
                    "message": "Memory key me phone/email jaisi PII nahi rakh sakte.",
                },
            )
        masked_value, masked_kinds = mask_pii(payload.value)
        replaced = self._replace_alias_siblings(
            db, user, payload.kind, payload.key, masked_value
        )
        existing = self.repo.get_by_key(db, user.id, payload.kind, payload.key)
        if existing is not None:
            existing.value = masked_value
            existing.source = payload.source
            existing.updated_at = _utc_now()
            if payload.ttl_days is not None or payload.kind == "conversation_summary":
                existing.expires_at = _expiry_for(payload.kind, payload.ttl_days)
            db.commit()
            db.refresh(existing)
            return existing, False, masked_kinds, replaced
        if self.repo.count_memories(db, user.id) >= MAX_MEMORIES_PER_USER:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "memory_limit_reached",
                    "message": (
                        f"Ek user ki zyada se zyada {MAX_MEMORIES_PER_USER} "
                        "yaadein ho sakti hain."
                    ),
                },
            )
        memory = UserMemory(
            user_id=user.id,
            kind=payload.kind,
            key=payload.key,
            value=masked_value,
            source=payload.source,
            expires_at=_expiry_for(payload.kind, payload.ttl_days),
        )
        db.add(memory)
        try:
            db.commit()
        except IntegrityError:
            # Parallel write me wahi (kind, key) ban gaya ho to use update karo.
            db.rollback()
            existing = self.repo.get_by_key(db, user.id, payload.kind, payload.key)
            if existing is None:
                raise
            existing.value = masked_value
            existing.source = payload.source
            existing.updated_at = _utc_now()
            existing.expires_at = _expiry_for(payload.kind, payload.ttl_days)
            db.commit()
            db.refresh(existing)
            return existing, False, masked_kinds, replaced
        db.refresh(memory)
        return memory, True, masked_kinds, replaced

    def update_memory(
        self,
        db: Session,
        user: User,
        memory_id: uuid.UUID,
        payload: MemoryUpdate,
    ) -> Optional[tuple[UserMemory, list[str], list[str]]]:
        self._require_consent(db, user)
        memory = self.repo.get_memory(db, user.id, memory_id)
        if memory is None:
            return None
        masked_kinds: list[str] = []
        replaced: list[str] = []
        key_changed = payload.key is not None and payload.key != memory.key
        if key_changed:
            if contains_pii(payload.key):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "pii_not_allowed_in_key",
                        "message": "Memory key me phone/email jaisi PII nahi rakh sakte.",
                    },
                )
            clash = self.repo.get_by_key(db, user.id, memory.kind, payload.key)
            if clash is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "memory_key_conflict",
                        "message": "Is kind me ye key pehle se hai.",
                    },
                )
            memory.key = payload.key
            replaced = self._replace_alias_siblings(
                db,
                user,
                memory.kind,
                payload.key,
                payload.value if payload.value is not None else memory.value,
            )
        if payload.value is not None:
            masked_value, masked_kinds = mask_pii(payload.value)
            memory.value = masked_value
            if not key_changed:
                # Key wahi rahi, sirf value badli (PATCH me key dobara
                # bhejna aam hai): ulta rang wali purani yaad phir bhi
                # mite, warna do ulta baatein saath reh jati theen.
                replaced = self._replace_alias_siblings(
                    db, user, memory.kind, memory.key, masked_value
                )
        if payload.clear_expiry:
            memory.expires_at = None
        elif payload.ttl_days is not None:
            memory.expires_at = _utc_now() + timedelta(days=payload.ttl_days)
        memory.updated_at = _utc_now()
        db.commit()
        db.refresh(memory)
        return memory, masked_kinds, replaced

    def delete_memory(
        self, db: Session, user: User, memory_id: uuid.UUID
    ) -> bool:
        deleted = self.repo.delete_memory(db, user.id, memory_id)
        if deleted:
            db.commit()
        return deleted

    def delete_all_memories(self, db: Session, user: User) -> int:
        deleted = self.repo.delete_all_memories(db, user.id)
        db.commit()
        return deleted

    def purge_expired(self, db: Session, user: User) -> int:
        purged = self.repo.purge_expired(db, user.id)
        if purged:
            db.commit()
        return purged

    # -- auto summary ------------------------------------------------------
    def summarize_conversation(
        self, db: Session, user: User, payload: SummarizeRequest
    ) -> dict:
        """Baaton se extractive summary banakar store karo.

        Emergency wali baat store nahi hoti (422 emergency_not_stored):
        pehle madad, yaad baad me. Kuch khaas na mile to bhi store nahi
        hota (422 nothing_to_summarize) — khaali summary jhoothi yaad hai.
        """
        self._require_consent(db, user)
        for message in payload.messages:
            if message.role == "user" and looks_like_emergency(message.text):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "emergency_not_stored",
                        "message": EMERGENCY_GUIDANCE,
                    },
                )
        statements = extract_summary_statements(payload.messages)
        if not statements:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "nothing_to_summarize",
                    "message": (
                        "In baaton me yaad rakhne layak koi khaas baat nahi "
                        "mili, isliye kuch store nahi kiya."
                    ),
                },
            )
        summary_text = "; ".join(statements)[:_MAX_SUMMARY_CHARS]
        memory, created, masked, replaced = self.upsert_memory(
            db,
            user,
            MemoryCreate(
                kind="conversation_summary",
                key=payload.key,
                value=summary_text,
                source="system",
                ttl_days=payload.ttl_days,
            ),
        )
        return {
            "memory": memory,
            "created": created,
            "pii_masked": masked,
            "replaced_keys": replaced,
            "messages_considered": len(payload.messages),
            "statements_kept": len(statements),
        }

    def greeting(self, db: Session, user: User) -> Dict:
        """Dusri baar aane par pehchan — sirf asal yaad se.

        Consent band ya yaad khaali ho to aam greeting, jhoothi yaad
        kabhi nahi. Naam/pasand/purani baat sirf stored memory se.
        """
        generic = "Hi, main Vaani hoon. Batao, aaj kya karna hai?"
        consent_row = self.repo.get_consent(db, user.id)
        if not self._consent_enabled(db, user):
            return {
                "recognized": False,
                "memory_enabled": False,
                "consent_asked": consent_row is not None,
                "greeting": generic,
                "based_on": [],
            }
        memories = self.repo.list_memories(db, user.id, limit=200)
        if not memories:
            return {
                "recognized": False,
                "memory_enabled": True,
                "consent_asked": True,
                "greeting": generic,
                "based_on": [],
            }
        by_key = {m.key: m for m in memories}
        name = None
        for key in ("naam", "name", "mera_naam", "user_name"):
            if key in by_key and by_key[key].value.strip():
                name = by_key[key].value.strip().split()[0][:40]
                break
        summary = next(
            (m for m in memories if m.kind == "conversation_summary"), None
        )
        preference = next(
            (m for m in memories if m.kind == "preference"
             and m.key.startswith(("pasand", "favourite", "favorite"))),
            None,
        ) or next(
            (m for m in memories if m.kind == "preference" and m.key not in
             ("naam", "name", "mera_naam", "user_name")), None
        )
        based_on = []
        parts = []
        if name:
            parts.append(f"Wapas aa gaye {name}, accha laga.")
            based_on.append("naam")
        else:
            parts.append("Wapas aa gaye, accha laga.")
        if summary is not None:
            snippet = summary.value.replace("User: ", "").split(";")[0][:120]
            parts.append(f"Pichli baat yaad hai: {snippet}.")
            based_on.append(f"conversation_summary:{summary.key}")
        elif preference is not None:
            parts.append(
                f"Tumhari pasand yaad hai: {preference.key.replace('_', ' ')} "
                f"{preference.value[:80]}."
            )
            based_on.append(f"preference:{preference.key}")
        parts.append("Batao, aaj kya karna hai?")
        return {
            "recognized": True,
            "memory_enabled": True,
            "consent_asked": True,
            "greeting": " ".join(parts),
            "based_on": based_on,
        }

    # -- baat-cheet se khud seekhna (auto-capture) -------------------------
    def capture_from_message(
        self, db: Session, user: User, message: str
    ) -> Dict:
        """Har user turn par: tathya khud seekho, command asal me karo.

        Consent band ho to kuch store nahi hota (bhoolne ka command
        phir bhi chalta hai — mitana hamesha user ka haq hai).
        Emergency wali baat kabhi yaad nahi banti. Wapas white-box
        hisaab milta hai: kya yaad kiya, kya mitaya, note plain
        Hinglish me — jo nahi hua uska daava note me bhi nahi.
        """
        result: Dict = {
            "memory_enabled": False,
            "consent_asked": False,
            "command": None,
            "captured": [],
            "forgotten": [],
            "forgotten_all": False,
            "summary_updated": False,
            "note": None,
        }
        text = " ".join(str(message or "").split())
        if not text or looks_like_emergency(text):
            return result
        consent_row = self.repo.get_consent(db, user.id)
        result["consent_asked"] = consent_row is not None
        result["memory_enabled"] = bool(
            consent_row and consent_row.memory_enabled
        )
        command, payload = detect_command(text)
        result["command"] = command

        if command == "forget":
            return self._forget(db, user, payload, result)

        facts = extract_facts(text)
        if command == "remember" and payload:
            facts = extract_facts(payload) or facts
        if not result["memory_enabled"]:
            if command == "remember":
                result["note"] = (
                    "Ye yaad rakhne ke liye pehle memory ki izaazat "
                    "chahiye. Izaazat band hai, isliye kuch store "
                    "nahi kiya."
                )
            elif facts and not result["consent_asked"]:
                result["note"] = (
                    "Ye baat yaad rakh sakti thi, par memory ki "
                    "izaazat abhi mili nahi hai, isliye kuch store "
                    "nahi kiya."
                )
            return result

        labels: List[str] = []
        if command == "remember":
            if not payload:
                result["note"] = (
                    "Kya yaad rakhna hai, wo saaf bata dijiye — "
                    "abhi kuch store nahi kiya."
                )
                return result
            if not facts:
                # Boli hui baat jaisi hai waisi yaad: PII mask hokar,
                # credential wali baat kabhi nahi.
                if re.search(
                    r"pass\s*word|passwd|pass\s*code|\botp\b|one\s*time\s*(?:code|password)"
                    r"|verification\s*code|security\s*code|\bmpin\b"
                    r"|\bpin\b(?!\s*code)|cvv|cvc|secret|token|पासवर्ड|ओटीपी",
                    payload,
                    re.I,
                ):
                    result["note"] = (
                        "Password/OTP jaisi cheez main yaad me kabhi "
                        "nahi rakhti, isliye ye store nahi kiya."
                    )
                    return result
                facts = [(
                    "preference",
                    remembered_fact_key(payload),
                    payload[:500],
                    payload[:200],
                )]
        for kind, key, value, label in facts:
            try:
                memory, created, _masked, _replaced = self.upsert_memory(
                    db,
                    user,
                    MemoryCreate(
                        kind=kind, key=key, value=value, source="system"
                    ),
                )
            except HTTPException:
                # Limit/PII jaisi rok par baaki turn nahi rukta;
                # jo store nahi hua wo captured me bhi nahi aayega.
                db.rollback()
                continue
            result["captured"].append(
                {
                    "kind": memory.kind,
                    "key": memory.key,
                    "value": memory.value,
                    "created": created,
                }
            )
            labels.append(label)
        if labels:
            result["note"] = (
                "Yaad rakh liya: " + "; ".join(labels) + ". "
                "Settings me ye yaad dekh, badal ya mita sakte hain."
            )
            return result

        # Koi saaf tathya nahi mila to baat ka saar (summary) taaza
        # karo — purani baat ke saath jodkar, dohraaye bina. Sawaal
        # aur chhoti aam baat summary nahi banti.
        if (
            command is None
            and not is_question(text)
            and not is_third_person(text.casefold())
        ):
            result["summary_updated"] = self._merge_summary(db, user, text)
            if result["summary_updated"]:
                result["note"] = (
                    "Is baat ka saar yaad me rakh liya hai, taaki "
                    "agli baar pehchan sakun."
                )
        return result

    def _merge_summary(self, db: Session, user: User, text: str) -> bool:
        statements = extract_summary_statements(
            [type("Msg", (), {"role": "user", "text": text})()]
        )
        if not statements:
            return False
        existing = self.repo.get_by_key(
            db, user.id, "conversation_summary", "auto_summary"
        )
        kept: List[str] = []
        if existing is not None and existing.value:
            kept = [
                part.strip()
                for part in existing.value.split(";")
                if part.strip()
            ]
        changed = False
        for statement in statements:
            if statement not in kept:
                kept.append(statement)
                changed = True
        if not changed:
            return False
        kept = kept[-_MAX_SUMMARY_STATEMENTS:]
        summary_text = "; ".join(kept)[:_MAX_SUMMARY_CHARS]
        try:
            self.upsert_memory(
                db,
                user,
                MemoryCreate(
                    kind="conversation_summary",
                    key="auto_summary",
                    value=summary_text,
                    source="system",
                ),
            )
        except HTTPException:
            db.rollback()
            return False
        return True

    def _forget(
        self, db: Session, user: User, topic: Optional[str], result: Dict
    ) -> Dict:
        """'Bhool jao' asal me mitaye — consent band ho tab bhi."""
        if topic is None:
            result["note"] = (
                "Kya bhoolna hai, wo saaf bata dijiye — jaise "
                "'mera naam bhool jao' ya 'saari yaadein bhool jao'. "
                "Abhi kuch mitaya nahi hai."
            )
            return result
        if topic == "sab":
            deleted = self.delete_all_memories(db, user)
            result["forgotten_all"] = True
            result["note"] = (
                f"Saari yaadein mita di hain ({deleted}). "
                "Ab dusri baar pehchan wali greeting nahi aayegi."
                if deleted
                else "Koi yaad thi hi nahi, isliye kuch mitaya nahi."
            )
            return result
        _label, keys = FORGET_TOPICS[topic]
        # Miti hui value summary me bhi ho to wo summary bhi jaye —
        # naam bhoolne ke baad purani baat me naam na bacha rahe.
        values = []
        for key in keys:
            row = self.repo.get_by_key(db, user.id, "preference", key)
            if row is not None and row.value.strip():
                values.append(row.value.strip().casefold())
        forgotten = self.repo.delete_by_keys(db, user.id, "preference", keys)
        if values:
            for memory in self.repo.list_memories(
                db, user.id, kind="conversation_summary"
            ):
                if any(value in memory.value.casefold() for value in values):
                    if self.repo.delete_memory(db, user.id, memory.id):
                        forgotten.append(memory.key)
        if forgotten:
            db.commit()
        result["forgotten"] = forgotten
        result["note"] = (
            f"Yaad mita di: {topic} wali yaad ab nahi hai."
            if forgotten
            else f"{topic.capitalize()} wali koi yaad mili hi nahi, "
            "isliye kuch mitaya nahi."
        )
        return result

    # -- context retrieval (jawab/routing me istemal) ----------------------
    def build_context(
        self,
        db: Session,
        user: User,
        query: str = "",
        limit: int = 8,
    ) -> Dict:
        """Relevant yaadein + taiyaar context_text.

        Brain routing/jawab wala hissa ise seedha bula sakta hai ya
        GET /v1/memory/context se le sakta hai. Consent band ya emergency
        query par context khaali milega, wajah ke saath.
        """
        limit = max(1, min(limit, 20))
        purged = self.repo.purge_expired(db, user.id)
        if purged:
            db.commit()
        if looks_like_emergency(query):
            return {
                "memory_enabled": self._consent_enabled(db, user),
                "emergency": True,
                "guidance": EMERGENCY_GUIDANCE,
                "items": [],
                "context_text": "",
                "expired_purged": purged,
            }
        if not self._consent_enabled(db, user):
            return {
                "memory_enabled": False,
                "emergency": False,
                "guidance": (
                    "Memory consent band hai, isliye yaadein istemal nahi "
                    "ho rahi hain."
                ),
                "items": [],
                "context_text": "",
                "expired_purged": purged,
            }

        memories = self.repo.list_memories(db, user.id, limit=200)
        query_words = content_words(query)
        scored = []
        for memory in memories:
            words = content_words(f"{memory.key.replace('_', ' ')} {memory.value}")
            matched = query_words & words
            relevance = (
                len(matched) / len(query_words) if query_words and matched else 0.0
            )
            scored.append((relevance, memory))

        matched_items = sorted(
            (pair for pair in scored if pair[0] > 0),
            key=lambda pair: (pair[0], pair[1].updated_at),
            reverse=True,
        )
        chosen: List[tuple[float, UserMemory, str]] = [
            (relevance, memory, "matched_words")
            for relevance, memory in matched_items
        ]
        chosen_ids = {memory.id for _, memory, _ in chosen}
        # Pasand hamesha kaam ki hai (budget/rang jaise), chahe query ke
        # shabd na milein; purani summary sirf tab jab query khaali ho ya
        # jagah bachi ho aur woh taaza ho.
        for relevance, memory in scored:
            if memory.id in chosen_ids:
                continue
            if memory.kind == "preference":
                chosen.append((0.0, memory, "preference"))
                chosen_ids.add(memory.id)
        if not query_words:
            for relevance, memory in scored:
                if memory.id not in chosen_ids:
                    chosen.append((0.0, memory, "recent_summary"))
                    chosen_ids.add(memory.id)
        chosen = chosen[:limit]

        items = [
            {
                "id": memory.id,
                "kind": memory.kind,
                "key": memory.key,
                "value": memory.value,
                "updated_at": memory.updated_at,
                "expires_at": memory.expires_at,
                "relevance": round(relevance, 3),
                "why": why,
            }
            for relevance, memory, why in chosen
        ]
        if items:
            lines = ["User ki yaad (consent ke saath, sirf madad ke liye):"]
            for item in items:
                lines.append(
                    f"- [{item['kind']}:{item['key']}] {item['value']}"
                )
            context_text = "\n".join(lines)
            self.repo.touch_last_used(db, user.id, [item["id"] for item in items])
            db.commit()
        else:
            context_text = ""
        return {
            "memory_enabled": True,
            "emergency": False,
            "guidance": None,
            "items": items,
            "context_text": context_text,
            "expired_purged": purged,
        }
