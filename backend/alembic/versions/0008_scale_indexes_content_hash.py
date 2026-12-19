"""scale indexes and content_hash on jobs

Revision ID: 0008_scale_indexes_content_hash
Revises: 0007_central_job_normalization
Create Date: 2026-12-16 01:22:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_scale_indexes_content_hash"
down_revision: Union[str, None] = "0007_central_job_normalization"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_jobs_active_posted_at",
        "jobs",
        ["is_active", sa.text("posted_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_jobs_company_active",
        "jobs",
        ["company_id", "is_active"],
        unique=False,
    )
    op.create_index(
        "ix_jobs_active_exp_min",
        "jobs",
        ["is_active", "experience_min_years"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_active_exp_min", table_name="jobs")
    op.drop_index("ix_jobs_company_active", table_name="jobs")
    op.drop_index("ix_jobs_active_posted_at", table_name="jobs")
    op.drop_column("jobs", "content_hash")
