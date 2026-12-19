"""add review_status column on jobs for two-tier walk-in moderation

Revision ID: 0015_job_review_status
Revises: 0014_walkin_attendees
Create Date: 2026-12-16 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0015_job_review_status"
down_revision: Union[str, None] = "0014_walkin_attendees"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "review_status",
            sa.String(length=20),
            server_default="approved",
            nullable=False,
        ),
    )
    op.create_index("ix_jobs_review_status", "jobs", ["review_status"])
    op.execute(
        "UPDATE jobs SET review_status = 'pending_review' "
        "WHERE source_type = 'community_walkin_pending'"
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_review_status", table_name="jobs")
    op.drop_column("jobs", "review_status")
