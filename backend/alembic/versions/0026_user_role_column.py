"""Add strict role column ('user' | 'admin') to users table.

Revision ID: 0026_user_role_column
Revises: 0025_job_jd_requirements
Create Date: 2026-12-23 22:26:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0026_user_role_column"
down_revision: Union[str, None] = "0025_job_jd_requirements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=16), nullable=False, server_default="user"),
    )
    op.execute("UPDATE users SET role = 'admin' WHERE is_admin = true")


def downgrade() -> None:
    op.drop_column("users", "role")
