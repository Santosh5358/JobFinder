"""Job matching engine — scores how well a resume aligns with a job posting."""

import json
import re
import logging
from collections import Counter

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from datetime import datetime, timedelta, timezone

from backend.models.database import SessionLocal, Job, Resume
from backend.models.schemas import MatchResult
from backend.services.resume_parser import SKILL_KEYWORDS
from backend.config import (
    MAX_JOB_AGE_DAYS,
    EXCLUDED_JOB_SOURCES,
    EXCLUDED_COMPANIES,
    ENFORCE_EXPERIENCE_GATE,
)

logger = logging.getLogger(__name__)


def _extract_required_years(text: str) -> int:
    """Extract minimum required years of experience from job text."""
    t = (text or "").lower()
    if not t:
        return 0

    candidates: list[int] = []

    # 5+ years / 5 years / minimum 5 years
    for m in re.finditer(r"(?:minimum\s+of\s+|at\s+least\s+)?(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?experience", t):
        candidates.append(int(m.group(1)))

    # 5-7 years -> take lower bound
    for m in re.finditer(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s*years?\s+(?:of\s+)?experience", t):
        candidates.append(int(m.group(1)))

    return max(candidates) if candidates else 0


def _estimate_resume_years(resume: Resume) -> int:
    """Estimate candidate years of experience from parsed entries/raw text."""
    now_year = datetime.now(timezone.utc).year
    spans: list[tuple[int, int]] = []

    # Parse structured experience durations first.
    try:
        exp_entries = json.loads(resume.experience) if resume.experience else []
    except Exception:
        exp_entries = []

    for entry in exp_entries:
        dur = str(entry.get("duration", ""))
        years = re.findall(r"(19\d{2}|20\d{2})", dur)
        if len(years) >= 2:
            start = int(years[0])
            end = int(years[1])
            if end < start:
                start, end = end, start
            spans.append((start, min(end, now_year)))
        elif len(years) == 1 and re.search(r"present|current", dur, re.IGNORECASE):
            start = int(years[0])
            spans.append((start, now_year))

    # Fallback to raw text clues like "3+ years experience".
    raw = (resume.raw_text or "").lower()
    hinted = [int(m.group(1)) for m in re.finditer(r"(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?experience", raw)]
    hinted_years = max(hinted) if hinted else 0

    if not spans:
        return hinted_years

    # Merge overlapping year spans.
    spans.sort(key=lambda x: x[0])
    merged: list[list[int]] = []
    for start, end in spans:
        if not merged or start > merged[-1][1] + 1:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)

    total = sum(max(0, end - start) for start, end in merged)
    return max(total, hinted_years)


def _normalize(text: str) -> str:
    """Lowercase and strip excess whitespace."""
    return re.sub(r"\s+", " ", text.lower().strip())


def _extract_skills_from_text(text: str) -> set[str]:
    """Find ALL known skills mentioned in a piece of text."""
    text_lower = text.lower()
    found: set[str] = set()
    for skill in SKILL_KEYWORDS:
        pattern = r"\b" + re.escape(skill) + r"\b"
        if re.search(pattern, text_lower):
            found.add(skill)
    return found


def compute_match_score(resume_text: str, resume_skills: list[str],
                        job_description: str, job_requirements: str) -> dict:
    """
    Compute a composite match score (0.0 – 1.0) between a resume and a job.

    Components:
      1. TF-IDF cosine similarity (boosted — raw scores are naturally low)   (25%)
      2. Skills coverage + relevance combined                                 (40%)
      3. Keyword frequency bonus                                              (20%)
      4. Requirements tag match bonus                                         (15%)
    """
    # ── 1. TF-IDF Cosine Similarity (boosted) ──
    resume_norm = _normalize(resume_text)
    job_norm = _normalize(f"{job_description} {job_requirements}")

    tfidf_score = 0.0
    if resume_norm and job_norm:
        try:
            vectorizer = TfidfVectorizer(stop_words="english", max_features=5000)
            matrix = vectorizer.fit_transform([resume_norm, job_norm])
            raw = float(cosine_similarity(matrix[0:1], matrix[1:2])[0][0])
            # Boost: raw TF-IDF between resume/job is typically 0.05–0.25
            tfidf_score = min(raw * 3.0, 1.0)
        except ValueError:
            tfidf_score = 0.0

    # ── 2. Skills Overlap (coverage + relevance) ──
    resume_skills_lower = {s.lower() for s in resume_skills}
    job_skills = _extract_skills_from_text(f"{job_description} {job_requirements}")
    for tag in job_requirements.split(","):
        tag = tag.strip().lower()
        if tag and tag in SKILL_KEYWORDS:
            job_skills.add(tag)

    matched = resume_skills_lower & job_skills
    missing_skills = sorted(job_skills - resume_skills_lower)
    matched_skills = sorted(matched)

    # Coverage: how many of the job's needs can I meet?
    coverage = len(matched) / max(len(job_skills), 1) if job_skills else 0.0
    # Relevance: how much of my profile aligns with this job?
    relevance = len(matched) / max(len(resume_skills_lower), 1) if resume_skills_lower else 0.0
    # Combined: weight coverage more (it matters more for matching)
    skill_score = coverage * 0.55 + relevance * 0.45
    # Bonus for high absolute skill overlap (5+ shared skills is very strong)
    if len(matched) >= 8:
        skill_score = max(skill_score, 0.85)
    elif len(matched) >= 5:
        skill_score = max(skill_score, 0.65)
    elif len(matched) >= 3:
        skill_score = max(skill_score, 0.45)

    # ── 3. Keyword Frequency Bonus ──
    job_keywords = Counter(re.findall(r"\b[a-z]{3,}\b", job_norm))
    resume_keywords = Counter(re.findall(r"\b[a-z]{3,}\b", resume_norm))
    top_job_kw = {kw for kw, _ in job_keywords.most_common(30)}
    top_resume_kw = set(resume_keywords.keys())
    kw_overlap = len(top_job_kw & top_resume_kw) / max(len(top_job_kw), 1)

    # ── 4. Requirements Tag Match ──
    req_tags = {t.strip().lower() for t in job_requirements.split(",") if t.strip()}
    if req_tags:
        tag_hits = sum(1 for t in req_tags if t in resume_norm)
        tag_score = tag_hits / len(req_tags)
    else:
        tag_score = kw_overlap  # Fallback to keyword overlap if no tags

    # ── Composite Score ──
    composite = (
        tfidf_score * 0.25
        + skill_score * 0.40
        + kw_overlap * 0.20
        + tag_score * 0.15
    )
    composite = round(min(composite, 1.0), 4)

    return {
        "score": composite,
        "tfidf_score": round(tfidf_score, 4),
        "skill_score": round(skill_score, 4),
        "keyword_score": round(kw_overlap, 4),
        "tag_score": round(tag_score, 4),
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
    }


def match_resume_to_jobs(resume_id: int, threshold: float = 0.60) -> list[MatchResult]:
    """
    Match a resume against all jobs in the database.
    Returns jobs with score >= threshold, sorted descending.
    """
    db = SessionLocal()
    try:
        resume = db.query(Resume).filter(Resume.id == resume_id).first()
        if not resume:
            return []

        resume_skills = json.loads(resume.skills) if resume.skills else []
        resume_years = _estimate_resume_years(resume)

        # Only consider jobs posted within the last N days
        cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_JOB_AGE_DAYS)
        jobs = (
            db.query(Job)
            .filter(
                (Job.posted_at >= cutoff) | (Job.posted_at.is_(None))
            )
            .all()
        )
        logger.info("Matching against %d jobs (posted within %d days or undated)",
                    len(jobs), MAX_JOB_AGE_DAYS)

        results: list[MatchResult] = []
        for job in jobs:
            # Skip excluded portals/companies (e.g., Accenture for now)
            if (job.source or "").strip().lower() in EXCLUDED_JOB_SOURCES:
                continue
            if (job.company or "").strip().lower() in EXCLUDED_COMPANIES:
                continue

            # Respect experience gate (e.g. skip 5+ year roles for lower-exp profiles).
            if ENFORCE_EXPERIENCE_GATE:
                required_years = _extract_required_years(
                    f"{job.title or ''} {job.description or ''} {job.requirements or ''}"
                )
                if required_years and resume_years and required_years > resume_years:
                    continue

            # Policy: non-India jobs must be fully remote
            is_india = (job.country or "").lower().strip() in ("india", "in")
            if not is_india and not job.is_remote:
                continue
            match = compute_match_score(
                resume_text=resume.raw_text or "",
                resume_skills=resume_skills,
                job_description=job.description or "",
                job_requirements=job.requirements or "",
            )
            score = match["score"]
            if score >= threshold:
                recommendation = (
                    "Strong match — auto-apply recommended"
                    if score >= 0.75
                    else "Good match — resume optimization suggested"
                    if score >= 0.60
                    else "Partial match"
                )
                results.append(MatchResult(
                    job_id=job.id,
                    job_title=job.title,
                    company=job.company,
                    match_score=score,
                    matched_skills=match["matched_skills"],
                    missing_skills=match["missing_skills"],
                    recommendation=recommendation,
                ))
        results.sort(key=lambda r: r.match_score, reverse=True)
        return results
    finally:
        db.close()
