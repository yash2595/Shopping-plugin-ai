import uuid
from datetime import datetime
from typing import Dict, List, Literal, Optional

from app.schemas.common import BaseSchema

ConsentType = Literal["memory", "cloud_processing", "page_capture"]

# Account delete ki explicit pushti. Galat shabd, khaali body ya extra
# field (jaise kisi aur ka user_id) — sab 422, kuch nahi mit ta.
ACCOUNT_DELETE_CONFIRMATION = "DELETE_MY_ACCOUNT"


class DeleteAccountRequest(BaseSchema):
    confirmation: Literal["DELETE_MY_ACCOUNT"]


class AccountDeletionRead(BaseSchema):
    deleted: Literal[True] = True
    deleted_counts: Dict[str, int]
    # Saaf seema: bahari identity provider (OIDC) ka account hum nahi
    # mita sakte; sirf Vaani ke andar ki identity row mit ti hai.
    external_identity_provider_account_deleted: Literal[False] = False
    notice: str


class ConsentEventRead(BaseSchema):
    id: uuid.UUID
    consent_type: ConsentType
    action: Literal["granted", "revoked"]
    previous_enabled: bool
    new_enabled: bool
    delete_existing: bool
    deleted_count: Optional[int] = None
    source: str
    policy_version: Optional[str] = None
    created_at: datetime


class ConsentEventPage(BaseSchema):
    items: List[ConsentEventRead]
    total: int
    limit: int
    offset: int
    has_more: bool
