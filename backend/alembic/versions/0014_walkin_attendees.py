"""add walkin_attendees table for walk-in drive attendance counter

Revision ID: 0014_walkin_attendees
Revises: 0013_endorsement_and_waitlist
Create Date: 2026-12-16 13:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0014_walkin_attendees"
down_revision: Union[str, None] = "0013_endorsement_and_waitlist"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "walkin_attendees",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "job_id", name="uq_walkin_attendee_user_job"),
    )
    op.create_index("ix_walkin_attendees_user_id", "walkin_attendees", ["user_id"])
    op.create_index("ix_walkin_attendees_job_id", "walkin_attendees", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_walkin_attendees_job_id", table_name="walkin_attendees")
    op.drop_index("ix_walkin_attendees_user_id", table_name="walkin_attendees")
    op.drop_table("walkin_attendees")
