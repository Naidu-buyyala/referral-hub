"""add scout_discovered_sources table for autonomous scout website directory

Revision ID: 0016_scout_discovered_sources
Revises: 0015_job_review_status
Create Date: 2026-12-16 21:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0016_scout_discovered_sources"
down_revision: Union[str, None] = "0015_job_review_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scout_discovered_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column("sample_url", sa.Text(), nullable=False),
        sa.Column(
            "source_type",
            sa.String(length=40),
            server_default="grounded_discovery",
            nullable=False,
        ),
        sa.Column("last_crawled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("drives_found_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("domain"),
    )
    op.create_index(
        "ix_scout_discovered_sources_domain",
        "scout_discovered_sources",
        ["domain"],
    )
    op.create_index(
        "ix_scout_discovered_sources_status",
        "scout_discovered_sources",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_scout_discovered_sources_status", table_name="scout_discovered_sources")
    op.drop_index("ix_scout_discovered_sources_domain", table_name="scout_discovered_sources")
    op.drop_table("scout_discovered_sources")
