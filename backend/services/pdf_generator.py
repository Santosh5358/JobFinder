"""
ATS-friendly single-page PDF resume generator — LaTeX/Overleaf style.

Matches the exact layout of a standard Overleaf resume template:
  - Centered bold name + contact with em-dashes
  - Bold section headers with thin horizontal rules
  - Experience: bold company left / italic dates right, italic role below
  - Bullet points with solid bullet and left indent
  - Skills: bold label + colon + values on same line
  - Education: bold degree + university left / dates right
  - Everything fits on ONE page with tight but readable spacing
"""

import re
from collections import OrderedDict

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, HRFlowable,
    Table, TableStyle, KeepTogether,
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT

# ── Colors ──
BLACK = HexColor("#000000")
DARK = HexColor("#222222")
BODY_CLR = HexColor("#333333")

# ── Fonts (Times = Computer Modern substitute for LaTeX look) ──
SERIF = "Times-Roman"
SERIF_B = "Times-Bold"
SERIF_I = "Times-Italic"
SERIF_BI = "Times-BoldItalic"

# ── Page ──
PAGE = LETTER  # 8.5 x 11 in
M_TOP = 0.45 * inch
M_BOT = 0.45 * inch
M_LEFT = 0.55 * inch
M_RIGHT = 0.55 * inch

# ── Compact Styles (tuned for single-page fit) ──
S_NAME = ParagraphStyle("Name", fontName="Helvetica-Bold", fontSize=18,
                         leading=21, textColor=BLACK, alignment=TA_CENTER,
                         spaceAfter=1)

S_CONTACT = ParagraphStyle("Contact", fontName=SERIF, fontSize=9,
                            leading=11, textColor=DARK, alignment=TA_CENTER,
                            spaceAfter=0)

S_SECTION = ParagraphStyle("Section", fontName=SERIF_B, fontSize=11,
                            leading=13, textColor=BLACK, spaceBefore=7,
                            spaceAfter=0)

S_BODY = ParagraphStyle("Body", fontName=SERIF, fontSize=9.5,
                         leading=11.5, textColor=BODY_CLR, spaceAfter=1)

S_BULLET = ParagraphStyle("Bullet", fontName=SERIF, fontSize=9.5,
                           leading=11.5, textColor=BODY_CLR,
                           leftIndent=14, bulletIndent=0, spaceAfter=1)

S_ENTRY_L = ParagraphStyle("EntryL", fontName=SERIF_B, fontSize=10,
                            leading=12, textColor=BLACK, spaceBefore=3,
                            spaceAfter=0)

S_ENTRY_R = ParagraphStyle("EntryR", fontName=SERIF_I, fontSize=10,
                            leading=12, textColor=DARK, alignment=TA_RIGHT,
                            spaceBefore=3, spaceAfter=0)

S_SUB_L = ParagraphStyle("SubL", fontName=SERIF_I, fontSize=9.5,
                          leading=11.5, textColor=DARK, spaceAfter=1)

S_SUB_R = ParagraphStyle("SubR", fontName=SERIF_I, fontSize=9.5,
                          leading=11.5, textColor=DARK, alignment=TA_RIGHT,
                          spaceAfter=1)

S_SKILL = ParagraphStyle("Skill", fontName=SERIF, fontSize=9.5,
                          leading=11.5, textColor=BODY_CLR, spaceAfter=0)


# ═══════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════

def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _md(t: str) -> str:
    """Markdown bold/italic to ReportLab XML."""
    t = _esc(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", t)
    return t


def _rule():
    return HRFlowable(width="100%", thickness=0.6, color=BLACK,
                       spaceBefore=1, spaceAfter=3)


def _row(left, right, ls, rs, w):
    """Two-column table row with zero padding."""
    t = Table([[Paragraph(left, ls), Paragraph(right, rs)]],
              colWidths=[w * 0.65, w * 0.35])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    return t


# ═══════════════════════════════════════════════
# Section Parser
# ═══════════════════════════════════════════════

KNOWN_SECTIONS = {
    "professional summary", "summary", "objective", "profile",
    "technical skills", "skills", "core competencies", "key competencies",
    "competencies", "key skills",
    "experience", "work experience", "professional experience",
    "employment history",
    "projects", "personal projects", "key projects",
    "education", "academic background",
    "certifications", "certificates", "licenses",
    "additional information", "additional", "other",
    "awards", "honors", "publications", "interests",
    "languages", "volunteer", "references",
}


def _parse(text: str) -> dict:
    secs = OrderedDict()
    cur = "_hdr"
    secs[cur] = []

    for raw in text.split("\n"):
        ln = raw.strip()
        if not ln or ln == "---":
            continue
        inner = ln.strip("*#\u2013\u2014 ").strip()

        is_sec = False
        if ln.startswith("## "):
            is_sec = True
        elif ln.startswith("**") and ln.rstrip().endswith("**") and ":" not in inner:
            if inner.lower() in KNOWN_SECTIONS:
                is_sec = True

        if is_sec:
            cur = inner
            secs[cur] = []
        else:
            secs.setdefault(cur, []).append(ln)
    return secs


# ═══════════════════════════════════════════════
# Main Generator
# ═══════════════════════════════════════════════

def generate_pdf(resume_text: str, output_path: str) -> str:
    """Generate an Overleaf-style single-page ATS-friendly PDF resume."""
    doc = SimpleDocTemplate(output_path, pagesize=PAGE,
                            topMargin=M_TOP, bottomMargin=M_BOT,
                            leftMargin=M_LEFT, rightMargin=M_RIGHT)
    W = PAGE[0] - M_LEFT - M_RIGHT
    story = []
    secs = _parse(resume_text)

    # ── Header: Name + Contact ──
    hdr = secs.pop("_hdr", [])
    if hdr:
        story.append(Paragraph(_esc(hdr[0].strip("*# ")), S_NAME))
        parts = []
        for h in hdr[1:]:
            c = h.strip("*-\u2013\u2014| ")
            if not c:
                continue
            for sep in [" \u2014 ", " \u2013 ", " \u2014 ", " \u2013 ", " | "]:
                if sep in c:
                    parts.extend(p.strip() for p in c.split(sep) if p.strip())
                    break
            else:
                parts.append(c)
        if parts:
            story.append(Paragraph(_esc(" \u2014 ".join(parts)), S_CONTACT))
        story.append(Spacer(1, 3))
        story.append(HRFlowable(width="100%", thickness=1.0, color=BLACK,
                                 spaceBefore=0, spaceAfter=4))

    # ── Sections ──
    for name, lines in secs.items():
        story.append(Paragraph(_esc(name), S_SECTION))
        story.append(_rule())

        lo = name.lower()
        if "skill" in lo or "competenc" in lo:
            _skills(story, lines, W)
        elif any(k in lo for k in ("experience", "work", "employment")):
            _entries(story, lines, W)
        elif "project" in lo:
            _projects(story, lines, W)
        elif "education" in lo:
            _education(story, lines, W)
        else:
            _generic(story, lines)

    doc.build(story)
    return output_path


# ═══════════════════════════════════════════════
# Section Renderers
# ═══════════════════════════════════════════════

def _skills(story, lines, W):
    """Skills: **Label:** values on one line, compact."""
    for ln in lines:
        c = ln.lstrip("- \u2022").strip()
        if not c:
            continue
        m = re.match(r"\*\*(.+?)\*\*[:\s]+(.+)", c)
        if m:
            lbl, val = m.group(1).strip(), m.group(2).strip()
            story.append(Paragraph(f"<b>{_esc(lbl)}:</b> {_esc(val)}", S_SKILL))
        elif ":" in c:
            p = c.split(":", 1)
            story.append(Paragraph(
                f"<b>{_esc(p[0].strip())}:</b> {_esc(p[1].strip())}", S_SKILL))
        else:
            story.append(Paragraph(_md(c), S_BODY))


def _entries(story, lines, W):
    """Experience: company+date row, italic role, bullet points."""
    i, elems = 0, []
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("**") and ln.rstrip().endswith("**"):
            if elems:
                story.append(KeepTogether(elems))
                elems = []
            title = ln.strip("* ")
            role, date = "", ""
            while (i + 1 < len(lines)
                   and lines[i + 1].startswith("*")
                   and not lines[i + 1].startswith("**")):
                i += 1
                val = lines[i].strip("* ")
                if re.search(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
                             r"\w*\s+\d{4}|^\d{4}\s*[-\u2013\u2014]", val):
                    date = val
                elif not role:
                    role = val
                else:
                    date = val
            # Role may embed date
            if role and not date:
                dm = re.search(
                    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*"
                    r"\s+\d{4}\s*[-\u2013\u2014]\s*(?:Present|\w+\s+\d{4})"
                    r"|\d{4}\s*[-\u2013\u2014]\s*(?:Present|\d{4}))", role)
                if dm:
                    date = dm.group(0).strip()
                    role = role[:dm.start()].rstrip(" ,/|\u2013\u2014-")
            elems.append(_row(f"<b>{_esc(title)}</b>",
                              _esc(date) if date else "", S_ENTRY_L, S_ENTRY_R, W))
            if role:
                elems.append(Paragraph(f"<i>{_esc(role)}</i>", S_SUB_L))
            i += 1
            continue
        if ln.startswith("- ") or ln.startswith("\u2022 "):
            elems.append(Paragraph(
                f"\u2022  {_md(ln.lstrip('-\u2022 '))}", S_BULLET))
            i += 1
            continue
        if ln.strip():
            elems.append(Paragraph(_md(ln), S_BODY))
        i += 1
    if elems:
        story.append(KeepTogether(elems))


def _projects(story, lines, W):
    """Projects: bold name left, italic tech right, bullet points."""
    i, elems = 0, []
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("**") and ln.rstrip().endswith("**"):
            if elems:
                story.append(KeepTogether(elems))
                elems = []
            title = ln.strip("* ")
            tech = ""
            if (i + 1 < len(lines)
                    and lines[i + 1].startswith("*")
                    and not lines[i + 1].startswith("**")):
                i += 1
                tech = lines[i].strip("* ")
            elems.append(_row(f"<b>{_esc(title)}</b>",
                              f"<i>{_esc(tech)}</i>" if tech else "",
                              S_ENTRY_L, S_SUB_R, W))
            i += 1
            continue
        if ln.startswith("- ") or ln.startswith("\u2022 "):
            elems.append(Paragraph(
                f"\u2022  {_md(ln.lstrip('-\u2022 '))}", S_BULLET))
            i += 1
            continue
        if ln.strip():
            elems.append(Paragraph(_md(ln), S_BODY))
        i += 1
    if elems:
        story.append(KeepTogether(elems))


def _education(story, lines, W):
    """Education: degree + university left, dates right."""
    i, elems = 0, []
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("**") and ln.rstrip().endswith("**"):
            if elems:
                story.append(KeepTogether(elems))
                elems = []
            title = ln.strip("* ")
            sub, date = "", ""
            while (i + 1 < len(lines)
                   and lines[i + 1].startswith("*")
                   and not lines[i + 1].startswith("**")):
                i += 1
                val = lines[i].strip("* ")
                if re.search(r"\d{4}", val) and len(val) < 20:
                    date = val
                elif not sub:
                    sub = val
                else:
                    date = val
            left = f"<b>{_esc(title)}</b>"
            if sub:
                left += f", {_esc(sub)}"
            elems.append(_row(left, _esc(date), S_ENTRY_L, S_ENTRY_R, W))
            i += 1
            continue
        if ln.startswith("- ") or ln.startswith("\u2022 "):
            elems.append(Paragraph(
                f"\u2022  {_md(ln.lstrip('-\u2022 '))}", S_BULLET))
            i += 1
            continue
        if ln.strip():
            elems.append(Paragraph(_md(ln), S_BODY))
        i += 1
    if elems:
        story.append(KeepTogether(elems))


def _generic(story, lines):
    """Certifications, additional info, etc."""
    for ln in lines:
        if ln.startswith("- ") or ln.startswith("\u2022 "):
            story.append(Paragraph(
                f"\u2022  {_md(ln.lstrip('-\u2022 '))}", S_BULLET))
        elif ln.strip():
            story.append(Paragraph(_md(ln), S_BODY))
