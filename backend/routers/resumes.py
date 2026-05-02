"""Resume management endpoints."""

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.config import UPLOAD_DIR
from backend.models.database import get_db, Resume, User
from backend.models.schemas import ResumeResponse
from backend.services.resume_parser import parse_resume

router = APIRouter(prefix="/resumes", tags=["Resumes"])


@router.post("/upload/{user_id}", response_model=ResumeResponse)
async def upload_resume(user_id: int, file: UploadFile = File(...),
                        db: Session = Depends(get_db)):
    """Upload and parse a resume (PDF or DOCX)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Validate file type
    allowed = {".pdf", ".docx", ".doc", ".txt"}
    ext = Path(file.filename or "file").suffix.lower()
    if ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(allowed)}",
        )

    # Save file
    safe_name = f"user{user_id}_{file.filename}"
    dest = UPLOAD_DIR / safe_name
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # Parse
    parsed = parse_resume(str(dest))

    # Deactivate previous primary resumes
    db.query(Resume).filter(
        Resume.user_id == user_id, Resume.is_primary.is_(True)
    ).update({"is_primary": False})

    resume = Resume(
        user_id=user_id,
        filename=safe_name,
        filepath=str(dest),
        raw_text=parsed["raw_text"],
        skills=parsed["skills"],
        experience=parsed["experience"],
        education=parsed["education"],
        is_primary=True,
    )
    db.add(resume)
    db.commit()
    db.refresh(resume)
    return resume


@router.get("/{user_id}", response_model=list[ResumeResponse])
async def list_resumes(user_id: int, db: Session = Depends(get_db)):
    """List all resumes for a user."""
    return db.query(Resume).filter(Resume.user_id == user_id).all()


@router.get("/detail/{resume_id}")
async def get_resume_detail(resume_id: int, db: Session = Depends(get_db)):
    """Get parsed resume details."""
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return {
        "id": resume.id,
        "filename": resume.filename,
        "skills": json.loads(resume.skills) if resume.skills else [],
        "experience": json.loads(resume.experience) if resume.experience else [],
        "education": json.loads(resume.education) if resume.education else [],
        "raw_text_preview": (resume.raw_text or "")[:500],
    }
