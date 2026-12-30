"""Workflow waiting_external status: browser-action command bante hi
step done nahi, frontend report ka intezaar hai.

Revision ID: a2b3c4d5e6f8
Revises: a1b2c3d4e5f7

Upgrade purane data par surakshit hai: maujooda statuses naye set ka
subset hain, sirf check constraint badalta hai. Downgrade par
waiting_external rows pehle paused (workflow) / pending (step) me
badli jati hain taaki purana constraint aur purana code dono chalein;
pending-action command row waisa hi rehta hai, purana code dobara run
par wahi command wapas dega, duplicate action nahi banega.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a2b3c4d5e6f8"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = (
    "status IN ('pending','running','waiting_confirmation','paused',"
    "'done','failed','cancelled')"
)
_NEW = (
    "status IN ('pending','running','waiting_confirmation',"
    "'waiting_external','paused','done','failed','cancelled')"
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_workflow_runs_status", "workflow_runs", type_="check"
    )
    op.create_check_constraint(
        "ck_workflow_runs_status", "workflow_runs", _NEW
    )


def downgrade() -> None:
    bind = op.get_bind()
    # state_json ke andar workflow/step/record statuses bhi purane set
    # me lao, warna purana code checkpoint load hi nahi kar payega.
    bind.execute(
        sa.text(
            """
            UPDATE workflow_runs
            SET state_json = (
                SELECT jsonb_set(
                    jsonb_set(
                        jsonb_set(
                            state_json::jsonb,
                            '{status}',
                            CASE
                                WHEN state_json::jsonb->>'status'
                                     = 'waiting_external'
                                THEN '"paused"'::jsonb
                                ELSE state_json::jsonb->'status'
                            END
                        ),
                        '{steps}',
                        COALESCE(
                            (
                                SELECT jsonb_agg(
                                    CASE
                                        WHEN elem->>'status'
                                             = 'waiting_external'
                                        THEN jsonb_set(
                                            elem, '{status}',
                                            '"pending"'::jsonb
                                        )
                                        ELSE elem
                                    END
                                    ORDER BY ord
                                )
                                FROM jsonb_array_elements(
                                    state_json::jsonb->'steps'
                                ) WITH ORDINALITY AS t(elem, ord)
                            ),
                            '[]'::jsonb
                        )
                    ),
                    '{records}',
                    COALESCE(
                        (
                            SELECT jsonb_agg(
                                CASE
                                    WHEN elem->>'status'
                                         = 'waiting_external'
                                    THEN jsonb_set(
                                        elem, '{status}',
                                        '"running"'::jsonb
                                    )
                                    ELSE elem
                                END
                                ORDER BY ord
                            )
                            FROM jsonb_array_elements(
                                COALESCE(
                                    state_json::jsonb->'records',
                                    '[]'::jsonb
                                )
                            ) WITH ORDINALITY AS t(elem, ord)
                        ),
                        '[]'::jsonb
                    )
                )::text
            )
            WHERE state_json LIKE '%waiting_external%'
            """
        )
    )
    bind.execute(
        sa.text(
            "UPDATE workflow_runs "
            "SET status = 'paused', pause_code = 'FRONTEND_REPORT_WAIT' "
            "WHERE status = 'waiting_external'"
        )
    )
    op.drop_constraint(
        "ck_workflow_runs_status", "workflow_runs", type_="check"
    )
    op.create_check_constraint(
        "ck_workflow_runs_status", "workflow_runs", _OLD
    )
