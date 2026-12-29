import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class Company(Base):
    """Tier-1 target company metadata and sync status."""

    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    career_portal_url: Mapped[str] = mapped_column(String(512), nullable=False)
    ats_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ats_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    active_jobs_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", index=True, nullable=False
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_sync_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_sync_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    tier: Mapped[str] = mapped_column(
        String(20), default="standard", server_default="standard", nullable=False
    )
    referral_fee_inr: Mapped[int] = mapped_column(
        Integer, default=99, server_default="99", nullable=False
    )

    jobs: Mapped[list["Job"]] = relationship(
        "Job", back_populates="company", cascade="all, delete-orphan"
    )
    referrer_verifications: Mapped[list["ReferrerVerification"]] = relationship(
        "ReferrerVerification", back_populates="company", cascade="all, delete-orphan"
    )


class Job(Base):
    """Normalized active India job opening persisted from portal ingestion."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("company_id", "external_job_id", name="uq_jobs_company_external_id"),
        Index("ix_jobs_locations_gin", "locations", postgresql_using="gin"),
        Index("ix_jobs_skills_gin", "skills", postgresql_using="gin"),
        Index("ix_jobs_company_active", "company_id", "is_active"),
        Index("ix_jobs_active_exp_min", "is_active", "experience_min_years"),
        Index("ix_jobs_active_walkin_date", "is_active", "is_walkin", "walkin_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    external_job_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(512), index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_role: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    seniority_level: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    locations: Mapped[list[str]] = mapped_column(ARRAY(String(120)), nullable=False, default=list)
    workplace_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    experience_min_years: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    experience_max_years: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    experience_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    jd_requirements: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    apply_url: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(32),
        default="synced_portal",
        server_default="synced_portal",
        index=True,
        nullable=False,
    )
    submitted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    is_walkin: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", index=True, nullable=False
    )
    walkin_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    walkin_time_slot: Mapped[str | None] = mapped_column(String(120), nullable=True)
    walkin_venue: Mapped[str | None] = mapped_column(Text, nullable=True)
    walkin_city: Mapped[str | None] = mapped_column(String(100), index=True, nullable=True)
    walkin_documents_required: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    walkin_poc_details: Mapped[str | None] = mapped_column(String(255), nullable=True)
    walkin_category: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
    source_post_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(20),
        default="approved",
        server_default="approved",
        index=True,
        nullable=False,
    )

    company: Mapped[Company] = relationship("Company", back_populates="jobs")

    @property
    def min_experience_years(self) -> int | None:
        return self.experience_min_years

    @min_experience_years.setter
    def min_experience_years(self, value: int | None) -> None:
        self.experience_min_years = value

    @property
    def max_experience_years(self) -> int | None:
        return self.experience_max_years

    @max_experience_years.setter
    def max_experience_years(self, value: int | None) -> None:
        self.experience_max_years = value


class User(Base):
    """Registered candidate / referrer platform account."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    role_mode: Mapped[str] = mapped_column(String(32), default="candidate", nullable=False)
    role: Mapped[str] = mapped_column(String(16), default="user", server_default="user", nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    wallet_credits_inr: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    invite_code: Mapped[str | None] = mapped_column(
        String(24), unique=True, index=True, nullable=True
    )
    referred_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    pro_credits_months: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    candidate_profile: Mapped["CandidateProfile | None"] = relationship(
        "CandidateProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    referrer_verification: Mapped["ReferrerVerification | None"] = relationship(
        "ReferrerVerification", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class CandidateProfile(Base):
    """Candidate referral readiness profile and extracted PDF resume."""

    __tablename__ = "candidate_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    total_experience_years: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    current_location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    preferred_locations: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    notice_period: Mapped[str] = mapped_column(
        String(20), default="30_days", server_default="30_days", nullable=False
    )
    current_salary_lpa: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_salary_lpa: Mapped[float | None] = mapped_column(Float, nullable=True)
    skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    github_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    portfolio_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    resume_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    resume_extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    bio_pitch: Mapped[str | None] = mapped_column(Text, nullable=True)
    completion_percentage: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    user: Mapped[User] = relationship("User", back_populates="candidate_profile")


class ReferrerVerification(Base):
    """Corporate work-email OTP and admin approval record for referrers."""

    __tablename__ = "referrer_verifications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    work_email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    work_email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    otp_code_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    otp_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    department_or_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    employee_tenure_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(40), default="unverified", nullable=False
    )
    upi_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    account_holder_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped[User] = relationship("User", back_populates="referrer_verification")
    company: Mapped[Company] = relationship("Company", back_populates="referrer_verifications")


class ReferralRequest(Base):
    """Candidate referral request backed by escrow payment and 24-hour SLA."""

    __tablename__ = "referral_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    claimed_by_referrer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(40), default="pending_payment", index=True, nullable=False
    )
    candidate_pitch: Mapped[str] = mapped_column(Text, default="", nullable=False)
    endorsement_pitch: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matched_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    missing_skills: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    resume_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resume_extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("job_resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    skip_reason: Mapped[str | None] = mapped_column(String(160), nullable=True)
    fee_amount_inr: Mapped[int] = mapped_column(Integer, default=99, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    job: Mapped[Job] = relationship("Job")
    company: Mapped[Company] = relationship("Company")
    candidate: Mapped[User] = relationship("User", foreign_keys=[candidate_id])
    claimed_by_referrer: Mapped[User | None] = relationship(
        "User", foreign_keys=[claimed_by_referrer_id]
    )
    payment_transaction: Mapped["PaymentTransaction | None"] = relationship(
        "PaymentTransaction",
        back_populates="referral_request",
        uselist=False,
        cascade="all, delete-orphan",
    )
    proof: Mapped["ReferralProof | None"] = relationship(
        "ReferralProof",
        back_populates="referral_request",
        uselist=False,
        cascade="all, delete-orphan",
    )
    payout_entry: Mapped["PayoutLedger | None"] = relationship(
        "PayoutLedger",
        back_populates="referral_request",
        uselist=False,
        cascade="all, delete-orphan",
    )


class PaymentTransaction(Base):
    """Escrow payment transaction linked 1:1 with a referral request."""

    __tablename__ = "payment_transactions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    referral_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("referral_requests.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    gateway: Mapped[str] = mapped_column(
        String(32), default="dev_sandbox", index=True, nullable=False
    )
    gateway_order_id: Mapped[str] = mapped_column(
        String(128), unique=True, index=True, nullable=False
    )
    gateway_payment_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gateway_signature: Mapped[str | None] = mapped_column(String(256), nullable=True)
    apple_transaction_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )
    apple_product_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    apple_jws_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    escrow_status: Mapped[str] = mapped_column(
        String(40), default="created", nullable=False
    )
    refund_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    referral_request: Mapped[ReferralRequest] = relationship(
        "ReferralRequest", back_populates="payment_transaction"
    )
    candidate: Mapped[User] = relationship("User")


class ReferralProof(Base):
    """Referrer-uploaded referral confirmation proof awaiting admin review."""

    __tablename__ = "referral_proofs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    referral_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("referral_requests.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    referrer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    proof_screenshot_path: Mapped[str] = mapped_column(String(512), nullable=False)
    internal_portal_reference_id: Mapped[str | None] = mapped_column(
        String(160), nullable=True
    )
    referrer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(40), default="pending_admin_review", index=True, nullable=False
    )
    reviewed_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    candidate_issue_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    referral_request: Mapped[ReferralRequest] = relationship(
        "ReferralRequest", back_populates="proof"
    )
    referrer: Mapped[User] = relationship("User", foreign_keys=[referrer_id])
    reviewed_by_admin: Mapped[User | None] = relationship(
        "User", foreign_keys=[reviewed_by_admin_id]
    )


class PayoutLedger(Base):
    """Weekly Saturday payout ledger entry created upon admin proof approval."""

    __tablename__ = "payout_ledger"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    referrer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    referral_request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("referral_requests.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    payment_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("payment_transactions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    gross_amount_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    platform_fee_inr: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    net_payout_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    payout_batch_saturday: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    payout_status: Mapped[str] = mapped_column(
        String(40), default="scheduled_for_saturday", index=True, nullable=False
    )
    payout_reference_utr: Mapped[str | None] = mapped_column(String(128), nullable=True)
    paid_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    referrer: Mapped[User] = relationship("User")
    referral_request: Mapped[ReferralRequest] = relationship(
        "ReferralRequest", back_populates="payout_entry"
    )
    payment_transaction: Mapped[PaymentTransaction] = relationship("PaymentTransaction")


class CompanyWaitlist(Base):
    """Candidate demand & waitlist notification registration for zero-referrer companies."""

    __tablename__ = "company_waitlists"
    __table_args__ = (
        UniqueConstraint("company_id", "user_id", name="uq_company_waitlist_company_user"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    notify_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    company: Mapped[Company] = relationship("Company")
    user: Mapped[User] = relationship("User")


class ReferrerInvite(Base):
    """Shareable viral invite link record generated by candidates to unlock a company."""

    __tablename__ = "referrer_invites"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    inviter_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    invite_code: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    company: Mapped[Company] = relationship("Company")
    inviter: Mapped[User] = relationship("User", foreign_keys=[inviter_user_id])


class UserNotification(Base):
    """Lightweight in-app notifications (e.g. company referrer unlocked alerts)."""

    __tablename__ = "user_notifications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    link_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    is_read: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WalkinAttendee(Base):
    """Lightweight 'I'm Attending' RSVP tracking for free walk-in drives."""

    __tablename__ = "walkin_attendees"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_walkin_attendee_user_job"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped[User] = relationship("User")
    job: Mapped[Job] = relationship("Job")


class ScoutDiscoveredSource(Base):
    """Autonomous Scout Agent directory of discovered Indian job & walk-in websites."""

    __tablename__ = "scout_discovered_sources"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    domain: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    sample_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(
        String(40), default="grounded_discovery", server_default="grounded_discovery", nullable=False
    )
    last_crawled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    drives_found_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), default="active", server_default="active", index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CompanyInsight(Base):
    """Anonymous interview experiences & compensation benchmarks per company."""

    __tablename__ = "company_insights"
    __table_args__ = (
        Index(
            "ix_company_insights_company_approved_created",
            "company_id",
            "is_approved",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Stored strictly for rate-limiting and verified badge attribution; NEVER returned publicly.
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    contributor_badge: Mapped[str] = mapped_column(String(100), nullable=False)
    role_title: Mapped[str] = mapped_column(String(160), nullable=False)
    experience_years: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    location: Mapped[str] = mapped_column(String(80), nullable=False)
    interview_outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False)
    rounds_summary: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    interview_tips: Mapped[str] = mapped_column(Text, default="", nullable=False)
    base_ctc_lpa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    total_ctc_lpa: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    is_approved: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", index=True, nullable=False
    )
    helpful_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True, nullable=False
    )

    company: Mapped[Company] = relationship("Company")


class CompanyInsightUpvote(Base):
    """Per-user helpful upvote deduplication for company insights."""

    __tablename__ = "company_insight_upvotes"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "insight_id",
            name="uq_company_insight_upvote_user_insight",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    insight_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company_insights.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Subscription(Base):
    """₹49/month Pro subscription state for candidates."""

    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    plan: Mapped[str] = mapped_column(String(20), default="free", nullable=False)
    amount_inr: Mapped[int] = mapped_column(Integer, default=49, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    auto_renew: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    payment_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payment_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class JobResume(Base):
    """Job-specific tailored resume, shortlist score, and interview prep (never overwrites master resume)."""

    __tablename__ = "job_resumes"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_job_resumes_user_job"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    base_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tailored_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    template_id: Mapped[str] = mapped_column(
        String(20), default="classic", server_default="classic", nullable=False
    )
    missing_keywords: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    tailored_sections: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    interview_prep: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SupportTicket(Base):
    """Customer support & refund inquiry tickets."""

    __tablename__ = "support_tickets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    category: Mapped[str] = mapped_column(
        String(40), default="other", server_default="other", nullable=False
    )
    referral_request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("referral_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="open", server_default="open", index=True, nullable=False
    )
    admin_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# Register database-level SQLAlchemy before_insert / before_update guardrails on Job
import app.models.job  # noqa: E402, F401
