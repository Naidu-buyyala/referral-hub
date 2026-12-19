"""add walk-in interview fields and composite index to jobs

Revision ID: 0010_walkin_interviews
Revises: 0009_company_is_active
Create Date: 2026-12-16 02:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0010_walkin_interviews"
down_revision: Union[str, None] = "0009_company_is_active"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("is_walkin", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column("jobs", sa.Column("walkin_date", sa.Date(), nullable=True))
    op.add_column("jobs", sa.Column("walkin_time_slot", sa.String(length=120), nullable=True))
    op.add_column("jobs", sa.Column("walkin_venue", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("walkin_city", sa.String(length=100), nullable=True))
    op.add_column(
        "jobs",
        sa.Column(
            "walkin_documents_required",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column("jobs", sa.Column("walkin_poc_details", sa.String(length=255), nullable=True))

    op.create_index("ix_jobs_is_walkin", "jobs", ["is_walkin"], unique=False)
    op.create_index("ix_jobs_walkin_date", "jobs", ["walkin_date"], unique=False)
    op.create_index("ix_jobs_walkin_city", "jobs", ["walkin_city"], unique=False)
    op.create_index(
        "ix_jobs_active_walkin_date",
        "jobs",
        ["is_active", "is_walkin", "walkin_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_active_walkin_date", table_name="jobs")
    op.drop_index("ix_jobs_walkin_city", table_name="jobs")
    op.drop_index("ix_jobs_walkin_date", table_name="jobs")
    op.drop_index("ix_jobs_is_walkin", table_name="jobs")

    op.drop_column("jobs", "walkin_poc_details")
    op.drop_column("jobs", "walkin_documents_required")
    op.drop_column("jobs", "walkin_city")
    op.drop_column("jobs", "walkin_venue")
    op.drop_column("jobs", "walkin_time_slot")
    op.drop_column("jobs", "walkin_date")
    op.drop_column("jobs", "is_walkin")
