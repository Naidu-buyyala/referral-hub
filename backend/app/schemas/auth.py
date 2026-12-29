from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

RoleMode = Literal["candidate", "referrer", "both"]
VerificationStatus = Literal[
    "unverified",
    "otp_verified_pending_admin",
    "approved",
    "rejected",
]


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    role_mode: RoleMode = "candidate"


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class DemoLoginRequest(BaseModel):
    persona: Literal["candidate", "referrer"]


class RoleModeSwitchRequest(BaseModel):
    role_mode: RoleMode


class CandidateProfileOut(BaseModel):
    id: UUID
    user_id: UUID
    headline: str | None = None
    current_company: str | None = None
    total_experience_years: float = 0.0
    current_location: str | None = None
    preferred_locations: list[str] = Field(default_factory=list)
    current_salary_lpa: float | None = None
    expected_salary_lpa: float | None = None
    notice_period: str = "30_days"
    skills: list[str] = Field(default_factory=list)
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    resume_filename: str | None = None
    resume_url: str | None = None
    resume_extracted_text: str | None = None
    bio_pitch: str | None = None
    completion_percentage: int = 0
    meets_referral_gate: bool = False


class CandidateProfileUpdate(BaseModel):
    headline: str | None = Field(default=None, max_length=255)
    current_company: str | None = Field(default=None, max_length=200)
    total_experience_years: float = Field(default=0.0, ge=0.0, le=50.0)
    current_location: str | None = Field(default=None, max_length=120)
    preferred_locations: list[str] = Field(default_factory=list)
    current_salary_lpa: float | None = Field(default=None, ge=0.0, le=500.0)
    expected_salary_lpa: float | None = Field(default=None, ge=0.0, le=500.0)
    notice_period: str | None = Field(default=None, max_length=20)
    skills: list[str] = Field(default_factory=list)
    linkedin_url: str | None = Field(default=None, max_length=512)
    github_url: str | None = Field(default=None, max_length=512)
    portfolio_url: str | None = Field(default=None, max_length=512)
    bio_pitch: str | None = None


class ResumeUploadResponse(BaseModel):
    profile: CandidateProfileOut
    detected_skills: list[str] = Field(default_factory=list)
    extracted_chars: int = 0
    resume_filename: str | None = None
    resume_url: str | None = None
    saved_to_profile: bool = True


class ReferrerVerificationOut(BaseModel):
    id: UUID
    user_id: UUID
    company_id: UUID
    company_name: str
    company_slug: str
    work_email: str
    work_email_verified: bool
    department_or_title: str | None = None
    employee_tenure_years: float | None = None
    verification_status: VerificationStatus
    verified_at: datetime | None = None


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    phone: str | None = None
    role_mode: RoleMode | str
    is_admin: bool
    wallet_credits_inr: int = 0
    created_at: datetime
    candidate_profile: CandidateProfileOut | None = None
    referrer_verification: ReferrerVerificationOut | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class SendOtpRequest(BaseModel):
    company_slug: str = Field(..., min_length=2, max_length=120)
    custom_company_name: str | None = Field(default=None, max_length=120)
    careers_url: str | None = Field(default=None, max_length=512)
    work_email: str = Field(..., min_length=5, max_length=255)
    department_or_title: str | None = Field(default=None, max_length=200)
    employee_tenure_years: float | None = Field(default=None, ge=0.0, le=50.0)


class SendOtpResponse(BaseModel):
    message: str
    verification: ReferrerVerificationOut
    expires_in_minutes: int = 10
    dev_otp_preview: str | None = None


class VerifyOtpRequest(BaseModel):
    otp_code: str = Field(..., min_length=6, max_length=6)
    invite_ref: str | None = Field(default=None, max_length=64)


class AdminApproveResponse(BaseModel):
    message: str
    verification: ReferrerVerificationOut
