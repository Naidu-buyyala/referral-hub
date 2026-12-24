from fastapi import Depends, HTTPException, status

from app.core.security import get_current_user
from app.db.models import User


def is_admin_account(user: User) -> bool:
    return bool(user.is_admin is True and getattr(user, "role", "user") == "admin")


async def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user is a strict admin account (role=='admin' & is_admin=True)."""
    if not is_admin_account(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required (role='admin').",
        )
    return current_user


async def require_non_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Block admin accounts from acting as candidates or referrers on user flows."""
    if is_admin_account(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts are isolated and cannot request referrals, claim referrals, or subscribe to Pro.",
        )
    return current_user


require_admin = get_current_admin_user
