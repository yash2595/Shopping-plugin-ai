import uuid
from datetime import datetime
from typing import Any, Dict, Literal, Optional

from app.schemas.common import BaseSchema


class NotificationRead(BaseSchema):
    """Ek notification: price alert, reminder ya bill-due.

    Price alert par ``alert_id``/``arm_count`` bhare hain; reminder/
    bill par ``kind`` + ``source_id`` + ``title``/``body`` aata hai
    aur alert wale field imaandaari se null hain.
    """

    id: uuid.UUID
    alert_id: Optional[uuid.UUID] = None
    user_id: uuid.UUID
    arm_count: Optional[int] = None
    kind: Literal[
        "price_alert", "reminder", "bill_due", "scheduled_task"
    ] = "price_alert"
    title: Optional[str] = None
    body: Optional[str] = None
    source_id: Optional[uuid.UUID] = None
    channel: str
    status: str
    payload: Dict[str, Any]
    created_at: datetime
    delivered_at: Optional[datetime] = None
