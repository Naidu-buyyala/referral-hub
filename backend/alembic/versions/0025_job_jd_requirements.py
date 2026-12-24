"""Add jd_requirements JSONB column to jobs for cached structured JD parsing.

Revision ID: 0025_job_jd_requirements
Revises: 0024_job_resume_template_id
Create Date: 2026-12-22 18:02:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025_job_jd_requirements"
down_revision: Union[str, None] = "0024_job_resume_template_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("jd_requirements", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("jobs", "jd_requirements")
