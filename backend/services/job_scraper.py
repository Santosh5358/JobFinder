"""Job scraper — browses company career pages like a real person."""

import logging
from datetime import datetime, timezone
from typing import Optional

from backend.models.database import SessionLocal, Job
from backend.config import MAX_JOB_AGE_DAYS

logger = logging.getLogger(__name__)


# ── Public API ──

async def fetch_all_jobs(keywords: Optional[str] = None) -> list[dict]:
    """
    Fetch jobs directly from company career portals using browser-based discovery.
    """
    kw = keywords or "software developer"

    from backend.services.job_browser import discover_jobs
    try:
        jobs = await discover_jobs(keywords=kw)
        logger.info("Career page discovery: %d jobs", len(jobs))
        return jobs
    except Exception as exc:
        logger.warning("Career page discovery failed: %s", exc)
        return []


def persist_jobs(jobs: list[dict]) -> int:
    """
    Store scraped jobs in the database, skipping duplicates by job_url.
    Drops jobs older than MAX_JOB_AGE_DAYS.
    Returns the number of new jobs inserted.
    """
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_JOB_AGE_DAYS)

    db = SessionLocal()
    inserted = 0
    try:
        existing_urls: set[str] = {
            row[0] for row in db.query(Job.job_url).all() if row[0]
        }
        for j in jobs:
            url = j.get("job_url", "")
            if not url or url in existing_urls:
                continue
            # Skip jobs that are confirmed older than the freshness window
            posted = j.get("posted_at")
            if posted and hasattr(posted, "tzinfo"):
                if posted.tzinfo is None:
                    posted = posted.replace(tzinfo=timezone.utc)
                if posted < cutoff:
                    continue
            db.add(Job(**j))
            existing_urls.add(url)
            inserted += 1
        db.commit()
    finally:
        db.close()
    return inserted
