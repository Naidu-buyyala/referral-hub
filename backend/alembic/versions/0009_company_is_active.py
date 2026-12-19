"""add is_active boolean to companies for 10k+ scale filtering

Revision ID: 0009_company_is_active
Revises: 0008_scale_indexes_content_hash
Create Date: 2026-12-16 01:48:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_company_is_active"
down_revision: Union[str, None] = "0008_scale_indexes_content_hash"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
    )
    op.create_index("ix_companies_is_active", "companies", ["is_active"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_companies_is_active", table_name="companies")
    op.drop_column("companies", "is_active")
