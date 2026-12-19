import asyncio
import sys

from sqlalchemy import select

from app.db.models import User
from app.db.session import AsyncSessionLocal


async def promote_to_admin(email: str) -> int:
    normalized = email.strip().lower()
    async with AsyncSessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.email == normalized))
        ).scalar_one_or_none()
        if user is None:
            print(f"Error: User with email '{normalized}' not found.", file=sys.stderr)
            return 1

        if user.is_admin:
            print(f"User '{normalized}' ({user.full_name}) is already an admin.")
            return 0

        user.is_admin = True
        await db.commit()
        print(f"Promoted '{normalized}' ({user.full_name}) to admin (is_admin=True).")
        return 0


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        print("Usage: python -m app.scripts.make_admin <email>", file=sys.stderr)
        sys.exit(2)
    exit_code = asyncio.run(promote_to_admin(sys.argv[1]))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
