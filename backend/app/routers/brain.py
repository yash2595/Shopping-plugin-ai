"""Brain routing API: message do, white-box route + plan lo.
Emergency hamesha pehle, active flow ke bawjud, model ka intezaar
kiye bina. Asli model configured ho to wahi primary hai (admission/
cost-cap/timeout/retry ke saath); fail par labelled rules fallback.

Per-user rate limit yahin hai: ek minute me seema se zyada rapid
request par sahi 429 (Retry-After ke saath). Normal baat-cheet
kabhi nahi rukti, aur emergency message seema ke bawjud hamesha
jawab payega — madad ki baat rate limit ke peeche nahi rukegi.
History me chipka page text brain me jaane se pehle injection
screening se guzarta hai; shak wala item hata diya jata hai.
"""

import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.ai.brain_route import ModelBrainRouter
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models.user import User
from app.schemas.brain import RouteRequest, RouteResponse
from app.services.emergency_text import looks_like_emergency
from app.services.page_screening import clean_history

router = APIRouter(prefix="/v1/brain", tags=["brain"])

# In-process sliding window (ek web process; kai worker hon to har
# ek apna counter rakhega — edge limiter phir bhi salah hai).
_hits: dict[uuid.UUID, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_WINDOW_SECONDS = 60.0


def _check_rate_limit(user_id: uuid.UUID, limit: int) -> None:
    now = time.monotonic()
    with _hits_lock:
        bucket = _hits[user_id]
        while bucket and bucket[0] <= now - _WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(
                1, int(bucket[0] + _WINDOW_SECONDS - now) + 1
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "rate_limited",
                    "message": (
                        "Bahut tez request aa rahi hain. "
                        "Thodi der ruk kar dobara bolo."
                    ),
                },
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)
        # Purane user ke khaali bucket saaf rakho taaki map na phoole.
        if len(_hits) > 10000:
            for key in [k for k, v in _hits.items() if not v]:
                del _hits[key]


def get_model_brain_router() -> ModelBrainRouter:
    return ModelBrainRouter(get_settings())


@router.post("/route", response_model=RouteResponse)
async def route_message(
    payload: RouteRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    brain_router: ModelBrainRouter = Depends(get_model_brain_router),
):
    """Suna/samjha/route/kyun/plan: message kis skill ko jayega ye batao.
    Koi action execute nahi hota, sirf route aur plan proposal banta
    hai; khatarnak step confirmation ke bina aage nahi badhta. Caller
    ki consent-wali yaad (sirf apni) model ko context bankar ja sakti
    hai; consent band/emergency par context khaali rehta hai aur jawab
    ke memory_used/memory_count wahi imaandaari se batate hain."""
    if not looks_like_emergency(payload.message):
        _check_rate_limit(
            current_user.id, get_settings().BRAIN_RATE_LIMIT_PER_MINUTE
        )
    history, _dropped = clean_history(payload.history)
    return await brain_router.route(
        payload.message,
        payload.active_flow,
        user_id=current_user.id,
        user=current_user,
        db=db,
        cloud_opt_in=request.headers.get("X-Shopping-Cloud-Opt-In") == "true",
        history=tuple(history),
    )
