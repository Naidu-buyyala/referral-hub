"""add ats_type and ats_slug columns to companies

Revision ID: 0019_company_ats_config
Revises: 0018_referral_request_resume
Create Date: 2026-12-19 04:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0019_company_ats_config"
down_revision: Union[str, None] = "0018_referral_request_resume"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("ats_type", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "companies",
        sa.Column("ats_slug", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("companies", "ats_slug")
    op.drop_column("companies", "ats_type")
