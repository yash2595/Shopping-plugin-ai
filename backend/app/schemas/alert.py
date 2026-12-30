import decimal
import uuid
from datetime import datetime
from typing import Optional
from pydantic import Field
from app.schemas.common import BaseSchema


class AlertCreate(BaseSchema):
    listing_id: uuid.UUID
    target_price: decimal.Decimal = Field(..., max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False)


class AlertUpdate(BaseSchema):
    version: int = Field(..., ge=1, le=9223372036854775807)
    target_price: Optional[decimal.Decimal] = Field(None, max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False)
    status: Optional[str] = Field(None, pattern="^(cancelled)$")


class AlertRead(BaseSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    listing_id: uuid.UUID
    target_price: decimal.Decimal
    status: str
    arm_count: int
    triggered_at: Optional[datetime] = None
    triggered_price: Optional[decimal.Decimal] = None
    version: int
    created_at: datetime
    updated_at: datetime


PriceAlertRead = AlertRead
