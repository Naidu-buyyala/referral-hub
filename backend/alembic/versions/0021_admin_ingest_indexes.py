"""Add lightweight indexes for fast /admin/ingest aggregation and filtering.

Revision ID: 0021_admin_ingest_indexes
Revises: 0020_company_sync_diagnostics
Create Date: 2026-12-21 03:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0021_admin_ingest_indexes"
down_revision: Union[str, None] = "0020_company_sync_diagnostics"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_jobs_company_active ON jobs (company_id, is_active)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_companies_ats_type ON companies (ats_type)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_companies_last_sync_status ON companies (last_sync_status)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_companies_name_lower ON companies (lower(name))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_companies_name_lower")
    op.execute("DROP INDEX IF EXISTS ix_companies_last_sync_status")
    op.execute("DROP INDEX IF EXISTS ix_companies_ats_type")
