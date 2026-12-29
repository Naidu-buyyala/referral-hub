export type WorkplaceType = "On-site" | "Hybrid" | "Remote" | "Not Specified";
export type CompanyStatus = "success" | "partial" | "error";
export type SortByOption =
  | "newest"
  | "company_asc"
  | "title_asc"
  | "exp_asc"
  | "exp_desc";
export type RoleMode = "candidate" | "referrer" | "both";
export type VerificationStatus =
  | "unverified"
  | "otp_verified_pending_admin"
  | "approved"
  | "rejected";

export interface NormalizedJob {
  external_job_id: string;
  company_name: string;
  title: string;
  normalized_role: string;
  locations: string[];
  city_names: string[];
  workplace_type: WorkplaceType;
  experience_range: string | null;
  experience_min_years: number | null;
  experience_max_years: number | null;
  experience_label: string | null;
  skills: string[];
  apply_url: string;
  posted_at: string | null;
}

export interface CompanyTelemetry {
  company: string;
  status: CompanyStatus;
  jobs_fetched: number;
  total_available?: number | null;
  latency_ms: number;
  error_message: string | null;
}

export interface SyncSummary {
  inserted: number;
  updated: number;
  marked_inactive: number;
  total_active: number;
  persisted_to_db: boolean;
  db_error: string | null;
}

export interface IngestResultPayload {
  last_run_at: string | null;
  total_jobs: number;
  telemetry: CompanyTelemetry[];
  sync_summary?: SyncSummary | null;
  jobs: NormalizedJob[];
}

export interface JobCardOut {
  id: string;
  company_id: string;
  company_name: string;
  company_slug: string;
  verified_referrers_count: number;
  insights_count?: number;
  external_job_id: string;
  title: string;
  normalized_role: string;
  seniority_level?: string | null;
  locations: string[];
  workplace_type: WorkplaceType | string;
  experience_min_years: number | null;
  experience_max_years: number | null;
  experience_label: string | null;
  skills: string[];
  apply_url: string;
  posted_at: string | null;
  first_seen_at?: string;
  last_seen_at?: string;
  is_active?: boolean;
  match_score?: number | null;
  is_walkin?: boolean;
  walkin_date?: string | null;
  walkin_time_slot?: string | null;
  walkin_venue?: string | null;
  walkin_city?: string | null;
  walkin_documents_required?: string[] | null;
  walkin_poc_details?: string | null;
  walkin_category?: string | null;
  source_post_url?: string | null;
  review_status?: "approved" | "pending_review" | string;
  attendee_count?: number;
  user_attending?: boolean;
}

export interface JobDetailOut extends JobCardOut {
  career_portal_url: string;
  company_logo_url?: string | null;
  employment_type?: string;
  description?: string | null;
  about_description?: string | null;
  qualifications?: string[];
  needs_description_hydration?: boolean;
}

export interface PaginatedJobsResponse {
  items: JobCardOut[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface JobsFacetsResponse {
  companies: {
    name: string;
    slug: string;
    count: number;
    verified_referrers_count: number;
    logo_url?: string | null;
  }[];
  roles: { role: string; count: number }[];
  locations: { city: string; count: number }[];
  workplace_types: { type: string; count: number }[];
  top_skills: { skill: string; count: number }[];
  walkin_count?: number;
}

export interface CandidateProfileOut {
  id: string;
  user_id: string;
  headline: string | null;
  current_company: string | null;
  total_experience_years: number;
  current_location: string | null;
  preferred_locations: string[];
  current_salary_lpa?: number | null;
  expected_salary_lpa?: number | null;
  notice_period?: string;
  skills: string[];
  linkedin_url: string | null;
  github_url: string | null;
  portfolio_url: string | null;
  resume_filename: string | null;
  resume_url?: string | null;
  resume_extracted_text: string | null;
  bio_pitch: string | null;
  completion_percentage: number;
  meets_referral_gate: boolean;
}

export interface CandidateProfileUpdate {
  headline: string | null;
  current_company: string | null;
  total_experience_years: number;
  current_location: string | null;
  preferred_locations: string[];
  current_salary_lpa?: number | null;
  expected_salary_lpa?: number | null;
  notice_period?: string;
  skills: string[];
  linkedin_url: string | null;
  github_url: string | null;
  portfolio_url: string | null;
  bio_pitch: string | null;
}

export interface ResumeUploadResponse {
  profile: CandidateProfileOut;
  detected_skills: string[];
  extracted_chars: number;
  resume_filename?: string | null;
  resume_url?: string | null;
  saved_to_profile?: boolean;
}

export interface ReferrerVerificationOut {
  id: string;
  user_id: string;
  company_id: string;
  company_name: string;
  company_slug: string;
  work_email: string;
  work_email_verified: boolean;
  department_or_title: string | null;
  employee_tenure_years: number | null;
  verification_status: VerificationStatus;
  verified_at: string | null;
}

export interface UserOut {
  id: string;
  email: string;
  full_name: string;
  phone: string | null;
  role_mode: RoleMode;
  is_admin: boolean;
  wallet_credits_inr?: number;
  created_at: string;
  candidate_profile: CandidateProfileOut | null;
  referrer_verification: ReferrerVerificationOut | null;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user: UserOut;
}

export interface SendOtpResponse {
  message: string;
  verification: ReferrerVerificationOut;
  expires_in_minutes: number;
  dev_otp_preview: string | null;
}

export interface AdminApproveResponse {
  message: string;
  verification: ReferrerVerificationOut;
}

export type ReferralStatus =
  | "pending_payment"
  | "open_for_referrers"
  | "claimed_in_progress"
  | "referral_submitted"
  | "expired_refunded"
  | "expired_credited"
  | "refunded_job_closed"
  | "cancelled";

export type EscrowStatus =
  | "created"
  | "held_in_escrow"
  | "released_to_payout"
  | "refunded_to_candidate"
  | "credited_to_wallet"
  | "failed";

export interface MatchPreviewOut {
  job_id: string;
  company_id: string;
  company_name: string;
  external_job_id?: string;
  source_type?: string;
  job_title: string;
  normalized_role: string;
  locations: string[];
  experience_label: string | null;
  match_score: number;
  matched_skills: string[];
  missing_skills: string[];
  summary_reason: string;
  verified_referrers_count: number;
  fee_amount_inr: number;
  default_pitch: string;
}

export interface CreateOrderResponse {
  referral_request_id: string;
  payment_transaction_id: string;
  gateway: "razorpay" | "dev_sandbox";
  gateway_order_id: string;
  razorpay_key_id: string | null;
  amount_inr: number;
  currency: string;
  job_title: string;
  company_name: string;
}

export interface PaymentTransactionOut {
  id: string;
  gateway: string;
  gateway_order_id: string;
  gateway_payment_id: string | null;
  amount_inr: number;
  currency: string;
  escrow_status: EscrowStatus | string;
  refund_id: string | null;
  refunded_at: string | null;
  created_at: string;
}

export interface ClaimedReferrerSummary {
  id: string;
  full_name: string;
  department_or_title: string | null;
  company_name: string;
}

export interface CandidateSnapshotForReferrer {
  full_name: string;
  email?: string | null;
  phone?: string | null;
  headline: string | null;
  current_company: string | null;
  total_experience_years: number;
  current_location: string | null;
  notice_period?: string;
  skills: string[];
  linkedin_url: string | null;
  github_url: string | null;
  portfolio_url: string | null;
  resume_filename: string | null;
  resume_url?: string | null;
  resume_extracted_text: string | null;
}

export interface ReferralProofSummaryOut {
  id: string;
  proof_url: string;
  internal_portal_reference_id: string | null;
  referrer_notes: string | null;
  review_status: "pending_admin_review" | "approved" | "rejected_resubmit_required" | string;
  rejection_reason: string | null;
  candidate_confirmed: boolean;
  candidate_issue_note: string | null;
  submitted_at: string;
  reviewed_at: string | null;
}

export interface ReferralRequestOut {
  id: string;
  job_id: string;
  company_id: string;
  company_name: string;
  company_slug: string;
  external_job_id?: string;
  job_source_type?: string;
  job_title: string;
  job_locations: string[];
  job_apply_url: string;
  normalized_role: string;
  status: ReferralStatus | string;
  candidate_pitch: string;
  endorsement_pitch?: string | null;
  match_score: number;
  matched_skills: string[];
  missing_skills: string[];
  fee_amount_inr: number;
  referrer_payout_inr?: number;
  ats_verified?: boolean;
  job_resume_id?: string | null;
  skip_reason?: string | null;
  expires_at: string | null;
  remaining_seconds: number | null;
  claimed_at: string | null;
  submitted_at: string | null;
  created_at: string;
  payment: PaymentTransactionOut | null;
  claimed_referrer: ClaimedReferrerSummary | null;
  candidate: CandidateSnapshotForReferrer | null;
  proof: ReferralProofSummaryOut | null;
}

export interface AdminProofQueueItem {
  id: string;
  referral_request_id: string;
  review_status: string;
  proof_url: string;
  proof_filename: string;
  internal_portal_reference_id: string | null;
  referrer_notes: string | null;
  rejection_reason: string | null;
  candidate_confirmed: boolean;
  candidate_issue_note: string | null;
  submitted_at: string;
  reviewed_at: string | null;
  company_name: string;
  job_title: string;
  job_apply_url: string;
  fee_amount_inr: number;
  escrow_status: string;
  candidate_name: string;
  candidate_email: string;
  referrer_name: string;
  referrer_work_email: string;
  referrer_title: string | null;
  referrer_upi_id: string | null;
}

export interface AdminProofActionResponse {
  message: string;
  proof_id: string;
  review_status: string;
  escrow_status: string;
  payout_batch_saturday: string | null;
  net_payout_inr: number | null;
}

export interface UpiDetailsOut {
  upi_id: string | null;
  account_holder_name: string | null;
}

export interface PayoutLedgerItemOut {
  id: string;
  referral_request_id: string;
  candidate_name: string;
  company_name: string;
  job_title: string;
  gross_amount_inr: number;
  platform_fee_inr: number;
  net_payout_inr: number;
  payout_batch_saturday: string;
  payout_status: string;
  payout_reference_utr: string | null;
  paid_out_at: string | null;
  created_at: string;
}

export interface SupportedCompanyOut {
  id?: string | null;
  name: string;
  slug: string;
  allowed_email_domains: string[];
  brand_color: string;
  logo_url?: string | null;
  career_portal_url: string;
  verified_referrers_count?: number;
}

export interface InspectUrlResponse {
  reachable: boolean;
  suggested_title: string | null;
  suggested_location: string | null;
  detected_skills: string[];
  detected_job_id: string | null;
  note: string | null;
}

export interface ReferrerEarningsResponse {
  upcoming_saturday: string;
  scheduled_saturday_payout_inr: number;
  total_paid_out_inr: number;
  total_platform_fee_inr: number;
  total_gross_inr: number;
  upi_details: UpiDetailsOut;
  ledger: PayoutLedgerItemOut[];
}

export interface AdminPayoutBatchSummary {
  payout_batch_saturday: string;
  referrers_count: number;
  entries_count: number;
  scheduled_count: number;
  paid_out_count: number;
  total_gross_inr: number;
  total_platform_revenue_inr: number;
  total_net_payout_inr: number;
  batch_status: "pending_settlement" | "partially_settled" | "settled";
}

export interface SettleBatchResponse {
  message: string;
  payout_batch_saturday: string;
  settled_count: number;
  total_settled_inr: number;
  utr_references: string[];
}

export interface GeneratePitchResponse {
  job_id: string;
  endorsement_pitch: string;
  matched_skills: string[];
  missing_keywords: string[];
  source?: "ai" | "template";
  generated_via: string;
}

export interface CompanyDemandOut {
  company_id: string;
  company_name: string;
  company_slug: string;
  demand_count: number;
  verified_referrers_count: number;
  already_requested: boolean;
  invite_url: string | null;
  whatsapp_share_url: string | null;
}

export interface AdminCompanyDemandItem {
  company_id: string;
  company_name: string;
  company_slug: string;
  logo_url: string | null;
  active_jobs_count: number;
  demand_count: number;
}

export interface UserNotificationItem {
  id: string;
  title: string;
  message: string;
  link_url: string | null;
  is_read: boolean;
  created_at: string;
}

export interface InterviewRoundItem {
  round: string;
  topics: string;
}

export interface CompanyInsightOut {
  id: number;
  company_id: string;
  company_name: string;
  contributor_badge: string;
  role_title: string;
  experience_years: number;
  experience_label: string;
  location: string;
  interview_outcome: string;
  difficulty: string;
  rounds_summary: InterviewRoundItem[];
  interview_tips: string;
  base_ctc_lpa: number | null;
  total_ctc_lpa: number | null;
  helpful_count: number;
  upvoted_by_me: boolean;
  created_at: string;
  created_at_iso: string;
}

export interface CompanyInsightsSummaryOut {
  company_id: string;
  company_name: string;
  total_entries: number;
  min_base_ctc_lpa: number | null;
  max_base_ctc_lpa: number | null;
  min_total_ctc_lpa: number | null;
  median_total_ctc_lpa: number | null;
  max_total_ctc_lpa: number | null;
  avg_difficulty: string | null;
  common_rounds: string[];
}

export interface CompanyInsightBenchmarkOut {
  is_estimate: boolean;
  source_label: string;
  role_title: string;
  role_category: string;
  experience_band: string;
  company_tier_label: string;
  min_base_ctc_lpa: number;
  max_base_ctc_lpa: number;
  min_total_ctc_lpa: number;
  max_total_ctc_lpa: number;
  typical_difficulty: string;
  typical_rounds: InterviewRoundItem[];
  prep_tips: string[];
  disclaimer: string;
}

export interface CompanyInsightsListResponse {
  summary: CompanyInsightsSummaryOut;
  items: CompanyInsightOut[];
  benchmark?: CompanyInsightBenchmarkOut | null;
}

export interface CheckoutJobLookupOut {
  id: string;
  company_id: string;
  company_name: string;
  company_slug: string;
  company_logo_url?: string | null;
  external_job_id: string;
  title: string;
  normalized_role: string;
  location: string;
  locations: string[];
  work_mode: string;
  employment_type: string;
  posted_at: string | null;
  min_experience_years: number | null;
  max_experience_years: number | null;
  experience_label: string | null;
  description: string;
  required_skills: string[];
  qualifications: string[];
  source_url: string;
  referral_fee_inr: number;
  gst_rate: number;
  gst_amount_inr: number;
  platform_fee_inr: number;
  total_payable_inr: number;
  is_referral_available: boolean;
  verified_referrers_count: number;
  needs_description_hydration?: boolean;
}

export interface HydrateDescriptionResponse {
  job_id: string;
  hydrated: boolean;
  description: string;
  required_skills: string[];
  qualifications: string[];
  min_experience_years: number | null;
  experience_label: string | null;
  cached_cooldown: boolean;
}
