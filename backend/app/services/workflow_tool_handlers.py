"""Orchestration tool handlers (Hissa C): workflow steps ko asal kaam se
jodta hai.

Do tarah ke handler hain, aur farq kabhi chhupta nahi:
1. Backend-asal (market_search, compare_offers, analyze_reviews):
   user ke apne captured data (frontend search state / apne snapshots /
   captured reviews) par asal analysis chalti hai aur result tool
   context me record hota hai. Data na ho to step imaandaar fail.
2. Browser-action (open_offer, scroll_to_reviews, capture_reviews):
   backend browser nahi chalata. Handler saaf pending-action command
   banata hai jise frontend executor asal me karega aur result report
   karega (POST .../pending-actions/{id}/report). Command banna step
   ki safalta BILKUL nahi hai: step waiting_external rehta hai (done
   nahi), workflow bhi waiting_external (FRONTEND_REPORT_WAIT), aur
   frontend report par hi step done/failed hota hai. Nakli success
   kabhi nahi.

doctor_search bhi browser-action hai: backend ke paas asal doctor data
nahi hai, isliye handler koi doctor invent nahi karta — query/area ke
saath frontend/maps executor ke liye pending command banata hai.

send_email/book_appointment dangerous hain: confirmation gate ke bina
yahan pahunchte hi nahi (engine rokta hai, handler step.confirmed
dobara jaanchta hai). Gate ke baad asal integration service chalti
hai — tool context ke email_draft_id/appointment_request_id par,
owner-scoped, idempotency key workflow+step se bandhi (resume/retry
par dusra email/booking kabhi nahi). Provider juda na ho to step
imaandaar fail hota hai, sent/booked ka jhooth kabhi nahi.

Har handler owner-scoped hai: sirf is user ke workflow ka context,
sirf is user ke snapshots. Dusre user ka data kabhi nahi.
"""

import decimal
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.product import Listing, ProductSnapshot
from app.models.user import User
from app.models.workflow import WorkflowRun
from app.repositories.workflow_tool_repo import WorkflowToolRepository
from app.schemas.review import ReviewItemInput
from app.schemas.tool_flow import OfferInput, ReviewVerdictRequest
from app.services.review_service import content_words, strip_html_and_control_chars
from app.services.review_verdict_service import ReviewVerdictService
from app.services.snapshot_service import SnapshotService

settings = get_settings()

TOOL_NAMES = (
    "market_search",
    "open_offer",
    "scroll_to_reviews",
    "capture_reviews",
    "analyze_reviews",
    "compare_offers",
    "doctor_search",
    "send_email",
    "book_appointment",
)

# Frontend executor wale tools: inka asal kaam browser me hota hai.
BROWSER_ACTION_TOOLS = (
    "open_offer",
    "scroll_to_reviews",
    "capture_reviews",
    "doctor_search",
)


def _outcome(verified: bool, detail: str, *, waiting_external: bool = False):
    from shopping_ai.planner import StepOutcome

    return StepOutcome(
        verified=verified, detail=detail[:500], waiting_external=waiting_external
    )


def _clean_offer(raw: dict) -> Optional[dict]:
    """Offer validate/saaf karo: title zaroor, URL sirf public https
    (query/fragment hata kar), keemat/rating sirf asal number ho tabhi."""
    try:
        offer = OfferInput.model_validate(raw)
    except Exception:
        return None
    title = strip_html_and_control_chars(offer.title)
    if not title:
        return None
    data = offer.model_dump(mode="json")
    data["title"] = title[:500]
    data["url"] = SnapshotService.public_product_url(offer.url)
    return data


def clean_offers(raw_offers) -> list[dict]:
    offers: list[dict] = []
    seen = set()
    for raw in raw_offers or []:
        if not isinstance(raw, dict):
            continue
        offer = _clean_offer(raw)
        if offer is None:
            continue
        key = (
            (offer.get("retailer") or "").lower(),
            offer["title"].lower(),
            offer.get("url") or "",
        )
        if key in seen:
            continue
        seen.add(key)
        offers.append(offer)
        if len(offers) >= settings.MAX_TOOL_OFFERS:
            break
    return offers


def _price(offer: dict) -> Optional[decimal.Decimal]:
    value = offer.get("price_inr")
    if value is None:
        return None
    try:
        return decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


def _rank_offers(offers: list[dict], budget: Optional[decimal.Decimal]) -> list[dict]:
    """Sasta pehle (keemat wale), budget ke andar wale aage, rating
    tie-break. Keemat na ho to offer peeche — invent kabhi nahi."""

    def key(offer):
        price = _price(offer)
        rating = offer.get("rating")
        return (
            0 if price is not None else 1,
            0 if (budget is None or price is None or price <= budget) else 1,
            price if price is not None else decimal.Decimal("999999999"),
            -(decimal.Decimal(str(rating)) if rating is not None else decimal.Decimal(0)),
        )

    return sorted(offers, key=key)


class WorkflowToolHandlers:
    """Ek workflow run ke liye bandhe handlers. WorkflowService.run har
    run par naya instance banata hai (db/user/run/ai_provider ke saath)."""

    def __init__(
        self,
        db: Session,
        user: User,
        run: WorkflowRun,
        ai_provider=None,
        repo: Optional[WorkflowToolRepository] = None,
        verdict_service: Optional[ReviewVerdictService] = None,
        integration_service=None,
    ):
        self.db = db
        self.user = user
        self.run = run
        self.ai_provider = ai_provider
        self.repo = repo or WorkflowToolRepository()
        self.verdict_service = verdict_service or ReviewVerdictService()
        self._integration_service = integration_service

    @property
    def integration_service(self):
        if self._integration_service is None:
            from app.services.integration_service import IntegrationService

            self._integration_service = IntegrationService()
        return self._integration_service

    # ---- context helpers ------------------------------------------------
    def _context(self) -> dict:
        return self.repo.load_context_dict(self.db, self.user.id, self.run.id)

    def _save(self, context: dict) -> None:
        self.repo.save_context_dict(self.db, self.user.id, self.run.id, context)

    def _budget(self, context: dict) -> Optional[decimal.Decimal]:
        value = context.get("budget_inr")
        if value is None:
            return None
        try:
            return decimal.Decimal(str(value))
        except decimal.InvalidOperation:
            return None

    def _selected_offer(self, context: dict) -> Optional[dict]:
        offers = context.get("offers") or []
        index = context.get("selected_offer_index")
        if isinstance(index, int) and 0 <= index < len(offers):
            return offers[index]
        return offers[0] if offers else None

    @staticmethod
    def _preserve_selection(context: dict, ranked: list[dict]) -> None:
        """Re-rank ke baad bhi user ka chuna offer wahi rahe (index
        badal sakta hai, pehchan title+url se hoti hai)."""
        offers_before = context.get("offers") or []
        index = context.get("selected_offer_index")
        if isinstance(index, int) and 0 <= index < len(offers_before):
            chosen = offers_before[index]
            for new_index, offer in enumerate(ranked):
                if (offer.get("title"), offer.get("url")) == (
                    chosen.get("title"),
                    chosen.get("url"),
                ):
                    context["selected_offer_index"] = new_index
                    return
        context["selected_offer_index"] = 0 if ranked else None

    # ---- registry ---------------------------------------------------------
    def registry(self) -> dict:
        return {
            "market_search": self.market_search,
            "open_offer": self.open_offer,
            "scroll_to_reviews": self.scroll_to_reviews,
            "capture_reviews": self.capture_reviews,
            "analyze_reviews": self.analyze_reviews,
            "compare_offers": self.compare_offers,
            "doctor_search": self.doctor_search,
            "send_email": self.send_email,
            "book_appointment": self.book_appointment,
        }

    # ---- backend-asal: market_search --------------------------------------
    async def market_search(self, step):
        """Offers state taiyaar karo: frontend ka capture kiya search
        state ho to wahi saaf/rank karo; na ho to user ke apne purane
        snapshots me query se milte offers dhoondho. Dono na mile to
        imaandaar fail — bazaar ki keemat invent nahi hoti."""
        context = self._context()
        query = (context.get("query") or self.run.goal or "").strip()
        offers = clean_offers(context.get("offers"))
        source_note = "frontend ke capture kiye search results"
        if not offers:
            offers = self._offers_from_own_snapshots(query)
            source_note = "tumhare pehle capture kiye snapshots"
        if not offers:
            return _outcome(
                False,
                "Search results ka asal data nahi mila: na frontend ne "
                "offers bheje, na tumhare purane snapshots me kuch mila. "
                "Pehle search karke results capture karo, phir chalao.",
            )
        budget = self._budget(context)
        ranked = _rank_offers(offers, budget)
        context["query"] = query[:500]
        self._preserve_selection(context, ranked)
        context["offers"] = ranked
        context["market_search"] = {
            "source": source_note,
            "offers_found": len(ranked),
            "searched_at": datetime.now(timezone.utc).isoformat(),
            "live_retailer_verified": False,
        }
        self._save(context)
        cheapest = _price(ranked[0])
        price_note = (
            f" Sabse sasta capture hua offer Rs {cheapest} ka hai."
            if cheapest is not None
            else " Kisi offer ki keemat capture nahi hui."
        )
        return _outcome(
            True,
            f"{len(ranked)} offer mile ({source_note} se), saste se "
            f"mehenge kram me rakhe.{price_note} "
            "Live retailer par keemat abhi verify nahi hui hai.",
        )

    def _offers_from_own_snapshots(self, query: str) -> list[dict]:
        """Sirf is user ke snapshots; query ke shabd title se milne
        chahiye. Har listing ka sabse taaza snapshot hi offer banta hai."""
        query_words = content_words(query)
        rows = self.db.execute(
            select(ProductSnapshot, Listing)
            .join(Listing, Listing.id == ProductSnapshot.listing_id)
            .where(ProductSnapshot.user_id == self.user.id)
            .order_by(ProductSnapshot.created_at.desc())
            .limit(200)
        ).all()
        offers: list[dict] = []
        seen_listings = set()
        for snapshot, listing in rows:
            if listing.id in seen_listings:
                continue
            if query_words and not (
                content_words(listing.title) & query_words
            ):
                continue
            seen_listings.add(listing.id)
            offers.append(
                {
                    "title": listing.title[:500],
                    "retailer": listing.retailer,
                    "url": SnapshotService.public_product_url(listing.url),
                    "price_inr": str(snapshot.captured_price),
                    "rating": None,
                    "rating_count": None,
                    "in_stock": snapshot.availability.strip().lower()
                    in ("in_stock", "available", "instock", "true"),
                    "listing_id": str(listing.id),
                    "source": "own_snapshot",
                }
            )
            if len(offers) >= settings.MAX_TOOL_OFFERS:
                break
        return clean_offers(offers)

    # ---- backend-asal: compare_offers --------------------------------------
    async def compare_offers(self, step):
        context = self._context()
        offers = clean_offers(context.get("offers"))
        if len(offers) < 2:
            return _outcome(
                False,
                "Compare ke liye kam se kam 2 offers chahiye; abhi "
                f"{len(offers)} hai. Pehle market_search chalao.",
            )
        budget = self._budget(context)
        ranked = _rank_offers(offers, budget)
        priced = [o for o in ranked if _price(o) is not None]
        comparison = {
            "offers_compared": len(ranked),
            "cheapest_index": 0 if priced else None,
            "cheapest_price_inr": str(_price(priced[0])) if priced else None,
            "priciest_price_inr": str(_price(priced[-1])) if priced else None,
            "saving_vs_priciest_inr": (
                str(_price(priced[-1]) - _price(priced[0]))
                if len(priced) >= 2
                else None
            ),
            "within_budget_count": (
                sum(1 for o in priced if _price(o) <= budget)
                if budget is not None
                else None
            ),
            "ranked_titles": [o["title"][:120] for o in ranked],
            "compared_at": datetime.now(timezone.utc).isoformat(),
            "live_retailer_verified": False,
        }
        self._preserve_selection(context, ranked)
        context["offers"] = ranked
        context["comparison"] = comparison
        self._save(context)
        if priced:
            detail = (
                f"{len(ranked)} offers compare hue. Sabse sasta "
                f"'{ranked[0]['title'][:80]}' Rs {_price(priced[0])} me hai"
            )
            if comparison["saving_vs_priciest_inr"]:
                detail += (
                    f", sabse mehenge se Rs "
                    f"{comparison['saving_vs_priciest_inr']} sasta"
                )
            detail += ". Live keemat verify nahi hui hai."
        else:
            detail = (
                f"{len(ranked)} offers compare hue par kisi ki keemat "
                "capture nahi hui, isliye sasta-mehenga nahi keh sakta."
            )
        return _outcome(True, detail)

    # ---- browser-action commands -------------------------------------------
    def _make_command(self, step, tool: str, command: dict, detail: str):
        expires = datetime.now(timezone.utc) + timedelta(
            minutes=settings.WORKFLOW_PENDING_ACTION_TTL_MINUTES
        )
        row = self.repo.create_pending(
            self.db,
            user_id=self.user.id,
            run_id=self.run.id,
            step_id=step.step_id,
            tool=tool,
            command=command,
            expires_at=expires,
        )
        # Command banna safalta nahi hai: verified=False +
        # waiting_external=True, taaki step waiting_external dikhe
        # (done nahi) aur report aane tak dependents na chalein.
        return _outcome(
            False,
            f"{detail} Command frontend ko diya gaya hai "
            f"(pending_action {row.id}); browser action abhi hua nahi "
            "hai, frontend ke report ka intezaar hai.",
            waiting_external=True,
        )

    async def open_offer(self, step):
        context = self._context()
        offer = self._selected_offer(context)
        if offer is None:
            return _outcome(
                False,
                "Kholne ke liye koi offer nahi hai. Pehle market_search "
                "se offers lao.",
            )
        url = SnapshotService.public_product_url(offer.get("url"))
        if not url:
            return _outcome(
                False,
                f"Chune offer '{offer.get('title', '')[:80]}' ka koi "
                "surakshit https link capture nahi hua, isliye kholne ka "
                "command nahi bana sakta.",
            )
        index = context.get("selected_offer_index") or 0
        return self._make_command(
            step,
            "open_offer",
            {
                "action": "open_offer",
                "offer_index": index,
                "title": offer.get("title", "")[:200],
                "retailer": offer.get("retailer"),
                "url": url,
            },
            f"'{offer.get('title', '')[:80]}' kholne ka command taiyaar hai.",
        )

    async def scroll_to_reviews(self, step):
        context = self._context()
        offer = self._selected_offer(context)
        return self._make_command(
            step,
            "scroll_to_reviews",
            {
                "action": "scroll_to_reviews",
                "target": "reviews_section",
                "title": (offer or {}).get("title", "")[:200] or None,
                "url": SnapshotService.public_product_url((offer or {}).get("url")),
            },
            "Reviews section tak scroll karne ka command taiyaar hai.",
        )

    async def capture_reviews(self, step):
        context = self._context()
        offer = self._selected_offer(context)
        return self._make_command(
            step,
            "capture_reviews",
            {
                "action": "capture_reviews",
                "title": (offer or {}).get("title", "")[:200] or None,
                "url": SnapshotService.public_product_url((offer or {}).get("url")),
                "max_reviews": settings.MAX_REVIEWS_PER_SUMMARY,
                "fields": ["rating", "title", "text"],
            },
            "Page se reviews capture karne ka command taiyaar hai "
            f"(zyada se zyada {settings.MAX_REVIEWS_PER_SUMMARY} reviews).",
        )

    # ---- backend-asal: analyze_reviews --------------------------------------
    async def analyze_reviews(self, step):
        context = self._context()
        captured = context.get("captured_reviews") or []
        reviews = []
        for raw in captured:
            try:
                reviews.append(ReviewItemInput.model_validate(raw))
            except Exception:
                continue
        if not reviews:
            return _outcome(
                False,
                "Analyze karne ke liye captured reviews nahi mile. "
                "Pehle capture_reviews command frontend se karwa kar "
                "result report karo, phir ye step chalao.",
            )
        offer = self._selected_offer(context) or {}
        listing_id = None
        if offer.get("listing_id"):
            try:
                listing_id = uuid.UUID(str(offer["listing_id"]))
            except (TypeError, ValueError):
                listing_id = None
        from fastapi import HTTPException

        try:
            verdict = self.verdict_service.analyze(
                self.db,
                self.user,
                ReviewVerdictRequest(
                    reviews=reviews[:100],
                    budget_inr=self._budget(context),
                    price_inr=_price(offer),
                    use_case=context.get("use_case"),
                    displayed_total_reviews=context.get("displayed_total_reviews"),
                    displayed_average_rating=context.get(
                        "displayed_average_rating"
                    ),
                ),
                listing_id=listing_id,
                ai_provider=self.ai_provider,
            )
        except HTTPException as exc:
            detail = exc.detail
            message = (
                detail.get("message") if isinstance(detail, dict) else str(detail)
            )
            return _outcome(
                False, f"Review analysis nahi ho paya: {message}"[:500]
            )
        context["verdict"] = verdict.model_dump(mode="json")
        self._save(context)
        return _outcome(
            True,
            f"{verdict.reviews_analyzed} captured reviews analyze hue "
            f"(average {verdict.average_rating_in_sample}/5). "
            f"Suggestion: {verdict.suggestion_label}. "
            + (verdict.reasons[0] if verdict.reasons else ""),
        )

    # ---- doctor_search --------------------------------------------------------
    async def doctor_search(self, step):
        """Asal doctor data backend ke paas nahi hai — invent kabhi nahi.
        Query/area record karke frontend/maps executor ke liye saaf
        pending command banao; results frontend report kare tabhi
        context me aayenge, source=frontend_capture ke saath.
        book_appointment dangerous gate ke peeche hai, yahan nahi."""
        context = self._context()
        query = (
            context.get("doctor_query") or context.get("query") or self.run.goal
        ).strip()
        area = (context.get("doctor_area") or "").strip()
        # PII jaisi cheez record mat karo: lambe number hatao.
        query = re.sub(r"\d{6,}", "", strip_html_and_control_chars(query))[:300]
        area = strip_html_and_control_chars(area)[:200]
        if not query:
            return _outcome(
                False,
                "Doctor khoj ke liye kya dhoondhna hai, ye saaf nahi hai. "
                "Bimari/visheshagyata aur ilaaka batao.",
            )
        context["doctor_search"] = {
            "query": query,
            "area": area or None,
            "results": [],
            "source": "pending_frontend_capture",
            "requested_at": datetime.now(timezone.utc).isoformat(),
        }
        self._save(context)
        where = f" {area} me" if area else ""
        return self._make_command(
            step,
            "doctor_search",
            {
                "action": "doctor_search",
                "query": query,
                "area": area or None,
                "max_results": 20,
            },
            f"Doctor khoj ka command taiyaar hai: '{query[:100]}'{where}. "
            "Backend ne koi doctor invent nahi kiya hai.",
        )

    # ---- dangerous: send_email / book_appointment --------------------------
    def _gate_ok(self, step, dangerous_action: str) -> bool:
        """Engine gate ke upar handler ki apni jaanch: bina explicit
        confirmation (step.confirmed) aur sahi dangerous_action ke
        provider tak baat kabhi nahi jayegi."""
        return bool(
            getattr(step, "confirmed", False)
            and getattr(step, "dangerous_action", None) == dangerous_action
            and getattr(step, "requires_confirmation", False)
        )

    def _context_uuid(self, context: dict, key: str) -> Optional[uuid.UUID]:
        try:
            return uuid.UUID(str(context.get(key))) if context.get(key) else None
        except (TypeError, ValueError):
            return None

    async def send_email(self, step):
        if not self._gate_ok(step, "send_email"):
            return _outcome(
                False,
                "Email bhejne ke liye tumhari explicit haan nahi mili, "
                "isliye email bheja nahi gaya.",
            )
        context = self._context()
        draft_id = self._context_uuid(context, "email_draft_id")
        if draft_id is None:
            return _outcome(
                False,
                "Bhejne ke liye email draft taiyaar nahi hai. Pehle draft "
                "banao aur tool-context me email_draft_id do, phir haan "
                "ke baad ye step chalega.",
            )
        from fastapi import HTTPException

        try:
            result = self.integration_service.send_email_workflow(
                self.db,
                self.user,
                draft_id,
                idempotency_key=f"workflow:{self.run.id}:{step.step_id}",
            )
        except HTTPException as exc:
            detail = exc.detail
            message = (
                detail.get("message") if isinstance(detail, dict) else str(detail)
            )
            return _outcome(False, f"Email bheja nahi gaya: {message}"[:500])
        context["email_send"] = {
            "draft_id": str(draft_id),
            "sent": result["sent"],
            "status": result["status"],
            "provider": result["provider"],
            "provider_message_id": result["provider_message_id"],
            "error_code": result["error_code"],
        }
        self._save(context)
        if result["sent"]:
            return _outcome(
                True,
                "Email asal me bhej diya gaya "
                f"(provider {result['provider']}, message id "
                f"{result['provider_message_id']}).",
            )
        return _outcome(
            False,
            result["reason"]
            or "Email bheja nahi gaya; wajah record me hai.",
        )

    async def book_appointment(self, step):
        if not self._gate_ok(step, "book_appointment"):
            return _outcome(
                False,
                "Appointment book karne ke liye tumhari explicit haan "
                "nahi mili, isliye booking nahi hui.",
            )
        context = self._context()
        request_id = self._context_uuid(context, "appointment_request_id")
        if request_id is None:
            return _outcome(
                False,
                "Book karne ke liye appointment request taiyaar nahi hai. "
                "Pehle request banao aur tool-context me "
                "appointment_request_id do, phir haan ke baad ye step "
                "chalega.",
            )
        from fastapi import HTTPException

        try:
            result = self.integration_service.book_appointment_workflow(
                self.db,
                self.user,
                request_id,
                idempotency_key=f"workflow:{self.run.id}:{step.step_id}",
            )
        except HTTPException as exc:
            detail = exc.detail
            message = (
                detail.get("message") if isinstance(detail, dict) else str(detail)
            )
            return _outcome(
                False, f"Appointment book nahi hua: {message}"[:500]
            )
        context["appointment_booking"] = {
            "appointment_request_id": str(request_id),
            "booked": result["booked"],
            "status": result["status"],
            "provider": result["provider"],
            "confirmation_id": result["confirmation_id"],
            "slot_start": (
                result["slot_start"].isoformat()
                if result["slot_start"]
                else None
            ),
            "error_code": result["error_code"],
        }
        self._save(context)
        if result["booked"]:
            slot = (
                f" Slot: {result['slot_start'].isoformat()}."
                if result["slot_start"]
                else ""
            )
            return _outcome(
                True,
                "Appointment asal me book ho gaya "
                f"(confirmation {result['confirmation_id']}).{slot}",
            )
        detail = result["reason"] or "Appointment book nahi hua."
        if result.get("next_step"):
            detail = f"{detail} {result['next_step']}"
        return _outcome(False, detail)
