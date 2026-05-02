"""Quick test: does Playwright discover_jobs work in a thread?"""
import asyncio
from backend.services.job_browser import discover_jobs

async def main():
    print("Starting discovery (max 3 per company)...")
    jobs = await discover_jobs(keywords="software developer", max_per_company=3)
    print(f"Found {len(jobs)} jobs")
    for j in jobs[:10]:
        src = j.get("source", "?")
        title = j.get("title", "?")[:60]
        desc_len = len(j.get("description", ""))
        print(f"  [{src}] {title} ({desc_len} chars)")

asyncio.run(main())
