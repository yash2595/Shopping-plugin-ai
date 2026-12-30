"""Parity service: saved shortcut + scheduled browser task +
per-site permission (backend hissa).

Pakke niyam:
- Har raasta owner-scoped hai; dusre user ki id 404 hai.
- Shortcut/schedule chalane par har baar naya WorkflowRun banta
  hai. Dangerous step ki confirmation kabhi save nahi hoti —
  dobara chalane par gate phir lagta hai, bina haan execute nahi.
- Emergency bol shortcut se pehle hai: emergency lage to shortcut
  nahi chalta, 112 ki guidance milti hai.
- Site permission policy module
  (``shopping_ai.browser_agent_policy``) hi faisla karta hai:
  block list wali site par shortcut/schedule nahi chalega,
  financial site par extra confirm, private/local pata hamesha band.
- Scheduled due claim atomic hai + notification dedupe_key par
  unique: do worker / do run par bhi ek due pal ek hi baar chalega.
  Beete hue kai cycle ek run me simat jate hain, agla pal
  bhavishya me jata hai. Ghadi Asia/Kolkata, store UTC-aware.
- Backend khud browser nahi chalata: scheduled run workflow banata
  hai, backend tools chalte hain, browser kadam frontend executor
  ke pending-action se hote hain — ho gaya ka jhooth kabhi nahi.
"""

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.alert import AlertNotification
from app.models.parity import (
    SavedShortcut,
    ScheduledBrowserTask,
    SitePermissionRule,
)
from app.models.user import User
from app.models.workflow import WorkflowRun
from app.repositories.calendar_repo import CalendarRepository
from app.repositories.parity_repo import ParityRepository
from app.schemas.parity import (
    ScheduledTaskCreate,
    ScheduledTaskUpdate,
    ShortcutCreate,
    ShortcutUpdate,
    SitePermissionSet,
)
from app.services.calendar_service import IST
from app.services.emergency_text import EMERGENCY_GUIDANCE, looks_like_emergency
from app.services.text_safety import mask_secrets

_URL_RE = re.compile(r"https?://[^\s<>\"']+")
# Bina scheme wala domain: "bad.example par jao", "www.shop.in dekho".
# TLD ki band list hai taaki "report.pdf" ya "1.5" domain na bane.
_BARE_DOMAIN_RE = re.compile(
    r"(?<![\w@.\-])((?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|in|co\.in|org|net|io|ai|app|site|online|shop|store|xyz|"
    r"info|biz|me|tv|bank|gov|gov\.in|ac\.in|edu|example|test|local))"
    r"(?::\d{1,5})?(?:/[^\s<>\"']*)?",
    re.IGNORECASE,
)
# Shortcut mana bol: "mera subah wala kaam mat chalao" — trigger bol
# ke saath mana ho to shortcut kabhi nahi chalega.
_SHORTCUT_NEGATION = re.compile(
    r"\b(?:mat|nahi|nahin|nhi|na)\s+"
    r"(?:chalao|chalana|chalaye|chalaiye|karo|karna|kijiye|kar)\b"
    r"|\b(?:chalao|chalana|karo|karna)\s+(?:mat|nahi|nahin)\b"
    r"|\b(?:band|rok|roko|cancel|stop)\s+(?:karo|kar\s*do|karna)\b"
    r"|\bdo\s+not\s+(?:run|start|do)\b|\bdon'?t\s+(?:run|start|do)\b"
    r"|मत\s+(?:चलाओ|चलाना|करो|करना)|नहीं\s+(?:चलाना|करना)"
    r"|बंद\s+करो|रोक\s+दो",
    re.IGNORECASE,
)
_NEGATION_ONLY_WORDS = {
    "mat", "nahi", "nahin", "nhi", "na", "chalao", "chalana",
    "chalaye", "chalaiye", "karo", "karna", "kijiye", "kar", "band",
    "rok", "roko", "cancel", "stop", "do", "not", "dont", "don",
    "t", "run", "start", "hai", "please",
    "मत", "चलाओ", "चलाना", "करो", "करना", "नहीं", "बंद", "रोक", "दो",
}


def _shortcut_negated(phrase: str, triggers) -> bool:
    """Mana bol sirf trigger wale clause par lage.

    "mera subah wala kaam chalao, alarm band karo" me band karo
    alarm ke liye hai, shortcut ke liye nahi — woh chalega.
    "mera subah wala kaam, mat chalao" me dusra clause sirf mana
    hai, isliye woh bhi rokega. "alarm band karo, mera subah wala
    kaam mat chalao" me mana trigger wale clause me hai — rokega.
    """
    clauses = re.split(
        r"[,;]|\b(?:aur|lekin|magar|par)\b", phrase or "", flags=re.I
    )
    normalized_clauses = [normalize_trigger(c) for c in clauses]
    normalized_clauses = [c for c in normalized_clauses if c]
    for clause in normalized_clauses:
        padded = f" {clause} "
        if any(f" {t} " in padded for t in triggers) and (
            _SHORTCUT_NEGATION.search(clause)
        ):
            return True
    # Trigger ke turant baad wala sirf-mana clause: "kaam, mat chalao".
    for index, clause in enumerate(normalized_clauses[:-1]):
        padded = f" {clause} "
        if not any(f" {t} " in padded for t in triggers):
            continue
        following = normalized_clauses[index + 1]
        if _SHORTCUT_NEGATION.search(following) and set(
            following.split()
        ) <= _NEGATION_ONLY_WORDS:
            return True
    return False


_MAX_STEPS_JSON_CHARS = 20000


class ParityError(Exception):
    """Router ke liye saaf galti: code + Hinglish sandesh + status."""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(code)
        self.code = code
        self.message = message
        self.status_code = status_code


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_trigger(phrase: str) -> str:
    """Bol match ka roop: case, extra space aur punctuation ka
    farq nahi padta. Devanagari akshar bache rehte hain."""
    lowered = (phrase or "").casefold()
    cleaned = re.sub(r"[^\w\s]", " ", lowered, flags=re.UNICODE)
    return " ".join(cleaned.split())


def advance_schedule(
    due_at: datetime, recurrence: str, now: datetime
) -> Optional[datetime]:
    """Due pal ke baad ka agla pal jo ``now`` se aage ho (ya None).

    Roz/hafte ka kadam Asia/Kolkata ki ghadi par lagta hai taaki
    subah 9 baje wala kaam hamesha subah 9 baje hi rahe.
    """
    if recurrence == "none":
        return None
    step = timedelta(days=1) if recurrence == "daily" else timedelta(days=7)
    nxt = due_at
    for _ in range(10000):
        nxt = (nxt.astimezone(IST) + step).astimezone(timezone.utc)
        if nxt > now:
            return nxt
    return nxt


def _validate_steps(steps: Optional[list]) -> Tuple[Optional[list], bool]:
    """Steps ki jaanch: unique id, depends_on maujood, cycle nahi,
    dangerous step par confirmation zabardasti on. Wapas saaf
    dict list (ya None) aur has_dangerous."""
    if not steps:
        return None, False
    cleaned = []
    ids = set()
    for step in steps:
        data = step.model_dump() if hasattr(step, "model_dump") else dict(step)
        if data["step_id"] in ids:
            raise ParityError(
                "SHORTCUT_STEPS_INVALID",
                f"Step id '{data['step_id']}' do baar hai.",
                422,
            )
        ids.add(data["step_id"])
        if data.get("title"):
            data["title"], _ = mask_secrets(str(data["title"]))
        if data.get("dangerous_action"):
            data["requires_confirmation"] = True
        cleaned.append(data)
    for data in cleaned:
        for dep in data.get("depends_on") or []:
            if dep not in ids:
                raise ParityError(
                    "SHORTCUT_STEPS_INVALID",
                    f"Step '{data['step_id']}' ka depends_on '{dep}' "
                    "maujood nahi hai.",
                    422,
                )
            if dep == data["step_id"]:
                raise ParityError(
                    "SHORTCUT_STEPS_INVALID",
                    f"Step '{data['step_id']}' khud par nirbhar hai.",
                    422,
                )
    # Cycle jaanch (Kahn): bache hue step matlab gol ghumav hai.
    remaining = {d["step_id"]: set(d.get("depends_on") or []) for d in cleaned}
    progressed = True
    while remaining and progressed:
        progressed = False
        for step_id in list(remaining):
            if not (remaining[step_id] & set(remaining)):
                del remaining[step_id]
                progressed = True
    if remaining:
        raise ParityError(
            "SHORTCUT_STEPS_INVALID",
            "Steps me gol ghumav (cycle) hai, aisa kaam nahi chalega.",
            422,
        )
    if len(json.dumps(cleaned)) > _MAX_STEPS_JSON_CHARS:
        raise ParityError(
            "SHORTCUT_STEPS_INVALID", "Steps bahut bade hain.", 422
        )
    has_dangerous = any(d.get("dangerous_action") for d in cleaned)
    return cleaned, has_dangerous


def _definition(goal, skill, intent, dangerous_action, steps) -> dict:
    cleaned_steps, steps_dangerous = _validate_steps(steps)
    # Goal DB me store hota hai: password/OTP/CVV/PIN plain kabhi nahi.
    goal, _ = mask_secrets(goal or "")
    return {
        "goal": goal,
        "skill": skill,
        "intent": intent,
        "dangerous_action": dangerous_action,
        "steps": cleaned_steps,
        "has_dangerous_step": bool(dangerous_action) or steps_dangerous,
    }


def _row_definition(row) -> dict:
    steps = json.loads(row.steps_json) if row.steps_json else None
    return {
        "goal": row.goal,
        "skill": row.skill,
        "intent": row.intent,
        "dangerous_action": row.dangerous_action,
        "steps": steps,
        "has_dangerous_step": row.has_dangerous_step,
    }


class ParityService:
    def __init__(self, repo: Optional[ParityRepository] = None):
        self.repo = repo or ParityRepository()
        self.notifications = CalendarRepository()

    # -- site permission (policy module se juda) --------------------------
    def _site_permissions(self, db: Session, user_id: uuid.UUID):
        from shopping_ai.browser_agent_policy import SitePermissions

        rules = self.repo.list_site_rules(db, user_id)
        return SitePermissions(
            allowed_hosts={r.host for r in rules if r.permission == "allow"},
            blocked_hosts={r.host for r in rules if r.permission == "block"},
            confirm_hosts={r.host for r in rules if r.permission == "confirm"},
        ), rules

    def check_site(
        self,
        db: Session,
        user: User,
        *,
        url: str,
        action: str = "read",
        category: Optional[str] = None,
    ) -> dict:
        from shopping_ai.browser_agent_policy import (
            decide_site_access,
            host_of,
            is_financial_host,
        )

        permissions, rules = self._site_permissions(db, user.id)
        decision = decide_site_access(
            url, permissions, category=category, action=action
        )
        host = host_of(url)
        matched = None
        for rule in rules:
            if host == rule.host or (
                rule.permission in ("block", "confirm")
                and host.endswith("." + rule.host)
            ):
                # Block sabse upar, phir confirm, phir allow.
                rank = {"block": 3, "confirm": 2, "allow": 1}
                if matched is None or rank[rule.permission] > rank[matched]:
                    matched = rule.permission
        return {
            "host": host,
            "allowed": decision.allowed,
            "needs_confirmation": decision.needs_confirmation,
            "financial": bool(host) and is_financial_host(host),
            "permission": matched,
            "reason": decision.reason,
        }

    def _blocked_url_in(
        self, db: Session, user_id: uuid.UUID, definition: dict
    ) -> Optional[dict]:
        """Goal/steps me band site ka URL/domain ho to woh faisla wapas.

        Step ke saare field (title, verification, tool, step_id,
        depends_on, ...) jaanche jate hain — band site sirf title me
        chhupakar nahi niklegi. Bina scheme wala bare domain
        ("bad.example par jao") bhi wahi policy se guzrega.
        Allow list ke bahar wali site bhi rukegi (izaazat pehle);
        confirm/financial site chalegi par sandesh me chetaavni
        jayegi — woh faisla yahan nahi rukta.
        """
        texts: List[str] = []

        def collect(value) -> None:
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, dict):
                for item in value.values():
                    collect(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    collect(item)

        collect(definition)
        user_stub = User(id=user_id)
        seen_hosts = set()
        for text in texts:
            candidates = [
                raw.rstrip(").,;!?") for raw in _URL_RE.findall(text or "")
            ]
            # URL ke andar wala domain dohra na ginna pade, isliye bare
            # domain URL hata kar dhoondho.
            without_urls = _URL_RE.sub(" ", text or "")
            candidates += [
                f"https://{match.group(0).rstrip(').,;!?')}"
                for match in _BARE_DOMAIN_RE.finditer(without_urls)
            ]
            for url in candidates:
                result = self.check_site(db, user_stub, url=url)
                host = result.get("host") or url
                if host in seen_hosts:
                    continue
                seen_hosts.add(host)
                if not result["allowed"]:
                    return result
        return None

    def list_site_rules(
        self, db: Session, user: User
    ) -> List[SitePermissionRule]:
        return self.repo.list_site_rules(db, user.id)

    def set_site_rule(
        self, db: Session, user: User, data: SitePermissionSet
    ) -> SitePermissionRule:
        from shopping_ai.browser_agent_policy import (
            is_private_host,
            normalize_host,
        )

        host = normalize_host(data.host)
        if not host:
            raise ParityError(
                "SITE_HOST_INVALID",
                "Site ka pata sahi nahi hai. Jaise: example.com ya "
                "https://example.com/path",
                422,
            )
        if is_private_host(host):
            raise ParityError(
                "SITE_HOST_INVALID",
                "Ye andar ka (private/local) pata hai, is par "
                "permission rule nahi lagega — wahan browser kaam "
                "hota hi nahi.",
                422,
            )
        existing = self.repo.get_site_rule_by_host(db, user.id, host)
        if existing is None:
            if (
                self.repo.count_site_rules(db, user.id)
                >= get_settings().MAX_SITE_PERMISSION_RULES_PER_USER
            ):
                raise ParityError(
                    "SITE_RULE_LIMIT_REACHED",
                    "Site permission ki seema poori ho gayi. "
                    "Ek purana rule mitao pehle.",
                    429,
                )
            row = self.repo.create_site_rule(
                db,
                user_id=user.id,
                host=host,
                permission=data.permission,
                note=data.note,
            )
        else:
            existing.permission = data.permission
            existing.note = data.note
            existing.updated_at = utc_now()
            row = existing
        db.commit()
        db.refresh(row)
        return row

    def delete_site_rule(
        self,
        db: Session,
        user: User,
        rule_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> uuid.UUID:
        row = self.repo.get_site_rule(db, rule_id, user.id)
        if row is None:
            raise ParityError(
                "not_found", "Site permission rule nahi mila.", 404
            )
        if not confirmed:
            raise ParityError(
                "confirmation_required",
                "Pehle confirm karo: confirmed=true bhejo.",
                409,
            )
        db.delete(row)
        db.commit()
        return rule_id

    # -- workflow banana (bina commit, caller ka transaction) -------------
    def _insert_workflow(
        self, db: Session, user: User, definition: dict, *, heard: str
    ) -> WorkflowRun:
        heard, _ = mask_secrets(heard or "")
        if definition.get("goal"):
            definition = {
                **definition,
                "goal": mask_secrets(definition["goal"])[0],
            }
        from shopping_ai.brain import BrainIntent
        from shopping_ai.workflow import WorkflowStep

        from app.repositories.usage_repo import UsageRepository
        from app.services.workflow_service import WorkflowService, _principal

        service = WorkflowService()
        if definition.get("steps"):
            steps = tuple(
                WorkflowStep(
                    step_id=s["step_id"],
                    title=s["title"],
                    kind=s["kind"],
                    tool=s["tool"],
                    verification=s["verification"],
                    depends_on=tuple(s.get("depends_on") or []),
                    dangerous_action=s.get("dangerous_action"),
                    requires_confirmation=bool(
                        s.get("requires_confirmation")
                        or s.get("dangerous_action")
                    ),
                    # Confirmed hamesha False: purani haan kabhi
                    # dobara istemal nahi hoti.
                    confirmed=False,
                    max_retries=s.get("max_retries", 2),
                    timeout_seconds=s.get("timeout_seconds", 30.0),
                )
                for s in definition["steps"]
            )
            state = service.orchestrator.create_custom(
                _principal(user),
                skill=definition["skill"],
                intent_name=definition["intent"],
                goal=definition["goal"],
                heard=heard,
                understood="Save kiya kaam dobara chal raha hai.",
                steps=steps,
            )
        else:
            intent = BrainIntent(
                skill=definition["skill"],
                intent=definition["intent"],
                dangerous_action=definition.get("dangerous_action"),
                requires_confirmation=bool(
                    definition.get("dangerous_action")
                ),
                understood="Save kiya kaam dobara chal raha hai.",
            )
            state = service.orchestrator.create_from_intent(
                _principal(user),
                intent,
                goal=definition["goal"],
                heard=heard,
            )
        count = UsageRepository().increment_and_get_count(
            db,
            user_id=user.id,
            day=datetime.now(timezone.utc).date(),
            key="workflow_daily",
        )
        if count > get_settings().MAX_WORKFLOWS_PER_USER_PER_DAY:
            raise ParityError(
                "RATE_LIMITED",
                "Aaj ke naye workflow ki seema poori ho gayi.",
                429,
            )
        run = WorkflowRun(
            user_id=user.id,
            workflow_key=state.workflow_id,
            skill=state.skill,
            intent=state.intent,
            goal=state.goal,
            status=state.status,
            pause_code=state.pause_code,
            version=state.version,
            state_json=state.model_dump_json(),
        )
        db.add(run)
        db.flush()
        return run

    # -- saved shortcuts ----------------------------------------------------
    def create_shortcut(
        self, db: Session, user: User, data: ShortcutCreate
    ) -> SavedShortcut:
        source_id = None
        if data.from_workflow_id is not None:
            from app.services.workflow_service import WorkflowService

            service = WorkflowService()
            run = service.get(db, user, data.from_workflow_id)
            if run is None:
                raise ParityError(
                    "not_found", "Workflow nahi mila.", 404
                )
            state = service.load_state(user, run)
            steps = [
                {
                    "step_id": s.step_id,
                    "title": s.title,
                    "kind": s.kind,
                    "tool": s.tool,
                    "verification": s.verification,
                    "depends_on": list(s.depends_on),
                    "dangerous_action": s.dangerous_action,
                    "requires_confirmation": s.requires_confirmation,
                    "max_retries": s.max_retries,
                    "timeout_seconds": s.timeout_seconds,
                }
                for s in state.steps
            ]
            definition = _definition(
                data.goal or run.goal,
                data.skill or run.skill,
                data.intent or run.intent,
                data.dangerous_action,
                steps,
            )
            source_id = run.id
        else:
            definition = _definition(
                data.goal,
                data.skill,
                data.intent,
                data.dangerous_action,
                data.steps,
            )
        normalized = normalize_trigger(data.trigger_phrase)
        if not normalized:
            raise ParityError(
                "SHORTCUT_TRIGGER_INVALID",
                "Bolne wala vaakya saaf shabdon me do.",
                422,
            )
        if self.repo.get_shortcut_by_trigger(db, user.id, normalized):
            raise ParityError(
                "SHORTCUT_TRIGGER_EXISTS",
                "Isi bol par pehle se ek shortcut hai. "
                "Doosra bol rakho ya purana badlo.",
                409,
            )
        if (
            self.repo.count_shortcuts(db, user.id)
            >= get_settings().MAX_SAVED_SHORTCUTS_PER_USER
        ):
            raise ParityError(
                "SHORTCUT_LIMIT_REACHED",
                "Shortcut ki seema poori ho gayi. Ek purana mitao pehle.",
                429,
            )
        row = self.repo.create_shortcut(
            db,
            user_id=user.id,
            name=data.name,
            trigger_phrase=data.trigger_phrase,
            normalized_trigger=normalized,
            goal=definition["goal"],
            skill=definition["skill"],
            intent=definition["intent"],
            dangerous_action=definition["dangerous_action"],
            steps_json=(
                json.dumps(definition["steps"])
                if definition["steps"]
                else None
            ),
            has_dangerous_step=definition["has_dangerous_step"],
            source_workflow_run_id=source_id,
        )
        db.commit()
        db.refresh(row)
        return row

    def list_shortcuts(
        self, db: Session, user: User
    ) -> List[SavedShortcut]:
        return self.repo.list_shortcuts(db, user.id)

    def get_shortcut(
        self, db: Session, user: User, shortcut_id: uuid.UUID
    ) -> SavedShortcut:
        row = self.repo.get_shortcut(db, shortcut_id, user.id)
        if row is None:
            raise ParityError("not_found", "Shortcut nahi mila.", 404)
        return row

    def update_shortcut(
        self,
        db: Session,
        user: User,
        shortcut_id: uuid.UUID,
        data: ShortcutUpdate,
    ) -> SavedShortcut:
        row = self.get_shortcut(db, user, shortcut_id)
        fields = data.model_fields_set
        if "trigger_phrase" in fields and data.trigger_phrase is not None:
            normalized = normalize_trigger(data.trigger_phrase)
            if not normalized:
                raise ParityError(
                    "SHORTCUT_TRIGGER_INVALID",
                    "Bolne wala vaakya saaf shabdon me do.",
                    422,
                )
            clash = self.repo.get_shortcut_by_trigger(
                db, user.id, normalized
            )
            if clash is not None and clash.id != row.id:
                raise ParityError(
                    "SHORTCUT_TRIGGER_EXISTS",
                    "Isi bol par pehle se ek shortcut hai.",
                    409,
                )
            row.trigger_phrase = data.trigger_phrase
            row.normalized_trigger = normalized
        if "name" in fields and data.name is not None:
            row.name = data.name
        if "goal" in fields and data.goal is not None:
            row.goal, _ = mask_secrets(data.goal)
        if "skill" in fields and data.skill is not None:
            row.skill = data.skill
        if "intent" in fields and data.intent is not None:
            row.intent = data.intent
        if "dangerous_action" in fields:
            row.dangerous_action = data.dangerous_action
        if data.clear_steps:
            row.steps_json = None
        elif "steps" in fields and data.steps is not None:
            cleaned, _ = _validate_steps(data.steps)
            row.steps_json = json.dumps(cleaned) if cleaned else None
        steps = json.loads(row.steps_json) if row.steps_json else []
        row.has_dangerous_step = bool(row.dangerous_action) or any(
            s.get("dangerous_action") for s in steps
        )
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        return row

    def delete_shortcut(
        self,
        db: Session,
        user: User,
        shortcut_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> uuid.UUID:
        row = self.get_shortcut(db, user, shortcut_id)
        if not confirmed:
            raise ParityError(
                "confirmation_required",
                "Pehle confirm karo: confirmed=true bhejo.",
                409,
            )
        db.delete(row)
        db.commit()
        return shortcut_id

    def resolve_phrase(
        self, db: Session, user: User, phrase: str
    ) -> SavedShortcut:
        """Ek bol se shortcut dhoondho. Emergency pehle, phir match:
        pura bol mile ya bol ke andar trigger mile (sabse lamba
        trigger jeetega; barabari par saaf sawaal, andaza nahi)."""
        if looks_like_emergency(phrase):
            raise ParityError("emergency_first", EMERGENCY_GUIDANCE, 409)
        normalized = normalize_trigger(phrase)
        if not normalized:
            raise ParityError(
                "SHORTCUT_NOT_FOUND",
                "Bol samajh nahi aaya. Shortcut ka naam bolo.",
                404,
            )
        exact = self.repo.get_shortcut_by_trigger(db, user.id, normalized)
        if exact is not None:
            return exact
        padded = f" {normalized} "
        matches = [
            row
            for row in self.repo.list_shortcuts(db, user.id)
            if f" {row.normalized_trigger} " in padded
        ]
        # Mana bol: trigger wale clause me "mat chalao / nahi
        # chalana / band karo" ho to shortcut kabhi nahi chalega —
        # mana hi jawab hai. Dusre clause ka mana (alarm band karo)
        # shortcut ko nahi rokta.
        if matches and _shortcut_negated(
            phrase, [row.normalized_trigger for row in matches]
        ):
            raise ParityError(
                "SHORTCUT_NEGATED",
                "Samajh gaya, shortcut nahi chalaya. "
                "Jab chalana ho to bol dena.",
                409,
            )
        if not matches:
            raise ParityError(
                "SHORTCUT_NOT_FOUND",
                "Is bol par koi shortcut nahi mila. "
                "Apne shortcut ki list dekho ya naya banao.",
                404,
            )
        longest = max(len(m.normalized_trigger) for m in matches)
        best = [m for m in matches if len(m.normalized_trigger) == longest]
        if len(best) > 1:
            names = ", ".join(m.name for m in best)
            raise ParityError(
                "SHORTCUT_AMBIGUOUS",
                f"Bol se kai shortcut mil rahe hain ({names}). "
                "Kaunsa wala, saaf bolo.",
                409,
            )
        return best[0]

    async def run_shortcut(
        self,
        db: Session,
        user: User,
        shortcut: SavedShortcut,
        *,
        heard: str,
        ai_provider=None,
    ) -> dict:
        definition = _row_definition(shortcut)
        blocked = self._blocked_url_in(db, user.id, definition)
        if blocked is not None:
            raise ParityError(
                "SITE_NOT_ALLOWED",
                blocked["reason"]
                + " Shortcut nahi chalaya gaya.",
                403,
            )
        try:
            run = self._insert_workflow(
                db, user, definition, heard=heard
            )
        except ParityError:
            db.rollback()
            raise
        shortcut.run_count = (shortcut.run_count or 0) + 1
        shortcut.last_run_at = utc_now()
        shortcut.updated_at = shortcut.last_run_at
        db.commit()
        db.refresh(run)

        from app.services.workflow_service import WorkflowService

        service = WorkflowService()
        try:
            run, _ = await service.run(
                db, user, run, ai_provider=ai_provider
            )
        except ValueError:
            db.refresh(run)
        needs_confirmation = run.status == "waiting_confirmation"
        if needs_confirmation:
            message = (
                f"'{shortcut.name}' shuru ho gaya, par khatarnak "
                "kadam par ruka hai. Tumhari pakki haan ke bina "
                "woh kadam nahi hoga."
            )
        elif run.status == "done":
            message = f"'{shortcut.name}' ho gaya, sab kadam check kiye."
        elif run.status == "waiting_external":
            message = (
                f"'{shortcut.name}' browser kadam par hai; page ka "
                "asal natija aate hi aage badhega."
            )
        elif run.status == "failed":
            message = (
                f"'{shortcut.name}' poora nahi ho paya. "
                "Workflow me wajah saaf likhi hai."
            )
        else:
            message = f"'{shortcut.name}' chal raha hai ({run.status})."
        return {
            "shortcut_id": shortcut.id,
            "shortcut_name": shortcut.name,
            "workflow_id": run.id,
            "workflow_status": run.status,
            "needs_confirmation": needs_confirmation,
            "message": message,
        }

    # -- scheduled browser tasks --------------------------------------------
    def create_scheduled_task(
        self,
        db: Session,
        user: User,
        data: ScheduledTaskCreate,
        *,
        now: Optional[datetime] = None,
    ) -> ScheduledBrowserTask:
        now = (now or utc_now()).astimezone(timezone.utc)
        run_at = data.run_at.astimezone(timezone.utc)
        if run_at <= now:
            raise ParityError(
                "SCHEDULE_IN_PAST",
                "Schedule ka samay beet chuka hai. "
                "Aane wala samay do (Asia/Kolkata).",
                422,
            )
        shortcut_id = None
        if data.shortcut_id is not None:
            shortcut = self.get_shortcut(db, user, data.shortcut_id)
            definition = _row_definition(shortcut)
            if data.goal is not None:
                definition["goal"], _ = mask_secrets(data.goal)
            shortcut_id = shortcut.id
        else:
            definition = _definition(
                data.goal,
                data.skill,
                data.intent,
                data.dangerous_action,
                data.steps,
            )
        if (
            self.repo.count_live_scheduled_tasks(db, user.id)
            >= get_settings().MAX_ACTIVE_SCHEDULED_TASKS_PER_USER
        ):
            raise ParityError(
                "SCHEDULE_LIMIT_REACHED",
                "Chalu schedule ki seema poori ho gayi. "
                "Ek band karo pehle.",
                429,
            )
        row = self.repo.create_scheduled_task(
            db,
            user_id=user.id,
            title=data.title,
            goal=definition["goal"],
            skill=definition["skill"],
            intent=definition["intent"],
            dangerous_action=definition["dangerous_action"],
            steps_json=(
                json.dumps(definition["steps"])
                if definition["steps"]
                else None
            ),
            has_dangerous_step=definition["has_dangerous_step"],
            shortcut_id=shortcut_id,
            recurrence=data.recurrence,
            run_at=run_at,
            next_run_at=run_at,
            timezone_name=data.timezone_name,
            status="active",
        )
        db.commit()
        db.refresh(row)
        return row

    def list_scheduled_tasks(
        self, db: Session, user: User
    ) -> List[ScheduledBrowserTask]:
        return self.repo.list_scheduled_tasks(db, user.id)

    def get_scheduled_task(
        self, db: Session, user: User, task_id: uuid.UUID
    ) -> ScheduledBrowserTask:
        row = self.repo.get_scheduled_task(db, task_id, user.id)
        if row is None:
            raise ParityError(
                "not_found", "Scheduled task nahi mila.", 404
            )
        return row

    def update_scheduled_task(
        self,
        db: Session,
        user: User,
        task_id: uuid.UUID,
        data: ScheduledTaskUpdate,
        *,
        now: Optional[datetime] = None,
    ) -> ScheduledBrowserTask:
        now = (now or utc_now()).astimezone(timezone.utc)
        row = self.get_scheduled_task(db, user, task_id)
        if row.status in ("done", "cancelled"):
            raise ParityError(
                "SCHEDULE_TERMINAL",
                "Ye schedule band ho chuka hai, naya banao.",
                409,
            )
        fields = data.model_fields_set
        if "title" in fields and data.title is not None:
            row.title = data.title
        if "recurrence" in fields and data.recurrence is not None:
            row.recurrence = data.recurrence
        if "run_at" in fields and data.run_at is not None:
            run_at = data.run_at.astimezone(timezone.utc)
            if run_at <= now:
                raise ParityError(
                    "SCHEDULE_IN_PAST",
                    "Schedule ka samay beet chuka hai. "
                    "Aane wala samay do (Asia/Kolkata).",
                    422,
                )
            row.run_at = run_at
            row.next_run_at = run_at
        if "status" in fields and data.status is not None:
            if data.status == "paused":
                row.status = "paused"
            else:  # active: resume
                nxt = row.next_run_at or row.run_at
                if nxt <= now:
                    advanced = advance_schedule(nxt, row.recurrence, now)
                    if advanced is None:
                        raise ParityError(
                            "SCHEDULE_IN_PAST",
                            "Ek baar wala schedule ka samay beet "
                            "gaya. Naya samay do, tabhi chalu hoga.",
                            422,
                        )
                    nxt = advanced
                row.next_run_at = nxt
                row.status = "active"
        row.updated_at = now
        db.commit()
        db.refresh(row)
        return row

    def cancel_scheduled_task(
        self,
        db: Session,
        user: User,
        task_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> ScheduledBrowserTask:
        row = self.get_scheduled_task(db, user, task_id)
        if not confirmed:
            raise ParityError(
                "confirmation_required",
                "Pehle confirm karo: confirmed=true bhejo.",
                409,
            )
        if row.status in ("done", "cancelled"):
            raise ParityError(
                "SCHEDULE_TERMINAL",
                "Ye schedule pehle se band hai.",
                409,
            )
        row.status = "cancelled"
        row.next_run_at = None
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        return row

    def delete_scheduled_task(
        self,
        db: Session,
        user: User,
        task_id: uuid.UUID,
        *,
        confirmed: bool,
    ) -> uuid.UUID:
        row = self.get_scheduled_task(db, user, task_id)
        if not confirmed:
            raise ParityError(
                "confirmation_required",
                "Pehle confirm karo: confirmed=true bhejo.",
                409,
            )
        db.delete(row)
        db.commit()
        return task_id

    def process_due_scheduled(
        self,
        db: Session,
        *,
        now: Optional[datetime] = None,
        commit: bool = True,
    ) -> dict:
        """Samay aa chuke schedule uthao: claim + workflow +
        notification ek transaction me. Dohra kabhi nahi."""
        now = (now or utc_now()).astimezone(timezone.utc)
        limit = get_settings().DUE_NOTIFICATION_BATCH_SIZE
        fired = 0
        workflows_created = 0
        notifications_created = 0
        blocked_count = 0
        fired_workflows = []
        try:
            for task in self.repo.due_scheduled_tasks(db, now, limit):
                due_at = task.next_run_at
                if due_at is None:  # pragma: no cover - query rokta hai
                    continue
                nxt = advance_schedule(due_at, task.recurrence, now)
                claimed = self.repo.claim_scheduled_due(
                    db,
                    task.id,
                    due_at,
                    next_run_at=nxt,
                    status="active" if nxt is not None else "done",
                    now=now,
                )
                if claimed is None:
                    continue  # dusra worker jeet gaya; duplicate nahi
                fired += 1
                definition = _row_definition(claimed)
                local = due_at.astimezone(IST)
                local_str = f"{local:%d %b %Y, %I:%M %p} IST"
                blocked = self._blocked_url_in(
                    db, claimed.user_id, definition
                )
                workflow_id = None
                if blocked is not None:
                    blocked_count += 1
                    claimed.last_result = "blocked_site"
                    claimed.last_workflow_run_id = None
                    body = (
                        f"Samay ho gaya tha ({local_str}), par kaam nahi chalaya: "
                        + blocked["reason"]
                    )
                else:
                    owner = db.get(User, claimed.user_id)
                    try:
                        run = self._insert_workflow(
                            db,
                            owner,
                            definition,
                            heard=claimed.title,
                        )
                        workflow_id = run.id
                        workflows_created += 1
                        claimed.last_workflow_run_id = run.id
                        claimed.last_result = "workflow_created"
                        fired_workflows.append(
                            (claimed.id, run.id, claimed.user_id)
                        )
                        gate = (
                            " Isme khatarnak kadam hai — tumhari "
                            "pakki haan ke bina woh nahi hoga."
                            if claimed.has_dangerous_step
                            else ""
                        )
                        body = (
                            f"Samay ho gaya ({local_str}). '{claimed.title}' ka "
                            "workflow taiyaar hai, kholkar chalao."
                            + gate
                        )
                    except ParityError as exc:
                        claimed.last_result = exc.code.lower()
                        claimed.last_workflow_run_id = None
                        body = (
                            f"Samay ho gaya tha ({local_str}), par kaam nahi chal "
                            f"paya: {exc.message}"
                        )
                claimed.updated_at = now
                created = self.notifications.create_notification(
                    db,
                    user_id=claimed.user_id,
                    kind="scheduled_task",
                    title=claimed.title,
                    body=body,
                    source_id=claimed.id,
                    dedupe_key=(
                        f"scheduled:{claimed.id}:{due_at.isoformat()}"
                    ),
                    payload={
                        "kind": "scheduled_task",
                        "scheduled_task_id": str(claimed.id),
                        "title": claimed.title,
                        "due_at": due_at.isoformat(),
                        "recurrence": claimed.recurrence,
                        "workflow_id": (
                            str(workflow_id) if workflow_id else None
                        ),
                        "needs_confirmation": bool(
                            claimed.has_dangerous_step
                        ),
                        "result": claimed.last_result,
                    },
                    now=now,
                )
                if created is not None:
                    notifications_created += 1
            if commit:
                db.commit()
        except Exception:
            if commit:
                db.rollback()
            raise
        return {
            "scheduled_tasks_fired": fired,
            "scheduled_workflows_created": workflows_created,
            "scheduled_notifications_created": notifications_created,
            "scheduled_blocked": blocked_count,
            "fired_workflows": fired_workflows,
        }

    async def run_due_scheduled(
        self, db: Session, *, now: Optional[datetime] = None
    ) -> dict:
        """Worker raasta: due uthao, phir workflow asal chalao aur
        natija task + notification par imaandaari se likho.
        Dangerous kadam waiting_confirmation par rukega — samay
        par chalna haan ka badal kabhi nahi hai."""
        result = self.process_due_scheduled(db, now=now, commit=True)
        from app.services.workflow_service import WorkflowService

        service = WorkflowService()
        for task_id, workflow_id, user_id in result["fired_workflows"]:
            owner = db.get(User, user_id)
            run = service.get(db, owner, workflow_id)
            if run is None:  # pragma: no cover - abhi banaya tha
                continue
            try:
                run, _ = await service.run(db, owner, run)
            except ValueError:
                db.refresh(run)
            task = db.get(ScheduledBrowserTask, task_id)
            if task is not None:
                task.last_result = run.status
                task.updated_at = utc_now()
            note = db.scalars(
                select(AlertNotification).where(
                    AlertNotification.source_id == task_id,
                    AlertNotification.kind == "scheduled_task",
                )
                .order_by(AlertNotification.created_at.desc())
            ).first()
            if note is not None:
                payload = dict(note.payload or {})
                payload["result"] = run.status
                payload["needs_confirmation"] = (
                    run.status == "waiting_confirmation"
                )
                note.payload = payload
                if run.status == "waiting_confirmation":
                    note.body = (
                        (note.body or "")
                        + " Kaam khatarnak kadam par ruka hai; "
                        "tumhari haan chahiye."
                    )[:1000]
                elif run.status == "done":
                    note.body = (
                        (note.body or "") + " Kaam ho gaya, "
                        "sab kadam check kiye."
                    )[:1000]
            db.commit()
        return result
