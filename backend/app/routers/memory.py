"""Lambi yaad (memory) API. Consent bina write reject, sab owner-scoped.

Context endpoint jawab/routing ke liye hai: relevant yaadein taiyaar
context_text ke saath. Summarize endpoint baaton se extractive summary
khud banakar store karta hai (model summary ka daava nahi).
"""

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_memory_service
from app.models.user import User
from app.schemas.memory import (
    ConsentRead,
    ConsentUpdate,
    MemoryContextRead,
    MemoryGreetingRead,
    MemoryCreate,
    MemoryKind,
    MemoryRead,
    MemoryUpdate,
    SummarizeRead,
    SummarizeRequest,
)
from app.services.memory_service import MemoryService

router = APIRouter(prefix="/v1/memory", tags=["memory"])


def _read(memory, pii_masked=None, replaced_keys=None) -> MemoryRead:
    return MemoryRead(
        id=memory.id,
        kind=memory.kind,
        key=memory.key,
        value=memory.value,
        source=memory.source,
        created_at=memory.created_at,
        updated_at=memory.updated_at,
        expires_at=memory.expires_at,
        last_used_at=memory.last_used_at,
        pii_masked=pii_masked or [],
        replaced_keys=replaced_keys or [],
    )


@router.get("/consent", response_model=ConsentRead)
def get_consent(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Memory consent ki haal: default OFF hai."""
    return service.get_consent(db, current_user)


@router.post("/consent", response_model=ConsentRead)
def set_consent(
    payload: ConsentUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Explicit consent do ya wapas lo. Band karte waqt delete_existing
    true ho to purani yaadein bhi mit jayengi. Band consent par yaadein
    context me istemal bhi nahi hongi."""
    return service.set_consent(
        db,
        current_user,
        memory_enabled=payload.memory_enabled,
        delete_existing=payload.delete_existing,
    )


@router.get("/context", response_model=MemoryContextRead)
def memory_context(
    q: str = Query(default="", max_length=500),
    limit: int = Query(default=8, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Jawab/routing ke liye relevant yaadein + taiyaar context_text.
    Consent band ho ya sawal emergency ka ho to context khaali milega,
    wajah ke saath. Expired yaadein kabhi nahi aati."""
    return service.build_context(db, current_user, query=q, limit=limit)


@router.get("/greeting", response_model=MemoryGreetingRead)
def memory_greeting(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Dusri baar pehchan wala greeting — sirf asal yaad se, consent
    band ho to aam greeting, jhoothi yaad kabhi nahi."""
    return service.greeting(db, current_user)


@router.post("/summarize", response_model=SummarizeRead)
def summarize_conversation(
    payload: SummarizeRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Baaton se summary khud banakar store karo (consent zaroori).
    Summary local extractive hai. Emergency wali baat store nahi hoti."""
    result = service.summarize_conversation(db, current_user, payload)
    response.status_code = (
        status.HTTP_201_CREATED if result["created"] else status.HTTP_200_OK
    )
    return SummarizeRead(
        memory=_read(
            result["memory"], result["pii_masked"], result["replaced_keys"]
        ),
        created=result["created"],
        messages_considered=result["messages_considered"],
        statements_kept=result["statements_kept"],
    )


@router.get("", response_model=List[MemoryRead])
def list_memories(
    kind: Optional[MemoryKind] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Apni saari yaadein dekho (sirf apni, dusre ki kabhi nahi).
    Expired yaadein nahi dikhti, mit jati hain."""
    return [_read(m) for m in service.list_memories(db, current_user, kind=kind)]


@router.post("", response_model=MemoryRead)
def create_memory(
    payload: MemoryCreate,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Yaad store karo. Consent na ho to 403. Wahi kind+key dobara aaye
    to purani yaad update ho jayegi (200), nayi bane to 201. Pasand ke
    alias key ki purani yaad badal jayegi (replaced_keys me dikhegi)."""
    memory, created, masked, replaced = service.upsert_memory(
        db, current_user, payload
    )
    response.status_code = (
        status.HTTP_201_CREATED if created else status.HTTP_200_OK
    )
    return _read(memory, masked, replaced)


@router.get("/{memory_id}", response_model=MemoryRead)
def get_memory(
    memory_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    memory = service.get_memory(db, current_user, memory_id)
    if memory is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found"
        )
    return _read(memory)


@router.patch("/{memory_id}", response_model=MemoryRead)
def update_memory(
    memory_id: uuid.UUID,
    payload: MemoryUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    result = service.update_memory(db, current_user, memory_id, payload)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found"
        )
    memory, masked, replaced = result
    return _read(memory, masked, replaced)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_memories(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    """Apni saari yaadein mita do."""
    service.delete_all_memories(db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    memory_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: MemoryService = Depends(get_memory_service),
):
    if not service.delete_memory(db, current_user, memory_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
