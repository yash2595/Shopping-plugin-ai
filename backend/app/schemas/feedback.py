import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import Field, model_validator

from app.schemas.common import BaseSchema

BrainRoute = Literal[
    "shopping", "email", "doctor", "form", "reminder", "bill", "travel",
    "emergency", "general",
    # Parity route bhi asal route hain: buyer_guide par pasand/
    # feedback save hona chahiye tha, enum me na hone se wo gir
    # jata tha. Shortcut/scheduled bhi apni route hai.
    "shortcut", "scheduled", "buyer_guide",
]


class FeedbackCreate(BaseSchema):
    verdict: Literal["correct", "incorrect"]
    route: Optional[BrainRoute] = None
    user_message: Optional[str] = Field(default=None, max_length=2000)
    assistant_response: Optional[str] = Field(default=None, max_length=4000)
    correction: Optional[str] = Field(default=None, max_length=2000)
    reason: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def incorrect_needs_detail(self):
        # "Galat tha" ke saath kya galat tha ye bhi chahiye, warna eval
        # set me ye feedback kaam ka nahi rahega.
        if self.verdict == "incorrect" and not (
            (self.correction and self.correction.strip())
            or (self.reason and self.reason.strip())
        ):
            raise ValueError(
                "incorrect feedback me correction ya reason zaroor do"
            )
        return self


class FeedbackRead(BaseSchema):
    id: uuid.UUID
    verdict: Literal["correct", "incorrect"]
    route: Optional[BrainRoute] = None
    user_message: Optional[str] = None
    assistant_response: Optional[str] = None
    correction: Optional[str] = None
    reason: Optional[str] = None
    created_at: datetime
    pii_masked: List[str] = Field(default_factory=list)
    # Learning loop ka imaandaar hisaab: galat feedback ka correction
    # consent-wali memory me gaya ya nahi, aur kyun. Ye model training
    # nahi hai — agli baar wahi correction preference/context bankar
    # jawab/routing me istemal hota hai.
    learning_applied: bool = False
    learning_note: Optional[str] = None


class FeedbackEvalItem(BaseSchema):
    """Eval set ki ek line: input, jawab, aur sahi/galat ka label."""

    id: uuid.UUID
    verdict: Literal["correct", "incorrect"]
    route: Optional[BrainRoute] = None
    user_message: Optional[str] = None
    assistant_response: Optional[str] = None
    correction: Optional[str] = None
    reason: Optional[str] = None
    created_at: datetime


class FeedbackEvalExport(BaseSchema):
    format: Literal["saarthi-feedback-eval/v1"] = "saarthi-feedback-eval/v1"
    note: str = (
        "Ye sirf eval set ke liye export hai. Isse koi model train nahi hua hai."
    )
    # count = is page me kitne items; total = user ka kul feedback.
    # truncated=True matlab aur items bache hain (offset badha kar lo),
    # chup-chaap kata hua export kabhi poora nahi dikhaya jata.
    count: int
    total: int = 0
    truncated: bool = False
    items: List[FeedbackEvalItem]
