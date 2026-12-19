# Adding New Hiring Companies to ReferHub (`companies_registry.json`)

ReferHub uses a data-driven JSON registry (`backend/app/fetchers/companies_registry.json`) paired with 5 universal public ATS JSON adapters (`greenhouse`, `lever`, `ashby`, `smartrecruiters`, `workable`) and the two-stage Hybrid AI Scout (`ai_scout`). Every onboarded company automatically inherits central experience parsing (Basic vs. Preferred splitting + seniority floors), India location filtering, SHA-256 `content_hash` deduplication, freshness/retention rules, match scoring, and dynamic UI branding.

---

## Step 1: Add Companies to `companies_registry.json` (or Import via CSV)

Add an entry to `backend/app/fetchers/companies_registry.json`:

```json
{
  "slug": "stripe",
  "name": "Stripe",
  "tier": "all_india",
  "ats_type": "greenhouse",
  "ats_board_token": "stripe",
  "careers_url": "https://stripe.com/jobs/search",
  "corporate_domains": ["stripe.com"],
  "active": true
}
```

Supported `ats_type` values: `"greenhouse"`, `"lever"`, `"ashby"`, `"smartrecruiters"`, `"workable"`, `"ai_scout"`.

To onboard **300–500+ companies in bulk**, import a CSV and switch `INGESTION_SCOPE="all_india"` in `backend/.env`:

```powershell
python -m app.scripts.import_companies_csv path\to\indian_companies.csv
```

---

## Step 2: Sync & Verify Ingestion

Run an admin sync (`POST /api/v1/admin/sync-jobs` or `POST /api/v1/admin/sync-jobs?company_slug=stripe`):

- `is_india_or_india_remote(...)` (`backend/app/fetchers/location_filter.py`) drops non-India postings.
- `AIJobScout` computes SHA-256 `content_hash` and skips LLM calls when unchanged in PostgreSQL (`skipped_unchanged`).
- `normalize_and_upsert_job(...)` / `normalize_and_upsert_batch(...)` (`backend/app/services/job_ingestion_service.py`) computes `experience_min_years`, `experience_max_years`, `seniority_level`, `normalized_role`, and `skills` via `experience_parser.py`, while SQLAlchemy `before_insert`/`before_update` hooks guard direct ORM writes.
- `maintenance_service.py` archives jobs unseen for `7` days or posted `>45` days ago, and hard-purges archived rows `>60` days old.

---

## Step 3: Automatic Frontend, Custom Link & Referrer Inheritance

Without touching React code:
- **`GET /api/v1/companies`** surfaces the new company dynamically in `LandingPage.tsx`, `VerifiedJobsPage.tsx`, `ReferrerVerifyPage.tsx`, and `CustomJobRequestModal.tsx` (with `<CompanyLogo />` falling back to branded initials and zero role counts displayed).
- **`GET /api/v1/jobs`** applies `posted_within_days=30` by default and supports `shortlist_only=True`.
