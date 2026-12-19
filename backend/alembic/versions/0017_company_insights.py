"""add company_insights and company_insight_upvotes tables

Revision ID: 0017_company_insights
Revises: 0016_scout_discovered_sources
Create Date: 2026-12-16 23:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0017_company_insights"
down_revision: Union[str, None] = "0016_scout_discovered_sources"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "company_insights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("contributor_badge", sa.String(length=100), nullable=False),
        sa.Column("role_title", sa.String(length=160), nullable=False),
        sa.Column("experience_years", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(length=80), nullable=False),
        sa.Column("interview_outcome", sa.String(length=30), nullable=False),
        sa.Column("difficulty", sa.String(length=20), nullable=False),
        sa.Column(
            "rounds_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("interview_tips", sa.Text(), nullable=False),
        sa.Column("base_ctc_lpa", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("total_ctc_lpa", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("is_approved", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("helpful_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_company_insights_company_id", "company_insights", ["company_id"]
    )
    op.create_index(
        "ix_company_insights_author_user_id", "company_insights", ["author_user_id"]
    )
    op.create_index(
        "ix_company_insights_is_approved", "company_insights", ["is_approved"]
    )
    op.create_index(
        "ix_company_insights_created_at", "company_insights", ["created_at"]
    )
    op.create_index(
        "ix_company_insights_company_approved_created",
        "company_insights",
        ["company_id", "is_approved", "created_at"],
    )

    op.create_table(
        "company_insight_upvotes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("insight_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["insight_id"], ["company_insights.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "insight_id",
            name="uq_company_insight_upvote_user_insight",
        ),
    )
    op.create_index(
        "ix_company_insight_upvotes_user_id", "company_insight_upvotes", ["user_id"]
    )
    op.create_index(
        "ix_company_insight_upvotes_insight_id",
        "company_insight_upvotes",
        ["insight_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_company_insight_upvotes_insight_id", table_name="company_insight_upvotes")
    op.drop_index("ix_company_insight_upvotes_user_id", table_name="company_insight_upvotes")
    op.drop_table("company_insight_upvotes")

    op.drop_index(
        "ix_company_insights_company_approved_created",
        table_name="company_insights",
    )
    op.drop_index("ix_company_insights_created_at", table_name="company_insights")
    op.drop_index("ix_company_insights_is_approved", table_name="company_insights")
    op.drop_index("ix_company_insights_author_user_id", table_name="company_insights")
    op.drop_index("ix_company_insights_company_id", table_name="company_insights")
    op.drop_table("company_insights")
