from fastapi import Depends, HTTPException, status

from app.core.security import get_current_user
from app.db.models import User


async def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user has admin privileges (is_admin=True)."""
    if current_user.is_admin is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user


require_admin = get_current_admin_user
