"""Sync existing notice_period and subscriptions.auto_renew columns."""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0027_notice_and_auto_renew"
down_revision: Union[str, Sequence[str], None] = "0026_user_role_column"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cp_cols = {c["name"] for c in insp.get_columns("candidate_profiles")}
    if "notice_period" not in cp_cols:
        op.add_column(
            "candidate_profiles",
            sa.Column("notice_period", sa.String(length=20), server_default="30_days", nullable=False),
        )
    sub_cols = {c["name"] for c in insp.get_columns("subscriptions")}
    if "auto_renew" not in sub_cols:
        op.add_column(
            "subscriptions",
            sa.Column("auto_renew", sa.Boolean(), server_default="false", nullable=False),
        )


def downgrade() -> None:
    op.drop_column("subscriptions", "auto_renew")
    op.drop_column("candidate_profiles", "notice_period")
