"""initial schema for companies and jobs

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-15 03:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("logo_url", sa.String(length=512), nullable=True),
        sa.Column("career_portal_url", sa.String(length=512), nullable=False),
        sa.Column("active_jobs_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_companies_name"), "companies", ["name"], unique=True)
    op.create_index(op.f("ix_companies_slug"), "companies", ["slug"], unique=True)

    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_job_id", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("normalized_role", sa.String(length=64), nullable=False),
        sa.Column("locations", postgresql.ARRAY(sa.String(length=120)), nullable=False),
        sa.Column("workplace_type", sa.String(length=32), nullable=False),
        sa.Column("experience_min_years", sa.Integer(), nullable=True),
        sa.Column("experience_max_years", sa.Integer(), nullable=True),
        sa.Column("experience_label", sa.String(length=64), nullable=True),
        sa.Column("skills", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("apply_url", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "external_job_id", name="uq_jobs_company_external_id"),
    )
    op.create_index(op.f("ix_jobs_company_id"), "jobs", ["company_id"], unique=False)
    op.create_index(op.f("ix_jobs_title"), "jobs", ["title"], unique=False)
    op.create_index(op.f("ix_jobs_normalized_role"), "jobs", ["normalized_role"], unique=False)
    op.create_index(op.f("ix_jobs_workplace_type"), "jobs", ["workplace_type"], unique=False)
    op.create_index(
        op.f("ix_jobs_experience_min_years"), "jobs", ["experience_min_years"], unique=False
    )
    op.create_index(
        op.f("ix_jobs_experience_max_years"), "jobs", ["experience_max_years"], unique=False
    )
    op.create_index(op.f("ix_jobs_posted_at"), "jobs", ["posted_at"], unique=False)
    op.create_index(op.f("ix_jobs_is_active"), "jobs", ["is_active"], unique=False)
    op.create_index("ix_jobs_locations_gin", "jobs", ["locations"], unique=False, postgresql_using="gin")
    op.create_index("ix_jobs_skills_gin", "jobs", ["skills"], unique=False, postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_jobs_skills_gin", table_name="jobs", postgresql_using="gin")
    op.drop_index("ix_jobs_locations_gin", table_name="jobs", postgresql_using="gin")
    op.drop_index(op.f("ix_jobs_is_active"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_posted_at"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_experience_max_years"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_experience_min_years"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_workplace_type"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_normalized_role"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_title"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_company_id"), table_name="jobs")
    op.drop_table("jobs")
    op.drop_index(op.f("ix_companies_slug"), table_name="companies")
    op.drop_index(op.f("ix_companies_name"), table_name="companies")
    op.drop_table("companies")
