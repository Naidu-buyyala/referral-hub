# ReferHub — Architecture, How It Works & Roadmap

**Tagline:** *Verified India jobs. Real employee referrals. Zero fake data.*
**Target Infrastructure Cost:** ₹0/month (FastAPI + PostgreSQL 18 + React/Vite + public ATS APIs + pure-Python ATS brain)
**Last Updated:** 25 Dec 2026

> **Think of ReferHub like this (Explain it to a 10-year-old):**
> Applying to a job website alone is like knocking on a giant locked door with 1,000 other kids.
> **ReferHub** does 4 helpful things:
> 1. **Checks which doors are actually open** (30,959 live verified India jobs straight from real company websites — dead links removed!).
> 2. **Checks if your resume fits the door** and helps polish it cleanly (with honest match scores and zero fake words).
> 3. **Finds a real friend inside the building** (verified company employee) to pass your resume in — while holding your money safely in a **piggy bank (escrow)** until proof arrives.
> 4. **Gives you an Interview Cheat Sheet** so you walk in prepared for all 5 rounds.

---

## Live Snapshot (Verified from PostgreSQL)
| Metric | Live Count |
| --- | --- |
| Tracked Active Companies | **6,035** (`2,681` actively hiring in India) |
| Active Verified India Jobs | **30,959** (100% indexed with `jd_requirements` v3) |
| Active Fresher & Internship Roles | **3,202** |
| Active Verified Walk-In Drives | **53** |
| Jobs with Full Official Descriptions (`>=500` chars) | **16,991** (incl. `1,083 / 1,113` Oracle Cloud jobs) |
| Top ATS Integrations | Greenhouse (`2,462`), SmartRecruiters (`1,036`), Zoho Recruit (`878`), AI Scout (`592`), Ashby (`200`), BambooHR (`190`), Rippling (`131`), Lever (`126`) |

---

## 1. Big-Picture System Architecture

```text
  [ Users & Admins in Browser / Mobile App ]
                     |
                     v
   [ React 18 + TypeScript + Vite + Tailwind ]
   (Lazy-loaded Admin chunks • Clean Single-Row Navbar)
                     |
          HTTPS / Bearer JWT / Signed URLs
                     v
   [ FastAPI Backend (Python 3.12 Async) ]
   ├── Auth & Security Guard (require_admin / HMAC uploads)
   ├── Unified 3-Layer ATS Brain (ats_scorer.py — <20ms scoring)
   ├── Resume Tailor & Lossless PDF Parser (pypdf + ReportLab)
   ├── Referral Escrow & 4h Claim / 24h Refund SLA Workers
   └── Job Mailman Ingestion (60+ ATS Adapters + Hydrators)
                     |
                     v
   [ PostgreSQL 18 (referhub_db) + Protected Uploads ]
```

---

## 2. Implemented Features (How Each Piece Works)

### A. Real Jobs Engine ("The Job Mailman")
- **Multi-ATS Ingestion:** Pulls straight from official APIs (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday CXS, Zwayam, Zoho Recruit, Phenom, Oracle Cloud HCM, Google Careers, Atlassian).
- **Polite Full-JD Hydration:**
  - **Phenom** (`phenom.py`): Auto-detects true `/global/en/job` vs `/in/en/job` vs `/us/en/job` locale URLs and hydrates 2-line teasers from official JSON-LD `JobPosting`.
  - **Oracle Cloud HCM** (`oracle_cloud.py`, `oracle.py`, `job_description_hydrator.py`): Calls `recruitingCEJobRequisitionDetails` (per-host `Semaphore(4)`), concatenates `ExternalDescriptionStr`, `ExternalResponsibilitiesStr`, and `ExternalQualificationsStr` without duplicates, and extracts real experience bounds. **1,017** jobs hydrated; **176** confirmed closed requisitions deactivated.
- **Strict Trust Rule:** Dead postings (`404`/`410` or Oracle `items: []`) are automatically deactivated so users never click a closed role. Zero fake experience ranges or placeholder descriptions.
- **Clean City Rollup:** Messy raw locations rolled up into **40 canonical Indian cities** (foreign offices, malls, and street addresses dropped).

### B. Unified Smart Matcher ("The 3-Layer ATS Brain")
- Single source of truth in `backend/app/services/ats_scorer.py` (`match_scorer.py` is a thin facade) — **identical `%` across job cards, shortlist, checkout, and Resume Tailor**.
- Strict reality guards: partial-cloud credit (`0.30x`), word-boundary role families (e.g., `sales` ≠ `salesforce`), primary stack & track mismatch caps, and experience mismatch guardrails (`3 yrs` candidates aren't pushed `10+ yr` / `Staff` / `Director` roles).
- **Sub-second performance:** All `30,959` jobs pre-indexed with `jd_requirements` v3 + 120s shortlist cache (**`3.9s → ~337ms cold / ~20ms cached`**).
- **Pro Default:** Pro users land on **Verified Jobs** with **Resume Shortlist** automatically active (unless explicitly turned off).

### C. Resume Tailor, Walk-Ins & Interview Cheat Sheet
- **Lossless Resume Tailor:** Keeps every uploaded bullet/section intact, removes company names and random prose words from summary suggestions, calculates **exact real `+N%` score deltas**, supports inline editing, green preview-only highlights (clean on download), `Fix All`, and reliable `Revert`.
- **5-Round Interactive Interview Cheat Sheet (₹0, No Fake CTC):** Replaced guessed salary estimates with real company-tier interview guides covering **OA / Coding Screen, Technical Round 1, System Design / LLD, Hiring Manager, and HR Round** with rich question banks across 10 role families.
- **Free Walk-In Drives (`/walk-ins`):** **53** verified physical India drives with date, venue, documents required, and attendance toggle.

### D. Referral Escrow Piggy Bank & 4-Hour Claim Window
- Candidate pays into escrow → Verified company employee claims request → submits proof screenshot → Admin verifies → payout queued.
- **4-Hour Claim Timeout:** If a referrer claims a request and doesn't submit proof within **4 hours**, the system automatically releases the claim, reopens the request for other referrers, and notifies both users.
- **24-Hour SLA Auto-Refund:** Unfulfilled requests automatically refund to wallet/source.
- Zero hardcoded `₹399` referrer-earning promises anywhere in the UI or WhatsApp invites.

### E. Security & Privacy Lockbox (Hardened)
- **Protected File Vault (`/uploads/{bucket}/{filename}`):** Public `StaticFiles` mount removed. Resumes and proof screenshots require a **1-hour HMAC-signed `?t=<exp>.<sig>` URL** or an **authorized Bearer JWT** (owner, admin, or assigned referrer/candidate). Unsigned/bad-signature requests return `401`.
- **Minimal Network Exposure:**
  - `resume_extracted_text` stripped from `GET /api/v1/auth/me` and `GET /api/v1/profile/me`.
  - `referrer_payout_inr` hidden (`null`) from candidate responses.
  - Candidate `email` and `phone` stay masked in Referrer Inbox while a request is `open_for_referrers` (unlock on claim).
  - Public `GET /api/v1/jobs` & `/api/v1/walkins` exclude `first_seen_at`, `last_seen_at`, `review_status`, and `is_active`.
  - `GET /api/v1/companies` omits `allowed_email_domains` unless `?include_domains=true`; `/verified-jobs` loads `limit=40` instead of `5,000`.
  - `503` error handlers sanitized (no DB host/port/exception leaks); `/docs`, `/redoc`, and `/openapi.json` disabled outside development.
- **Frontend Bundle Hygiene:** Admin pages lazy-loaded into separate chunks (main bundle reduced **`704.5 kB → 564.7 kB`**).
- **Clean Navigation:** Single-row navbar (`Verified Jobs`, `Walk-in Drives FREE`, `Become a Referrer`, `Admin` for admins only), with `My Referrals` & `My Profile` neatly tucked inside the Account dropdown.

---

## 3. Database Filing Cabinets (Key Tables)
| Table | What It Stores | Key Columns |
| --- | --- | --- |
| `users` | Accounts & roles | `id`, `email`, `role` (`user`/`admin`), `is_admin`, `wallet_credits_inr`, `invite_code`, `pro_credits_months` |
| `companies` | Career boards & pricing tiers | `id`, `name`, `slug`, `ats_type`, `ats_slug`, `tier`, `active_jobs_count`, `last_sync_status` |
| `jobs` | Live India roles & walk-ins | `id`, `company_id`, `external_job_id`, `title`, `description`, `jd_requirements` (JSONB), `experience_min/max_years`, `is_active`, `is_walkin` |
| `candidate_profiles` | Master profile & resume | `id`, `user_id`, `headline`, `skills`, `total_experience_years`, `resume_file_path`, `resume_extracted_text`, `completion_percentage` |
| `job_resumes` | Per-job tailored resumes | `id`, `user_id`, `job_id`, `base_score`, `tailored_score`, `template_id`, `tailored_sections` (JSONB) |
| `referral_requests` | Escrow lifecycle & claims | `id`, `job_id`, `company_id`, `candidate_id`, `claimed_by_referrer_id`, `status`, `fee_amount_inr`, `expires_at` |
| `payment_transactions` | Razorpay / Wallet / IAP escrow | `id`, `referral_request_id`, `gateway`, `amount_inr`, `escrow_status`, `refund_id` |
| `subscriptions` | ReferHub Pro (`₹49/mo`) | `id`, `user_id`, `plan`, `amount_inr`, `status`, `current_period_end` |
| `user_notifications` | Claim release & waitlist alerts | `id`, `user_id`, `title`, `message`, `link_url`, `is_read` |
| `company_insights` | Community interview experiences | `id`, `company_id`, `role`, `difficulty`, `rounds`, `outcome` |

---

## 4. Roadmap — YET TO BE IMPLEMENTED

### Phase 1.5 — Next Priority (₹0 CAC Growth)
| # | Feature | Status | Why & Plan |
| --- | --- | --- | --- |
| 1 | **`/for-institutes` — College Placement Cells & Telegram Job Alerts** | **Yet to be implemented** | Best ₹0-CAC growth engine! Uses our **3,202** live fresher/intern roles. MVP: landing page + request form (100+ member min, ₹0 free forever for colleges) + Telegram Bot pushing newly synced fresher/intern roles daily to approved student channels (Google Groups optional later). No fake `"5×"` claims. |
| 2 | **Recruiter Shortlist Opt-In Consent Toggle (`/profile`)** | **Yet to be implemented** | Privacy / India DPDP Act readiness: let candidates opt in early (*"Include my anonymized profile in hiring shortlists — hide email/phone/PDF until I accept"*). |

### Phase 2 — Scale & B2B Revenue (Gate-Protected)
| # | Feature | Status | Gate / Trigger |
| --- | --- | --- | --- |
| 3 | **Threshold-Gated Weekly Social Proof Strip** (`"In the last week on ReferHub"`) | **Yet to be implemented** | Show ONLY when real DB counts pass credible thresholds: users joined **`>=100`**, referrers joined **`>=25`**, referrals delivered **`>=50`**. Until then, show real supply stats (`30,959` roles, `6,035` companies, `24h` SLA). |
| 4 | **`/for-companies` — Curated Engineering Shortlists (B2B, starting ₹1,999)** | **Yet to be implemented** | Launch once **`>=500`** active opted-in engineers exist. Reuses `ats_scorer.py` in reverse (1 role brief → up to 100 matching anonymized profiles). MVP: landing page + brief form / manual delivery before building a self-serve recruiter dashboard. |

### Production Security & Engineering Backlog
| # | Feature | Status | Notes |
| --- | --- | --- | --- |
| 5 | **Strict Razorpay Signature Check on Pro Upgrade (`POST /api/v1/subscriptions/verify`)** | **Yet to be implemented** | Required before live paid launch (currently sandbox-friendly for local testing). |
| 6 | **Disable Dev Endpoints in Production (`ENV=production`)** | **Yet to be implemented** | Gate `demo-login`, `dev-simulate-expire`, and `dev_otp_preview` off completely in prod. |
| 7 | **`HttpOnly; Secure; SameSite=Lax` Auth Cookies** | **Yet to be implemented** | Move JWT out of `localStorage` so JavaScript cannot read auth tokens. |
| 8 | **Apple App Store Server Notifications V2 JWS Verification** | **Yet to be implemented** | Enforce full cryptographic certificate-chain validation for `/api/v1/webhooks/apple` in prod. |
| 9 | **`.doc` / `.docx` Resume Upload Support** | **Yet to be implemented** | Currently `.pdf` only. |
| 10 | **Optional Gemini API Key in Production `.env`** | **Yet to be implemented** | Pure-Python / rule-based fallbacks run today at ₹0. |
| 11 | **Scheduled Cron Worker for Playwright Workday/ADP Sync** | **Yet to be implemented** | Run every 12–24h separately from fast ATS API sync. |
| 12 | **Admin-Only Toggle Visibility for `Candidate | Referrer` Switcher** | **Yet to be implemented** | Optionally show the mode toggle only for approved referrers (regular candidates already have `Become a Referrer`). |

---

## 5. How to Regenerate the Presentation PDF
```bash
---

## 9. Phase 1 & Phase 2 Growth, Revenue, Trust & Support Features (2026-12-28)

### New Public & Authenticated Routes
- **`/resume-roast`** (`POST /api/v1/public/resume-roast`): Free, no-login, rate-limited, in-memory PDF ATS roast (flags 2-column layouts, scanned/image PDFs, broken headers, missing sections, and weak metrics; never stores uploaded files). Includes WhatsApp share + **₹49 30-Day Job Hunt Pass** CTA.
- **`/companies/:slug`** (`GET /api/v1/public/companies/{slug}`): Public SEO company hiring page with dynamic `<title>` & meta description, **`Direct ATS Verified · Open X days`** freshness badges, verified referrers count, truthful `median_claim_minutes` (shows `"New"` when `< 3` samples), and 1-click WhatsApp share.
- **`/referrals/custom`** (`POST /api/v1/referrals/custom-link`): Paste any external career/ATS job URL; auto-matches company domain/tier (`₹199 / ₹149 / ₹99`, defaults to `₹99` standard) and routes cleanly into `/referrals/checkout`.
- **`/support`** (`POST /api/v1/support/tickets`, `GET /api/v1/support/my-tickets`): Searchable FAQ accordion, ticket submission form (authenticated or rate-limited public), and `My Tickets` tab.
- **`/admin/support`** (`GET /api/v1/admin/support/tickets`, `PATCH /api/v1/admin/support/tickets/{id}`): Isolated admin-only queue strictly guarded by `require_admin`.

### New Database Schema (`0027_notice_and_auto_renew`, `0028_support_tickets`)
- `candidate_profiles.notice_period`: `"immediate" | "15_days" | "30_days" | "60_days" | "90_days"` (default `"30_days"`). Powers **`Fast-Track · Immediate Joiner`** badges and filter chip inside `Review requests`.
- `subscriptions.auto_renew`: Boolean, default `false` — powers the **One-Time UPI Payment · No Auto-Renew** `₹49` 30-Day Job Hunt Pass.
- `support_tickets`: `id`, `user_id` (nullable FK), `email`, `category`, `referral_request_id` (nullable FK), `subject`, `message`, `status` (`open | in_progress | resolved`), `admin_reply`, `created_at`, `updated_at`.

### Checkout Trust Guardrails (`/referrals/checkout`)
- **Scam-Shield Trust Strip** directly above payment button (*Escrow-Held Guarantee · 24h Auto-Refund via Razorpay*, *Verified Work-Email Referrers · Timestamped ATS Proof*, WhatsApp warning).
- **Required Pre-Referral Duplicate Check** checkbox (*"I confirm I have NOT directly applied to this exact requisition ID in the past 6 months."*).

### New Enterprise ATS Adapters (`ats_sync_service.py`)
- **`oracle_hcm`**: Public Oracle Cloud HCM REST API (`recruitingCEJobRequisitions`) — 112 enterprises mapped.
- **`phenom`**: Public Phenom People `/widgets` JSON API (`ABB`, `Cisco`, `HPE`, `NTT DATA`, `DHL`, `State Street`, etc.) — 92 sites mapped.

---

backend/.venv/Scripts/python.exe backend/scripts/build_architecture_pdf.py
```
Outputs: **`docs/ReferHub_Architecture_and_Features.pdf`**
