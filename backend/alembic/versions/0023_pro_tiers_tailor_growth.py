"""Add Pro subscriptions, tiered referral pricing, job_resumes, and invite growth loop.

Revision ID: 0023_pro_tiers_tailor_growth
Revises: 0022_candidate_salary_fields
Create Date: 2026-12-22 02:53:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_pro_tiers_tailor_growth"
down_revision: Union[str, None] = "0022_candidate_salary_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. companies: tier + dynamic referral_fee_inr
    op.add_column(
        "companies",
        sa.Column("tier", sa.String(length=20), nullable=False, server_default="standard"),
    )
    op.add_column(
        "companies",
        sa.Column("referral_fee_inr", sa.Integer(), nullable=False, server_default="99"),
    )

    # 2. users: invite growth loop columns
    op.add_column(
        "users",
        sa.Column("invite_code", sa.String(length=24), nullable=True),
    )
    op.create_index("ix_users_invite_code", "users", ["invite_code"], unique=True)
    op.add_column(
        "users",
        sa.Column(
            "referred_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column("pro_credits_months", sa.Integer(), nullable=False, server_default="0"),
    )

    # 3. subscriptions table
    op.create_table(
        "subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("plan", sa.String(length=20), nullable=False, server_default="free"),
        sa.Column("amount_inr", sa.Integer(), nullable=False, server_default="49"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_order_id", sa.String(length=128), nullable=True),
        sa.Column("payment_id", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )

    # 4. job_resumes table
    op.create_table(
        "job_resumes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("jobs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("base_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tailored_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "missing_keywords",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "tailored_sections",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "interview_prep",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("user_id", "job_id", name="uq_job_resumes_user_job"),
    )

    # 5. referral_requests: attached job_resume_id + optional skip_reason
    op.add_column(
        "referral_requests",
        sa.Column(
            "job_resume_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("job_resumes.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "referral_requests",
        sa.Column("skip_reason", sa.String(length=160), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("referral_requests", "skip_reason")
    op.drop_column("referral_requests", "job_resume_id")
    op.drop_table("job_resumes")
    op.drop_table("subscriptions")
    op.drop_column("users", "pro_credits_months")
    op.drop_column("users", "referred_by_user_id")
    op.drop_index("ix_users_invite_code", table_name="users")
    op.drop_column("users", "invite_code")
    op.drop_column("companies", "referral_fee_inr")
    op.drop_column("companies", "tier")
