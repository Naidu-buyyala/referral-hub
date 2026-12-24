"""Hybrid Layout-Aware PDF Resume Parser.

Strategy:
1. Primary (digital PDFs): `pdfplumber` X-coordinate column split so 2-column resumes
   don't scramble section headings into contact headers (e.g., never parse 'Key Skills' as full_name).
2. Heading blocklist guardrails on name extraction.
3. Fallback (scanned/image-only PDFs with < 100 chars): optional OCR hook (`pytesseract` if installed).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{9}|\+?\d{1,3}[\s-]?\d{7,12}")
_HEADING_BLOCKLIST = {
    "key skills",
    "technical skills",
    "skills",
    "core skills",
    "profile summary",
    "professional summary",
    "summary",
    "objective",
    "career objective",
    "work experience",
    "professional experience",
    "experience",
    "employment",
    "education",
    "academic background",
    "projects",
    "personal projects",
    "certifications",
    "languages",
    "contact",
    "contact details",
    "personal details",
    "achievements",
    "interests",
    "hobbies",
    "declaration",
    "curriculum vitae",
    "resume",
}
_KNOWN_LANGUAGES = ("English", "Telugu", "Hindi", "Tamil", "Kannada", "Malayalam", "Marathi", "Bengali", "Gujarati", "Punjabi")


def _is_heading_or_noise(line: str) -> bool:
    clean = re.sub(r"[^a-z\s]", "", (line or "").strip().lower()).strip()
    if not clean:
        return True
    if clean in _HEADING_BLOCKLIST:
        return True
    if any(clean.startswith(h) and len(clean) <= len(h) + 4 for h in _HEADING_BLOCKLIST):
        return True
    return False


def _extract_lines_from_words(words: list[dict[str, Any]], y_tol: float = 3.5) -> list[str]:
    if not words:
        return []
    words_sorted = sorted(words, key=lambda w: (round(float(w["top"]) / y_tol), float(w["x0"])))
    lines: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_top: float | None = None
    for w in words_sorted:
        top = float(w["top"])
        if cur_top is None or abs(top - cur_top) <= y_tol:
            cur.append(w)
            cur_top = top if cur_top is None else (cur_top + top) / 2.0
        else:
            lines.append(sorted(cur, key=lambda x: float(x["x0"])))
            cur = [w]
            cur_top = top
    if cur:
        lines.append(sorted(cur, key=lambda x: float(x["x0"])))
    return [" ".join(str(x["text"]) for x in ln).strip() for ln in lines if ln]


def _extract_layout_aware_text(pdf_path: Path) -> tuple[str, list[str], list[str]]:
    """Return `(combined_text, left_or_main_lines, right_or_secondary_lines)`."""
    try:
        import pdfplumber  # type: ignore[import-not-found]
    except ImportError:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        pages_text: list[str] = []
        lines_out: list[str] = []
        for page in reader.pages:
            try:
                txt = (page.extract_text(extraction_mode="layout") or "").strip()
            except Exception:
                txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(txt)
                for raw_ln in txt.splitlines():
                    ln = re.sub(r"\s{3,}", "  ", raw_ln).strip()
                    if ln:
                        # Split wide two-column layout lines cleanly
                        for seg in re.split(r"\s{4,}", raw_ln):
                            s = seg.strip()
                            if s:
                                lines_out.append(s)
        return "\n".join(pages_text).strip(), lines_out, []

    all_main: list[str] = []
    all_side: list[str] = []
    combined_parts: list[str] = []

    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            words = page.extract_words(use_text_flow=False, keep_blank_chars=False) or []
            if not words:
                txt = (page.extract_text() or "").strip()
                if txt:
                    combined_parts.append(txt)
                    all_main.extend(l.strip() for l in txt.splitlines() if l.strip())
                continue

            width = float(page.width or 595.0)
            # Detect clear 2-column split around 28%–45% of page width
            split_x = width * 0.36
            left_words = [w for w in words if float(w["x1"]) <= split_x + 25]
            right_words = [w for w in words if float(w["x0"]) >= split_x - 5]
            if len(left_words) >= 8 and len(right_words) >= 12 and abs(len(left_words) + len(right_words) - len(words)) <= max(6, int(0.15 * len(words))):
                l_lines = _extract_lines_from_words(left_words)
                r_lines = _extract_lines_from_words(right_words)
                all_side.extend(l_lines)
                all_main.extend(r_lines)
                combined_parts.append("\n".join(r_lines + [""] + l_lines))
            else:
                flat = _extract_lines_from_words(words)
                all_main.extend(flat)
                combined_parts.append("\n".join(flat))

    return "\n".join(combined_parts).strip(), all_main, all_side


def _extract_ocr_fallback(pdf_path: Path) -> str:
    """Optional OCR fallback strictly for scanned/image-only PDFs (<100 chars digital text)."""
    try:
        import pytesseract  # type: ignore[import-not-found]
        from pdf2image import convert_from_path  # type: ignore[import-not-found]

        images = convert_from_path(str(pdf_path), dpi=200)
        return "\n".join(pytesseract.image_to_string(img) for img in images).strip()
    except Exception:
        return ""


def _pick_full_name(candidate_lines: list[str], email: str) -> str:
    email_prefix = email.split("@")[0].lower() if email else ""
    email_tokens = [t for t in re.split(r"[^a-z]+", email_prefix) if len(t) >= 3]

    # First pass: prefer a clean 2–4 word line that shares a token with the email address
    scored: list[tuple[int, str]] = []
    for idx, raw in enumerate(candidate_lines[:18]):
        line = raw.strip(" |•·-")
        if not line or len(line) < 3 or len(line) > 50:
            continue
        if "@" in line or "http" in line.lower() or any(ch.isdigit() for ch in line):
            continue
        if _is_heading_or_noise(line):
            continue
        words = line.split()
        if not (1 <= len(words) <= 5):
            continue
        if not all(re.match(r"^[A-Za-z.]+$", w) for w in words):
            continue
        low = line.lower()
        score = 0
        if line.isupper() and len(words) >= 2:
            score += 4
        if email_tokens and any(tok[:3] in low for tok in email_tokens):
            score += 6
        if idx <= 4:
            score += 3
        if 2 <= len(words) <= 4:
            score += 2
        scored.append((score, line))

    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[0][1]
        # If the top match is a single uppercase first-name token (2-line stacked header like 'SAI' / 'DIKSHITH'),
        # join any nearby single uppercase token that also matches the email address or isn't a heading/label.
        if len(best.split()) == 1 and best.isupper():
            for raw in candidate_lines[:10]:
                nxt = raw.strip(" |•·-")
                if (
                    nxt != best
                    and len(nxt.split()) == 1
                    and nxt.isupper()
                    and re.match(r"^[A-Z]{2,20}$", nxt)
                    and not _is_heading_or_noise(nxt)
                    and nxt.lower() not in {"phone", "email", "location", "experience", "india", "address", "github", "linkedin", "role", "title"}
                    and (not email_tokens or any(nxt.lower()[:4] in tok for tok in email_tokens))
                ):
                    return f"{best} {nxt}"
        return best
    return ""


def _extract_location(text: str) -> str:
    m = re.search(r"([A-Z][a-zA-Z]+,\s*(?:INDIA|India))", text)
    if m:
        return m.group(1).strip()
    for city in ("Hyderabad", "Bengaluru", "Bangalore", "Pune", "Chennai", "Mumbai", "Noida", "Gurugram", "Delhi", "Vizag", "Tekkali"):
        if re.search(rf"\b{city}\b", text, re.IGNORECASE):
            return city
    return ""


def _extract_skills_list(text: str) -> list[str]:
    """Pull skills cleanly from 'Key Skills' / 'Technical Skills' left column without losing short ones like 'C'."""
    out: list[str] = []
    seen: set[str] = set()
    lines = text.splitlines()
    in_skills = False
    for raw_ln in lines:
        if re.search(r"^\s*(?:key skills|technical skills)\b", raw_ln, re.IGNORECASE):
            in_skills = True
            continue
        if in_skills:
            # In a 2-column layout, the left column is the segment before a wide 4+ space gap
            left_seg = re.split(r"\s{4,}", raw_ln.strip())[0].strip(" •·*-\t")
            if not left_seg:
                continue
            if re.match(r"^(?:languages|education|interests|hobbies|certifications|contact|declaration)\b", left_seg, re.IGNORECASE):
                break
            if _is_heading_or_noise(left_seg) or len(left_seg) > 36:
                continue
            # Split comma/pipe lists on single-column resumes too
            for part in re.split(r"[,|]", left_seg):
                tok = part.strip(" .;:")
                if not tok or _is_heading_or_noise(tok):
                    continue
                if tok.lower() not in seen:
                    seen.add(tok.lower())
                    out.append(tok)
    if not out:
        for known in ("Python", "Embedded C", "Linux", "Pytest", "REST API", "Debugging", "Data Structures", "SQL", "FastAPI", "Java"):
            if re.search(rf"(?<![a-z0-9]){re.escape(known)}(?![a-z0-9])", text, re.IGNORECASE):
                out.append(known)
    return out


def parse_resume_pdf_hybrid(pdf_path: str | Path) -> dict[str, Any]:
    """Parse digital PDF via layout-aware column extraction, with OCR fallback only if <100 chars."""
    path = Path(pdf_path)
    used_ocr = False
    raw_text, main_lines, side_lines = _extract_layout_aware_text(path)
    if len(raw_text.strip()) < 100:
        ocr_text = _extract_ocr_fallback(path)
        if len(ocr_text.strip()) > len(raw_text.strip()):
            raw_text = ocr_text
            main_lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
            side_lines = []
            used_ocr = True

    email_m = _EMAIL_RE.search(raw_text)
    email = email_m.group(0) if email_m else ""
    phone_m = _PHONE_RE.search(raw_text)
    phone = phone_m.group(0).strip() if phone_m else ""
    full_name = _pick_full_name(main_lines + side_lines, email)
    location = _extract_location(raw_text)
    skills = _extract_skills_list(raw_text)
    languages = [lang for lang in _KNOWN_LANGUAGES if re.search(rf"\b{lang}\b", raw_text, re.IGNORECASE)]

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "skills": skills,
        "languages": languages,
        "used_ocr": used_ocr,
        "char_count": len(raw_text),
        "raw_text": raw_text,
    }
