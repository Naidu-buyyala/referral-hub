"""Add template_id column to job_resumes for Classic/Modern/Executive ATS PDF templates.

Revision ID: 0024_job_resume_template_id
Revises: 0023_pro_tiers_tailor_growth
Create Date: 2026-12-22 03:20:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0024_job_resume_template_id"
down_revision: Union[str, None] = "0023_pro_tiers_tailor_growth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_resumes",
        sa.Column("template_id", sa.String(length=20), nullable=False, server_default="classic"),
    )


def downgrade() -> None:
    op.drop_column("job_resumes", "template_id")
