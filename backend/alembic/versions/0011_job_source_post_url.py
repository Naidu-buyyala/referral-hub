"""add source_post_url to jobs for LinkedIn / recruiter walk-in announcements

Revision ID: 0011_job_source_post_url
Revises: 0010_walkin_interviews
Create Date: 2026-12-16 03:02:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_job_source_post_url"
down_revision: Union[str, None] = "0010_walkin_interviews"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("source_post_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "source_post_url")
