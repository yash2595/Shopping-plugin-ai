"""Workflow tool-flow repo: context + pending actions, har query
owner-scoped (dusre user ka data har raaste par None/404)."""

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowPendingAction, WorkflowToolContext

MAX_CONTEXT_BYTES = 262_144


def _advisory_lock(db: Session, key: str) -> None:
    """Transaction-scoped lock: concurrent run/report ek hi step par
    duplicate pending/context row nahi bana sakte. Commit/rollback par
    lock khud chhootta hai. (Partial unique index migration me aaye to
    ye aur pakka hoga; tab tak lock hi raksha hai.)"""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


class WorkflowToolRepository:
    # ---- context -------------------------------------------------------
    def get_context(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID
    ) -> WorkflowToolContext | None:
        return db.execute(
            select(WorkflowToolContext).where(
                WorkflowToolContext.workflow_run_id == run_id,
                WorkflowToolContext.user_id == user_id,
            )
        ).scalar_one_or_none()

    def load_context_dict(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID
    ) -> dict:
        row = self.get_context(db, user_id, run_id)
        if row is None:
            return {}
        try:
            data = json.loads(row.context_json or "{}")
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save_context_dict(
        self,
        db: Session,
        user_id: uuid.UUID,
        run_id: uuid.UUID,
        context: dict,
    ) -> WorkflowToolContext:
        payload = json.dumps(context, ensure_ascii=False, default=str)
        if len(payload.encode("utf-8")) > MAX_CONTEXT_BYTES:
            raise ValueError("TOOL_CONTEXT_TOO_LARGE")
        _advisory_lock(db, f"tool-context:{run_id}")
        row = self.get_context(db, user_id, run_id)
        if row is None:
            row = WorkflowToolContext(
                workflow_run_id=run_id,
                user_id=user_id,
                context_json=payload,
            )
            db.add(row)
        else:
            row.context_json = payload
            row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return row

    # ---- pending actions ----------------------------------------------
    def create_pending(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        run_id: uuid.UUID,
        step_id: str,
        tool: str,
        command: dict,
        expires_at: datetime,
    ) -> WorkflowPendingAction:
        """Ek step ka ek hi pending command: dobara run par purana pending
        hi wapas (duplicate browser action kabhi nahi banta). Purana
        command expire ho chuka ho to use expired mark karke naya banta
        hai — mara hua command kabhi wapas nahi diya jata."""
        _advisory_lock(db, f"pending:{run_id}:{step_id}")
        existing = self.pending_for_step(db, user_id, run_id, step_id)
        if existing is not None:
            expires = existing.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires >= datetime.now(timezone.utc):
                return existing
            self.finish_pending(
                db,
                existing,
                status="expired",
                result=None,
                detail="Command ki samay-seema khatm ho gayi; step dobara chalao.",
            )
            # finish_pending commit karta hai, lock chhoot gaya:
            # dobara lock + recheck, warna do concurrent creator
            # dono naya pending bana denge.
            _advisory_lock(db, f"pending:{run_id}:{step_id}")
            existing = self.pending_for_step(db, user_id, run_id, step_id)
            if existing is not None:
                return existing
        # Polling order pakka: ek run ke commands ka created_at hamesha
        # badhta hua, taaki ek hi pal bane open/scroll/capture bhi sahi
        # kram me milein (timestamp tie par order andhere me na rahe).
        created_at = datetime.now(timezone.utc)
        latest = db.scalar(
            select(func.max(WorkflowPendingAction.created_at)).where(
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
            )
        )
        if latest is not None:
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=timezone.utc)
            if created_at <= latest:
                created_at = latest + timedelta(microseconds=1)
        row = WorkflowPendingAction(
            workflow_run_id=run_id,
            user_id=user_id,
            step_id=step_id,
            tool=tool,
            status="pending",
            command_json=json.dumps(command, ensure_ascii=False, default=str),
            expires_at=expires_at,
            created_at=created_at,
            updated_at=created_at,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    def pending_for_step(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID, step_id: str
    ) -> WorkflowPendingAction | None:
        return db.execute(
            select(WorkflowPendingAction)
            .where(
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
                WorkflowPendingAction.step_id == step_id,
                WorkflowPendingAction.status == "pending",
            )
            .order_by(WorkflowPendingAction.created_at.desc())
        ).scalars().first()

    def latest_for_step(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID, step_id: str
    ) -> WorkflowPendingAction | None:
        return db.execute(
            select(WorkflowPendingAction)
            .where(
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
                WorkflowPendingAction.step_id == step_id,
            )
            .order_by(WorkflowPendingAction.created_at.desc())
        ).scalars().first()

    def get_pending_owned(
        self,
        db: Session,
        user_id: uuid.UUID,
        run_id: uuid.UUID,
        action_id: uuid.UUID,
    ) -> WorkflowPendingAction | None:
        return db.execute(
            select(WorkflowPendingAction).where(
                WorkflowPendingAction.id == action_id,
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
            )
        ).scalar_one_or_none()

    def list_pending(
        self,
        db: Session,
        user_id: uuid.UUID,
        run_id: uuid.UUID,
        *,
        only_pending: bool = False,
        limit: int = 50,
    ) -> list[WorkflowPendingAction]:
        stmt = select(WorkflowPendingAction).where(
            WorkflowPendingAction.workflow_run_id == run_id,
            WorkflowPendingAction.user_id == user_id,
        )
        if only_pending:
            stmt = stmt.where(WorkflowPendingAction.status == "pending")
        # Polling order = banne ka order (open -> scroll -> capture):
        # frontend pehla command pehle chalaye, ulta kabhi nahi. Limit
        # par sabse purana command pehle mile, bhooka kabhi na rahe.
        return list(
            db.execute(
                stmt.order_by(
                    WorkflowPendingAction.created_at.asc(),
                    WorkflowPendingAction.id.asc(),
                ).limit(max(1, min(limit, 200)))
            ).scalars()
        )

    def expire_stale_for_run(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID
    ) -> int:
        """Samay-seema paar pending commands ek hi update me expired:
        polling par 50 ki limit ke peeche purane mare command chhupte
        nahi, aur har poll par row-by-row commit bhi nahi hota."""
        now = datetime.now(timezone.utc)
        outcome = db.execute(
            update(WorkflowPendingAction)
            .where(
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
                WorkflowPendingAction.status == "pending",
                WorkflowPendingAction.expires_at < now,
            )
            .values(
                status="expired",
                detail="Command ki samay-seema khatm ho gayi; step dobara chalao.",
                updated_at=now,
            )
        )
        db.commit()
        return outcome.rowcount or 0

    def expired_for_run(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID, *, limit: int = 50
    ) -> list[WorkflowPendingAction]:
        """Expire ho chuke commands (chahe list-read ne expire kiye hon
        ya maintenance job ne) taaki waiting_external step ko imaandaar
        failed kiya ja sake."""
        return list(
            db.execute(
                select(WorkflowPendingAction)
                .where(
                    WorkflowPendingAction.workflow_run_id == run_id,
                    WorkflowPendingAction.user_id == user_id,
                    WorkflowPendingAction.status == "expired",
                )
                .order_by(WorkflowPendingAction.created_at.asc())
                .limit(max(1, min(limit, 200)))
            ).scalars()
        )

    def finish_pending(
        self,
        db: Session,
        row: WorkflowPendingAction,
        *,
        status: str,
        result: dict | None,
        detail: str | None,
    ) -> bool:
        """CAS: sirf pending row hi reported/failed/expired ho sakti hai;
        dobara report purane result ko kabhi overwrite nahi karta."""
        now = datetime.now(timezone.utc)
        outcome = db.execute(
            update(WorkflowPendingAction)
            .where(
                WorkflowPendingAction.id == row.id,
                WorkflowPendingAction.user_id == row.user_id,
                WorkflowPendingAction.status == "pending",
            )
            .values(
                status=status,
                result_json=(
                    json.dumps(result, ensure_ascii=False, default=str)
                    if result is not None
                    else None
                ),
                detail=(detail or "")[:500] or None,
                reported_at=now if status in {"reported", "failed"} else None,
                updated_at=now,
            )
        )
        db.commit()
        if outcome.rowcount:
            db.refresh(row)
            return True
        return False

    def cancel_pending_for_run(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID
    ) -> int:
        outcome = db.execute(
            update(WorkflowPendingAction)
            .where(
                WorkflowPendingAction.workflow_run_id == run_id,
                WorkflowPendingAction.user_id == user_id,
                WorkflowPendingAction.status == "pending",
            )
            .values(status="cancelled", updated_at=datetime.now(timezone.utc))
        )
        db.commit()
        return outcome.rowcount or 0
