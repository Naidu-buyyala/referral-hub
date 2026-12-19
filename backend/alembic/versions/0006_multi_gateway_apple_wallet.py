"""multi gateway apple iap wallet credits and account deletion

Revision ID: 0006_multi_gateway_apple_wallet
Revises: 0005_custom_job_submissions
Create Date: 2026-12-15 20:22:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_multi_gateway_apple_wallet"
down_revision: Union[str, None] = "0005_custom_job_submissions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("wallet_credits_inr", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("is_deleted", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "payment_transactions",
        sa.Column("apple_transaction_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "payment_transactions",
        sa.Column("apple_product_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "payment_transactions",
        sa.Column("apple_jws_payload", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_payment_transactions_gateway",
        "payment_transactions",
        ["gateway"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_payment_transactions_apple_transaction_id",
        "payment_transactions",
        ["apple_transaction_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_payment_transactions_apple_transaction_id",
        "payment_transactions",
        type_="unique",
    )
    op.drop_index("ix_payment_transactions_gateway", table_name="payment_transactions")
    op.drop_column("payment_transactions", "apple_jws_payload")
    op.drop_column("payment_transactions", "apple_product_id")
    op.drop_column("payment_transactions", "apple_transaction_id")
    op.drop_column("users", "deleted_at")
    op.drop_column("users", "is_deleted")
    op.drop_column("users", "wallet_credits_inr")
