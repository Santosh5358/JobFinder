"""Resume parser — extracts structured data from PDF and DOCX files."""

import json
import re
from pathlib import Path

import pdfplumber
from docx import Document


# ── Common skill keywords (expandable) ──
SKILL_KEYWORDS: set[str] = {
    "python", "java", "javascript", "typescript", "c++", "c#", "go", "rust",
    "ruby", "php", "swift", "kotlin", "scala", "r", "matlab", "sql", "nosql",
    "html", "css", "react", "angular", "vue", "svelte", "next.js", "nuxt",
    "node.js", "express", "django", "flask", "fastapi", "spring", "spring boot",
    "rails", "laravel", ".net", "asp.net",
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ansible",
    "jenkins", "ci/cd", "github actions", "gitlab ci",
    "postgresql", "mysql", "mongodb", "redis", "elasticsearch", "dynamodb",
    "kafka", "rabbitmq", "graphql", "rest", "grpc",
    "machine learning", "deep learning", "nlp", "computer vision",
    "tensorflow", "pytorch", "scikit-learn", "pandas", "numpy",
    "data analysis", "data engineering", "etl", "spark", "hadoop",
    "agile", "scrum", "jira", "confluence", "git", "linux",
    "microservices", "system design", "api design",
    "figma", "sketch", "adobe xd", "ui/ux",
    "power bi", "tableau", "excel",
    "communication", "leadership", "problem solving", "teamwork",
}

DEGREE_PATTERNS = [
    r"(?:b\.?tech|bachelor(?:'?s)?)\s*(?:of|in)?\s*[\w\s,]+",
    r"(?:m\.?tech|master(?:'?s)?)\s*(?:of|in)?\s*[\w\s,]+",
    r"(?:b\.?sc|b\.?s\.?)\s*(?:in)?\s*[\w\s,]+",
    r"(?:m\.?sc|m\.?s\.?)\s*(?:in)?\s*[\w\s,]+",
    r"(?:mba|ph\.?d|diploma)\s*(?:in)?\s*[\w\s,]*",
    r"(?:b\.?e\.?|m\.?e\.?)\s*(?:in)?\s*[\w\s,]+",
    r"(?:b\.?ca|m\.?ca)\s*(?:in)?\s*[\w\s,]*",
]


def extract_text_from_pdf(filepath: str) -> str:
    """Extract all text from a PDF file."""
    text_parts: list[str] = []
    with pdfplumber.open(filepath) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
    return "\n".join(text_parts)


def extract_text_from_docx(filepath: str) -> str:
    """Extract all text from a DOCX file."""
    doc = Document(filepath)
    return "\n".join(para.text for para in doc.paragraphs if para.text.strip())


def extract_text(filepath: str) -> str:
    """Route to the correct extractor based on file extension."""
    ext = Path(filepath).suffix.lower()
    if ext == ".pdf":
        return extract_text_from_pdf(filepath)
    elif ext in (".docx", ".doc"):
        return extract_text_from_docx(filepath)
    else:
        # Treat as plain text
        return Path(filepath).read_text(encoding="utf-8", errors="ignore")


def extract_skills(text: str) -> list[str]:
    """Find known skills mentioned in the resume text."""
    text_lower = text.lower()
    found: list[str] = []
    for skill in SKILL_KEYWORDS:
        # Word-boundary match to avoid partial hits
        pattern = r"\b" + re.escape(skill) + r"\b"
        if re.search(pattern, text_lower):
            found.append(skill)
    return sorted(set(found))


def extract_experience(text: str) -> list[dict]:
    """Heuristically extract work-experience blocks."""
    entries: list[dict] = []
    # Match patterns like "Company Name | Role | Duration" or dated sections
    exp_pattern = re.compile(
        r"(?P<role>[A-Z][\w\s/&,]+?)\s*(?:[-–|@])\s*"
        r"(?P<company>[A-Z][\w\s/&,.]+?)\s*(?:[-–|])\s*"
        r"(?P<duration>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[\w\s,–-]+)",
        re.IGNORECASE,
    )
    for m in exp_pattern.finditer(text):
        entries.append({
            "role": m.group("role").strip(),
            "company": m.group("company").strip(),
            "duration": m.group("duration").strip(),
        })
    # Fallback: look for year ranges
    if not entries:
        year_pattern = re.compile(
            r"(.{5,80}?)\s*[\(]?\s*(20\d{2})\s*[-–]\s*(20\d{2}|[Pp]resent)\s*[\)]?",
        )
        for m in year_pattern.finditer(text):
            entries.append({
                "role": m.group(1).strip(),
                "company": "",
                "duration": f"{m.group(2)} - {m.group(3)}",
            })
    return entries


def extract_education(text: str) -> list[dict]:
    """Extract education entries from resume text."""
    entries: list[dict] = []
    for pattern in DEGREE_PATTERNS:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            degree_text = m.group(0).strip()
            if len(degree_text) > 5:
                entries.append({"degree": degree_text})
    # Deduplicate
    seen = set()
    unique: list[dict] = []
    for e in entries:
        key = e["degree"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique


def parse_resume(filepath: str) -> dict:
    """
    Full pipeline: extract text → skills, experience, education.
    Returns a dict ready to store in the database.
    """
    raw_text = extract_text(filepath)
    skills = extract_skills(raw_text)
    experience = extract_experience(raw_text)
    education = extract_education(raw_text)
    return {
        "raw_text": raw_text,
        "skills": json.dumps(skills),
        "experience": json.dumps(experience),
        "education": json.dumps(education),
    }
