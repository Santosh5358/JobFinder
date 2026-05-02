"""Auto-applicant — submits applications and sends notifications."""

import json
import logging
import smtplib
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path

from backend.config import (
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, NOTIFICATION_EMAIL,
)
from backend.models.database import SessionLocal, Application, ApplicationStatus, Job, User
from backend.services.pdf_generator import generate_pdf

logger = logging.getLogger(__name__)


def create_application(user_id: int, job_id: int, match_score: float,
                       optimized_resume_path: str = "") -> Application:
    """Create an application record in the database."""
    db = SessionLocal()
    try:
        # Check for duplicate
        existing = (
            db.query(Application)
            .filter(Application.user_id == user_id, Application.job_id == job_id)
            .first()
        )
        if existing:
            return existing

        app = Application(
            user_id=user_id,
            job_id=job_id,
            match_score=match_score,
            status=ApplicationStatus.READY,
            optimized_resume_path=optimized_resume_path,
        )
        db.add(app)
        db.commit()
        db.refresh(app)
        return app
    finally:
        db.close()


def mark_applied(application_id: int) -> Application | None:
    """Mark an application as submitted."""
    db = SessionLocal()
    try:
        app = db.query(Application).filter(Application.id == application_id).first()
        if app:
            app.status = ApplicationStatus.APPLIED
            app.applied_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(app)
        return app
    finally:
        db.close()


def mark_manual_followup(application_id: int, reason: str = "") -> Application | None:
    """Mark an application as ready for manual follow-up with a failure note."""
    db = SessionLocal()
    try:
        app = db.query(Application).filter(Application.id == application_id).first()
        if app:
            app.status = ApplicationStatus.READY
            app.applied_at = None
            reason = (reason or "Auto-apply failed; manual submission required").strip()
            app.notes = f"AUTO_APPLY_FAILED: {reason}"
            db.commit()
            db.refresh(app)
        return app
    finally:
        db.close()


def send_application_email(application_id: int) -> bool:
    """
    Send an email notification with the optimized resume attached.
    This notifies the user about the auto-application or can be routed
    to a company's application email.
    """
    if not all([SMTP_USER, SMTP_PASSWORD]):
        logger.info("Email not configured — skipping notification for app %s", application_id)
        return False

    db = SessionLocal()
    try:
        app = db.query(Application).filter(Application.id == application_id).first()
        if not app:
            return False

        job = db.query(Job).filter(Job.id == app.job_id).first()
        user = db.query(User).filter(User.id == app.user_id).first()
        if not job or not user:
            return False

        recipient_email = (NOTIFICATION_EMAIL or user.email or "").strip()
        if not recipient_email:
            logger.info("No notification recipient available — skipping app %s", application_id)
            return False

        msg = MIMEMultipart()
        msg["From"] = SMTP_USER
        msg["To"] = recipient_email
        msg["Subject"] = f"JobFinder: Application for {job.title} at {job.company}"

        body = (
            f"Hi {user.name},\n\n"
            f"JobFinder has found a match for you!\n\n"
            f"Position: {job.title}\n"
            f"Company: {job.company}\n"
            f"Location: {job.location}\n"
            f"Match Score: {app.match_score:.0%}\n"
            f"Job URL: {job.job_url}\n\n"
            f"Your optimized PDF resume is attached.\n\n"
            f"— JobFinder Bot"
        )
        msg.attach(MIMEText(body, "plain"))

        # Attach optimized PDF resume if available (generate from txt when needed)
        resume_txt = Path(app.optimized_resume_path)
        resume_pdf = resume_txt.with_suffix(".pdf")
        if resume_txt.exists() and not resume_pdf.exists():
            try:
                resume_text = resume_txt.read_text(encoding="utf-8")
                generate_pdf(resume_text, str(resume_pdf))
            except Exception as exc:
                logger.warning("Failed to generate PDF for application %s: %s", application_id, exc)

        attachment_path = resume_pdf if resume_pdf.exists() else resume_txt
        if attachment_path.exists():
            with open(attachment_path, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition",
                f"attachment; filename={attachment_path.name}",
            )
            msg.attach(part)

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)

        logger.info("Email sent for application %s", application_id)
        return True

    except Exception as exc:
        logger.error("Failed to send email for application %s: %s", application_id, exc)
        return False
    finally:
        db.close()


def get_user_applications(user_id: int) -> list[dict]:
    """Retrieve all applications for a user with job details."""
    db = SessionLocal()
    try:
        apps = (
            db.query(Application)
            .filter(Application.user_id == user_id)
            .order_by(Application.created_at.desc())
            .all()
        )
        results = []
        for app in apps:
            job = db.query(Job).filter(Job.id == app.job_id).first()
            results.append({
                "id": app.id,
                "job_title": job.title if job else "Unknown",
                "company": job.company if job else "Unknown",
                "location": job.location if job else "",
                "is_remote": job.is_remote if job else False,
                "country": job.country if job else "",
                "job_url": job.job_url if job else "",
                "match_score": app.match_score,
                "status": app.status.value if app.status else "pending",
                "needs_manual_apply": bool((app.notes or "").startswith("AUTO_APPLY_FAILED:")),
                "manual_reason": (app.notes or "").replace("AUTO_APPLY_FAILED:", "").strip() if app.notes else "",
                "notes": app.notes or "",
                "applied_at": app.applied_at.isoformat() if app.applied_at else None,
                "created_at": app.created_at.isoformat() if app.created_at else None,
                "has_optimized_resume": bool(app.optimized_resume_path and Path(app.optimized_resume_path).exists()),
                "has_optimized_resume_pdf": bool(app.optimized_resume_path and Path(app.optimized_resume_path).with_suffix(".pdf").exists()),
                "optimized_resume_txt": app.optimized_resume_path if app.optimized_resume_path else "",
                "optimized_resume_pdf": str(Path(app.optimized_resume_path).with_suffix(".pdf")) if app.optimized_resume_path else "",
            })
        return results
    finally:
        db.close()
