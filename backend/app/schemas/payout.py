from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ProofReviewStatus = Literal[
    "pending_admin_review",
    "approved",
    "rejected_resubmit_required",
]

PayoutStatus = Literal["scheduled_for_saturday", "paid_out", "on_hold"]


class CandidateFeedbackRequest(BaseModel):
    confirmed_email_received: bool = True
    issue_note: str | None = Field(default=None, max_length=1000)


class AdminRejectProofRequest(BaseModel):
    rejection_reason: str = Field(..., min_length=5, max_length=1000)


class AdminProofQueueItem(BaseModel):
    id: UUID
    referral_request_id: UUID
    review_status: ProofReviewStatus | str
    proof_url: str
    proof_filename: str
    internal_portal_reference_id: str | None = None
    referrer_notes: str | None = None
    rejection_reason: str | None = None
    candidate_confirmed: bool = False
    candidate_issue_note: str | None = None
    submitted_at: datetime
    reviewed_at: datetime | None = None

    # Context
    company_name: str
    job_title: str
    job_apply_url: str
    fee_amount_inr: int
    escrow_status: str

    candidate_name: str
    candidate_email: str

    referrer_name: str
    referrer_work_email: str
    referrer_title: str | None = None
    referrer_upi_id: str | None = None


class AdminProofActionResponse(BaseModel):
    message: str
    proof_id: UUID
    review_status: str
    escrow_status: str
    payout_batch_saturday: date | None = None
    net_payout_inr: int | None = None


class UpiUpdateRequest(BaseModel):
    upi_id: str = Field(..., min_length=5, max_length=120)
    account_holder_name: str = Field(..., min_length=2, max_length=200)


class UpiDetailsOut(BaseModel):
    upi_id: str | None = None
    account_holder_name: str | None = None


class PayoutLedgerItemOut(BaseModel):
    id: UUID
    referral_request_id: UUID
    candidate_name: str
    company_name: str
    job_title: str
    gross_amount_inr: int
    platform_fee_inr: int
    net_payout_inr: int
    payout_batch_saturday: date
    payout_status: PayoutStatus | str
    payout_reference_utr: str | None = None
    paid_out_at: datetime | None = None
    created_at: datetime


class ReferrerEarningsResponse(BaseModel):
    upcoming_saturday: date
    scheduled_saturday_payout_inr: int
    total_paid_out_inr: int
    total_platform_fee_inr: int
    total_gross_inr: int
    upi_details: UpiDetailsOut
    ledger: list[PayoutLedgerItemOut] = Field(default_factory=list)


class AdminPayoutBatchSummary(BaseModel):
    payout_batch_saturday: date
    referrers_count: int
    entries_count: int
    scheduled_count: int
    paid_out_count: int
    total_gross_inr: int
    total_platform_revenue_inr: int
    total_net_payout_inr: int
    batch_status: Literal["pending_settlement", "partially_settled", "settled"]


class SettleBatchRequest(BaseModel):
    payout_batch_saturday: date
    utr_prefix: str = Field(default="UTRREFERHUB", min_length=3, max_length=32)


class SettleBatchResponse(BaseModel):
    message: str
    payout_batch_saturday: date
    settled_count: int
    total_settled_inr: int
    utr_references: list[str] = Field(default_factory=list)
