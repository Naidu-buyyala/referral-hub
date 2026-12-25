import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models import ReferrerVerification, User
from app.db.session import get_db

settings = get_settings()
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password or OTP using bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verify a plaintext password or OTP against its bcrypt hash."""
    if not hashed_password:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: UUID, email: str) -> str:
    """Create a signed HS256 JWT access token."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": str(user_id),
        "email": email,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def sign_upload_url(bucket: str, filename: str, ttl_seconds: int = 3600) -> str:
    """Return a relative /uploads/{bucket}/{filename}?t=<exp>.<sig> URL valid for ttl_seconds."""
    exp = int(time.time()) + ttl_seconds
    msg = f"{bucket}/{filename}:{exp}".encode("utf-8")
    sig = hmac.new(settings.jwt_secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]
    return f"/uploads/{bucket}/{filename}?t={exp}.{sig}"


def verify_upload_token(bucket: str, filename: str, token: str | None) -> bool:
    """Verify a short-lived HMAC token for /uploads/{bucket}/{filename}."""
    if not token or "." not in token:
        return False
    exp_str, provided_sig = token.split(".", 1)
    if not exp_str.isdigit() or not provided_sig:
        return False
    exp = int(exp_str)
    if exp < int(time.time()):
        return False
    msg = f"{bucket}/{filename}:{exp}".encode("utf-8")
    expected_sig = hmac.new(settings.jwt_secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(provided_sig, expected_sig)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """FastAPI dependency returning the authenticated User with profile & verification."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    payload = decode_access_token(credentials.credentials)
    sub = payload.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token payload",
        )

    try:
        user_uuid = UUID(sub)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in token",
        ) from exc

    stmt = (
        select(User)
        .options(
            selectinload(User.candidate_profile),
            selectinload(User.referrer_verification).selectinload(ReferrerVerification.company),
        )
        .where(User.id == user_uuid)
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or user.is_deleted:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account not found or deleted",
        )
    return user


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Return authenticated User when a Bearer token is supplied, else None."""
    if credentials is None or not credentials.credentials:
        return None
    return await get_current_user(credentials=credentials, db=db)
