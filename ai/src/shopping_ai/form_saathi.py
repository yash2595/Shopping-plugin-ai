"""Form Saathi: koi bhi form, ek-ek field, suna-confirm chakkar ke saath.

Generic raasta asal hai (Yash, 2026-12-25): fields ki list (label, type,
required, options, help text) input me aati hai, ``study`` dhaancha use
padhkar Hinglish samajh + kram tay karta hai, phir ye state machine
ek-ek field poochhta hai:

    sawaal -> jawab -> "maine suna ye, kya ye sahi hai?" -> haan par
    bhara mana -> agli field. Na/correction par wahi field dobara,
    aage kabhi nahi. Bina confirmation koi field final nahi.

College/sarkari/general sirf example template hain. Anjaane label
("Father's Occupation", "Permanent Address Line 2") par bhi study ka
shabd-matlab sahi Hinglish sawaal banata hai.

Suraksha: PII (mobile/email/Aadhaar/password) summary aur spoken me
hamesha masked; asal value sirf state me hai jo backend ko surakshit
rakhna hai. Submit ye module KABHI nahi karta — summary ke baad explicit
confirmation phrase par sirf ``ready_to_submit=True`` hota hai, asal
submit backend/frontend user ke saamne karta hai. Galat/invent data
kabhi nahi bharta; skip sirf optional field par.
"""

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from shopping_ai.models import Contract, ShortText
from shopping_ai.study import (
    StudyItem,
    StudyObservation,
    StudyPlan,
    hinglish_label,
    hinglish_question,
    rules_study_plan,
)

FieldType = Literal[
    "text", "mobile", "email", "date", "pincode", "number", "select", "textarea", "aadhaar"
]
FormPhase = Literal["asking", "confirming", "summary", "ready_to_submit", "stopped"]
TemplateName = Literal["college", "sarkari", "general"]

# Secret field kabhi collect nahi hota: password/OTP ke saath
# CVV, ATM/UPI PIN, secret code aur unke Devanagari roop bhi.
# "Pin Code" ilaake ka code hai, secret nahi — wo nahi rukega.
_SECRET_LABEL_RE = re.compile(
    r"password|passcode|pass\s*word|one[-\s]*time\s*password|\botp\b"
    r"|\bcvv\b|\bcvc\b|\bpin\b(?!\s*code)|secret\s*code|gupt\s*code"
    r"|पासवर्ड|ओटीपी|पासकोड|गुप्त",
    re.I,
)


class FormField(Contract):
    field_id: Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_]+$")]
    label: ShortText
    field_type: FieldType = "text"
    required: bool = False
    options: tuple[ShortText, ...] = Field(default=(), max_length=30)
    help_text: Annotated[str, Field(max_length=500)] | None = None

    @property
    def sensitive(self) -> bool:
        return self.field_type in {"mobile", "email", "aadhaar"} or bool(
            re.search(r"password|otp|pin\b|account|aadha+r|pan\b", self.label, re.I)
        )

    @property
    def secret(self) -> bool:
        """Password/OTP/CVV/PIN: ye kabhi collect hi nahi hota."""
        return bool(_SECRET_LABEL_RE.search(self.label))


class FormState(Contract):
    """Pure state: backend ise serialize karke rakhe, har jawab par aage badhaye."""

    title: ShortText = "Form"
    fields: tuple[FormField, ...] = Field(min_length=1, max_length=60)
    order: tuple[str, ...]  # study se tay kram (field_id)
    phase: FormPhase = "asking"
    current_field_id: str | None = None
    values: dict[str, str] = Field(default_factory=dict)  # sirf confirmed value
    pending_value: str | None = None  # suna hua, confirm baaki
    confirmed: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    attempts: int = Field(default=0, ge=0, le=500)
    study_source: Literal["model", "rules_fallback", "rules_only"] = "rules_only"

    @model_validator(mode="after")
    def coherent(self):
        ids = [field.field_id for field in self.fields]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate field_id")
        if set(self.order) != set(ids) or len(self.order) != len(ids):
            raise ValueError("Order must cover every field exactly once")
        if self.phase in {"asking", "confirming"} and self.current_field_id not in ids:
            raise ValueError("Asking/confirming needs a current field")
        if self.phase == "confirming" and self.pending_value is None:
            raise ValueError("Confirming needs the heard value")
        if self.phase == "ready_to_submit":
            missing = [
                f.field_id for f in self.fields if f.required and f.field_id not in self.confirmed
            ]
            if missing:
                raise ValueError("Required field bina confirm ready_to_submit nahi ho sakta")
        return self

    def field(self, field_id: str) -> FormField:
        return next(f for f in self.fields if f.field_id == field_id)


class SummaryLine(Contract):
    field_id: str
    label: ShortText
    masked_value: Annotated[str, Field(max_length=300)]
    skipped: bool = False


class FormTurn(Contract):
    state: FormState
    spoken_text: Annotated[str, Field(min_length=1, max_length=2000)]
    phase: FormPhase
    current_field_id: str | None = None
    question: Annotated[str, Field(max_length=600)] | None = None
    heard_masked: Annotated[str, Field(max_length=300)] | None = None
    ready_to_submit: bool = False
    summary: tuple[SummaryLine, ...] = ()
    error: ShortText | None = None


# --- PII mask --------------------------------------------------------------
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?|91[\s-]?|0)?([6-9]\d{9})(?!\d)")
_LONG_DIGITS_RE = re.compile(r"\b\d{7,}\b")
_PAN_RE = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")


def mask_pii_text(text: str) -> str:
    """Kisi bhi text me email/Aadhaar/mobile/lamba number chhupao."""
    masked = _EMAIL_RE.sub(lambda m: mask_email(m.group()), text)
    masked = _AADHAAR_RE.sub(lambda m: "XXXX XXXX " + re.sub(r"\D", "", m.group())[-4:], masked)
    masked = _MOBILE_RE.sub(lambda m: "XXXXXX" + m.group(1)[-4:], masked)
    masked = _LONG_DIGITS_RE.sub(lambda m: "X" * (len(m.group()) - 4) + m.group()[-4:], masked)
    masked = _PAN_RE.sub(lambda m: "XXXXX" + m.group()[-5:], masked)
    return masked


def mask_email(value: str) -> str:
    local, _, domain = value.partition("@")
    head = local[:1] if local else ""
    return f"{head}***@{domain}" if domain else "***"


def mask_value(field: FormField, value: str) -> str:
    """Summary/spoken ke liye masked roop. Asal value kabhi sunai nahi deti."""
    digits = re.sub(r"\D", "", value)
    if field.field_type == "aadhaar" or "aadha" in field.label.casefold():
        return "XXXX XXXX " + digits[-4:] if len(digits) >= 4 else "XXXX"
    if field.field_type == "mobile":
        return "XXXXXX" + digits[-4:] if len(digits) >= 4 else "XXXX"
    if field.field_type == "email":
        return mask_email(value)
    if field.secret:
        return "******** (chhupaya hua)"
    if re.search(r"\bpan\b|pan\s*card", field.label, re.I):
        # PAN poora kabhi sunai nahi dega: aakhri 5 akshar-ank hi.
        cleaned = re.sub(r"[^A-Za-z0-9]", "", value)
        return "XXXXX" + cleaned[-5:] if len(cleaned) >= 5 else "XXXXX"
    if re.search(r"account|card\s*number", field.label, re.I):
        return "XXXX XXXX " + digits[-4:] if len(digits) >= 4 else "XXXX"
    return mask_pii_text(value)


# --- Generic fields samajhna ------------------------------------------------
_TYPE_ALIASES = {
    "tel": "mobile",
    "phone": "mobile",
    "mobile": "mobile",
    "email": "email",
    "date": "date",
    "dob": "date",
    "pincode": "pincode",
    "pin": "pincode",
    "number": "number",
    "numeric": "number",
    "select": "select",
    "dropdown": "select",
    "radio": "select",
    "choice": "select",
    "textarea": "textarea",
    "aadhaar": "aadhaar",
    "aadhar": "aadhaar",
    "text": "text",
}


def _slug(label: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")[:60] or "field"
    slug, suffix = base, 2
    while slug in taken:
        slug = f"{base}_{suffix}"
        suffix += 1
    taken.add(slug)
    return slug


def _infer_type(label: str, declared: str | None, options: tuple[str, ...]) -> FieldType:
    if declared and declared.casefold() in _TYPE_ALIASES:
        return _TYPE_ALIASES[declared.casefold()]  # type: ignore[return-value]
    text = label.casefold()
    if options:
        return "select"
    if re.search(r"aadha+r", text):
        return "aadhaar"
    if re.search(r"mobile|phone|contact\s*(no|number)", text):
        return "mobile"
    if "email" in text or "e-mail" in text:
        return "email"
    if re.search(r"pin\s*code|postal", text):
        return "pincode"
    if re.search(r"date|dob|janm", text):
        return "date"
    if re.search(r"\b(age|umar|income|marks|percentage|amount|fees?|salary)\b", text):
        return "number"
    if re.search(r"address|pata|remarks|details", text):
        return "textarea"
    return "text"


def normalize_form_fields(raw_fields) -> tuple[FormField, ...]:
    """Kisi bhi source ke fields ko FormField me badlo.

    Dict keys: label/name/title, type/input_type/field_type, required,
    options/choices, help/help_text/placeholder, field_id/id/name_id.
    Label na ho to field reject hai — bina matlab ke invent nahi.
    """
    fields: list[FormField] = []
    taken: set[str] = set()
    for raw in list(raw_fields)[:60]:
        if isinstance(raw, FormField):
            # Password/OTP field collect kabhi nahi hota: use
            # list se hi hata do, user wo khud bharega.
            if raw.secret:
                continue
            fields.append(raw)
            taken.add(raw.field_id)
            continue
        data = raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
        label = str(data.get("label") or data.get("title") or data.get("name") or "").strip()
        if not label:
            raise ValueError("Har field ka label zaroori hai, bina label invent nahi karunga")
        declared_secret = str(
            data.get("field_type") or data.get("type") or data.get("input_type") or ""
        ).casefold()
        if declared_secret in {
            "password", "otp", "passcode", "cvv", "cvc", "secret",
        } or _SECRET_LABEL_RE.search(label):
            continue
        options = tuple(
            str(option).strip()
            for option in (data.get("options") or data.get("choices") or ())
            if str(option).strip()
        )[:30]
        declared = data.get("field_type") or data.get("type") or data.get("input_type")
        field_id = str(data.get("field_id") or data.get("id") or "").strip()
        field_id = re.sub(r"[^a-z0-9_]+", "_", field_id.casefold()).strip("_") if field_id else ""
        if not field_id or field_id in taken:
            field_id = _slug(label, taken)
        else:
            taken.add(field_id)
        help_text = data.get("help_text") or data.get("help") or data.get("placeholder")
        fields.append(
            FormField(
                field_id=field_id,
                label=label[:500],
                field_type=_infer_type(label, str(declared) if declared else None, options),
                required=bool(data.get("required", False)),
                options=options,
                help_text=str(help_text)[:500] if help_text else None,
            )
        )
    if not fields:
        raise ValueError(
            "Form me bharne layak field nahi mila. Password/OTP wala "
            "field main kabhi collect nahi karta, wo aapko khud bharna hoga."
        )
    return tuple(fields)


# --- Example template (asal raasta generic hai) ------------------------------
def template_fields(template: TemplateName) -> tuple[FormField, ...]:
    raw = {
        "college": [
            {"label": "First Name", "required": True},
            {"label": "Last Name", "required": True},
            {"label": "Father's Occupation"},
            {"label": "Date of Birth", "type": "date", "required": True},
            {"label": "Mobile Number", "type": "mobile", "required": True},
            {"label": "Email", "type": "email"},
            {"label": "Course", "options": ["B.Tech", "B.Sc", "B.Com", "BA"], "required": True},
            {"label": "Permanent Address", "required": True},
            {"label": "Permanent Address Line 2"},
            {"label": "Pin Code", "type": "pincode", "required": True},
        ],
        "sarkari": [
            {"label": "Applicant Full Name", "required": True},
            {"label": "Father's Name", "required": True},
            {"label": "Mother's Name"},
            {"label": "Date of Birth", "type": "date", "required": True},
            {
                "label": "Category",
                "options": ["General", "OBC", "SC", "ST", "EWS"],
                "required": True,
            },
            {"label": "Aadhaar Number", "type": "aadhaar", "required": True},
            {"label": "Mobile Number", "type": "mobile", "required": True},
            {"label": "Permanent Address", "required": True},
            {"label": "District", "required": True},
            {"label": "Pin Code", "type": "pincode", "required": True},
            {"label": "Annual Family Income", "type": "number"},
        ],
        "general": [
            {"label": "Full Name", "required": True},
            {"label": "Mobile Number", "type": "mobile", "required": True},
            {"label": "Email", "type": "email"},
            {"label": "Address"},
            {"label": "Pin Code", "type": "pincode"},
        ],
    }[template]
    return normalize_form_fields(raw)


# --- Validation --------------------------------------------------------------
_MONTHS = {
    "january": 1,
    "jan": 1,
    "janvari": 1,
    "february": 2,
    "feb": 2,
    "farvari": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "agast": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "sitambar": 9,
    "october": 10,
    "oct": 10,
    "aktubar": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    "disambar": 12,
}


def _parse_date(value: str) -> date | None:
    text = value.strip().casefold()
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        year, month, day = (int(part) for part in match.groups())
    else:
        match = re.fullmatch(r"(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})", text)
        if match:
            day, month, year = (int(part) for part in match.groups())
        else:
            match = re.fullmatch(r"(\d{1,2})\s+([a-z]+)\s+(\d{4})", text)
            if not match or match.group(2) not in _MONTHS:
                return None
            day, month, year = int(match.group(1)), _MONTHS[match.group(2)], int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def validate_value(field: FormField, raw: str) -> tuple[str | None, str | None]:
    """(normalized value, Hinglish error). Dono me se ek hi hoga."""
    if field.secret:
        # Defence in depth: state haath se bana ho tab bhi password
        # /OTP ki value kabhi accept/store nahi hogi.
        return None, (
            "Password/OTP main kabhi collect nahi karta. "
            "Wo aapko khud bharna hoga."
        )
    value = " ".join(raw.strip().split())
    if not value:
        return None, "Jawab khaali hai. Kripya dobara bataiye."
    if field.field_type == "mobile":
        digits = re.sub(r"\D", "", value)
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        if digits.startswith("0") and len(digits) == 11:
            digits = digits[1:]
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            return None, (
                "Mobile number 10 ank ka hona chahiye aur 6, 7, 8 ya 9 se "
                "shuru hona chahiye. Dobara bataiye."
            )
        return digits, None
    if field.field_type == "email":
        email = value.replace(" ", "").casefold()
        if not re.fullmatch(r"[\w.+-]+@[\w-]+\.[\w.]{2,}", email):
            return None, "Email sahi nahi lag raha. Jaise naam@gmail.com, aise bataiye."
        return email, None
    if field.field_type == "pincode":
        digits = re.sub(r"\D", "", value)
        if not re.fullmatch(r"[1-9]\d{5}", digits):
            return None, "Pin code 6 ank ka hota hai. Dobara bataiye."
        return digits, None
    if field.field_type == "aadhaar":
        digits = re.sub(r"\D", "", value)
        if not re.fullmatch(r"[2-9]\d{11}", digits):
            return None, "Aadhaar number 12 ank ka hota hai. Dobara bataiye."
        return digits, None
    if field.field_type == "date":
        parsed = _parse_date(value)
        if parsed is None:
            return None, "Taareekh samajh nahi aayi. Jaise 12 March 2005, aise bataiye."
        if re.search(r"birth|dob|janm", field.label, re.I):
            today = date.today()
            if parsed > today:
                return None, "Janm taareekh aaj se aage ki nahi ho sakti. Dobara bataiye."
            if (today - parsed).days > 120 * 366:
                return None, "Ye taareekh bahut purani lag rahi hai. Dobara bataiye."
        return parsed.isoformat(), None
    if field.field_type == "number":
        cleaned = value.replace(",", "").replace("₹", "").strip()
        if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
            return None, "Yahan sirf number likhna hai. Dobara bataiye."
        return cleaned, None
    if field.field_type == "select" and field.options:
        lowered = value.casefold()
        exact = [o for o in field.options if o.casefold() == lowered]
        partial = [o for o in field.options if lowered in o.casefold()]
        if len(exact) == 1:
            return exact[0], None
        if len(partial) == 1:
            return partial[0], None
        return None, ("In vikalpon me se ek chuniye: " + ", ".join(field.options[:8]) + ".")
    if len(value) > 500:
        return None, "Jawab bahut lamba hai, thoda chhota karke bataiye."
    return value, None


# --- State machine -----------------------------------------------------------
_YES_RE = re.compile(
    r"^(haan|han|ha|yes|bilkul|sahi hai|sahi|theek hai|thik hai|theek|ok|okay|"
    r"ji haan|ji|correct|pakka sahi)\b"
)
_NO_RE = re.compile(r"^(nahi|nahin|na|no|galat|wrong|badlo|badal do|sahi nahi)\b")
_SKIP_RE = re.compile(
    r"^(skip|chhod do|chhoddo|chod do|baad me|baad mein|nahi pata|pata nahi|"
    r"khali chhod|khaali chhod|rehne do)\b"
)
_SUBMIT_RE = re.compile(
    r"\b(submit kar do|submit karo|submit kar dijiye|form bhej do|form bhej dijiye|"
    r"final submit|haan submit|jama kar do|jama karo)\b"
)
_STOP_RE = re.compile(r"^(ruko|ruk jao|band karo|stop|cancel|abhi nahi)\b")


def _study_plan_for(fields: tuple[FormField, ...], title: str) -> StudyPlan:
    observation = StudyObservation(
        title=title,
        kind="form",
        items=tuple(
            StudyItem(
                label=field.label,
                kind="field",
                item_type=field.field_type,
                required=field.required,
                options=field.options,
                help_text=field.help_text,
            )
            for field in fields
        ),
    )
    return rules_study_plan(observation)


def _question_for(field: FormField) -> str:
    return hinglish_question(
        StudyItem(
            label=field.label,
            kind="field",
            item_type=field.field_type,
            required=field.required,
            options=field.options,
            help_text=field.help_text,
        )
    )


def _summary(state: FormState) -> tuple[SummaryLine, ...]:
    lines = []
    for field_id in state.order:
        field = state.field(field_id)
        if field_id in state.skipped:
            lines.append(
                SummaryLine(
                    field_id=field_id,
                    label=field.label,
                    masked_value="(chhoda gaya)",
                    skipped=True,
                )
            )
        elif field_id in state.values:
            lines.append(
                SummaryLine(
                    field_id=field_id,
                    label=field.label,
                    masked_value=mask_value(field, state.values[field_id]),
                )
            )
    return tuple(lines)


def _turn(
    state: FormState,
    spoken: str,
    *,
    question: str | None = None,
    heard_masked: str | None = None,
    error: str | None = None,
) -> FormTurn:
    return FormTurn(
        state=state,
        spoken_text=spoken[:2000],
        phase=state.phase,
        current_field_id=state.current_field_id,
        question=question,
        heard_masked=heard_masked,
        ready_to_submit=state.phase == "ready_to_submit",
        summary=_summary(state) if state.phase in {"summary", "ready_to_submit"} else (),
        error=error,
    )


def _next_unfilled(state: FormState) -> str | None:
    done = set(state.confirmed) | set(state.skipped)
    return next((fid for fid in state.order if fid not in done), None)


def _ask_turn(state: FormState, prefix: str = "") -> FormTurn:
    field = state.field(state.current_field_id)  # type: ignore[arg-type]
    question = _question_for(field)
    spoken = f"{prefix}{question}".strip()
    return _turn(state, spoken, question=question)


def _summary_turn(state: FormState, prefix: str = "") -> FormTurn:
    lines = _summary(state)
    listing = "; ".join(f"{hinglish_label(line.label)}: {line.masked_value}" for line in lines)
    spoken = (
        f"{prefix}Saari jaankari bhar gayi hai. Ek baar sun lijiye: {listing}. "
        "Agar sab sahi hai to saaf boliye 'submit kar do'. "
        "Kuch badalna ho to us field ka naam boliye. "
        "Main khud submit nahi karunga, aapke kehne par hi aage hoga."
    )
    return _turn(state, spoken)


def start_form(
    fields=None,
    *,
    template: TemplateName | None = None,
    title: str | None = None,
    study_plan: StudyPlan | None = None,
) -> FormTurn:
    """Form shuru karo: generic fields ya example template.

    ``study_plan`` model se aaya ho to uska kram istemal hota hai
    (labels grounded hone chahiye), warna rules study kram tay karta hai.
    """
    if fields is None and template is None:
        raise ValueError("Ya to fields do, ya template ka naam do")
    _raw_text = str(fields) if fields is not None else ""
    _has_secret = bool(_SECRET_LABEL_RE.search(_raw_text))
    normalized = normalize_form_fields(fields) if fields is not None else template_fields(template)  # type: ignore[arg-type]
    form_title = title or (f"{template} form" if template else "Form")
    plan = study_plan or _study_plan_for(normalized, form_title)
    by_label: dict[str, list[str]] = {}
    for field in normalized:
        by_label.setdefault(field.label, []).append(field.field_id)
    order: list[str] = []
    for step in plan.steps:
        bucket = by_label.get(step.item_label)
        if bucket:
            order.append(bucket.pop(0))
    order.extend(fid for fid in (f.field_id for f in normalized) if fid not in order)
    state = FormState(
        title=form_title[:500],
        fields=normalized,
        order=tuple(order),
        phase="asking",
        current_field_id=order[0],
        study_source=plan.source,
    )
    required_count = sum(1 for f in normalized if f.required)
    prefix = (
        f"Namaste, main form bharne me madad karunga. Maine form padh liya hai: "
        f"kul {len(normalized)} sawaal hain, {required_count} bharna zaroori hai. "
        "Ek-ek karke poochhunga, har jawab aapke confirm karne par hi bharunga. "
        + (
            "Password/OTP wala field main kabhi nahi poochhunga, "
            "wo aapko khud bharna hoga. "
            if _has_secret
            else ""
        )
    )
    return _ask_turn(state, prefix)


def _confirm_turn(state: FormState) -> FormTurn:
    field = state.field(state.current_field_id)  # type: ignore[arg-type]
    heard = mask_value(field, state.pending_value or "")
    spoken = (
        f"Maine suna: {hinglish_label(field.label)} — {heard}. "
        "Kya ye sahi hai? Haan ya nahi boliye."
    )
    return _turn(state, spoken, heard_masked=heard)


def form_reply(state: FormState, text: str) -> FormTurn:
    """User ke jawab se state aage badhao. Submit kabhi yahan nahi hota."""
    reply = " ".join(text.strip().split())
    lowered = reply.casefold()
    state = state.model_copy(update={"attempts": min(500, state.attempts + 1)})

    if state.phase == "ready_to_submit":
        return _turn(
            state,
            "Form submit ke liye taiyaar hai. Asal submit aapke saamne hoga, "
            "maine abhi kuch bheja nahi hai.",
        )
    if state.phase == "stopped":
        return _turn(state, "Form roka hua hai. Dobara shuru karna ho to boliye.")
    if _STOP_RE.search(lowered) and state.phase != "summary":
        stopped = state.model_copy(
            update={"phase": "stopped", "pending_value": None, "current_field_id": None}
        )
        return _turn(stopped, "Theek hai, form yahin rok diya. Kuch bhi submit nahi hua hai.")

    if state.phase == "summary":
        # Summary par mana: "nahi submit abhi nahi" / "submit mat
        # karo" ready nahi banata, aur mana saaf suna bhi jata hai.
        if re.search(
            r"\b(?:nahi|nahin|mat)\b[^.]{0,30}\bsubmit\b"
            r"|\bsubmit\b[^.]{0,30}\b(?:nahi|nahin|mat)\b"
            r"|\babhi\s+(?:nahi|nahin)\b",
            lowered,
        ):
            return _summary_turn(
                state,
                "Theek hai, abhi submit nahi karunga. "
                "Jaankari yahin rakhi hai, kuch bheja nahi gaya. ",
            )
        # Summary par correction: "haan nahi Suresh hai" / "nahi,
        # mera naam Suresh hai" — haan ke baad wala nahi correction
        # hai, submit ki haan nahi. Naam wala (ya ekmatra) field
        # kholkar nayi value confirm chakkar me le jao.
        correction_match = re.match(
            r"^(?:haan[, ]+)?(?:nahi|nahin)[, ]+"
            r"(?:mera\s+naam\s+|meri\s+|mera\s+|ye\s+|yeh\s+)?"
            r"(.+?)(?:\s+hai)?$",
            reply,
            flags=re.I,
        )
        if correction_match and not re.search(
            r"\b(submit|bhej|jama)\b", correction_match.group(1), re.I
        ):
            new_value = correction_match.group(1).strip(" ,.")
            # Field ka naam bolkar correction: "nahi sheher Mumbai
            # hai" me sheher wala field khulega, naam wala nahi —
            # pehle naam field me "sheher Mumbai" bhar jata tha.
            named_target = None
            for fid in state.order:
                if fid not in state.values:
                    continue
                field = state.field(fid)
                phrases = {
                    field.label.casefold(),
                    hinglish_label(field.label).casefold(),
                }
                for phrase in phrases:
                    match = re.match(
                        rf"{re.escape(phrase)}\s+(.+)$", new_value, flags=re.I
                    )
                    if match:
                        named_target = fid
                        new_value = match.group(1).strip(" ,.")
                        break
                if named_target:
                    break
            name_fields = [
                fid
                for fid in state.order
                if re.search(r"name|naam", state.field(fid).label, re.I)
                and fid in state.values
            ]
            target = named_target or (
                name_fields[0]
                if len(name_fields) == 1
                else state.order[0]
                if len(state.order) == 1
                else None
            )
            if target and new_value and len(new_value) > 1:
                reopened = state.model_copy(
                    update={
                        "phase": "asking",
                        "current_field_id": target,
                        "pending_value": None,
                        "values": {
                            k: v for k, v in state.values.items() if k != target
                        },
                        "confirmed": tuple(
                            c for c in state.confirmed if c != target
                        ),
                        "skipped": tuple(s for s in state.skipped if s != target),
                    }
                )
                return form_reply(reopened, new_value)
            return _summary_turn(
                state,
                "Samajh gaya, kuch badalna hai. "
                "Badalne wale field ka naam boliye. ",
            )
        if _SUBMIT_RE.search(lowered):
            ready = state.model_copy(update={"phase": "ready_to_submit"})
            return _turn(
                ready,
                "Dhanyavaad, aapne saaf kaha isliye form submit ke liye taiyaar hai. "
                "Asal submit aapke saamne hoga, maine khud kuch nahi bheja hai.",
            )
        # Kisi field ka naam bola to wahi field dobara kholo.
        for field_id in state.order:
            field = state.field(field_id)
            label_words = [w for w in re.findall(r"[a-z]+", field.label.casefold()) if len(w) > 3]
            if label_words and all(w in lowered for w in label_words):
                reopened = state.model_copy(
                    update={
                        "phase": "asking",
                        "current_field_id": field_id,
                        "pending_value": None,
                        "values": {k: v for k, v in state.values.items() if k != field_id},
                        "confirmed": tuple(c for c in state.confirmed if c != field_id),
                        "skipped": tuple(s for s in state.skipped if s != field_id),
                    }
                )
                return _ask_turn(reopened, "Theek hai, wahi field dobara bharte hain. ")
        return _summary_turn(
            state,
            "Submit ke liye saaf boliye 'submit kar do', ya badalne wale field ka naam boliye. ",
        )

    field = state.field(state.current_field_id)  # type: ignore[arg-type]

    if field.secret:
        # Haath se bana state bhi password collect nahi karega:
        # jawab ignore karke field chhod do, value store kabhi nahi.
        skipped_state = state.model_copy(
            update={
                "pending_value": None,
                "values": {
                    k: v for k, v in state.values.items() if k != field.field_id
                },
                "confirmed": tuple(
                    c for c in state.confirmed if c != field.field_id
                ),
                "skipped": tuple(
                    dict.fromkeys((*state.skipped, field.field_id))
                ),
            }
        )
        next_id = _next_unfilled(skipped_state)
        note = (
            "Password/OTP main kabhi collect nahi karta, wo aapko "
            "khud bharna hoga. "
        )
        if next_id is None:
            summary_state = skipped_state.model_copy(
                update={"phase": "summary", "current_field_id": None}
            )
            return _summary_turn(summary_state, note)
        asking = skipped_state.model_copy(
            update={"phase": "asking", "current_field_id": next_id}
        )
        return _ask_turn(asking, note)

    if state.phase == "confirming":
        # "haan nahi Suresh hai": haan ke baad nahi correction hai,
        # purani value ki haan nahi.
        _correction_after_yes = bool(
            re.match(r"^haan[, ]+(?:nahi|nahin)\b", lowered)
        )
        if (
            _YES_RE.search(lowered)
            and not _NO_RE.search(lowered)
            and not _correction_after_yes
        ):
            values = {**state.values, field.field_id: state.pending_value or ""}
            confirmed = (*state.confirmed, field.field_id)
            advanced = state.model_copy(
                update={
                    "values": values,
                    "confirmed": confirmed,
                    "pending_value": None,
                    "skipped": tuple(s for s in state.skipped if s != field.field_id),
                }
            )
            next_id = _next_unfilled(advanced)
            if next_id is None:
                summary_state = advanced.model_copy(
                    update={"phase": "summary", "current_field_id": None}
                )
                return _summary_turn(summary_state, "Bahut badhiya. ")
            asking = advanced.model_copy(update={"phase": "asking", "current_field_id": next_id})
            return _ask_turn(asking, "Theek hai, bhar diya. ")
        if _NO_RE.search(lowered) or _correction_after_yes:
            # Correction ke saath naya jawab bhi bola ho to wahi le lo,
            # warna wahi field dobara poochho. Aage kabhi nahi.
            remainder = re.sub(
                r"^(?:haan[, ]+)?(nahi|nahin|na|no|galat|wrong|badlo|badal do|sahi nahi)[, ]*",
                "",
                reply,
                flags=re.I,
            ).strip()
            remainder = re.sub(
                r"^(mera|meri|ye|yeh|hai|hoga)\s+", "", remainder, flags=re.I
            ).strip()
            # "nahi, mera naam Ramesh Chandra Kumar hai" — naam ke
            # peeche chipka "hai" value ka hissa nahi hai.
            remainder = re.sub(
                r"^naam\s+", "", remainder, flags=re.I
            ).strip()
            remainder = re.sub(
                r"\s+(hai|hain|hoga|hogi)$", "", remainder, flags=re.I
            ).strip()
            asking = state.model_copy(update={"phase": "asking", "pending_value": None})
            if remainder and len(remainder) > 1 and not _YES_RE.search(remainder.casefold()):
                return form_reply(asking, remainder)
            return _ask_turn(asking, "Koi baat nahi, wahi dobara bataiye. ")
        return _confirm_turn(state)

    # phase == asking
    if _SKIP_RE.search(lowered):
        if field.required:
            return _ask_turn(
                state,
                "Ye bharna zaroori hai, ise chhod nahi sakte. ",
            )
        skipped_state = state.model_copy(update={"skipped": (*state.skipped, field.field_id)})
        next_id = _next_unfilled(skipped_state)
        if next_id is None:
            summary_state = skipped_state.model_copy(
                update={"phase": "summary", "current_field_id": None}
            )
            return _summary_turn(summary_state, "Theek hai, wo chhod diya. ")
        asking = skipped_state.model_copy(update={"phase": "asking", "current_field_id": next_id})
        return _ask_turn(asking, "Theek hai, wo chhod diya. ")
    value, error = validate_value(field, reply)
    if error or value is None:
        turn = _ask_turn(state, f"{error} ")
        return turn.model_copy(update={"error": error})
    confirming = state.model_copy(update={"phase": "confirming", "pending_value": value})
    return _confirm_turn(confirming)
