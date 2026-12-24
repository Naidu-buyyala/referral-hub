"""Provision a standalone Admin account strictly separated from candidate/referrer accounts.

Usage:
    python backend/scripts/create_admin.py --email admin@referhub.in --password <secret>
    # Or set ADMIN_EMAIL / ADMIN_PASSWORD in environment / backend/.env
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.core.security import hash_password
from app.db.models import User
from app.db.session import AsyncSessionLocal


async def create_or_update_admin(email: str, password: str, full_name: str = "ReferHub Admin") -> None:
    norm_email = email.strip().lower()
    if not norm_email or not password:
        raise ValueError("Both admin email and password are required.")
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(User).where(User.email == norm_email))
        ).scalar_one_or_none()
        if existing:
            existing.role = "admin"
            existing.is_admin = True
            existing.password_hash = hash_password(password)
            existing.full_name = existing.full_name or full_name
            await db.commit()
            print(f"Updated standalone admin account: {norm_email} (role='admin')")
            return
        admin = User(
            email=norm_email,
            password_hash=hash_password(password),
            full_name=full_name,
            role="admin",
            is_admin=True,
            role_mode="candidate",
        )
        db.add(admin)
        await db.commit()
        print(f"Created standalone admin account: {norm_email} (role='admin')")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or update a standalone ReferHub admin account.")
    parser.add_argument("--email", default=os.getenv("ADMIN_EMAIL", "admin@referhub.in"))
    parser.add_argument("--password", default=os.getenv("ADMIN_PASSWORD", ""))
    parser.add_argument("--name", default=os.getenv("ADMIN_NAME", "ReferHub Admin"))
    args = parser.parse_args()
    if not args.password:
        print("ERROR: Provide --password or set ADMIN_PASSWORD environment variable.")
        sys.exit(1)
    asyncio.run(create_or_update_admin(args.email, args.password, args.name))


if __name__ == "__main__":
    main()
