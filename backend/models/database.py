"""SQLAlchemy database models and session management."""

from datetime import datetime, timezone
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text,
    DateTime, Boolean, ForeignKey, Enum as SAEnum,
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
import enum

from backend.config import DATABASE_URL

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ApplicationStatus(str, enum.Enum):
    READY = "ready"          # Resume optimized, ready to apply via career page
    APPLIED = "applied"      # User confirmed they applied through career page
    INTERVIEW = "interview"
    REJECTED = "rejected"
    OFFERED = "offered"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    phone = Column(String(50), default="")
    linkedin_url = Column(String(1000), default="")
    naukri_url = Column(String(1000), default="")
    target_role = Column(String(500), default="")    # e.g. "Java Backend Developer"
    target_location = Column(String(500), default="")  # e.g. "Bengaluru, India"
    job_hunt_start = Column(DateTime, nullable=True)   # When user started the hunt
    job_hunt_deadline = Column(DateTime, nullable=True) # Target date (e.g. 3 months)
    weekly_apply_goal = Column(Integer, default=10)     # Weekly application target
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    resumes = relationship("Resume", back_populates="user")
    applications = relationship("Application", back_populates="user")


class Resume(Base):
    __tablename__ = "resumes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    filename = Column(String(500), nullable=False)
    filepath = Column(String(1000), nullable=False)
    raw_text = Column(Text, default="")
    skills = Column(Text, default="")          # JSON list
    experience = Column(Text, default="")      # JSON list
    education = Column(Text, default="")       # JSON list
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    is_primary = Column(Boolean, default=True)

    user = relationship("User", back_populates="resumes")


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(500), nullable=False)
    company = Column(String(500), nullable=False)
    location = Column(String(500), default="")
    description = Column(Text, default="")
    requirements = Column(Text, default="")
    job_url = Column(String(2000), default="")
    source = Column(String(255), default="")       # e.g. "naukri", "linkedin", "remote"
    job_type = Column(String(100), default="")      # full-time, contract, etc.
    is_remote = Column(Boolean, default=False)
    country = Column(String(100), default="India")
    salary_range = Column(String(255), default="")
    posted_at = Column(DateTime, nullable=True)
    scraped_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    applications = relationship("Application", back_populates="job")


class Application(Base):
    __tablename__ = "applications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    match_score = Column(Float, default=0.0)
    status = Column(SAEnum(ApplicationStatus), default=ApplicationStatus.READY)
    optimized_resume_path = Column(String(1000), default="")
    applied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    notes = Column(Text, default="")

    user = relationship("User", back_populates="applications")
    job = relationship("Job", back_populates="applications")


# Create all tables
Base.metadata.create_all(bind=engine)
