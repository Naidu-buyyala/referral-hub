"""add endorsement_pitch and company waitlist/invite/notification tables

Revision ID: 0013_endorsement_and_waitlist
Revises: 0012_walkin_category
Create Date: 2026-12-16 12:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0013_endorsement_and_waitlist"
down_revision: Union[str, None] = "0012_walkin_category"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("referral_requests", sa.Column("endorsement_pitch", sa.Text(), nullable=True))

    op.create_table(
        "company_waitlists",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("notify_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "user_id", name="uq_company_waitlist_company_user"),
    )
    op.create_index("ix_company_waitlists_company_id", "company_waitlists", ["company_id"])
    op.create_index("ix_company_waitlists_user_id", "company_waitlists", ["user_id"])

    op.create_table(
        "referrer_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inviter_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invite_code", sa.String(length=64), nullable=False),
        sa.Column("accepted_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["accepted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inviter_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invite_code"),
    )
    op.create_index("ix_referrer_invites_company_id", "referrer_invites", ["company_id"])
    op.create_index("ix_referrer_invites_inviter_user_id", "referrer_invites", ["inviter_user_id"])
    op.create_index("ix_referrer_invites_invite_code", "referrer_invites", ["invite_code"])

    op.create_table(
        "user_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("link_url", sa.String(length=300), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_notifications_user_id", "user_notifications", ["user_id"])
    op.create_index("ix_user_notifications_is_read", "user_notifications", ["is_read"])


def downgrade() -> None:
    op.drop_index("ix_user_notifications_is_read", table_name="user_notifications")
    op.drop_index("ix_user_notifications_user_id", table_name="user_notifications")
    op.drop_table("user_notifications")
    op.drop_index("ix_referrer_invites_invite_code", table_name="referrer_invites")
    op.drop_index("ix_referrer_invites_inviter_user_id", table_name="referrer_invites")
    op.drop_index("ix_referrer_invites_company_id", table_name="referrer_invites")
    op.drop_table("referrer_invites")
    op.drop_index("ix_company_waitlists_user_id", table_name="company_waitlists")
    op.drop_index("ix_company_waitlists_company_id", table_name="company_waitlists")
    op.drop_table("company_waitlists")
    op.drop_column("referral_requests", "endorsement_pitch")
