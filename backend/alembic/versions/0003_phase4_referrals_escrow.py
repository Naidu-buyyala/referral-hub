"""phase 4 referral_requests and payment_transactions

Revision ID: 0003_phase4_referrals
Revises: 0002_phase3_auth
Create Date: 2026-12-15 04:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_phase4_referrals"
down_revision: Union[str, None] = "0002_phase3_auth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "referral_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("claimed_by_referrer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="pending_payment"),
        sa.Column("candidate_pitch", sa.Text(), nullable=False, server_default=""),
        sa.Column("match_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("missing_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fee_amount_inr", sa.Integer(), nullable=False, server_default="499"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["candidate_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["claimed_by_referrer_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_referral_requests_job_id"), "referral_requests", ["job_id"], unique=False)
    op.create_index(op.f("ix_referral_requests_company_id"), "referral_requests", ["company_id"], unique=False)
    op.create_index(op.f("ix_referral_requests_candidate_id"), "referral_requests", ["candidate_id"], unique=False)
    op.create_index(op.f("ix_referral_requests_claimed_by_referrer_id"), "referral_requests", ["claimed_by_referrer_id"], unique=False)
    op.create_index(op.f("ix_referral_requests_status"), "referral_requests", ["status"], unique=False)
    op.create_index(op.f("ix_referral_requests_expires_at"), "referral_requests", ["expires_at"], unique=False)

    op.create_table(
        "payment_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("referral_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gateway", sa.String(length=32), nullable=False, server_default="dev_sandbox"),
        sa.Column("gateway_order_id", sa.String(length=128), nullable=False),
        sa.Column("gateway_payment_id", sa.String(length=128), nullable=True),
        sa.Column("gateway_signature", sa.String(length=256), nullable=True),
        sa.Column("amount_inr", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="INR"),
        sa.Column("escrow_status", sa.String(length=40), nullable=False, server_default="created"),
        sa.Column("refund_id", sa.String(length=128), nullable=True),
        sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["candidate_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["referral_request_id"], ["referral_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("referral_request_id"),
    )
    op.create_index(op.f("ix_payment_transactions_candidate_id"), "payment_transactions", ["candidate_id"], unique=False)
    op.create_index(op.f("ix_payment_transactions_gateway_order_id"), "payment_transactions", ["gateway_order_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_payment_transactions_gateway_order_id"), table_name="payment_transactions")
    op.drop_index(op.f("ix_payment_transactions_candidate_id"), table_name="payment_transactions")
    op.drop_table("payment_transactions")
    op.drop_index(op.f("ix_referral_requests_expires_at"), table_name="referral_requests")
    op.drop_index(op.f("ix_referral_requests_status"), table_name="referral_requests")
    op.drop_index(op.f("ix_referral_requests_claimed_by_referrer_id"), table_name="referral_requests")
    op.drop_index(op.f("ix_referral_requests_candidate_id"), table_name="referral_requests")
    op.drop_index(op.f("ix_referral_requests_company_id"), table_name="referral_requests")
    op.drop_index(op.f("ix_referral_requests_job_id"), table_name="referral_requests")
    op.drop_table("referral_requests")
