"""Feedback route me travel: brain ka yatra route bhi feedback me aaye.

Calendar round (g4a5b6c7d8e9) ki tarah sirf ck_feedback_route check
constraint badalta hai — brain route ab travel bhi ho sakta hai, isliye
us route ka sahi/galat feedback bhi store hona chahiye. Koi table/
column nahi badalta.

Downgrade: travel route wale feedback rows ka route NULL ho jata hai
(feedback bacha rehta hai), phir purana constraint wapas lagta hai.

Revision ID: i6c7d8e9f1a2
Revises: h5b6c7d8e9f1
"""

from typing import Sequence, Union

from alembic import op

revision: str = "i6c7d8e9f1a2"
down_revision: Union[str, Sequence[str], None] = "h5b6c7d8e9f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        "route IS NULL OR route IN ('shopping', 'email', 'doctor', "
        "'reminder', 'bill', 'travel', 'emergency', 'general')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE feedback SET route = NULL WHERE route = 'travel'"
    )
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        "route IS NULL OR route IN ('shopping', 'email', 'doctor', "
        "'reminder', 'bill', 'emergency', 'general')",
    )
