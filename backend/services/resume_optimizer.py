"""Resume optimizer — tailors a resume to a specific job description using AI."""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from openai import OpenAI

from backend.config import GITHUB_TOKEN, LLM_MODEL, GITHUB_MODELS_ENDPOINT, OPTIMIZED_DIR
from backend.models.database import SessionLocal, Resume, Job

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are an expert ATS resume optimization assistant. Rewrite the candidate's
resume tailored to the target job description. Output MUST follow this EXACT
Markdown structure (our PDF engine depends on it):

```
Full Name
email@example.com — +91 1234567890 — LinkedIn — GitHub

**Professional Summary**
2-3 sentence summary emphasizing relevance to the target role.

**Technical Skills**
- **Languages:** Java, Python, SQL
- **Backend:** Spring Boot, Node.js
- **Frontend:** Angular, React
- **Databases:** MySQL, MongoDB
- **Tools:** Git, Maven, Docker
- **Cloud:** AWS, Azure
- **Domain:** relevant domain keywords

**Experience**
**Company Name**
*Job Title*
*Jan 2024 – Present*
- Achievement bullet with metrics and action verbs
- Another achievement bullet

**Projects**
**Project Name**
*Tech stack used*
- What you built and impact

**Education**
**B.Tech — Computer Science & Engineering**
*University Name*
*2019 – 2023*

**Certifications**
- Certification name
```

STRICT RULES:
1. KEEP resume to MAXIMUM 6-8 bullet points per experience entry.
2. KEEP total resume content SHORT — it MUST fit on ONE page when printed.
3. Section headers MUST be **Bold** on their own line (exactly as shown).
4. Company/project names MUST be **Bold** on their own line.
5. Roles, dates, and tech stacks MUST be *Italic* on separate lines.
6. Use "- " for bullet points. Keep bullets concise (1-2 lines max each).
7. PRESERVE all factual information (dates, companies, degrees).
8. ADD relevant keywords from the job description naturally.
9. DO NOT fabricate experience or skills the candidate does not have.
10. DO NOT add filler sections. Only include sections with real content.
"""


def optimize_resume(resume_id: int, job_id: int) -> dict:
    """
    Use LLM to optimize a resume for a specific job.

    Returns:
        dict with keys: optimized_text, optimized_path, changes_summary
    """
    db = SessionLocal()
    try:
        resume = db.query(Resume).filter(Resume.id == resume_id).first()
        job = db.query(Job).filter(Job.id == job_id).first()

        if not resume or not job:
            return {"error": "Resume or job not found"}

        resume_text = resume.raw_text or ""
        resume_skills = json.loads(resume.skills) if resume.skills else []
        job_desc = f"{job.title} at {job.company}\n\n{job.description}"
        job_reqs = job.requirements or ""

        user_prompt = f"""\
## Current Resume
{resume_text}

## Current Skills
{', '.join(resume_skills)}

## Target Job Description
{job_desc}

## Target Job Requirements
{job_reqs}

Please produce an optimized version of this resume tailored to the job above.
Also provide a brief summary of the key changes you made.

Respond in this JSON format:
{{
  "optimized_resume": "<the full optimized resume text>",
  "changes_summary": "<bullet list of key changes>"
}}
"""

        if not GITHUB_TOKEN:
            # Fallback: return a template-based optimization without LLM
            return _fallback_optimize(resume_text, resume_skills, job)

        # Use GitHub Copilot via GitHub Models (OpenAI-compatible endpoint)
        client = OpenAI(
            api_key=GITHUB_TOKEN,
            base_url=GITHUB_MODELS_ENDPOINT,
        )
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.4,
            max_tokens=4000,
            response_format={"type": "json_object"},
        )

        result_text = response.choices[0].message.content or "{}"
        result = json.loads(result_text)

        optimized_text = result.get("optimized_resume", resume_text)
        changes_summary = result.get("changes_summary", "No changes reported")

        # Save optimized resume to file (text + PDF)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"optimized_{resume.id}_job{job.id}_{timestamp}"
        txt_path = OPTIMIZED_DIR / f"{filename}.txt"
        pdf_path = OPTIMIZED_DIR / f"{filename}.pdf"
        txt_path.write_text(optimized_text, encoding="utf-8")

        # Generate Overleaf-style PDF
        try:
            from backend.services.pdf_generator import generate_pdf
            generate_pdf(optimized_text, str(pdf_path))
            logger.info("Generated PDF: %s", pdf_path)
        except Exception as e:
            logger.warning("PDF generation failed: %s", e)

        return {
            "optimized_text": optimized_text,
            "optimized_path": str(txt_path),
            "pdf_path": str(pdf_path) if pdf_path.exists() else None,
            "changes_summary": changes_summary,
        }
    finally:
        db.close()


def _fallback_optimize(resume_text: str, skills: list[str], job) -> dict:
    """
    Template-based resume optimization when no LLM API key is configured.
    Injects relevant keywords and reorders emphasis.
    """
    job_keywords = set()
    for word in (job.requirements or "").split(","):
        word = word.strip().lower()
        if word:
            job_keywords.add(word)
    for word in (job.description or "").lower().split():
        if len(word) > 4:
            job_keywords.add(word)

    # Build a keyword-enhanced header
    matched = sorted(set(s.lower() for s in skills) & job_keywords)
    missing = sorted(job_keywords - set(s.lower() for s in skills))

    header = (
        f"=== OPTIMIZED FOR: {job.title} at {job.company} ===\n\n"
        f"KEY MATCHING SKILLS: {', '.join(matched) if matched else 'N/A'}\n"
        f"SKILLS TO HIGHLIGHT: {', '.join(missing[:10]) if missing else 'N/A'}\n\n"
    )

    optimized_text = header + resume_text

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"optimized_{job.id}_{timestamp}.txt"
    out_path = OPTIMIZED_DIR / filename
    out_path.write_text(optimized_text, encoding="utf-8")

    return {
        "optimized_text": optimized_text,
        "optimized_path": str(out_path),
        "changes_summary": (
            f"Fallback optimization (no LLM key). "
            f"Matched {len(matched)} skills, highlighted {len(missing)} missing keywords."
        ),
    }
