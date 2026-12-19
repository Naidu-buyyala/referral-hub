from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

WorkplaceType = Literal["On-site", "Hybrid", "Remote", "Not Specified"]
CompanyStatus = Literal["success", "partial", "error"]
SortByOption = Literal["newest", "company_asc", "title_asc", "exp_asc", "exp_desc"]

ROLE_CATEGORIES: tuple[str, ...] = (
    "Backend",
    "Frontend",
    "Full Stack",
    "AI / ML",
    "Data Engineering & Analytics",
    "DevOps & Cloud",
    "Mobile",
    "Security",
    "Product & Design",
    "QA / SDET",
    "Other",
)


class RawJobPosting(BaseModel):
    """Unnormalized job payload emitted by company fetchers and custom submissions.

    Fetchers MUST return raw fields only; derived fields such as experience bounds,
    seniority level, normalized role, and skill tags are computed centrally.
    """

    model_config = ConfigDict(extra="forbid")

    external_job_id: str
    company_name: str
    title: str
    description: str | None = None
    locations: list[str] = Field(default_factory=list)
    workplace_type: WorkplaceType = "Not Specified"
    raw_experience_text: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    skills_hint: list[str] = Field(default_factory=list)
    apply_url: str
    posted_at: str | None = None
    content_hash: str | None = None
    is_walkin: bool = False
    walkin_date: date | None = None
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None
    walkin_documents_required: list[str] | None = None
    walkin_poc_details: str | None = None
    walkin_category: str | None = None
    source_post_url: str | None = None
    review_status: str = "approved"


class NormalizedJob(BaseModel):
    """Unified normalized job posting schema across all career portals."""

    external_job_id: str
    company_name: str
    title: str
    description: str | None = None
    normalized_role: str = "Other"
    seniority_level: str | None = None
    locations: list[str] = Field(default_factory=list)
    city_names: list[str] = Field(default_factory=list)
    workplace_type: WorkplaceType = "Not Specified"
    experience_range: str | None = None
    experience_min_years: int | None = None
    experience_max_years: int | None = None
    experience_label: str | None = None
    skills: list[str] = Field(default_factory=list)
    apply_url: str
    posted_at: str | None = None
    content_hash: str | None = None
    is_walkin: bool = False
    walkin_date: date | None = None
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None
    walkin_documents_required: list[str] | None = None
    walkin_poc_details: str | None = None
    walkin_category: str | None = None
    source_post_url: str | None = None
    review_status: str = "approved"


class CompanyTelemetry(BaseModel):
    """Per-company ingestion execution telemetry."""

    company: str
    status: CompanyStatus
    jobs_fetched: int = 0
    fetched: int = 0
    india_matched: int = 0
    new_inserted: int = 0
    updated: int = 0
    skipped_unchanged: int = 0
    archived: int = 0
    total_available: int | None = None
    latency_ms: int = 0
    error_message: str | None = None
    diagnostic_code: str | None = None


class SyncSummary(BaseModel):
    """PostgreSQL persistence summary returned after ingestion."""

    inserted: int = 0
    updated: int = 0
    skipped_unchanged: int = 0
    marked_inactive: int = 0
    purged_archived: int = 0
    total_active: int = 0
    persisted_to_db: bool = True
    db_error: str | None = None


class IngestResultPayload(BaseModel):
    """Response payload for both ingestion run and cached preview endpoints."""

    last_run_at: str | None = None
    total_jobs: int = 0
    telemetry: list[CompanyTelemetry] = Field(default_factory=list)
    sync_summary: SyncSummary | None = None
    jobs: list[NormalizedJob] = Field(default_factory=list)


class JobCardOut(BaseModel):
    """Database-backed job card returned by GET /api/v1/jobs."""

    id: UUID
    company_id: UUID
    company_name: str
    company_slug: str
    verified_referrers_count: int = 0
    insights_count: int = 0
    external_job_id: str
    title: str
    normalized_role: str
    seniority_level: str | None = None
    locations: list[str]
    workplace_type: str
    experience_min_years: int | None = None
    experience_max_years: int | None = None
    experience_label: str | None = None
    skills: list[str]
    apply_url: str
    posted_at: datetime | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    is_active: bool
    match_score: int | None = None
    is_walkin: bool = False
    walkin_date: date | None = None
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None
    walkin_documents_required: list[str] | None = None
    walkin_poc_details: str | None = None
    walkin_category: str | None = None
    source_post_url: str | None = None
    review_status: str = "approved"
    attendee_count: int = 0
    user_attending: bool = False


class JobDetailOut(JobCardOut):
    """Full job detail response for GET /api/v1/jobs/{job_id}."""

    career_portal_url: str
    company_logo_url: str | None = None
    employment_type: str = "Full-time"
    description: str | None = None
    about_description: str | None = None
    qualifications: list[str] = Field(default_factory=list)
    needs_description_hydration: bool = False


class CompanyPublicOut(BaseModel):
    """Dynamic company directory item returned by GET /api/v1/companies."""

    id: UUID | None = None
    name: str
    slug: str
    logo_url: str | None = None
    brand_color: str = "#4F46E5"
    career_portal_url: str
    allowed_email_domains: list[str] = Field(default_factory=list)
    verified_referrers_count: int = 0
    insights_count: int = 0


class PaginatedJobsResponse(BaseModel):
    """Paginated response for GET /api/v1/jobs."""

    items: list[JobCardOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class CompanyFacetItem(BaseModel):
    name: str
    slug: str
    count: int
    verified_referrers_count: int = 0
    insights_count: int = 0
    logo_url: str | None = None


class RoleFacetItem(BaseModel):
    role: str
    count: int


class LocationFacetItem(BaseModel):
    city: str
    count: int


class WorkplaceFacetItem(BaseModel):
    type: str
    count: int


class SkillFacetItem(BaseModel):
    skill: str
    count: int


class JobsFacetsResponse(BaseModel):
    """Aggregated filter facets from PostgreSQL."""

    companies: list[CompanyFacetItem] = Field(default_factory=list)
    roles: list[RoleFacetItem] = Field(default_factory=list)
    locations: list[LocationFacetItem] = Field(default_factory=list)
    workplace_types: list[WorkplaceFacetItem] = Field(default_factory=list)
    top_skills: list[SkillFacetItem] = Field(default_factory=list)
    walkin_count: int = 0


class InspectUrlRequest(BaseModel):
    apply_url: HttpUrl
    company_slug: str | None = None
    company_name: str | None = None


class InspectUrlResponse(BaseModel):
    reachable: bool
    suggested_title: str | None = None
    suggested_location: str | None = None
    detected_skills: list[str] = Field(default_factory=list)
    detected_job_id: str | None = None
    note: str | None = None


class CheckoutJobLookupOut(BaseModel):
    """Full job summary & itemized fee breakdown for /referrals/checkout."""

    id: UUID
    company_id: UUID
    company_name: str
    company_slug: str
    company_logo_url: str | None = None
    external_job_id: str
    title: str
    normalized_role: str
    location: str
    locations: list[str] = Field(default_factory=list)
    work_mode: str = "Not Specified"
    employment_type: str = "Full-time"
    posted_at: str | None = None
    min_experience_years: int | None = None
    max_experience_years: int | None = None
    experience_label: str | None = None
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    source_url: str
    referral_fee_inr: float
    gst_rate: float = 0.18
    gst_amount_inr: float
    platform_fee_inr: float = 0.0
    total_payable_inr: float
    is_referral_available: bool = False
    verified_referrers_count: int = 0
    needs_description_hydration: bool = False


class HydrateDescriptionResponse(BaseModel):
    """Result payload for POST /api/v1/jobs/{job_id}/hydrate-description."""

    job_id: UUID
    hydrated: bool
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    min_experience_years: int | None = None
    experience_label: str | None = None
    cached_cooldown: bool = False
