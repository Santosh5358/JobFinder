"""
JobFinder — FastAPI application entry point.

Intelligent job matching and automated resume optimization platform.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.config import BASE_DIR
from backend.models.database import get_db, User
from backend.models.schemas import UserCreate, UserResponse, UserUpdate
from backend.routers import resumes, jobs, applications, browser
from backend.services.scheduler import start_scheduler, stop_scheduler, run_workflow

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("jobfinder")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start scheduler on startup, stop on shutdown."""
    logger.info("Starting JobFinder…")
    start_scheduler()
    yield
    logger.info("Shutting down JobFinder…")
    stop_scheduler()


app = FastAPI(
    title="JobFinder",
    description=(
        "Intelligent job matching and automated resume optimization platform. "
        "Sources jobs from Indian career portals and remote boards, matches "
        "them to your resume, optimizes your CV, and initiates applications."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow the frontend to talk to the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend static files
frontend_dir = BASE_DIR / "frontend"
if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


# ── Root & Frontend ──

@app.get("/")
async def root():
    index = frontend_dir / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return {"message": "JobFinder API is running", "docs": "/docs"}


# ── User endpoints (simple, inline) ──

@app.post("/users/", response_model=UserResponse, tags=["Users"])
async def create_user(user: UserCreate, db: Session = Depends(get_db)):
    """Create a new user account."""
    existing = db.query(User).filter(User.email == user.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    db_user = User(email=user.email, name=user.name)
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@app.get("/users/{user_id}", response_model=UserResponse, tags=["Users"])
async def get_user(user_id: int, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@app.put("/users/{user_id}", response_model=UserResponse, tags=["Users"])
async def update_user(user_id: int, updates: UserUpdate, db: Session = Depends(get_db)):
    """Update user profile — LinkedIn/Naukri URLs, target role, job hunt goals."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    for field, value in updates.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return user


@app.get("/users/{user_id}/tracker", tags=["Users"])
async def job_hunt_tracker(user_id: int, db: Session = Depends(get_db)):
    """Get job hunt progress stats for the 3-month tracker dashboard."""
    from datetime import datetime, timedelta, timezone
    from backend.models.database import Application, Job
    from sqlalchemy import func

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    now = datetime.now(timezone.utc)

    # Parse dates — SQLite may store as string or naive datetime
    def _to_aware(val, fallback=None):
        if val is None:
            return fallback
        if isinstance(val, str):
            val = datetime.fromisoformat(val)
        if val.tzinfo is None:
            val = val.replace(tzinfo=timezone.utc)
        return val

    start = _to_aware(user.job_hunt_start, _to_aware(user.created_at, now))
    deadline = _to_aware(user.job_hunt_deadline, start + timedelta(days=90))

    total_days = max((deadline - start).days, 1)
    elapsed_days = max((now - start).days, 0)
    remaining_days = max((deadline - now).days, 0)
    progress_pct = min(round(elapsed_days / total_days * 100), 100)

    # Application stats
    total_apps = db.query(Application).filter(Application.user_id == user_id).count()
    applied_apps = db.query(Application).filter(
        Application.user_id == user_id, Application.status == "applied"
    ).count()
    ready_apps = db.query(Application).filter(
        Application.user_id == user_id, Application.status == "ready"
    ).count()
    interview_apps = db.query(Application).filter(
        Application.user_id == user_id, Application.status == "interview"
    ).count()
    offered_apps = db.query(Application).filter(
        Application.user_id == user_id, Application.status == "offered"
    ).count()

    # This week's applications
    week_start = now - timedelta(days=now.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    this_week = db.query(Application).filter(
        Application.user_id == user_id,
        Application.created_at >= week_start,
    ).count()

    weekly_goal = user.weekly_apply_goal or 10

    # Jobs available
    total_jobs = db.query(Job).count()
    india_jobs = db.query(Job).filter(Job.country == "India").count()
    remote_jobs = db.query(Job).filter(Job.is_remote.is_(True)).count()

    return {
        "hunt_start": start.isoformat(),
        "hunt_deadline": deadline.isoformat(),
        "total_days": total_days,
        "elapsed_days": elapsed_days,
        "remaining_days": remaining_days,
        "progress_pct": progress_pct,
        "total_applications": total_apps,
        "applied": applied_apps,
        "ready_to_apply": ready_apps,
        "interviews": interview_apps,
        "offers": offered_apps,
        "this_week_apps": this_week,
        "weekly_goal": weekly_goal,
        "weekly_pct": min(round(this_week / max(weekly_goal, 1) * 100), 100),
        "total_jobs": total_jobs,
        "india_jobs": india_jobs,
        "remote_jobs": remote_jobs,
        "target_role": user.target_role or "",
        "target_location": user.target_location or "",
        "linkedin_url": user.linkedin_url or "",
        "naukri_url": user.naukri_url or "",
    }


@app.post("/users/{user_id}/profile-suggestions", tags=["Users"])
async def generate_profile_suggestions(user_id: int, db: Session = Depends(get_db)):
    """
    Use AI to generate optimized LinkedIn/Naukri profile suggestions
    based on the user's resume and current job market trends.
    """
    from backend.models.database import Resume
    from backend.config import GITHUB_TOKEN, LLM_MODEL, GITHUB_MODELS_ENDPOINT
    from openai import OpenAI

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    resume = db.query(Resume).filter(
        Resume.user_id == user_id, Resume.is_primary.is_(True)
    ).first()
    if not resume:
        raise HTTPException(status_code=404, detail="No resume found. Upload one first.")

    if not GITHUB_TOKEN:
        raise HTTPException(status_code=500, detail="AI not configured")

    import json
    skills = json.loads(resume.skills) if resume.skills else []
    target = user.target_role or "Software Developer"

    client = OpenAI(api_key=GITHUB_TOKEN, base_url=GITHUB_MODELS_ENDPOINT)
    response = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": (
                "You are an expert career coach. Generate optimized LinkedIn and Naukri "
                "profile suggestions. Return JSON with these keys:\n"
                "- headline: A compelling one-line professional headline (120 chars max)\n"
                "- summary: A 3-4 sentence professional summary for the About section\n"
                "- skills_to_add: List of 5-10 trending skills to add to the profile\n"
                "- naukri_title: Optimized resume title for Naukri\n"
                "- keywords: Top 10 ATS keywords to include in profiles\n"
                "- tips: 3-5 actionable tips to improve profile visibility"
            )},
            {"role": "user", "content": (
                f"Name: {user.name}\n"
                f"Target Role: {target}\n"
                f"Current Skills: {', '.join(skills)}\n"
                f"Experience Summary:\n{resume.raw_text[:1500]}"
            )},
        ],
        temperature=0.5,
        max_tokens=1500,
        response_format={"type": "json_object"},
    )

    result = json.loads(response.choices[0].message.content or "{}")
    return result


# ── Workflow trigger ──

@app.post("/workflow/run", tags=["Workflow"])
async def trigger_workflow():
    """Manually trigger the full job-matching workflow."""
    await run_workflow()
    return {"status": "Workflow completed"}


# ── Include routers ──

app.include_router(resumes.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(browser.router)
