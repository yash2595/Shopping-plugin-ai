"""Workflow runs repo: har query owner-scoped, update CAS version ke saath."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowRun


class WorkflowRepository:
    def create(self, db: Session, run: WorkflowRun) -> WorkflowRun:
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    def get_owned(
        self, db: Session, user_id: uuid.UUID, run_id: uuid.UUID
    ) -> WorkflowRun | None:
        """Dusre user ka workflow kabhi nahi: owner mismatch = None (404)."""
        return db.execute(
            select(WorkflowRun).where(
                WorkflowRun.id == run_id, WorkflowRun.user_id == user_id
            )
        ).scalar_one_or_none()

    def list_owned(
        self, db: Session, user_id: uuid.UUID, *, limit: int = 50
    ) -> list[WorkflowRun]:
        return list(
            db.execute(
                select(WorkflowRun)
                .where(WorkflowRun.user_id == user_id)
                .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
                .limit(max(1, min(limit, 500)))
            ).scalars()
        )

    def list_state_json(
        self, db: Session, user_id: uuid.UUID, *, limit: int = 500
    ) -> list[str]:
        """Metrics ke liye sirf state_json column (poori ORM row nahi),
        sabse naye bounded sample me."""
        return list(
            db.execute(
                select(WorkflowRun.state_json)
                .where(WorkflowRun.user_id == user_id)
                .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
                .limit(max(1, min(limit, 500)))
            ).scalars()
        )

    def save_state(
        self,
        db: Session,
        run: WorkflowRun,
        *,
        status: str,
        pause_code: str | None,
        version: int,
        state_json: str,
    ) -> bool:
        """Compare-and-swap: sirf tab likho jab DB version purane se chhota
        ho (checkpoint aage badha hai). Purana/stale checkpoint kabhi
        naye ko overwrite nahi karta."""
        result = db.execute(
            update(WorkflowRun)
            .where(
                WorkflowRun.id == run.id,
                WorkflowRun.user_id == run.user_id,
                WorkflowRun.version < version,
            )
            .values(
                status=status,
                pause_code=pause_code,
                version=version,
                state_json=state_json,
                updated_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
        if result.rowcount:
            db.refresh(run)
            return True
        return False

    def status_counts(self, db: Session, user_id: uuid.UUID) -> dict[str, int]:
        rows = db.execute(
            select(WorkflowRun.status, func.count())
            .where(WorkflowRun.user_id == user_id)
            .group_by(WorkflowRun.status)
        ).all()
        return {status: count for status, count in rows}

    def stuck_counts(self, db: Session, user_id: uuid.UUID) -> dict[str, int]:
        rows = db.execute(
            select(WorkflowRun.status, WorkflowRun.pause_code, func.count())
            .where(
                WorkflowRun.user_id == user_id,
                WorkflowRun.status.in_(
                    (
                        "waiting_confirmation",
                        "waiting_external",
                        "paused",
                        "running",
                    )
                ),
            )
            .group_by(WorkflowRun.status, WorkflowRun.pause_code)
        ).all()
        counts: dict[str, int] = {}
        for status, code, count in rows:
            key = code or status
            counts[key] = counts.get(key, 0) + count
        return counts
