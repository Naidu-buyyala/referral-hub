"""add per-request resume snapshot columns to referral_requests

Revision ID: 0018_referral_request_resume
Revises: 0017_company_insights
Create Date: 2026-12-19 04:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0018_referral_request_resume"
down_revision: Union[str, None] = "0017_company_insights"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "referral_requests",
        sa.Column("resume_file_path", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "referral_requests",
        sa.Column("resume_extracted_text", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("referral_requests", "resume_extracted_text")
    op.drop_column("referral_requests", "resume_file_path")
