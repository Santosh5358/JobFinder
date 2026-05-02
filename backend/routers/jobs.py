"""Job listing and matching endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.models.database import get_db, Job
from backend.models.schemas import JobResponse, MatchResult
from backend.services.job_scraper import fetch_all_jobs, persist_jobs
from backend.services.job_matcher import match_resume_to_jobs

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.get("/count")
async def count_jobs(db: Session = Depends(get_db)):
    """Return total number of jobs in the database."""
    total = db.query(Job).count()
    return {"total": total}


@router.get("/", response_model=list[JobResponse])
async def list_jobs(
    skip: int = 0,
    limit: int = Query(default=50, le=200),
    source: str | None = None,
    is_remote: bool | None = None,
    country: str | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
):
    """List jobs with optional filters."""
    query = db.query(Job)
    if source:
        if source.endswith("_"):
            # Prefix filter: e.g. "career_" matches career_amazon, career_google, etc.
            query = query.filter(Job.source.like(f"{source}%"))
        else:
            query = query.filter(Job.source == source)
    if is_remote is not None:
        query = query.filter(Job.is_remote == is_remote)
    if country:
        query = query.filter(Job.country.ilike(f"%{country}%"))
    if search:
        query = query.filter(
            Job.title.ilike(f"%{search}%") | Job.description.ilike(f"%{search}%")
        )
    return query.order_by(Job.scraped_at.desc()).offset(skip).limit(limit).all()


@router.post("/fetch")
async def trigger_job_fetch(keywords: str = Query(default="software developer")):
    """Manually trigger a job fetch from all sources, then enrich sparse descriptions."""
    raw_jobs = await fetch_all_jobs(keywords=keywords)
    new_count = persist_jobs(raw_jobs)

    # Enrich career page jobs that have short descriptions
    enriched = 0
    try:
        from backend.services.job_browser import enrich_db_jobs
        enriched = await enrich_db_jobs()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Enrichment failed: %s", e)

    return {
        "fetched": len(raw_jobs),
        "new_jobs_saved": new_count,
        "enriched": enriched,
    }


@router.get("/match/{resume_id}", response_model=list[MatchResult])
async def match_jobs(
    resume_id: int,
    threshold: float = Query(default=0.60, ge=0.0, le=1.0),
):
    """Match a resume against all jobs and return scored results."""
    matches = match_resume_to_jobs(resume_id, threshold=threshold)
    if not matches:
        return []
    return matches


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: int, db: Session = Depends(get_db)):
    """Get details for a single job."""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
