from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.db.models import CandidateProfile, ReferrerVerification, User
from app.db.repository import ensure_company
from app.db.session import get_db
from app.schemas.auth import (
    AuthTokenResponse,
    DemoLoginRequest,
    LoginRequest,
    RegisterRequest,
    RoleModeSwitchRequest,
    UserOut,
)
from app.services.profile_service import (
    calculate_completion_percentage,
    serialize_user,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = get_settings()


async def _load_user_full(db: AsyncSession, user_id) -> User:
    stmt = (
        select(User)
        .options(
            selectinload(User.candidate_profile),
            selectinload(User.referrer_verification).selectinload(ReferrerVerification.company),
        )
        .where(User.id == user_id)
    )
    return (await db.execute(stmt)).scalar_one()


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    """Register a new candidate/referrer account and initialize their profile."""
    normalized_email = payload.email.strip().lower()
    existing = (
        await db.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        role_mode=payload.role_mode,
        is_admin=(normalized_email in settings.admin_email_set),
    )
    db.add(user)
    await db.flush()

    profile = CandidateProfile(
        user_id=user.id,
        preferred_locations=[],
        skills=[],
        completion_percentage=0,
    )
    db.add(profile)
    await db.commit()

    full_user = await _load_user_full(db, user.id)
    token = create_access_token(full_user.id, full_user.email)
    return AuthTokenResponse(access_token=token, user=serialize_user(full_user))


@router.post("/login", response_model=AuthTokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    """Authenticate an existing account with email and password."""
    normalized_email = payload.email.strip().lower()
    stmt = (
        select(User)
        .options(
            selectinload(User.candidate_profile),
            selectinload(User.referrer_verification).selectinload(ReferrerVerification.company),
        )
        .where(User.email == normalized_email)
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or user.is_deleted or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    changed = False
    if normalized_email in settings.admin_email_set and not user.is_admin:
        user.is_admin = True
        changed = True
    if user.candidate_profile is None:
        profile = CandidateProfile(user_id=user.id, preferred_locations=[], skills=[])
        db.add(profile)
        changed = True
    if changed:
        await db.commit()
        user = await _load_user_full(db, user.id)

    token = create_access_token(user.id, user.email)
    return AuthTokenResponse(access_token=token, user=serialize_user(user))


@router.post("/demo-login", response_model=AuthTokenResponse)
async def demo_login(
    payload: DemoLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    """Seed (if missing) and sign in as a ready-to-test Demo Candidate or Verified Referrer."""
    if payload.persona == "candidate":
        demo_email = "aarav.sharma@referhub-demo.in"
        existing = (
            await db.execute(select(User).where(User.email == demo_email))
        ).scalar_one_or_none()
        if existing is None:
            user = User(
                email=demo_email,
                password_hash=hash_password("DemoPass123!"),
                full_name="Aarav Sharma",
                phone="+91 9876543210",
                role_mode="candidate",
                is_admin=False,
            )
            db.add(user)
            await db.flush()
            profile = CandidateProfile(
                user_id=user.id,
                headline="Senior Backend Engineer | Python, FastAPI & Distributed Systems",
                current_company="Flipkart",
                total_experience_years=4.5,
                current_location="Bengaluru",
                preferred_locations=["Bengaluru", "Hyderabad", "Remote"],
                skills=["Python", "FastAPI", "PostgreSQL", "AWS", "Kubernetes", "Redis"],
                linkedin_url="https://www.linkedin.com/in/aarav-sharma-demo",
                github_url="https://github.com/aarav-sharma-demo",
                bio_pitch=(
                    "4.5+ years building high-throughput payment and order microservices in Python "
                    "and Go. Looking for Senior Backend / Platform Engineering roles in Bengaluru."
                ),
            )
            profile.completion_percentage = calculate_completion_percentage(profile)
            db.add(profile)
            await db.commit()
            user_id = user.id
        else:
            user_id = existing.id
    else:
        demo_email = "priya.nair@google-demo.in"
        existing = (
            await db.execute(select(User).where(User.email == demo_email))
        ).scalar_one_or_none()
        if existing is None:
            google_company = await ensure_company(db, "Google")
            user = User(
                email=demo_email,
                password_hash=hash_password("DemoPass123!"),
                full_name="Priya Nair",
                phone="+91 9811122233",
                role_mode="both",
                is_admin=(demo_email in settings.admin_email_set),
            )
            db.add(user)
            await db.flush()
            profile = CandidateProfile(
                user_id=user.id,
                headline="Staff Software Engineer @ Google Cloud India",
                current_company="Google",
                total_experience_years=7.0,
                current_location="Bengaluru",
                preferred_locations=["Bengaluru"],
                skills=["Go", "Kubernetes", "GCP", "Distributed Systems", "Python"],
                linkedin_url="https://www.linkedin.com/in/priya-nair-demo",
                bio_pitch="Staff Engineer at Google Bengaluru mentoring backend & infra engineers.",
            )
            profile.completion_percentage = calculate_completion_percentage(profile)
            db.add(profile)

            verif = ReferrerVerification(
                user_id=user.id,
                company_id=google_company.id,
                work_email="priya.nair@google.com",
                work_email_verified=True,
                department_or_title="Staff Software Engineer, Cloud Infra",
                employee_tenure_years=3.5,
                verification_status="approved",
                verified_at=datetime.now(timezone.utc),
            )
            db.add(verif)
            await db.commit()
            user_id = user.id
        else:
            user_id = existing.id

    full_user = await _load_user_full(db, user_id)
    token = create_access_token(full_user.id, full_user.email)
    return AuthTokenResponse(access_token=token, user=serialize_user(full_user))


@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    """Return the authenticated user, candidate profile, and referrer verification status."""
    if current_user.email.lower() in settings.admin_email_set and not current_user.is_admin:
        current_user.is_admin = True
        await db.commit()
        current_user = await _load_user_full(db, current_user.id)
    return serialize_user(current_user)


@router.patch("/role-mode", response_model=UserOut)
async def switch_role_mode(
    payload: RoleModeSwitchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    """Switch active role mode between candidate, referrer, and both."""
    current_user.role_mode = payload.role_mode
    await db.commit()
    full_user = await _load_user_full(db, current_user.id)
    return serialize_user(full_user)
