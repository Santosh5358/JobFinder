"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "resumes"
OPTIMIZED_DIR = DATA_DIR / "optimized_resumes"
DB_PATH = DATA_DIR / "jobfinder.db"

# Ensure directories exist
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OPTIMIZED_DIR.mkdir(parents=True, exist_ok=True)

# GitHub Copilot / LLM Configuration
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
GITHUB_MODELS_ENDPOINT = "https://models.inference.ai.azure.com"

# Job scraping settings
JOB_SCAN_INTERVAL_MINUTES = int(os.getenv("JOB_SCAN_INTERVAL_MINUTES", "60"))
MATCH_THRESHOLD = float(os.getenv("MATCH_THRESHOLD", "0.60"))
MAX_JOB_AGE_DAYS = int(os.getenv("MAX_JOB_AGE_DAYS", "3"))

# Matching/apply focus settings
EXCLUDED_JOB_SOURCES = {
	s.strip().lower()
	for s in os.getenv("EXCLUDED_JOB_SOURCES", "career_accenture").split(",")
	if s.strip()
}
EXCLUDED_COMPANIES = {
	s.strip().lower()
	for s in os.getenv("EXCLUDED_COMPANIES", "accenture").split(",")
	if s.strip()
}
AUTO_APPLY_MIN_MATCH_SCORE = float(os.getenv("AUTO_APPLY_MIN_MATCH_SCORE", "0.60"))
AUTO_APPLY_MIN_MATCHED_SKILLS = int(os.getenv("AUTO_APPLY_MIN_MATCHED_SKILLS", "3"))
ENFORCE_EXPERIENCE_GATE = os.getenv("ENFORCE_EXPERIENCE_GATE", "true").lower() in {"1", "true", "yes", "on"}

# Email / Notification settings
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
NOTIFICATION_EMAIL = os.getenv("NOTIFICATION_EMAIL", "")

# Career portal credentials (optional)
ACCENTURE_EMAIL = os.getenv("ACCENTURE_EMAIL", "")
ACCENTURE_PASSWORD = os.getenv("ACCENTURE_PASSWORD", "")
PORTAL_LOGIN_EMAIL = os.getenv("PORTAL_LOGIN_EMAIL", "")
PORTAL_LOGIN_PASSWORD = os.getenv("PORTAL_LOGIN_PASSWORD", "")

# Database
DATABASE_URL = f"sqlite:///{DB_PATH}"
