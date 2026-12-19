"""add walkin_category to jobs

Revision ID: 0012_walkin_category
Revises: 0011_job_source_post_url
Create Date: 2026-12-16 03:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_walkin_category"
down_revision: Union[str, None] = "0011_job_source_post_url"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("walkin_category", sa.String(length=80), nullable=True))
    op.create_index("ix_jobs_walkin_category", "jobs", ["walkin_category"])


def downgrade() -> None:
    op.drop_index("ix_jobs_walkin_category", table_name="jobs")
    op.drop_column("jobs", "walkin_category")
