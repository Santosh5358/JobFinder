"""Application tracking and auto-apply endpoints."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, FileResponse
from sqlalchemy.orm import Session

from backend.models.database import get_db, Application, Job, User
from backend.models.schemas import ApplicationResponse
from backend.services.resume_optimizer import optimize_resume
from backend.services.auto_applicant import (
    create_application,
    send_application_email,
    get_user_applications,
    mark_applied,
    mark_manual_followup,
)
from backend.services.job_matcher import match_resume_to_jobs
from backend.config import (
    MATCH_THRESHOLD,
    EXCLUDED_JOB_SOURCES,
    EXCLUDED_COMPANIES,
    AUTO_APPLY_MIN_MATCH_SCORE,
    AUTO_APPLY_MIN_MATCHED_SKILLS,
)

router = APIRouter(prefix="/applications", tags=["Applications"])


@router.post("/auto-apply/{user_id}/{resume_id}")
async def auto_apply(user_id: int, resume_id: int,
                     threshold: float = Query(default=0.60, ge=0.0, le=1.0)):
    """
    Full auto-apply pipeline:
      1. Match resume to jobs
      2. For matches ≥ threshold, optimize resume
      3. Create application records
      4. AUTO-APPLY via browser (LinkedIn / Naukri / career page)
      5. Send email notifications
    """
    from backend.services.scheduler import auto_apply_single

    db = next(get_db())
    user = db.query(User).filter(User.id == user_id).first()

    matches = match_resume_to_jobs(resume_id, threshold=threshold)
    results = []

    for match in matches:
        # Focus mode: only jobs with enough skills/experience alignment.
        skills_count = len(match.matched_skills or [])
        if match.match_score < AUTO_APPLY_MIN_MATCH_SCORE and skills_count < AUTO_APPLY_MIN_MATCHED_SKILLS:
            results.append({
                "job_id": match.job_id,
                "job_title": match.job_title,
                "company": match.company,
                "match_score": match.match_score,
                "status": "skipped_low_score",
                "reason": (
                    f"match_score < {AUTO_APPLY_MIN_MATCH_SCORE:.2f} and "
                    f"matched_skills < {AUTO_APPLY_MIN_MATCHED_SKILLS}"
                ),
            })
            continue
        if skills_count < AUTO_APPLY_MIN_MATCHED_SKILLS:
            results.append({
                "job_id": match.job_id,
                "job_title": match.job_title,
                "company": match.company,
                "match_score": match.match_score,
                "status": "skipped_low_skill_overlap",
                "reason": f"matched_skills < {AUTO_APPLY_MIN_MATCHED_SKILLS}",
                "matched_skills": match.matched_skills,
            })
            continue

        job = db.query(Job).filter(Job.id == match.job_id).first()
        if job and (job.source or "").strip().lower() in EXCLUDED_JOB_SOURCES:
            results.append({
                "job_id": match.job_id,
                "job_title": match.job_title,
                "company": match.company,
                "match_score": match.match_score,
                "status": "skipped_excluded_source",
                "source": job.source,
            })
            continue
        if job and (job.company or "").strip().lower() in EXCLUDED_COMPANIES:
            results.append({
                "job_id": match.job_id,
                "job_title": match.job_title,
                "company": match.company,
                "match_score": match.match_score,
                "status": "skipped_excluded_company",
                "source": job.source,
            })
            continue

        # Optimize resume
        opt = optimize_resume(resume_id, match.job_id)
        if "error" in opt:
            results.append({
                "job_id": match.job_id,
                "status": "optimization_failed",
                "error": opt["error"],
            })
            continue

        # Create application
        app = create_application(
            user_id=user_id,
            job_id=match.job_id,
            match_score=match.match_score,
            optimized_resume_path=opt.get("optimized_path", ""),
        )

        # AUTO-APPLY via browser
        job = job or db.query(Job).filter(Job.id == match.job_id).first()
        apply_result = {"success": False, "message": "No job URL", "method": "skipped"}
        if job and job.job_url:
            resume_pdf = ""
            if app.optimized_resume_path:
                pdf_path = Path(app.optimized_resume_path).with_suffix(".pdf")
                if pdf_path.exists():
                    resume_pdf = str(pdf_path)

            apply_result = await auto_apply_single(
                application_id=app.id,
                job_url=job.job_url,
                resume_pdf_path=resume_pdf,
                user_name=user.name if user else "",
                user_email=user.email if user else "",
                user_phone=user.phone if user else "",
            )

        # Send notification
        email_sent = send_application_email(app.id)

        needs_manual = not apply_result.get("success", False)
        if needs_manual:
            mark_manual_followup(app.id, apply_result.get("message", ""))

        txt_resume = opt.get("optimized_path", "")
        pdf_resume = str(Path(txt_resume).with_suffix(".pdf")) if txt_resume else ""

        results.append({
            "job_id": match.job_id,
            "job_title": match.job_title,
            "company": match.company,
            "match_score": match.match_score,
            "application_id": app.id,
            "auto_applied": apply_result.get("success", False),
            "apply_method": apply_result.get("method", "skipped"),
            "apply_message": apply_result.get("message", ""),
            "needs_manual_apply": needs_manual,
            "manual_apply_reason": apply_result.get("message", "") if needs_manual else "",
            "email_sent": email_sent,
            "optimized_resume": opt.get("optimized_path", ""),
            "optimized_resume_pdf": pdf_resume,
            "changes_summary": opt.get("changes_summary", ""),
        })

    applied_count = len([r for r in results if r.get("auto_applied")])
    return {
        "total_matches": len(matches),
        "applications_created": len([r for r in results if "application_id" in r]),
        "auto_applied": applied_count,
        "manual_followup_needed": len([r for r in results if r.get("needs_manual_apply")]),
        "details": results,
    }


@router.get("/manual/{user_id}")
async def list_manual_followups(user_id: int):
    """List applications that failed auto-apply and need manual submission."""
    apps = get_user_applications(user_id)
    manual = [a for a in apps if a.get("needs_manual_apply")]
    return {
        "total": len(manual),
        "items": manual,
    }


@router.get("/{user_id}", response_model=list[dict])
async def list_applications(user_id: int):
    """List all applications for a user."""
    return get_user_applications(user_id)


@router.get("/resume/{application_id}")
async def view_optimized_resume(application_id: int, db: Session = Depends(get_db)):
    """View the optimized resume text for an application."""
    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if not app.optimized_resume_path:
        raise HTTPException(status_code=404, detail="No optimized resume for this application")
    resume_path = Path(app.optimized_resume_path)
    if not resume_path.exists():
        raise HTTPException(status_code=404, detail="Optimized resume file not found")
    content = resume_path.read_text(encoding="utf-8")
    return {"application_id": application_id, "resume_text": content}


@router.get("/resume/{application_id}/pdf")
async def download_resume_pdf(application_id: int, db: Session = Depends(get_db)):
    """Download the Overleaf-style PDF resume for an application."""
    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    if not app.optimized_resume_path:
        raise HTTPException(status_code=404, detail="No optimized resume for this application")

    # PDF path is the .txt path with .pdf extension
    txt_path = Path(app.optimized_resume_path)
    pdf_path = txt_path.with_suffix(".pdf")

    # If PDF doesn't exist yet, generate it on-the-fly from the text
    if not pdf_path.exists():
        if not txt_path.exists():
            raise HTTPException(status_code=404, detail="Resume file not found")
        try:
            from backend.services.pdf_generator import generate_pdf
            resume_text = txt_path.read_text(encoding="utf-8")
            generate_pdf(resume_text, str(pdf_path))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"PDF generation failed: {e}")

    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=f"resume_application_{application_id}.pdf",
    )


@router.put("/{application_id}/status")
async def update_status(application_id: int, status: str,
                        db: Session = Depends(get_db)):
    """Update application status. When set to 'applied', records the timestamp."""
    from datetime import datetime, timezone
    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    app.status = status
    if status.lower() == "applied" and not app.applied_at:
        app.applied_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": app.id, "status": app.status}
