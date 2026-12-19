"""add source_type and submitted_by_user_id to jobs

Revision ID: 0005_custom_job_submissions
Revises: 0004_phase5_proofs_payouts
Create Date: 2026-12-15 19:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_custom_job_submissions"
down_revision: Union[str, None] = "0004_phase5_proofs_payouts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "source_type",
            sa.String(length=32),
            server_default="synced_portal",
            nullable=False,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_jobs_source_type", "jobs", ["source_type"], unique=False)
    op.create_index(
        "ix_jobs_submitted_by_user_id", "jobs", ["submitted_by_user_id"], unique=False
    )
    op.create_foreign_key(
        "fk_jobs_submitted_by_user_id",
        "jobs",
        "users",
        ["submitted_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_jobs_submitted_by_user_id", "jobs", type_="foreignkey")
    op.drop_index("ix_jobs_submitted_by_user_id", table_name="jobs")
    op.drop_index("ix_jobs_source_type", table_name="jobs")
    op.drop_column("jobs", "submitted_by_user_id")
    op.drop_column("jobs", "source_type")
