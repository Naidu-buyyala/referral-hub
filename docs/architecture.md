# ReferHub — Architecture & Living Feature Tracker

**Target Infrastructure Cost:** ₹0/month (FastAPI + PostgreSQL 16 + React/Vite + free-tier ATS APIs + pure-Python TF-IDF + Gemini free tier fallback)

---

## 1. Executive Overview & Tech Stack
- **Backend:** FastAPI (Python 3.12), SQLAlchemy 2.0 Async, Alembic migrations, `httpx.AsyncClient`, ReportLab PDF generator, `pdfplumber` layout-aware parser.
- **Database:** PostgreSQL 16 (`referhub_db`) — **6,043** companies, **27,000+** active India jobs.
- **Frontend:** React 18 + TypeScript + Vite + Tailwind CSS.
- **Ingestion:** Continuous `asyncio.Queue` worker pool (80 balanced workers, per-ATS semaphores, streaming DB flusher) + Playwright fallback for WAF-blocked Workday/ADP portals.
- **Payments & Growth:** Razorpay sandbox escrow (`tier_1`: ₹199 / ₹150 payout, `tier_2`/`tier_3`: ₹149 / ₹110, `standard`: ₹99 / ₹70), ReferHub Pro (`₹49/mo`), Invite-a-Friend (`+30 days` Pro reward).

---

## 2. User Architecture (Candidate & Referrer Dual-Role Flow)
- Auth (`role = "user"`, normal `/login` & `/register`)
- Job & Walk-In Discovery (URL-persisted filters, tier pricing badges)
- 3-Layer Hybrid ATS Scorer (`compute_ats_score` — single source of truth, strict overlap caps)
- Live Editable PDF-First Resume Tailor (`/jobs/:id/tailor-resume`, 4 ATS templates: `market`, `classic`, `modern`, `executive`, preview-only green highlights, `Fix All` / `Revert`)
- Dual-Role Manage Referrals (`My requests` / `Review requests`, `candidate_id != current_user.id` self-referral block)
- Unified Resume & Shortlist Card + Tiered Escrow Checkout (`/referrals/checkout`)
- Pro Subscription (`₹49/mo`) & Invite-a-Friend Growth Loop

---

## 3. Admin Architecture (Strictly Isolated)
- Dedicated **`/admin/login`** page (blocks normal users with `403 Unauthorized`)
- Standalone Admin account (`role = "admin"`, `is_admin = True`) provisioned via `backend/scripts/create_admin.py`
- **`require_admin`** dependency on all `/api/v1/admin/*` routes (`403` for normal users)
- **`require_non_admin_user`** dependency blocking admins from candidate/referrer flows (`create-order`, `claim`, `subscriptions/create-order`)
- `/admin/ingest` Console (paginated 50/page, live polling banner, `Cancel Sync`, 1-click company sync)
- Company Tier Manager & Escrow Operations / Payout Verification

---

## 4. Database Schema Summary
| Table | Purpose | Key Columns |
| --- | --- | --- |
| `users` | Auth & role isolation | `id`, `email`, `role` (`user`/`admin`), `is_admin`, `wallet_credits_inr`, `invite_code`, `pro_credits_months` |
| `companies` | ATS boards & tier pricing | `id`, `name`, `slug`, `ats_type`, `ats_slug`, `tier`, `referral_fee_inr`, `last_sync_status`, `last_sync_message` |
| `jobs` | Active India openings | `id`, `company_id`, `external_job_id`, `title`, `locations`, `skills`, `jd_requirements` (JSONB), `is_active`, `is_walkin` |
| `subscriptions` | Pro plan state | `id`, `user_id`, `plan`, `amount_inr`, `status`, `current_period_end` |
| `job_resumes` | Tailored resumes per job | `id`, `user_id`, `job_id`, `base_score`, `tailored_score`, `template_id`, `tailored_sections` (JSONB), `interview_prep` (JSONB) |
| `referral_requests` | Escrow & claims | `id`, `job_id`, `company_id`, `candidate_id`, `claimed_by_referrer_id`, `job_resume_id`, `status`, `fee_amount_inr`, `skip_reason` |
| `candidate_profiles` | Master profile & resume | `id`, `user_id`, `headline`, `skills`, `resume_file_path`, `resume_extracted_text`, `current_salary_lpa`, `expected_salary_lpa` |

---

## 5. Living Feature Tracker
| Module | Feature | Status | Notes |
| --- | --- | --- | --- |
| Auth & Security | Strict `role` (`user`/`admin`) isolation | Fixed/Upgraded | Migration `0026`, `require_admin`, `require_non_admin_user`, `/admin/login`, `create_admin.py` |
| Ingestion | Continuous `asyncio.Queue` bulk sync | Implemented | 6,043 companies, 27,000+ India jobs, SmartRecruiters `country=in` fix |
| Ingestion | WAF fallback (`playwright_workday`, `scout_indexed`) | Implemented | Target & ADP verified via headless Playwright |
| Ingestion | `ai_scout` safe skip & diagnostics | Fixed/Upgraded | Preserves active India jobs for Qualcomm, Oracle, Google, Cisco, etc. |
| ATS Scorer | 3-Layer Hybrid ATS Engine | Fixed/Upgraded | `jd_requirements` cache, proof-of-use weighting, pure-Python TF-IDF |
| ATS Scorer | Strict Skill-Overlap Reality Caps | Fixed/Upgraded | `0%→35%`, `<30%→49%`, `<50%→64%`, `<75%→79%`, `≥75%→80–95+` |
| Resume Parser | Hybrid Layout-Aware PDF Parser | Fixed/Upgraded | `pdfplumber` column split, heading blocklist, OCR fallback `<100` chars |
| Resume Tailor | Live Editable A4 Canvas + Green Diff | Implemented | Preview-only highlights, `Fix All`, `Revert`, `Revert All`, multi-section cards |
| Resume Tailor | 4 ATS PDF Templates | Implemented | `market` (FAANG/Jake's), `classic`, `modern`, `executive` |
| Checkout | Unified Resume & Shortlist Card | Implemented | Single `ATS Score` badge + dynamic `₹199 / ₹149 / ₹99` tier pricing + tailored PDF snapshot |
| Referrals | Dual-Role `My requests` / `Review requests` | Implemented | Self-referral guard (`candidate_id != current_user.id`), clean status labels |
| Growth | Pro (`₹49/mo`) & Invite-a-Friend Loop | Implemented | `+30 days` Pro reward on friend's first completed referral |
| Docs | Living Architecture & Features PDF | Fixed/Upgraded | Generated via `backend/scripts/build_architecture_pdf.py` |
| Upload | `.doc` / `.docx` resume upload support | Planned | Currently `.pdf` only |
| AI | Optional Gemini API key in prod `.env` | Planned | Rule-based fallbacks active today at ₹0 |
| Infra | Cron schedule for Playwright Workday worker | Planned | Run every 12–24h separately from fast ATS sync |
