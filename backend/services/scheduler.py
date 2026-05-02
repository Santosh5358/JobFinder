"""Scheduler — orchestrates the full workflow on a cron-like schedule.

Workflow steps (full automation, like a real person):
  1. Trigger        — APScheduler cron trigger
  2. Career Pages   — Browse company career pages + remote boards for jobs
  3. Filter         — Match jobs against the user's resume (≥ 60%)
  4. Resume Tailor  — Optimize resume for each matched job
  5. Auto-Apply     — Apply on company career pages via browser
  6. Notification   — Email the optimized resume / application notice
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.config import (
    JOB_SCAN_INTERVAL_MINUTES,
    MATCH_THRESHOLD,
    EXCLUDED_JOB_SOURCES,
    EXCLUDED_COMPANIES,
    AUTO_APPLY_MIN_MATCH_SCORE,
    AUTO_APPLY_MIN_MATCHED_SKILLS,
)
from backend.models.database import SessionLocal, Resume, User, Job, Application
from backend.services.job_scraper import fetch_all_jobs, persist_jobs
from backend.services.job_matcher import match_resume_to_jobs
from backend.services.resume_optimizer import optimize_resume
from backend.services.auto_applicant import create_application, send_application_email, mark_applied

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


async def auto_apply_single(application_id: int, job_url: str,
                            resume_pdf_path: str = "",
                            user_name: str = "", user_email: str = "",
                            user_phone: str = "") -> dict:
    """
    Automatically apply to a job by visiting its career page via browser.
    Works with any company career portal (Greenhouse, Lever, Workday, generic).
    """
    try:
        from backend.services.career_applicant import apply_career_page
        result = await apply_career_page(
            job_url, resume_pdf_path,
            user_name=user_name, user_email=user_email, user_phone=user_phone,
        )

        if result.get("success"):
            mark_applied(application_id)
            logger.info("  ✓ Auto-applied (app #%d): %s", application_id, result.get("message", ""))
        else:
            logger.warning("  ✗ Auto-apply failed (app #%d): %s", application_id, result.get("message", ""))

        return result

    except Exception as e:
        logger.error("  ✗ Auto-apply error (app #%d): %s", application_id, e)
        return {"success": False, "message": str(e), "method": "error"}


async def run_workflow():
    """
    Execute the full job-matching workflow for every user with a primary resume.

    Steps: Cron Trigger → Fetch Jobs → Match → Tailor Resume → Auto-Apply → Notify
    """
    logger.info("═══ Workflow triggered at %s ═══", datetime.now(timezone.utc).isoformat())

    # ── Step 1: Browse career pages + remote boards for jobs ──
    logger.info("Step 1/6 — Browsing company career pages & remote boards…")
    raw_jobs = await fetch_all_jobs(keywords="software developer India")
    new_count = persist_jobs(raw_jobs)
    logger.info("  Fetched %d jobs, %d new", len(raw_jobs), new_count)

    # ── Step 2-6: For each user with a primary resume ──
    db = SessionLocal()
    try:
        resumes = db.query(Resume).filter(Resume.is_primary.is_(True)).all()
        for resume in resumes:
            user = db.query(User).filter(User.id == resume.user_id).first()
            if not user:
                continue

            logger.info("Processing user: %s (resume #%d)", user.name, resume.id)

            # ── Step 2: Filter — match resume against jobs ──
            total_jobs = db.query(Job).count()
            logger.info("  Step 2/6 — Matching resume against %d jobs…", total_jobs)
            matches = match_resume_to_jobs(resume.id, threshold=MATCH_THRESHOLD)
            logger.info("  Found %d matches above %.0f%% threshold",
                        len(matches), MATCH_THRESHOLD * 100)

            for match in matches:
                skills_count = len(match.matched_skills or [])
                if match.match_score < AUTO_APPLY_MIN_MATCH_SCORE and skills_count < AUTO_APPLY_MIN_MATCHED_SKILLS:
                    logger.info(
                        "  Skipping %s at %s — low score/skills (%.2f, %d)",
                        match.job_title, match.company, match.match_score, skills_count,
                    )
                    continue
                if skills_count < AUTO_APPLY_MIN_MATCHED_SKILLS:
                    logger.info(
                        "  Skipping %s at %s — low skill overlap %d (< %d)",
                        match.job_title, match.company,
                        skills_count, AUTO_APPLY_MIN_MATCHED_SKILLS,
                    )
                    continue

                job = db.query(Job).filter(Job.id == match.job_id).first()
                if job and (job.source or "").strip().lower() in EXCLUDED_JOB_SOURCES:
                    logger.info(
                        "  Skipping %s at %s — excluded source %s",
                        match.job_title, match.company, job.source,
                    )
                    continue
                if job and (job.company or "").strip().lower() in EXCLUDED_COMPANIES:
                    logger.info(
                        "  Skipping %s at %s — excluded company",
                        match.job_title, match.company,
                    )
                    continue

                # ── Step 3: Resume Tailoring ──
                logger.info("  Step 3/6 — Optimizing resume for: %s at %s (%.0f%%)",
                            match.job_title, match.company, match.match_score * 100)
                opt_result = optimize_resume(resume.id, match.job_id)

                if "error" in opt_result:
                    logger.warning("    Optimization failed: %s", opt_result["error"])
                    continue

                # ── Step 4: Create application record ──
                logger.info("  Step 4/6 — Creating application record…")
                application = create_application(
                    user_id=user.id,
                    job_id=match.job_id,
                    match_score=match.match_score,
                    optimized_resume_path=opt_result.get("optimized_path", ""),
                )

                # ── Step 5: Auto-Apply via browser ──
                job = job or db.query(Job).filter(Job.id == match.job_id).first()
                if job and job.job_url:
                    logger.info("  Step 5/6 — Auto-applying to %s…", job.job_url)
                    resume_pdf = ""
                    if application.optimized_resume_path:
                        pdf_path = Path(application.optimized_resume_path).with_suffix(".pdf")
                        if pdf_path.exists():
                            resume_pdf = str(pdf_path)

                    await auto_apply_single(
                        application_id=application.id,
                        job_url=job.job_url,
                        resume_pdf_path=resume_pdf,
                        user_name=user.name or "",
                        user_email=user.email or "",
                        user_phone=user.phone or "",
                    )
                else:
                    logger.info("  Step 5/6 — No job URL, skipping auto-apply")

                # ── Step 6: Send notification ──
                logger.info("  Step 6/6 — Sending notification…")
                sent = send_application_email(application.id)
                if sent:
                    logger.info("    ✓ Email sent for %s at %s", match.job_title, match.company)
                else:
                    logger.info("    → Email skipped (not configured or already sent)")

    finally:
        db.close()

    logger.info("═══ Workflow complete ═══")


def start_scheduler():
    """Start the background scheduler."""
    scheduler.add_job(
        run_workflow,
        trigger=IntervalTrigger(minutes=JOB_SCAN_INTERVAL_MINUTES),
        id="job_finder_workflow",
        name="JobFinder Workflow",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Scheduler started — running every %d minutes", JOB_SCAN_INTERVAL_MINUTES
    )


def stop_scheduler():
    """Gracefully shut down the scheduler."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
