"""central job normalization description and seniority_level

Revision ID: 0007_central_job_normalization
Revises: 0006_multi_gateway_apple_wallet
Create Date: 2026-12-16 01:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_central_job_normalization"
down_revision: Union[str, None] = "0006_multi_gateway_apple_wallet"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("seniority_level", sa.String(length=32), nullable=True))
    op.create_index("ix_jobs_seniority_level", "jobs", ["seniority_level"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_jobs_seniority_level", table_name="jobs")
    op.drop_column("jobs", "seniority_level")
    op.drop_column("jobs", "description")
