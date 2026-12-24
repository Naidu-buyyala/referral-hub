"""Add optional current_salary_lpa and expected_salary_lpa to candidate_profiles.

Revision ID: 0022_candidate_salary_fields
Revises: 0021_admin_ingest_indexes
Create Date: 2026-12-22 02:33:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022_candidate_salary_fields"
down_revision: Union[str, None] = "0021_admin_ingest_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "candidate_profiles",
        sa.Column("current_salary_lpa", sa.Float(), nullable=True),
    )
    op.add_column(
        "candidate_profiles",
        sa.Column("expected_salary_lpa", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("candidate_profiles", "expected_salary_lpa")
    op.drop_column("candidate_profiles", "current_salary_lpa")
