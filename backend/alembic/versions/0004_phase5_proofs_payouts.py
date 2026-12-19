"""phase 5 referral_proofs, payout_ledger, and referrer upi fields

Revision ID: 0004_phase5_proofs_payouts
Revises: 0003_phase4_referrals
Create Date: 2026-12-15 04:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0004_phase5_proofs_payouts"
down_revision: Union[str, None] = "0003_phase4_referrals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "referrer_verifications",
        sa.Column("upi_id", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "referrer_verifications",
        sa.Column("account_holder_name", sa.String(length=200), nullable=True),
    )

    op.create_table(
        "referral_proofs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("referral_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("referrer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proof_screenshot_path", sa.String(length=512), nullable=False),
        sa.Column("internal_portal_reference_id", sa.String(length=160), nullable=True),
        sa.Column("referrer_notes", sa.Text(), nullable=True),
        sa.Column(
            "review_status",
            sa.String(length=40),
            nullable=False,
            server_default="pending_admin_review",
        ),
        sa.Column("reviewed_by_admin_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "candidate_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("candidate_issue_note", sa.Text(), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["referral_request_id"], ["referral_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["referrer_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by_admin_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("referral_request_id"),
    )
    op.create_index(op.f("ix_referral_proofs_referrer_id"), "referral_proofs", ["referrer_id"], unique=False)
    op.create_index(op.f("ix_referral_proofs_review_status"), "referral_proofs", ["review_status"], unique=False)

    op.create_table(
        "payout_ledger",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("referrer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("referral_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gross_amount_inr", sa.Integer(), nullable=False),
        sa.Column("platform_fee_inr", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("net_payout_inr", sa.Integer(), nullable=False),
        sa.Column("payout_batch_saturday", sa.Date(), nullable=False),
        sa.Column(
            "payout_status",
            sa.String(length=40),
            nullable=False,
            server_default="scheduled_for_saturday",
        ),
        sa.Column("payout_reference_utr", sa.String(length=128), nullable=True),
        sa.Column("paid_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["payment_transaction_id"], ["payment_transactions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["referral_request_id"], ["referral_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["referrer_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("payment_transaction_id"),
        sa.UniqueConstraint("referral_request_id"),
    )
    op.create_index(op.f("ix_payout_ledger_referrer_id"), "payout_ledger", ["referrer_id"], unique=False)
    op.create_index(op.f("ix_payout_ledger_payout_batch_saturday"), "payout_ledger", ["payout_batch_saturday"], unique=False)
    op.create_index(op.f("ix_payout_ledger_payout_status"), "payout_ledger", ["payout_status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_payout_ledger_payout_status"), table_name="payout_ledger")
    op.drop_index(op.f("ix_payout_ledger_payout_batch_saturday"), table_name="payout_ledger")
    op.drop_index(op.f("ix_payout_ledger_referrer_id"), table_name="payout_ledger")
    op.drop_table("payout_ledger")
    op.drop_index(op.f("ix_referral_proofs_review_status"), table_name="referral_proofs")
    op.drop_index(op.f("ix_referral_proofs_referrer_id"), table_name="referral_proofs")
    op.drop_table("referral_proofs")
    op.drop_column("referrer_verifications", "account_holder_name")
    op.drop_column("referrer_verifications", "upi_id")
