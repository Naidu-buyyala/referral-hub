"""add last_sync_status and last_sync_message to companies

Revision ID: 0020_company_sync_diagnostics
Revises: 0019_company_ats_config
Create Date: 2026-12-19 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0020_company_sync_diagnostics"
down_revision: Union[str, None] = "0019_company_ats_config"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("last_sync_status", sa.String(length=30), nullable=True),
    )
    op.add_column(
        "companies",
        sa.Column("last_sync_message", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("companies", "last_sync_message")
    op.drop_column("companies", "last_sync_status")
