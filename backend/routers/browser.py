"""Browser automation endpoints — auto-apply on company career pages."""

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.models.database import get_db, Application, Job, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/browser", tags=["Browser Automation"])


@router.get("/status")
async def browser_status():
    """Check if the auto-apply browser is running."""
    from backend.services.browser_automation import browser_manager
    try:
        status = await asyncio.to_thread(browser_manager.check_browser_status_safe)
        return status
    except Exception as e:
        logger.error("Browser status check failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Browser error: {e}")


@router.post("/apply/{application_id}")
async def browser_apply(application_id: int, db: Session = Depends(get_db)):
    """
    Auto-apply to a job using browser automation.
    Supports LinkedIn, Naukri, and generic career pages.
    """
    from backend.services.scheduler import auto_apply_single

    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")

    job = db.query(Job).filter(Job.id == app.job_id).first()
    if not job or not job.job_url:
        raise HTTPException(status_code=400, detail="Job has no URL")

    user = db.query(User).filter(User.id == app.user_id).first()

    # Determine resume PDF path
    resume_pdf = ""
    if app.optimized_resume_path:
        pdf_path = Path(app.optimized_resume_path).with_suffix(".pdf")
        if pdf_path.exists():
            resume_pdf = str(pdf_path)

    result = await auto_apply_single(
        application_id=application_id,
        job_url=job.job_url,
        resume_pdf_path=resume_pdf,
        user_name=user.name if user else "",
        user_email=user.email if user else "",
        user_phone=user.phone if user else "",
    )

    return {
        "application_id": application_id,
        "job_title": job.title,
        "company": job.company,
        "job_url": job.job_url,
        **result,
    }


@router.post("/apply-batch/{user_id}")
async def browser_apply_batch(user_id: int, db: Session = Depends(get_db)):
    """Auto-apply to all READY applications for a user on their career pages."""
    from backend.services.scheduler import auto_apply_single

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    apps = (
        db.query(Application)
        .filter(Application.user_id == user_id, Application.status == "ready")
        .all()
    )

    if not apps:
        return {"message": "No READY applications to apply to", "total": 0, "applied": 0, "failed": 0, "results": []}

    results = []
    for app in apps:
        job = db.query(Job).filter(Job.id == app.job_id).first()
        if not job or not job.job_url:
            continue

        resume_pdf = ""
        if app.optimized_resume_path:
            pdf_path = Path(app.optimized_resume_path).with_suffix(".pdf")
            if pdf_path.exists():
                resume_pdf = str(pdf_path)

        try:
            result = await auto_apply_single(
                application_id=app.id,
                job_url=job.job_url,
                resume_pdf_path=resume_pdf,
                user_name=user.name or "",
                user_email=user.email or "",
                user_phone=user.phone or "",
            )
            results.append({
                "application_id": app.id,
                "job_title": job.title,
                "company": job.company,
                **result,
            })
        except Exception as e:
            results.append({
                "application_id": app.id,
                "job_title": job.title,
                "company": job.company,
                "success": False,
                "message": str(e),
            })

    return {
        "total": len(results),
        "applied": len([r for r in results if r.get("success")]),
        "failed": len([r for r in results if not r.get("success")]),
        "results": results,
    }


@router.post("/close")
async def close_browser():
    """Close the automated browser instance."""
    from backend.services.browser_automation import browser_manager
    await asyncio.to_thread(browser_manager.close_safe)
    return {"message": "Browser closed"}


@router.post("/open-page")
async def open_career_page(url: str):
    """Open a career page in the browser so the user can review or apply manually."""
    from backend.services.browser_automation import browser_manager
    try:
        result = await asyncio.to_thread(browser_manager.open_career_page_safe, url)
        if not result["success"]:
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Open page failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
