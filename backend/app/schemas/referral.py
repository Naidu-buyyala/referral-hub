from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, model_validator

ReferralStatus = Literal[
    "pending_payment",
    "open_for_referrers",
    "claimed_in_progress",
    "referral_submitted",
    "expired_refunded",
    "expired_credited",
    "refunded_job_closed",
    "cancelled",
]

EscrowStatus = Literal[
    "created",
    "held_in_escrow",
    "released_to_payout",
    "refunded_to_candidate",
    "credited_to_wallet",
    "failed",
]

PaymentGateway = Literal["razorpay", "apple_iap", "wallet_credit", "dev_sandbox"]


class MatchPreviewOut(BaseModel):
    job_id: UUID
    company_id: UUID
    company_name: str
    external_job_id: str = ""
    source_type: str = "synced_portal"
    job_title: str
    normalized_role: str
    locations: list[str]
    experience_label: str | None = None
    match_score: int
    matched_skills: list[str]
    missing_skills: list[str]
    summary_reason: str
    verified_referrers_count: int
    fee_amount_inr: int
    default_pitch: str


class CustomJobPreviewRequest(BaseModel):
    company_id: UUID | None = None
    company_slug: str | None = None
    company_name: str | None = Field(default=None, min_length=2, max_length=120)
    external_job_id: str = Field(..., min_length=2, max_length=128)
    apply_url: HttpUrl
    job_title: str = Field(..., min_length=2, max_length=300)
    location: str = Field(default="Bengaluru", min_length=2, max_length=120)

    @model_validator(mode="after")
    def validate_company_identifier(self) -> "CustomJobPreviewRequest":
        if (
            self.company_id is None
            and not (self.company_slug and self.company_slug.strip())
            and not (self.company_name and self.company_name.strip())
        ):
            raise ValueError("Either company_id, company_slug, or company_name is required")
        return self


class GeneratePitchRequest(BaseModel):
    job_id: UUID
    regenerate: bool = False
    previous_pitch: str | None = Field(default=None, max_length=2000)


class GeneratePitchResponse(BaseModel):
    job_id: UUID
    endorsement_pitch: str
    matched_skills: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    source: Literal["ai", "template"] = "template"
    generated_via: str = "template"


class CreateOrderRequest(BaseModel):
    job_id: UUID
    candidate_pitch: str = Field(..., min_length=10, max_length=2000)
    endorsement_pitch: str | None = Field(default=None, max_length=2000)
    resume_url: str | None = Field(default=None, max_length=500)
    job_resume_id: UUID | None = None


class CreateOrderResponse(BaseModel):
    referral_request_id: UUID
    payment_transaction_id: UUID
    gateway: PaymentGateway
    gateway_order_id: str
    razorpay_key_id: str | None = None
    amount_inr: int
    currency: str = "INR"
    job_title: str
    company_name: str


class ConfirmPaymentRequest(BaseModel):
    referral_request_id: UUID
    gateway_order_id: str
    gateway_payment_id: str | None = None
    gateway_signature: str | None = None
    simulate_failure: bool = False


class ConfirmAppleIapRequest(BaseModel):
    referral_request_id: UUID
    product_id: str = Field(..., min_length=3, max_length=128)
    transaction_id: str = Field(..., min_length=3, max_length=128)
    jws_representation: str = Field(..., min_length=6)


class PayWithWalletRequest(BaseModel):
    referral_request_id: UUID | None = None
    job_id: UUID | None = None
    candidate_pitch: str | None = Field(default=None, min_length=10, max_length=2000)
    endorsement_pitch: str | None = Field(default=None, max_length=2000)
    resume_url: str | None = Field(default=None, max_length=500)
    job_resume_id: UUID | None = None


class PaymentTransactionOut(BaseModel):
    id: UUID
    gateway: str
    gateway_order_id: str
    gateway_payment_id: str | None = None
    apple_transaction_id: str | None = None
    apple_product_id: str | None = None
    amount_inr: int
    currency: str
    escrow_status: str
    refund_id: str | None = None
    refunded_at: datetime | None = None
    created_at: datetime


class ClaimedReferrerSummary(BaseModel):
    id: UUID
    full_name: str
    department_or_title: str | None = None
    company_name: str


class CandidateSnapshotForReferrer(BaseModel):
    full_name: str
    email: str | None = None
    phone: str | None = None
    headline: str | None = None
    current_company: str | None = None
    total_experience_years: float = 0.0
    current_location: str | None = None
    notice_period: str = "30_days"
    skills: list[str] = Field(default_factory=list)
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    resume_filename: str | None = None
    resume_url: str | None = None
    resume_extracted_text: str | None = None


class ReferralProofSummaryOut(BaseModel):
    id: UUID
    proof_url: str
    internal_portal_reference_id: str | None = None
    referrer_notes: str | None = None
    review_status: str
    rejection_reason: str | None = None
    candidate_confirmed: bool = False
    candidate_issue_note: str | None = None
    submitted_at: datetime
    reviewed_at: datetime | None = None


class ReferralRequestOut(BaseModel):
    id: UUID
    job_id: UUID
    company_id: UUID
    company_name: str
    company_slug: str
    external_job_id: str = ""
    job_source_type: str = "synced_portal"
    job_title: str
    job_locations: list[str]
    job_apply_url: str
    normalized_role: str
    status: str
    candidate_pitch: str
    endorsement_pitch: str | None = None
    match_score: int
    matched_skills: list[str]
    missing_skills: list[str]
    fee_amount_inr: int
    referrer_payout_inr: int | None = None
    ats_verified: bool = False
    job_resume_id: UUID | None = None
    skip_reason: str | None = None
    expires_at: datetime | None = None
    remaining_seconds: int | None = None
    claimed_at: datetime | None = None
    submitted_at: datetime | None = None
    created_at: datetime
    payment: PaymentTransactionOut | None = None
    claimed_referrer: ClaimedReferrerSummary | None = None
    candidate: CandidateSnapshotForReferrer | None = None
    proof: ReferralProofSummaryOut | None = None
