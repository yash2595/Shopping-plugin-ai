"""Feedback route me form/shortcut/scheduled/buyer_guide.

Brain route ab shortcut, scheduled aur buyer_guide bhi ho sakta
hai, aur form pehle se tha par DB constraint me nahi tha — un
route ka sahi/galat feedback (buyer guide ki pasand samet) store
hote waqt constraint par gir jata tha. Sirf ck_feedback_route
check constraint badalta hai, koi table/column nahi.

Downgrade: naye route wale feedback rows ka route NULL ho jata
hai (feedback bacha rehta hai), phir purana constraint wapas
lagta hai.

Revision ID: m0a1b2c3d4e5
Revises: l9f0a1b2c3d4
"""

from typing import Sequence, Union

from alembic import op

revision: str = "m0a1b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "l9f0a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_ROUTES = (
    "'shopping', 'email', 'doctor', 'form', 'reminder', 'bill', "
    "'travel', 'emergency', 'general', 'shortcut', 'scheduled', "
    "'buyer_guide'"
)
_OLD_ROUTES = (
    "'shopping', 'email', 'doctor', 'reminder', 'bill', "
    "'travel', 'emergency', 'general'"
)


def upgrade() -> None:
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        f"route IS NULL OR route IN ({_NEW_ROUTES})",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE feedback SET route = NULL WHERE route IN "
        "('form', 'shortcut', 'scheduled', 'buyer_guide')"
    )
    op.drop_constraint("ck_feedback_route", "feedback", type_="check")
    op.create_check_constraint(
        "ck_feedback_route",
        "feedback",
        f"route IS NULL OR route IN ({_OLD_ROUTES})",
    )
