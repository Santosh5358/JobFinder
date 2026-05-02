"""Pydantic schemas for API request/response validation."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr


# ── User ──
class UserCreate(BaseModel):
    email: EmailStr
    name: str


class UserUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: Optional[str] = None
    naukri_url: Optional[str] = None
    target_role: Optional[str] = None
    target_location: Optional[str] = None
    job_hunt_start: Optional[datetime] = None
    job_hunt_deadline: Optional[datetime] = None
    weekly_apply_goal: Optional[int] = None


class UserResponse(BaseModel):
    id: int
    email: str
    name: str
    phone: Optional[str] = ""
    linkedin_url: Optional[str] = ""
    naukri_url: Optional[str] = ""
    target_role: Optional[str] = ""
    target_location: Optional[str] = ""
    job_hunt_start: Optional[datetime] = None
    job_hunt_deadline: Optional[datetime] = None
    weekly_apply_goal: Optional[int] = 10
    created_at: datetime

    class Config:
        from_attributes = True


# ── Resume ──
class ResumeResponse(BaseModel):
    id: int
    user_id: int
    filename: str
    skills: str
    experience: str
    education: str
    uploaded_at: datetime
    is_primary: bool

    class Config:
        from_attributes = True


class ResumeParsed(BaseModel):
    raw_text: str
    skills: list[str]
    experience: list[dict]
    education: list[dict]


# ── Job ──
class JobResponse(BaseModel):
    id: int
    title: str
    company: str
    location: str
    description: str
    requirements: str
    job_url: str
    source: str
    job_type: str
    is_remote: bool
    country: str
    salary_range: str
    posted_at: Optional[datetime] = None
    scraped_at: datetime

    class Config:
        from_attributes = True


class JobFilter(BaseModel):
    keywords: Optional[list[str]] = None
    location: Optional[str] = None
    is_remote: Optional[bool] = None
    job_type: Optional[str] = None


# ── Application ──
class ApplicationResponse(BaseModel):
    id: int
    user_id: int
    job_id: int
    match_score: float
    status: str
    optimized_resume_path: str
    applied_at: Optional[datetime] = None
    created_at: datetime
    notes: str

    class Config:
        from_attributes = True


class MatchResult(BaseModel):
    job_id: int
    job_title: str
    company: str
    match_score: float
    matched_skills: list[str]
    missing_skills: list[str]
    recommendation: str
