"""Build `docs/ReferHub_Architecture_and_Features.pdf` from structured architecture definitions."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT_PDF = REPO_ROOT / "docs" / "ReferHub_Architecture_and_Features.pdf"


def _box_diagram(title: str, steps: list[str], fill_hex: str, border_hex: str) -> Table:
    """Render a clean horizontal/wrapped flow diagram as a styled ReportLab table."""
    row = []
    for i, s in enumerate(steps):
        row.append(
            Paragraph(
                f"<b>{s}</b>",
                ParagraphStyle("Box", fontName="Helvetica", fontSize=7.4, leading=9.5, alignment=1, textColor=colors.HexColor("#0F172A")),
            )
        )
        if i < len(steps) - 1:
            row.append(
                Paragraph(
                    "<b>&rarr;</b>",
                    ParagraphStyle("Arr", fontName="Helvetica-Bold", fontSize=10, alignment=1, textColor=colors.HexColor(border_hex)),
                )
            )
    col_w = 500.0
    n_boxes = len(steps)
    n_arrows = n_boxes - 1
    arrow_w = 14.0
    box_w = (col_w - n_arrows * arrow_w) / n_boxes
    widths = []
    for i in range(n_boxes):
        widths.append(box_w)
        if i < n_boxes - 1:
            widths.append(arrow_w)

    t = Table([row], colWidths=widths)
    style_cmds = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(n_boxes):
        col = i * 2
        style_cmds.extend([
            ("BACKGROUND", (col, 0), (col, 0), colors.HexColor(fill_hex)),
            ("BOX", (col, 0), (col, 0), 0.9, colors.HexColor(border_hex)),
        ])
    t.setStyle(TableStyle(style_cmds))
    return t


def build_pdf(out_path: Path = OUT_PDF) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=0.5 * inch,
        rightMargin=0.5 * inch,
        topMargin=0.48 * inch,
        bottomMargin=0.48 * inch,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("Title", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=19, textColor=colors.HexColor("#0F172A"), spaceAfter=3)
    sub_st = ParagraphStyle("Sub", parent=styles["Normal"], fontName="Helvetica", fontSize=9.2, textColor=colors.HexColor("#475569"), spaceAfter=8)
    h2_st = ParagraphStyle("H2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=colors.HexColor("#1E3A8A"), spaceBefore=12, spaceAfter=4)
    body_st = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=8.7, leading=12, textColor=colors.HexColor("#1E293B"), spaceAfter=4)
    cell_st = ParagraphStyle("Cell", parent=styles["Normal"], fontName="Helvetica", fontSize=7.8, leading=10.2, textColor=colors.HexColor("#1E293B"))
    hdr_st = ParagraphStyle("Hdr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.0, textColor=colors.white)

    story = []
    story.append(Paragraph("ReferHub — Architecture &amp; Living Feature Tracker", title_st))
    story.append(
        Paragraph(
            f"Generated {datetime.now().strftime('%d %b %Y, %H:%M')} &nbsp;|&nbsp; Source: docs/architecture.md &nbsp;|&nbsp; Infra Target: Rs. 0/month",
            sub_st,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1E3A8A"), spaceAfter=8))

    # 1. Executive Overview & Tech Stack
    story.append(Paragraph("1. Executive Overview &amp; Tech Stack", h2_st))
    story.append(
        Paragraph(
            "<b>Backend:</b> FastAPI (Python 3.12), SQLAlchemy 2.0 Async, Alembic, httpx, ReportLab PDF, pdfplumber layout-aware parser. "
            "<b>Database:</b> PostgreSQL 16 (referhub_db) — 6,043 companies, 27,000+ active India jobs. "
            "<b>Frontend:</b> React 18, TypeScript, Vite, Tailwind CSS. "
            "<b>Ingestion:</b> Continuous asyncio.Queue worker pool (80 balanced workers) + Playwright WAF fallback (Target, ADP). "
            "<b>Payments &amp; Growth:</b> Razorpay sandbox escrow (Tier 1: Rs.199, Tier 2/3: Rs.149, Standard: Rs.99), Pro Plan (Rs.49/mo), Invite-a-Friend (+30 days).",
            body_st,
        )
    )

    # 2. User Architecture
    story.append(Paragraph("2. User Architecture (Candidate &amp; Referrer Dual-Role Flow)", h2_st))
    story.append(
        _box_diagram(
            "User Flow",
            [
                "User Auth\n(role='user')",
                "Jobs &amp; Walk-Ins\n(URL Filters)",
                "3-Layer Hybrid\nATS Scorer",
                "Live Resume\nTailor (4 Tpls)",
                "My / Review\nRequests",
                "Escrow Checkout\n&amp; Pro (Rs.49)",
            ],
            "#EEF2FF",
            "#4338CA",
        )
    )
    story.append(Spacer(1, 5))
    story.append(
        Paragraph(
            "Single account supports both requesting referrals (My requests) and referring peers (Review requests, with candidate_id != current_user.id self-referral guard). "
            "Pro unlocks full ATS breakdown, live editable A4 tailor canvas with preview-only green highlights, 4 ATS templates (Top Market / FAANG, Classic, Modern, Executive), and Interview Prep.",
            body_st,
        )
    )

    # 3. Admin Architecture
    story.append(Paragraph("3. Admin Architecture (Strictly Isolated)", h2_st))
    story.append(
        _box_diagram(
            "Admin Flow",
            [
                "/admin/login\n(role='admin')",
                "require_admin\nAPI Guard (403)",
                "/admin/ingest\n6,043+ Sync",
                "Company Tiers\n(Rs.199/149/99)",
                "Escrow Verify\n&amp; Payouts",
            ],
            "#F1F5F9",
            "#0F172A",
        )
    )
    story.append(Spacer(1, 5))
    story.append(
        Paragraph(
            "Admin accounts are provisioned strictly via backend/scripts/create_admin.py (role='admin', is_admin=True). "
            "Normal users receive 403 Forbidden on /api/v1/admin/* and cannot see admin links. "
            "Admin accounts are blocked via require_non_admin_user from requesting referrals, claiming referrals, or subscribing to Pro.",
            body_st,
        )
    )

    # 4. Database Schema Summary
    story.append(Paragraph("4. Database Schema Summary", h2_st))
    schema_rows = [
        [Paragraph("Table", hdr_st), Paragraph("Purpose", hdr_st), Paragraph("Key Columns", hdr_st)],
        [Paragraph("<b>users</b>", cell_st), Paragraph("Auth &amp; role isolation", cell_st), Paragraph("id, email, role (user/admin), is_admin, wallet_credits_inr, invite_code, pro_credits_months", cell_st)],
        [Paragraph("<b>companies</b>", cell_st), Paragraph("ATS boards &amp; tier pricing", cell_st), Paragraph("id, name, slug, ats_type, ats_slug, tier, referral_fee_inr, last_sync_status, last_sync_message", cell_st)],
        [Paragraph("<b>jobs</b>", cell_st), Paragraph("Active India openings", cell_st), Paragraph("id, company_id, external_job_id, title, locations, skills, jd_requirements (JSONB), is_active, is_walkin", cell_st)],
        [Paragraph("<b>subscriptions</b>", cell_st), Paragraph("Pro plan state", cell_st), Paragraph("id, user_id, plan, amount_inr, status, current_period_end", cell_st)],
        [Paragraph("<b>job_resumes</b>", cell_st), Paragraph("Tailored resumes per job", cell_st), Paragraph("id, user_id, job_id, base_score, tailored_score, template_id, tailored_sections, interview_prep", cell_st)],
        [Paragraph("<b>referral_requests</b>", cell_st), Paragraph("Escrow &amp; claims", cell_st), Paragraph("id, job_id, company_id, candidate_id, claimed_by_referrer_id, job_resume_id, status, fee_amount_inr", cell_st)],
        [Paragraph("<b>candidate_profiles</b>", cell_st), Paragraph("Master profile &amp; resume", cell_st), Paragraph("id, user_id, headline, skills, resume_file_path, resume_extracted_text, current/expected_salary_lpa", cell_st)],
    ]
    st = Table(schema_rows, colWidths=[105, 130, 288])
    st.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(st)

    # 5. Living Feature Tracker
    story.append(Paragraph("5. Living Feature Tracker", h2_st))
    tracker_rows = [
        [Paragraph("Module", hdr_st), Paragraph("Feature", hdr_st), Paragraph("Status", hdr_st), Paragraph("Notes", hdr_st)],
        [Paragraph("Auth &amp; Security", cell_st), Paragraph("Strict role (user/admin) isolation", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("Migration 0026, require_admin, require_non_admin_user, /admin/login, create_admin.py", cell_st)],
        [Paragraph("Ingestion", cell_st), Paragraph("Continuous asyncio.Queue bulk sync", cell_st), Paragraph("Implemented", cell_st), Paragraph("6,043 companies, 27,000+ India jobs, SmartRecruiters country=in fix", cell_st)],
        [Paragraph("Ingestion", cell_st), Paragraph("WAF fallback (Playwright / Scout)", cell_st), Paragraph("Implemented", cell_st), Paragraph("Target &amp; ADP verified via headless Playwright", cell_st)],
        [Paragraph("Ingestion", cell_st), Paragraph("ai_scout safe skip &amp; diagnostics", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("Preserves active India jobs (Qualcomm, Oracle, Google, Cisco, etc.)", cell_st)],
        [Paragraph("ATS Scorer", cell_st), Paragraph("3-Layer Hybrid ATS Engine", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("jd_requirements cache, proof-of-use weighting, pure-Python TF-IDF", cell_st)],
        [Paragraph("ATS Scorer", cell_st), Paragraph("Strict skill-overlap reality caps", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("0%->35%, &lt;30%->49%, &lt;50%->64%, &lt;75%->79%, &gt;=75%->80-95+", cell_st)],
        [Paragraph("Resume Parser", cell_st), Paragraph("Hybrid layout-aware PDF parser", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("pdfplumber column split, heading blocklist, OCR fallback &lt;100 chars", cell_st)],
        [Paragraph("Resume Tailor", cell_st), Paragraph("Live editable A4 canvas + green diff", cell_st), Paragraph("Implemented", cell_st), Paragraph("Preview-only highlights, Fix All, Revert, Revert All, multi-section cards", cell_st)],
        [Paragraph("Resume Tailor", cell_st), Paragraph("4 ATS PDF templates", cell_st), Paragraph("Implemented", cell_st), Paragraph("Top Market (FAANG/Jake's), Classic, Modern, Executive", cell_st)],
        [Paragraph("Checkout", cell_st), Paragraph("Unified Resume &amp; Shortlist card", cell_st), Paragraph("Implemented", cell_st), Paragraph("Single ATS score badge + dynamic Rs.199/149/99 tier pricing", cell_st)],
        [Paragraph("Referrals", cell_st), Paragraph("Dual-role My / Review requests", cell_st), Paragraph("Implemented", cell_st), Paragraph("Self-referral guard, clean status labels", cell_st)],
        [Paragraph("Growth", cell_st), Paragraph("Pro (Rs.49/mo) &amp; Invite-a-Friend", cell_st), Paragraph("Implemented", cell_st), Paragraph("+30 days Pro reward on friend's first completed referral", cell_st)],
        [Paragraph("Docs", cell_st), Paragraph("Living Architecture &amp; Features PDF", cell_st), Paragraph("<b>Fixed/Upgraded</b>", cell_st), Paragraph("Regenerate via backend/scripts/build_architecture_pdf.py", cell_st)],
        [Paragraph("Upload", cell_st), Paragraph(".doc / .docx resume upload support", cell_st), Paragraph("Planned", cell_st), Paragraph("Currently .pdf only", cell_st)],
        [Paragraph("AI", cell_st), Paragraph("Optional Gemini API key in prod .env", cell_st), Paragraph("Planned", cell_st), Paragraph("Rule-based fallbacks active at Rs.0", cell_st)],
        [Paragraph("Infra", cell_st), Paragraph("Cron for Playwright Workday worker", cell_st), Paragraph("Planned", cell_st), Paragraph("Run every 12-24h separately from fast ATS sync", cell_st)],
    ]
    tt = Table(tracker_rows, colWidths=[78, 138, 78, 229])
    tt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(tt)

    # 6. Maintenance Rule
    story.append(Paragraph("6. Maintenance Rule", h2_st))
    story.append(
        Paragraph(
            "Every time a feature, route, DB column, or architectural flow is modified, update <b>docs/architecture.md</b> "
            "and re-run <b>python backend/scripts/build_architecture_pdf.py</b> to keep <b>docs/ReferHub_Architecture_and_Features.pdf</b> current.",
            body_st,
        )
    )

    doc.build(story)
    return out_path


if __name__ == "__main__":
    p = build_pdf()
    print(f"Generated {p} ({p.stat().st_size} bytes)")
