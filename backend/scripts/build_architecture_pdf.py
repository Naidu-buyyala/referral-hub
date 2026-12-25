"""Build presentation-ready, kid-friendly `docs/ReferHub_Architecture_and_Features.pdf`."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT_PDF = REPO_ROOT / "docs" / "ReferHub_Architecture_and_Features.pdf"

# Brand palette
NAVY = colors.HexColor("#0F172A")
INDIGO = colors.HexColor("#4338CA")
INDIGO_SOFT = colors.HexColor("#EEF2FF")
INDIGO_BORDER = colors.HexColor("#A5B4FC")
EMERALD = colors.HexColor("#059669")
EMERALD_SOFT = colors.HexColor("#ECFDF5")
EMERALD_BORDER = colors.HexColor("#6EE7B7")
AMBER = colors.HexColor("#B45309")
AMBER_SOFT = colors.HexColor("#FFFBEB")
AMBER_BORDER = colors.HexColor("#FCD34D")
SLATE_SOFT = colors.HexColor("#F8FAFC")
SLATE_LIGHT = colors.HexColor("#F1F5F9")
SLATE_BORDER = colors.HexColor("#CBD5E1")
TEXT = colors.HexColor("#1E293B")
MUTED = colors.HexColor("#475569")
WHITE = colors.white

PAGE_W = A4[0] - 1.0 * inch  # usable width (~523 pt)


def _flow_row(steps: list[tuple[str, str]], fill: colors.Color, border: colors.Color) -> Table:
    """Render a crisp horizontal step-by-step diagram with titles + tiny subtitles."""
    n = len(steps)
    arrow_w = 14.0
    box_w = (PAGE_W - (n - 1) * arrow_w) / n
    cells = []
    widths = []
    title_st = ParagraphStyle("FT", fontName="Helvetica-Bold", fontSize=7.4, leading=9.2, alignment=1, textColor=NAVY)
    sub_st = ParagraphStyle("FS", fontName="Helvetica", fontSize=6.6, leading=8.2, alignment=1, textColor=MUTED)
    arr_st = ParagraphStyle("FA", fontName="Helvetica-Bold", fontSize=11, alignment=1, textColor=border)
    for i, (t, s) in enumerate(steps):
        cells.append([Paragraph(t, title_st), Paragraph(s, sub_st)])
        widths.append(box_w)
        if i < n - 1:
            cells.append(Paragraph("&rarr;", arr_st))
            widths.append(arrow_w)
    tbl = Table([cells], colWidths=widths)
    cmds = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(n):
        c = i * 2
        cmds.extend([
            ("BACKGROUND", (c, 0), (c, 0), fill),
            ("BOX", (c, 0), (c, 0), 1.0, border),
            ("ROUNDEDCORNERS", [4, 4, 4, 4]),
        ])
    tbl.setStyle(TableStyle(cmds))
    return tbl


def _system_diagram() -> Drawing:
    """Vector diagram showing how ReferHub's front door, brain, vault, and mailman connect."""
    w, h = 520, 175
    d = Drawing(w, h)

    def box(x, y, bw, bh, title, sub, fill, stroke, tcol=NAVY):
        d.add(Rect(x, y, bw, bh, rx=6, ry=6, fillColor=fill, strokeColor=stroke, strokeWidth=1.2))
        d.add(String(x + bw / 2, y + bh - 16, title, fontName="Helvetica-Bold", fontSize=8.0, fillColor=tcol, textAnchor="middle"))
        for idx, line in enumerate(sub.split("\n")):
            d.add(String(x + bw / 2, y + bh - 29 - idx * 9.5, line, fontName="Helvetica", fontSize=6.5, fillColor=MUTED if tcol == NAVY else WHITE, textAnchor="middle"))

    def arrow(x1, y1, x2, y2, col=INDIGO):
        d.add(Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=1.2))
        if x2 > x1 and y1 == y2:
            d.add(Polygon([x2, y2, x2 - 5, y2 + 3, x2 - 5, y2 - 3], fillColor=col, strokeColor=col))
        elif y2 < y1 and x1 == x2:
            d.add(Polygon([x2, y2, x2 - 3, y2 + 5, x2 + 3, y2 + 5], fillColor=col, strokeColor=col))
        elif y2 > y1 and x1 == x2:
            d.add(Polygon([x2, y2, x2 - 3, y2 - 5, x2 + 3, y2 - 5], fillColor=col, strokeColor=col))

    # Top row: Users + React Frontend + FastAPI Backend + External ATS
    box(8, 108, 108, 54, "Users & Referrers", "Web Browser / Mobile\nAdmins (separate chunk)", INDIGO_SOFT, INDIGO_BORDER)
    box(138, 108, 122, 54, "React + Vite UI", "Single-Row Navbar\nJobs, Tailor, Cheat Sheet", INDIGO_SOFT, INDIGO)
    box(282, 108, 126, 54, "FastAPI Backend", "Security + ATS Brain\nEscrow + 4h Claim SLA", colors.HexColor("#E0E7FF"), INDIGO)
    box(428, 108, 86, 54, "Company Portals", "Oracle, Phenom,\nGreenhouse, etc.", EMERALD_SOFT, EMERALD_BORDER)

    arrow(116, 135, 138, 135, INDIGO)
    arrow(260, 135, 282, 135, INDIGO)
    arrow(408, 135, 428, 135, EMERALD)

    # Bottom row: Postgres, Protected Uploads, Telegram Bot (Planned), B2B Shortlists (Planned)
    box(8, 18, 130, 58, "PostgreSQL 18", "6,035 Companies\n30,959 Live India Jobs\njd_requirements v3", SLATE_LIGHT, NAVY)
    box(156, 18, 118, 58, "Locked File Vault", "Resumes & Proof PDFs\n1-hr HMAC Signed URLs", SLATE_LIGHT, colors.HexColor("#334155"))
    box(292, 18, 112, 58, "Telegram Bot (NEXT)", "Phase 1.5 • Rs.0 CAC\n3,202 Fresher/Intern\nDaily Alerts to Colleges", AMBER_SOFT, AMBER_BORDER)
    box(420, 18, 94, 58, "For Companies", "Phase 2 • Rs.1,999+\nReverse ATS Match\n(500+ opt-in gate)", AMBER_SOFT, AMBER_BORDER)

    # Vertical connectors from FastAPI down
    d.add(Line(315, 108, 315, 92, strokeColor=INDIGO, strokeWidth=1.0))
    d.add(Line(73, 92, 467, 92, strokeColor=INDIGO, strokeWidth=1.0))
    arrow(73, 92, 73, 76, NAVY)
    arrow(215, 92, 215, 76, NAVY)
    arrow(348, 92, 348, 76, AMBER)
    arrow(467, 92, 467, 76, AMBER)

    d.add(String(260, 3, "Solid boxes = LIVE TODAY    |    Amber boxes = YET TO BE IMPLEMENTED (Roadmap)", fontName="Helvetica-Bold", fontSize=6.7, fillColor=MUTED, textAnchor="middle"))
    return d


def _kpi_card(num: str, label: str, sub: str, accent: colors.Color, bg: colors.Color) -> Table:
    num_st = ParagraphStyle("KN", fontName="Helvetica-Bold", fontSize=15, leading=18, alignment=1, textColor=accent)
    lbl_st = ParagraphStyle("KL", fontName="Helvetica-Bold", fontSize=7.4, leading=9.2, alignment=1, textColor=NAVY)
    sub_st = ParagraphStyle("KS", fontName="Helvetica", fontSize=6.2, leading=7.6, alignment=1, textColor=MUTED)
    t = Table([[Paragraph(num, num_st)], [Paragraph(label, lbl_st)], [Paragraph(sub, sub_st)]], colWidths=[(PAGE_W - 24) / 4])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("LINEABOVE", (0, 0), (-1, 0), 2.5, accent),
        ("BOX", (0, 0), (-1, -1), 0.6, SLATE_BORDER),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _callout(title: str, body: str, bg: colors.Color, accent: colors.Color, body_st: ParagraphStyle) -> Table:
    t_st = ParagraphStyle("CT", fontName="Helvetica-Bold", fontSize=8.6, leading=11, textColor=accent, spaceAfter=2)
    tbl = Table([[Paragraph(title, t_st)], [Paragraph(body, body_st)]], colWidths=[PAGE_W])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("LINEBEFORE", (0, 0), (0, -1), 3.2, accent),
        ("BOX", (0, 0), (-1, -1), 0.5, SLATE_BORDER),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    return tbl


def _styled_table(headers: list[str], rows: list[list[str]], col_widths: list[float], hdr_bg: colors.Color = NAVY, pad_v: float = 4.0) -> Table:
    h_st = ParagraphStyle("TH", fontName="Helvetica-Bold", fontSize=7.4, leading=9.5, textColor=WHITE)
    c_st = ParagraphStyle("TC", fontName="Helvetica", fontSize=7.2, leading=9.4, textColor=TEXT)
    data = [[Paragraph(h, h_st) for h in headers]]
    for r in rows:
        data.append([Paragraph(c, c_st) for c in r])
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SLATE_SOFT]),
        ("GRID", (0, 0), (-1, -1), 0.4, SLATE_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return tbl


def _draw_footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(SLATE_BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(0.5 * inch, 0.42 * inch, A4[0] - 0.5 * inch, 0.42 * inch)
    canvas.setFont("Helvetica", 7.2)
    canvas.setFillColor(MUTED)
    canvas.drawString(0.5 * inch, 0.27 * inch, "ReferHub  |  Architecture, How It Works & Roadmap  |  Zero Fake Data")
    canvas.drawRightString(A4[0] - 0.5 * inch, 0.27 * inch, f"Page {doc.page}")
    canvas.restoreState()


def build_pdf(out_path: Path = OUT_PDF) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=0.5 * inch,
        rightMargin=0.5 * inch,
        topMargin=0.48 * inch,
        bottomMargin=0.58 * inch,
        title="ReferHub - Architecture, How It Works & Roadmap",
        author="ReferHub Engineering",
    )
    styles = getSampleStyleSheet()
    hero_kicker = ParagraphStyle("Kicker", fontName="Helvetica-Bold", fontSize=8.5, textColor=INDIGO, spaceAfter=4)
    hero_title = ParagraphStyle("HeroTitle", fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=NAVY, spaceAfter=6)
    hero_sub = ParagraphStyle("HeroSub", fontName="Helvetica", fontSize=10.5, leading=14.5, textColor=MUTED, spaceAfter=12)
    h1 = ParagraphStyle("H1", fontName="Helvetica-Bold", fontSize=13.5, leading=17, textColor=NAVY, spaceBefore=10, spaceAfter=4)
    h2 = ParagraphStyle("H2", fontName="Helvetica-Bold", fontSize=9.8, leading=12.5, textColor=INDIGO, spaceBefore=8, spaceAfter=3)
    body = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=8.3, leading=11.8, textColor=TEXT, spaceAfter=4)
    bullet = ParagraphStyle("Bullet", parent=body, leftIndent=12, bulletIndent=4, spaceAfter=2.5)

    story = []

    # ===================== PAGE 1: COVER & ELI10 OVERVIEW =====================
    story.append(Spacer(1, 20))
    story.append(Paragraph("REFERHUB  &bull;  INDIA &bull;  SYSTEM &amp; PRESENTATION HANDBOOK", hero_kicker))
    story.append(Paragraph("How ReferHub Works — Explained So Simply Anyone Can Present It", hero_title))
    story.append(
        Paragraph(
            "A complete, beginner-friendly guide to our live job referral marketplace, "
            "smart resume brain, security lockbox, database cabinets, and what we plan to build next.<br/>"
            f"<b>Updated:</b> {datetime.now().strftime('%d %b %Y, %H:%M')} &nbsp;&bull;&nbsp; "
            "<b>Source:</b> docs/architecture.md &nbsp;&bull;&nbsp; <b>Infra Target:</b> Rs. 0 / month",
            hero_sub,
        )
    )
    story.append(HRFlowable(width="100%", thickness=2, color=INDIGO, spaceAfter=14))

    story.append(
        _callout(
            "Explain ReferHub Like I Am 10 Years Old",
            "Imagine applying for a job online is like knocking on a giant locked door with 1,000 other people. "
            "Most never even get noticed!<br/><br/>"
            "<b>ReferHub is your smart helper with 4 superpowers:</b><br/>"
            "<b>1. Real Open Doors Only:</b> We check real company websites directly and remove closed doors automatically.<br/>"
            "<b>2. Smart Resume Helper:</b> We score your resume honestly and help polish it cleanly without fake words.<br/>"
            "<b>3. A Friend Inside + Safe Piggy Bank:</b> A verified employee refers you inside, while our piggy bank (escrow) "
            "holds your money safely until they prove it — or gives it right back.<br/>"
            "<b>4. Interview Cheat Sheet:</b> You get a 5-round question guide so you walk in ready for every interview.",
            INDIGO_SOFT,
            INDIGO,
            body,
        )
    )
    story.append(Spacer(1, 14))

    # Live KPI row
    story.append(Paragraph("Live Database Snapshot (100% Real, Zero Fake Numbers)", h2))
    kpi_row = Table(
        [[
            _kpi_card("6,035", "Companies Tracked", "2,681 actively hiring in India", INDIGO, INDIGO_SOFT),
            _kpi_card("30,959", "Active India Jobs", "100% indexed for ATS matching", EMERALD, EMERALD_SOFT),
            _kpi_card("3,202", "Fresher &amp; Interns", "Ready for college alerts", AMBER, AMBER_SOFT),
            _kpi_card("53", "Walk-In Drives", "Free physical India drives", NAVY, SLATE_LIGHT),
        ]],
        colWidths=[PAGE_W / 4] * 4,
    )
    kpi_row.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(kpi_row)
    story.append(Spacer(1, 14))

    story.append(Paragraph("The Big Picture — How All the Pieces Talk to Each Other", h2))
    story.append(_system_diagram())
    story.append(Spacer(1, 10))

    story.append(
        _styled_table(
            ["Layer", "Technology Used", "Simple Analogy"],
            [
                ["<b>Screen You See (Frontend)</b>", "React 18 + TypeScript + Vite + Tailwind CSS", "The neat shop window &amp; buttons you click"],
                ["<b>Brain Server (Backend)</b>", "FastAPI (Python 3.12 Async) + SQLAlchemy", "The smart manager who answers every request"],
                ["<b>Filing Cabinets (Database)</b>", "PostgreSQL 18 (referhub_db)", "Giant organized drawers holding jobs &amp; users"],
                ["<b>Locked Vault (Files)</b>", "Local Uploads + 1-hr HMAC Signed Passes", "A locked safe — only your ticket opens your PDF"],
                ["<b>Job Mailmen (Ingestion)</b>", "60+ ATS Adapters + Phenom &amp; Oracle Hydrators", "Helpers who fetch fresh jobs straight from companies"],
                ["<b>Payments &amp; Growth</b>", "Razorpay Escrow + Wallet + Pro (Rs. 49/mo)", "Safe piggy bank that protects both sides"],
            ],
            [130, 200, 193],
            hdr_bg=NAVY,
        )
    )

    story.append(PageBreak())

    # ===================== PAGE 2: JOBS, ATS BRAIN, TAILOR & CHEAT SHEET =====================
    story.append(Paragraph("1. How We Collect Real, Honest Jobs (\"The Job Mailman\")", h1))
    story.append(
        Paragraph(
            "Instead of copying random links from job boards, ReferHub connects straight to the official hiring systems "
            "(ATS APIs) that big companies actually use. If a company closes a job, we turn it off automatically — "
            "because <b>trust is our #1 rule</b>.",
            body,
        )
    )
    story.append(
        _flow_row(
            [
                ("Company Portal", "6,035 tracked"),
                ("Fetch List", "Polite rate limits"),
                ("Hydrate Full JD", "No 2-line teasers"),
                ("India + Exp Filter", "40 clean cities"),
                ("Auto-Close Dead", "404/410 = OFF"),
            ],
            EMERALD_SOFT,
            EMERALD,
        )
    )
    story.append(Spacer(1, 6))
    story.append(Paragraph("&bull; <b>Top Live Integrations:</b> Greenhouse (2,462), SmartRecruiters (1,036), Zoho Recruit (878), AI Scout (592), Ashby (200), BambooHR (190), Rippling (131), Lever (126), Recruiterbox (107), SuccessFactors (83).", bullet))
    story.append(Paragraph("&bull; <b>Oracle Cloud Full Hydration (FIXED):</b> Previously only stored 120-char teasers (or 0 chars for Oracle!). Now calls <i>recruitingCEJobRequisitionDetails</i> politely (4 concurrent/host), merges Description + Responsibilities + Qualifications without duplicates, and keeps experience exact. <b>1,017 jobs hydrated</b> (SBI Card #22312: 120 -&gt; 4,003 chars; Oracle: 0 -&gt; 161 full jobs), <b>638 gained real years</b>, and <b>176 closed jobs deactivated</b>. 1,083 / 1,113 active Oracle Cloud jobs now show full text!", bullet))
    story.append(Paragraph("&bull; <b>Phenom Full Hydration (FIXED):</b> Auto-detects true <i>/global/en/job</i> vs <i>/in/en/job</i> vs <i>/us/en/job</i> URLs (no homepage redirects!) and hydrates teasers from official JSON-LD <i>JobPosting</i>.", bullet))
    story.append(Paragraph("&bull; <b>Clean City List:</b> Messy raw strings, malls, street addresses, and foreign offices are cleaned into <b>40 canonical Indian cities</b>. <b>16,991+</b> total jobs currently carry full official descriptions (&gt;= 500 chars).", bullet))

    story.append(Paragraph("2. Our Smart Resume Matcher (\"The 3-Layer ATS Brain\")", h1))
    story.append(
        Paragraph(
            "One single scoring engine (<i>backend/app/services/ats_scorer.py</i>) calculates your match score everywhere — "
            "so the <b>job card %, shortlist %, checkout %, and Tailor % are ALWAYS identical</b>.",
            body,
        )
    )
    story.append(
        _styled_table(
            ["Guardrail / Upgrade", "How It Helps Candidates (Plain English)"],
            [
                ["<b>Honest Skill Matching</b>", "Word-boundary checks (so 'sales' never matches 'salesforce') and partial-cloud credit (AWS S3 alone = 0.30x, not fake 1.0x)."],
                ["<b>No Wrong-Level Spam</b>", "Experience &amp; title guards stop 3-year developers from being pushed 10+ year, Staff, Principal, or Director roles."],
                ["<b>Sub-Second Speed</b>", "All <b>30,959</b> active jobs are pre-indexed with <i>jd_requirements</i> v3 + 120s cache. Shortlist dropped from <b>3.9s to ~337ms cold / ~20ms cached!</b>"],
                ["<b>Pro Auto-Shortlist</b>", "Pro users automatically land on Verified Jobs with <b>Resume Shortlist</b> turned ON by default (unless they manually turn it off)."],
            ],
            [135, 388],
            hdr_bg=INDIGO,
        )
    )

    story.append(Paragraph("3. Lossless Resume Tailor, Walk-Ins &amp; 5-Round Interview Cheat Sheet", h1))
    story.append(Paragraph("&bull; <b>Lossless Resume Tailor:</b> Keeps every single letter/bullet from the PDF you uploaded. Never puts the company's name or random JD prose words inside your summary. Shows <b>exact real +N% score jumps</b> (verified against live ATS scoring), green preview-only highlights (never printed on downloads), one-click <i>Fix All</i>, and reliable <i>Revert</i>.", bullet))
    story.append(Paragraph("&bull; <b>5-Round Interactive Interview Cheat Sheet (Rs. 0, No Fake Salaries):</b> Replaced guessed CTC ranges with real company-tier interview guides covering <b>1) OA / Coding Screen, 2) Technical Round 1, 3) System Design / LLD, 4) Hiring Manager, and 5) HR Round</b> — with large clickable question banks for 10 role families.", bullet))
    story.append(Paragraph("&bull; <b>Free Walk-In Drives (/walk-ins):</b> <b>53</b> verified physical India walk-in drives with date, venue, documents checklist, and 1-click attendance tracking.", bullet))

    story.append(Paragraph("4. The Referral Escrow Piggy Bank &amp; 4-Hour Claim Rule", h1))
    story.append(
        _flow_row(
            [
                ("1. Candidate Pays", "Money held safely"),
                ("2. Employee Claims", "4-hr proof timer"),
                ("3. Proof Uploaded", "Screenshot + Ref ID"),
                ("4. Admin Checks", "Approves real proof"),
                ("5. Payout / Refund", "24-hr SLA safety"),
            ],
            INDIGO_SOFT,
            INDIGO,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            "If an employee claims a referral but does <b>not</b> upload proof within <b>4 hours</b>, our background helper "
            "automatically releases the claim, reopens the request for other referrers, and alerts both users. "
            "Unfulfilled requests auto-refund after 24 hours. No hardcoded fake referrer-payout promises (like Rs. 399) remain anywhere.",
            body,
        )
    )

    story.append(PageBreak())

    # ===================== PAGE 3: SECURITY, UI & DATABASE =====================
    story.append(Paragraph("5. Security &amp; Privacy Lockbox (What We Hide from Everyone)", h1))
    story.append(
        Paragraph(
            "We audited both our UI and browser Network tab so private files, user contact details, and internal database "
            "details stay safely hidden — <b>with zero loss of functionality</b>.",
            body,
        )
    )
    story.append(
        _styled_table(
            ["Protection", "Before (Risk)", "Now (Locked Down &amp; Verified)"],
            [
                ["<b>Uploaded Resumes &amp; Proofs</b>", "Public folder (/uploads/*) readable by anyone with a link", "<b>1-hr HMAC-signed ?t=&lt;exp&gt;.&lt;sig&gt; passes</b> or authorized Bearer JWT. Unsigned / tampered URLs return <b>401</b>."],
                ["<b>Raw Resume Text</b>", "Full resume text dumped on /auth/me &amp; /profile/me", "<b>Stripped (null)</b> on both endpoints; signed resume_url opens PDF cleanly when clicked."],
                ["<b>Candidate Contact Info</b>", "Email &amp; phone visible before referrer claimed", "<b>Hidden while open_for_referrers</b>; unlocks immediately once referrer claims."],
                ["<b>Referrer Payouts</b>", "Candidates could see referrer_payout_inr in JSON", "<b>Hidden (null) for candidates</b>; visible only inside Referrer Inbox."],
                ["<b>Public Jobs &amp; Companies</b>", "5,000 companies + internal timestamps &amp; domains dumped", "Drops first/last_seen_at, review_status, is_active. Loads <b>40</b> initial companies; email domains opt-in only."],
                ["<b>Errors, Docs &amp; Admin Code</b>", "DB port/errors in 503s; Admin inside main JS bundle", "Clean generic 503s; /docs off outside dev; Admin pages <b>lazy-loaded</b> (main JS: <b>704 kB -&gt; 565 kB</b>)."],
            ],
            [118, 175, 230],
            hdr_bg=NAVY,
            pad_v=3.0,
        )
    )
    story.append(Spacer(1, 3))

    story.append(Paragraph("6. Clean Navigation &amp; User Experience", h1))
    story.append(Paragraph("&bull; <b>Zero-Overlap Navbar:</b> Fixed wrapping bug by enforcing single-row <i>flex-nowrap</i> + <i>whitespace-nowrap</i> with a scrollable secondary strip on smaller screens/tablets.", bullet))
    story.append(Paragraph("&bull; <b>Focused Top Bar:</b> Shows <b>Verified Jobs</b>, <b>Walk-in Drives (FREE)</b>, <b>Become a Referrer</b> (plus <b>Admin</b> only for admins). <i>My Referrals</i> (with badge) and <i>My Profile (%)</i> live neatly inside the right-side Account dropdown.", bullet))
    story.append(Paragraph("&bull; <b>Zero Account-Delete Accident Risk:</b> Removed Danger Zone Delete Account &amp; noisy Preview Extracted Text badges from Profile; added a clean one-click <b>View Resume</b> button.", bullet))

    story.append(Paragraph("7. Our Database Filing Cabinets (PostgreSQL 18)", h1))
    story.append(
        _styled_table(
            ["Cabinet (Table)", "What Goes Inside", "Key Columns"],
            [
                ["<b>users</b>", "Login accounts, roles &amp; rewards", "id, email, role (user/admin), is_admin, wallet_credits_inr, invite_code, pro_credits_months"],
                ["<b>companies</b>", "6,035 hiring boards &amp; tiers", "id, name, slug, ats_type, ats_slug, tier, active_jobs_count, last_sync_status"],
                ["<b>jobs</b>", "30,959 India jobs + 53 walk-ins", "id, company_id, external_job_id, title, description, jd_requirements (JSONB), experience_min/max_years, is_active"],
                ["<b>candidate_profiles</b>", "User skills, exp &amp; resume file", "id, user_id, headline, skills, total_experience_years, resume_file_path, completion_percentage"],
                ["<b>job_resumes</b>", "Tailored resume per job", "id, user_id, job_id, base_score, tailored_score, template_id, tailored_sections (JSONB)"],
                ["<b>referral_requests</b>", "Referral lifecycle &amp; SLA timer", "id, job_id, company_id, candidate_id, claimed_by_referrer_id, status, fee_amount_inr, expires_at"],
                ["<b>payment_transactions</b>", "Escrow piggy bank ledger", "id, referral_request_id, gateway, amount_inr, escrow_status, refund_id"],
                ["<b>subscriptions</b>", "ReferHub Pro (Rs. 49/mo)", "id, user_id, plan, amount_inr, status, current_period_end"],
                ["<b>user_notifications</b>", "Claim release &amp; waitlist alerts", "id, user_id, title, message, link_url, is_read"],
                ["<b>company_insights</b>", "Community interview stories", "id, company_id, role, difficulty, rounds, outcome"],
            ],
            [110, 145, 268],
            hdr_bg=NAVY,
            pad_v=2.8,
        )
    )
    story.append(Spacer(1, 3))

    # Living Status Summary
    story.append(Paragraph("8. What Is LIVE Today (Quick Checklist)", h1))
    story.append(
        _styled_table(
            ["Area", "Feature", "Status"],
            [
                ["Jobs &amp; Ingestion", "6,035 companies, 30,959 active India jobs, Phenom + Oracle Cloud full hydration, auto-deactivate dead jobs, 40 clean cities", "<b>LIVE</b>"],
                ["Matching &amp; Tailor", "Unified 3-layer ATS scorer (&lt;20ms cached), Pro auto-shortlist, lossless Resume Tailor, exact +N% deltas, 4 PDF templates", "<b>LIVE</b>"],
                ["Prep &amp; Walk-Ins", "5-round Interactive Interview Cheat Sheet (Rs. 0, no fake CTC) + 53 verified free Walk-In Drives", "<b>LIVE</b>"],
                ["Referrals &amp; SLA", "Escrow checkout, 4-hr claim auto-release + notifications, 24-hr auto-refund, zero fake Rs. 399 promises", "<b>LIVE</b>"],
                ["Security &amp; UI", "Signed /uploads URLs, stripped API JSON, lazy-loaded Admin chunks, clean single-row Navbar, View Resume button", "<b>LIVE</b>"],
            ],
            [92, 376, 55],
            hdr_bg=EMERALD,
            pad_v=2.8,
        )
    )

    story.append(PageBreak())

    # ===================== PAGE 4: YET TO BE IMPLEMENTED + PRESENTATION SCRIPT =====================
    story.append(Paragraph("9. Roadmap — YET TO BE IMPLEMENTED", h1))
    story.append(
        Paragraph(
            "These are all the strategic ideas and production hardening tasks we reviewed and decided to build "
            "<b>in the right order</b> — keeping zero fake data, zero wasted engineering, and Rs. 0 infra cost.",
            body,
        )
    )

    story.append(Paragraph("Phase 1.5 — Launch Next (Best Rs. 0-CAC Growth Engine)", h2))
    story.append(
        _styled_table(
            ["#", "Feature (Yet to Be Implemented)", "Status", "How &amp; Why We Will Build It"],
            [
                [
                    "1",
                    "<b>/for-institutes</b><br/>College Placement Cells &amp; Telegram Alerts",
                    "<b>PLANNED</b><br/>(Next)",
                    "Uses our <b>3,202 live fresher &amp; intern roles</b> today! Free forever for colleges &amp; clubs (100+ members min). "
                    "MVP: clean landing page + request form -&gt; <b>Telegram Bot</b> pushes daily verified openings to approved channels "
                    "(Google Groups later). Skip unverified claims like '5x shortlist' — lead with official links, ATS Tailor &amp; Cheat Sheet.",
                ],
                [
                    "2",
                    "<b>Recruiter Shortlist Opt-In Toggle</b><br/>(on /profile)",
                    "<b>PLANNED</b><br/>(Next)",
                    "India DPDP Act privacy readiness: let candidates check <i>'Include my anonymized profile in hiring shortlists'</i> "
                    "now so we build opted-in supply early while keeping email/phone/PDF hidden until they accept.",
                ],
            ],
            [20, 145, 68, 290],
            hdr_bg=AMBER,
        )
    )

    story.append(Paragraph("Phase 2 — Scale &amp; B2B Revenue (Gate-Protected: Real Numbers Only!)", h2))
    story.append(
        _styled_table(
            ["#", "Feature (Yet to Be Implemented)", "Status", "Gate / Trigger Before Showing"],
            [
                [
                    "3",
                    "<b>Weekly Social Proof Strip</b><br/>('In the last week on ReferHub')",
                    "<b>PLANNED</b><br/>(Phase 2)",
                    "Presio-style weekly numbers — ONLY show each counter once real DB crosses credible threshold: "
                    "<b>users &gt;= 100</b>, <b>referrers &gt;= 25</b>, <b>referrals delivered &gt;= 50</b>. Until then, show real supply stats (30,959 roles, 6,035 companies, 24h SLA).",
                ],
                [
                    "4",
                    "<b>/for-companies</b><br/>Curated Engineering Shortlists (starting Rs. 1,999)",
                    "<b>PLANNED</b><br/>(Phase 2)",
                    "High-margin B2B revenue! Launch once <b>&gt;= 500 active opted-in engineers</b> have parsed resumes. "
                    "Reuses <i>ats_scorer.py</i> in reverse (1 role brief -&gt; up to 100 anonymized matches). MVP = landing page + brief form with manual delivery first.",
                ],
            ],
            [20, 145, 68, 290],
            hdr_bg=INDIGO,
        )
    )

    story.append(Paragraph("Production Security &amp; Engineering Backlog (Before Public Launch)", h2))
    story.append(
        _styled_table(
            ["#", "Task (Yet to Be Implemented)", "Priority", "Details"],
            [
                ["5", "<b>Strict Razorpay Signature Check (Pro)</b>", "High (Prod)", "Verify HMAC payment signature inside POST /api/v1/subscriptions/verify when ENV=production (sandbox kept open locally)."],
                ["6", "<b>Disable Dev Helpers in Production</b>", "High (Prod)", "Gate off demo-login, dev-simulate-expire, and dev_otp_preview whenever ENV != development."],
                ["7", "<b>HttpOnly; Secure Auth Cookies</b>", "High (Prod)", "Move JWT out of localStorage into HttpOnly SameSite=Lax cookies so browser scripts cannot read tokens."],
                ["8", "<b>Apple Webhook JWS Cert-Chain Check</b>", "Medium (Prod)", "Enforce full Apple StoreKit2 certificate verification on POST /api/v1/webhooks/apple."],
                ["9", "<b>.doc / .docx Resume Upload Support</b>", "Medium", "Expand Profile &amp; Tailor upload beyond .pdf only."],
                ["10", "<b>Optional Gemini API Key in Prod .env</b>", "Low", "Enhance parsing/suggestions; Rs. 0 rule-based engine already works today."],
                ["11", "<b>Scheduled Cron for Playwright Sync</b>", "Low", "Run Workday/ADP Playwright worker every 12-24h separately from fast ATS API sync."],
                ["12", "<b>Hide Candidate/Referrer Toggle for Non-Referrers</b>", "UX Polish", "Regular candidates already have 'Become a Referrer'; show the dual toggle only for approved referrers."],
            ],
            [20, 178, 72, 253],
            hdr_bg=NAVY,
        )
    )

    story.append(Spacer(1, 10))
    story.append(
        KeepTogether([
            _callout(
                "60-Second Presentation Script (Read This on Stage!)",
                "<b>Problem:</b> Most job seekers waste weeks applying on dead links and never hear back.<br/>"
                "<b>Solution:</b> ReferHub pulls <b>30,959 live verified India jobs</b> directly from <b>6,035 company portals</b> — "
                "including <b>3,202 fresher &amp; intern roles</b> — and automatically removes closed postings.<br/>"
                "<b>How It Helps You Win:</b> Our unified <b>ATS brain</b> scores your resume in milliseconds, tailors it cleanly "
                "without fake words, prepares you with a <b>5-round Interview Cheat Sheet</b>, and connects you to a verified company "
                "employee protected by a <b>4-hour claim window</b> and <b>24-hour escrow refund guarantee</b>.<br/>"
                "<b>Trust &amp; Privacy:</b> Files are locked with 1-hour signed passes, contact info stays hidden until a referrer claims, "
                "and every number we show comes live from PostgreSQL.<br/>"
                "<b>What's Next:</b> Free Telegram fresher alerts for Indian colleges (<b>/for-institutes</b>), "
                "followed by real weekly stats and B2B engineering shortlists (<b>/for-companies</b>) as our active community grows.",
                EMERALD_SOFT,
                EMERALD,
                body,
            ),
            Spacer(1, 8),
            Paragraph(
                "<b>How to keep this PDF up to date:</b> Edit <i>docs/architecture.md</i> and run "
                "<i>backend/.venv/Scripts/python.exe backend/scripts/build_architecture_pdf.py</i>.",
                ParagraphStyle("Foot", fontName="Helvetica", fontSize=7.5, textColor=MUTED, alignment=1),
            ),
        ])
    )

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return out_path


if __name__ == "__main__":
    p = build_pdf()
    print(f"Generated {p} ({p.stat().st_size} bytes)")
