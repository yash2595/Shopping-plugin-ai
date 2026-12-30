"""Brain routing API: message do, white-box route + plan lo.
Emergency hamesha pehle, active flow ke bawjud, model ka intezaar
kiye bina. Asli model configured ho to wahi primary hai (admission/
cost-cap/timeout/retry ke saath); fail par labelled rules fallback."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.ai.brain_route import ModelBrainRouter
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models.user import User
from app.schemas.brain import RouteRequest, RouteResponse

router = APIRouter(prefix="/v1/brain", tags=["brain"])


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
    return await brain_router.route(
        payload.message,
        payload.active_flow,
        user_id=current_user.id,
        user=current_user,
        db=db,
        cloud_opt_in=request.headers.get("X-Shopping-Cloud-Opt-In") == "true",
        history=tuple(payload.history),
    )
