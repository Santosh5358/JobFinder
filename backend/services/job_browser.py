"""
Browser-based Job Discovery — Like a real person searching company career pages.

Uses Playwright (headless) to:
  1. Visit company career pages
  2. Search for relevant jobs by keyword
  3. Extract job listings (title, URL, location)
  4. Visit each job page to get the full description

Also searches Google for additional job listings.
"""

import asyncio
import logging
import os
import re
import threading
from concurrent.futures import Future
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, quote_plus

from playwright.async_api import async_playwright, Page, Browser

logger = logging.getLogger(__name__)


def _run_in_playwright_thread(coro_func, *args, **kwargs):
    """
    Run an async Playwright coroutine in a dedicated thread with its own
    ProactorEventLoop (required on Windows for subprocess support).
    """
    future: Future = Future()

    def _thread_target():
        try:
            if os.name == "nt":
                loop = asyncio.ProactorEventLoop()
            else:
                loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                result = loop.run_until_complete(coro_func(*args, **kwargs))
                future.set_result(result)
            except Exception as exc:
                future.set_exception(exc)
            finally:
                loop.close()
        except Exception as exc:
            future.set_exception(exc)

    t = threading.Thread(target=_thread_target, daemon=True)
    t.start()
    return future.result(timeout=600)

# ── Company career portals ──
# Each entry defines how to browse a company's career page.
# {query} in search_url is replaced with the user's keywords.
COMPANY_PORTALS = [
    {
        "name": "Amazon",
        "search_url": "https://www.amazon.jobs/en/search?base_query={query}&country=IND",
        "link_pattern": r"/en/jobs/\d+",
        "base_url": "https://www.amazon.jobs",
    },
    {
        "name": "Microsoft",
        "search_url": "https://jobs.careers.microsoft.com/global/en/search?q={query}&lc=India&l=en_us&pg=1&pgSz=20&o=Relevance&flt=true",
        "link_pattern": r"/global/en/job/\d+|/careers/job/\d+",
        "base_url": "https://jobs.careers.microsoft.com",
    },
    {
        "name": "Google",
        "search_url": "https://www.google.com/about/careers/applications/jobs/results/?q={query}&location=India",
        "link_pattern": r"/jobs/results/\d+",
        "base_url": "https://www.google.com/about/careers/applications",
    },
    {
        "name": "Wipro",
        "search_url": "https://careers.wipro.com/search-jobs/{query}/India",
        "link_pattern": r"/job/[^\"']+",
        "base_url": "https://careers.wipro.com",
    },
    {
        "name": "TCS",
        "search_url": "https://www.tcs.com/careers/india/search-jobs?query={query}",
        "link_pattern": r"/careers/.*job",
        "base_url": "https://www.tcs.com",
    },
    {
        "name": "Cisco",
        "search_url": "https://jobs.cisco.com/jobs/SearchJobs/{query}?21178=%5B169482%5D&21178_format=6020",
        "link_pattern": r"/jobs/ProjectDetail/\d+",
        "base_url": "https://jobs.cisco.com",
    },
    {
        "name": "Accenture",
        "search_url": "https://www.accenture.com/in-en/careers/jobsearch?jk={query}&sb=0&pg=1&is=10",
        "link_pattern": r"/in-en/careers/jobdetails\?id=",
        "base_url": "https://www.accenture.com",
    },
    {
        "name": "Infosys",
        "search_url": "https://career.infosys.com/joblist?query={query}",
        "link_pattern": r"/jobdesc\?|/joblist\?.*jobId=",
        "base_url": "https://career.infosys.com",
    },
    {
        "name": "Cognizant",
        "search_url": "https://careers.cognizant.com/global/en/search-results?keywords={query}&location=India",
        "link_pattern": r"/global/en/job/[A-Za-z0-9_/-]+",
        "base_url": "https://careers.cognizant.com",
    },
    {
        "name": "JPMorgan",
        "search_url": "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/requisitions?keyword={query}&location=India&locationId=300000000289738&locationLevel=country",
        "link_pattern": r"/requisitions/preview/\d+",
        "base_url": "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001",
    },
    {
        "name": "Adobe",
        "search_url": "https://careers.adobe.com/us/en/search-results?keywords={query}&location=India",
        "link_pattern": r"/us/en/job/[A-Za-z0-9_/-]+",
        "base_url": "https://careers.adobe.com",
    },
    {
        "name": "Deloitte",
        "search_url": "https://apply.deloitte.com/careers/SearchJobs/{query}?sort=relevancy&listFilterMode=1",
        "link_pattern": r"/careers/JobDetail/\d+",
        "base_url": "https://apply.deloitte.com",
    },
    {
        "name": "Capgemini",
        "search_url": "https://www.capgemini.com/in-en/careers/job-search/?search_term={query}",
        "link_pattern": r"/job/",
        "base_url": "https://www.capgemini.com",
    },
    {
        "name": "Oracle",
        "search_url": "https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/jobcreation/requisitions?keyword={query}&location=India&locationId=300000000149325&locationLevel=country",
        "link_pattern": r"/requisitions/preview/\d+",
        "base_url": "https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/jobcreation",
    },
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
}

# Words commonly found in job listing links / titles
JOB_TITLE_WORDS = {
    "developer", "engineer", "architect", "analyst", "manager", "designer",
    "consultant", "specialist", "lead", "senior", "junior", "intern",
    "software", "backend", "frontend", "fullstack", "full-stack", "devops",
    "data", "cloud", "security", "product", "project", "qa", "test",
    "sre", "platform", "mobile", "ios", "android", "ml", "ai",
}


async def discover_jobs(keywords: str = "software developer",
                        max_per_company: int = 15) -> list[dict]:
    """
    Browse company career pages like a real person and extract job listings.
    Returns raw job dicts ready for persist_jobs().
    Runs Playwright in a separate thread to avoid Windows event loop issues.
    """
    return await asyncio.to_thread(
        _run_in_playwright_thread,
        _discover_jobs_impl,
        keywords,
        max_per_company,
    )


async def _discover_jobs_impl(keywords: str = "software developer",
                              max_per_company: int = 15) -> list[dict]:
    all_jobs: list[dict] = []
    browser = None
    pw = None

    try:
        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )

        for portal in COMPANY_PORTALS:
            try:
                jobs = await _browse_career_page(
                    browser, portal, keywords, max_per_company
                )
                all_jobs.extend(jobs)
                logger.info(
                    "%s: found %d jobs", portal["name"], len(jobs)
                )
            except Exception as exc:
                logger.warning(
                    "%s: career page scrape failed — %s", portal["name"], exc
                )

        # Also try Google job search as a bonus source
        try:
            google_jobs = await _search_google_jobs(browser, keywords)
            all_jobs.extend(google_jobs)
            logger.info("Google search: found %d jobs", len(google_jobs))
        except Exception as exc:
            logger.warning("Google job search failed: %s", exc)

        # Deduplicate before enriching
        seen: set[str] = set()
        unique: list[dict] = []
        for j in all_jobs:
            url = j.get("job_url", "")
            if url and url not in seen:
                seen.add(url)
                unique.append(j)

        # Enrich: visit each job page to get the full description
        logger.info("Enriching %d jobs with full descriptions…", len(unique))
        enriched = await _enrich_jobs_batch(browser, unique)

    except Exception as exc:
        logger.error("Browser job discovery failed: %s", exc)
        enriched = all_jobs
    finally:
        if browser:
            await browser.close()
        if pw:
            await pw.stop()

    # Final deduplicate
    seen2: set[str] = set()
    final: list[dict] = []
    for j in enriched:
        url = j.get("job_url", "")
        if url and url not in seen2:
            seen2.add(url)
            final.append(j)

    logger.info("Browser discovery total: %d unique jobs (enriched)", len(final))
    return final


async def enrich_db_jobs() -> int:
    """
    Find career page jobs in the DB with short descriptions and enrich them
    by visiting their job pages. Returns count of enriched jobs.
    Runs Playwright in a separate thread to avoid Windows event loop issues.
    """
    return await asyncio.to_thread(_run_in_playwright_thread, _enrich_db_jobs_impl)


async def _enrich_db_jobs_impl() -> int:
    from backend.models.database import SessionLocal, Job

    db = SessionLocal()
    enriched_count = 0
    try:
        sparse_jobs = (
            db.query(Job)
            .filter(
                Job.source.like("career_%"),
                Job.job_url.isnot(None),
            )
            .all()
        )
        sparse_jobs = [j for j in sparse_jobs if len(j.description or "") < 200]

        if not sparse_jobs:
            logger.info("No sparse career page jobs to enrich")
            return 0

        logger.info("Enriching %d sparse career page jobs…", len(sparse_jobs))

        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )

        try:
            for job in sparse_jobs:
                try:
                    desc = await _fetch_page_description(browser, job.job_url)
                    if desc and len(desc) > len(job.description or ""):
                        job.description = desc[:5000]
                        job.requirements = _extract_requirements(desc)
                        enriched_count += 1
                except Exception as exc:
                    logger.debug("Enrich failed for %s: %s", job.job_url, exc)
            db.commit()
        finally:
            await browser.close()
            await pw.stop()

        logger.info("Enriched %d jobs with full descriptions", enriched_count)
    finally:
        db.close()

    return enriched_count


async def _enrich_jobs_batch(browser: Browser, jobs: list[dict]) -> list[dict]:
    """Visit each job page to get a full description. Modifies jobs in-place."""
    for job in jobs:
        url = job.get("job_url", "")
        desc = job.get("description", "")

        # Skip if already has a rich description
        if len(desc) > 200:
            continue

        try:
            full_desc = await _fetch_page_description(browser, url)
            if full_desc and len(full_desc) > len(desc):
                job["description"] = full_desc[:5000]
                job["requirements"] = _extract_requirements(full_desc)
        except Exception as exc:
            logger.debug("Enrich failed for %s: %s", url, exc)

    return jobs


async def _fetch_page_description(browser: Browser, url: str) -> str:
    """Visit a single job URL and extract the description text."""
    page = await browser.new_page()
    try:
        page.set_default_timeout(15000)
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(2500)

        text = await page.evaluate("""() => {
            const selectors = [
                '[class*="job-description"]', '[class*="jobDescription"]',
                '[class*="job-detail"]', '[class*="jobDetail"]',
                '[id*="job-description"]', '[id*="jobDescription"]',
                '[class*="description"]', '[class*="posting-"]',
                '[class*="qualifications"]', '[class*="requirements"]',
                'article', 'main', '[role="main"]',
            ];
            for (const sel of selectors) {
                const el = document.querySelector(sel);
                if (el && el.innerText.trim().length > 200) {
                    return el.innerText.trim();
                }
            }
            return document.body.innerText.trim();
        }""")
        return text[:8000] if text else ""
    except Exception:
        return ""
    finally:
        await page.close()


def _extract_requirements(text: str) -> str:
    """Pull out skills and requirements keywords from a job description."""
    from backend.services.resume_parser import SKILL_KEYWORDS
    text_lower = text.lower()
    found = []
    for skill in SKILL_KEYWORDS:
        if re.search(r"\b" + re.escape(skill) + r"\b", text_lower):
            found.append(skill)
    return ", ".join(found)


async def get_job_description(job_url: str) -> str:
    """
    Visit a job page and extract the full description text.
    Standalone version that creates its own browser.
    Runs Playwright in a separate thread.
    """
    return await asyncio.to_thread(_run_in_playwright_thread, _get_job_description_impl, job_url)


async def _get_job_description_impl(job_url: str) -> str:
    pw = None
    browser = None
    try:
        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        return await _fetch_page_description(browser, job_url)
    except Exception as exc:
        logger.warning("Failed to get JD from %s: %s", job_url, exc)
        return ""
    finally:
        if browser:
            await browser.close()
        if pw:
            await pw.stop()


# ── Internal helpers ──

async def _browse_career_page(browser: Browser, portal: dict,
                              keywords: str, max_jobs: int) -> list[dict]:
    """Visit a single company career page, search, and extract job listings."""
    page = await browser.new_page()
    page.set_default_timeout(20000)
    jobs: list[dict] = []

    try:
        search_url = portal["search_url"].format(query=quote_plus(keywords))
        await page.goto(search_url, wait_until="domcontentloaded", timeout=25000)

        # Wait for dynamic content — try networkidle first, fallback to timer
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        await page.wait_for_timeout(3000)

        # Try scrolling down to load more results (lazy-loaded SPAs)
        for _ in range(3):
            await page.evaluate("window.scrollBy(0, window.innerHeight)")
            await page.wait_for_timeout(1000)

        # Extract all links from the page
        links = await page.evaluate("""() => {
            const results = [];
            const seen = new Set();
            document.querySelectorAll('a[href]').forEach(a => {
                const href = a.href;
                const text = (a.innerText || a.textContent || '').trim();
                // Also check parent element text for job title
                const parentText = a.closest('li, div, tr, article')?.innerText?.trim() || '';
                if (href && !seen.has(href) && text.length > 0) {
                    seen.add(href);
                    results.push({
                        href: href,
                        text: text.substring(0, 300),
                        parentText: parentText.substring(0, 500),
                    });
                }
            });
            return results;
        }""")

        link_pattern = portal.get("link_pattern", "")
        base_url = portal.get("base_url", "")
        company_name = portal["name"]

        for link in links:
            href = link["href"]
            text = link["text"]
            parent_text = link.get("parentText", "")

            # Check if this link matches the job link pattern
            is_job_link = False
            if link_pattern and re.search(link_pattern, href, re.IGNORECASE):
                is_job_link = True

            # If no specific pattern matched, try heuristic detection
            if not is_job_link:
                href_lower = href.lower()
                # URL must have a job-like path segment
                has_job_path = any(seg in href_lower for seg in
                                   ["/job/", "/jobs/", "/requisition", "/position",
                                    "/opening", "/jobdetail", "/jobdesc", "/vacancy"])
                if not has_job_path:
                    continue
                # The link text should look like a job title (multiple words, not nav text)
                text_lower = text.lower()
                word_count = len(text.split())
                has_title_word = any(w in text_lower for w in JOB_TITLE_WORDS)
                if has_title_word or word_count >= 3:
                    is_job_link = True

            if not is_job_link:
                continue

            # Skip navigation/utility links
            if len(text) < 5 or len(text) > 200:
                continue
            skip_words = {"sign in", "login", "register", "home", "about", "contact",
                          "privacy", "terms", "cookie", "menu", "search", "filter",
                          "next", "previous", "page", "load more", "show more",
                          "skip to main content", "explore all careers", "how we hire",
                          "back to search", "view all", "see all", "apply now"}
            if text.lower().strip() in skip_words:
                continue
            # Skip if text is too generic (nav links)
            if len(text.split()) <= 1 and text.lower() not in JOB_TITLE_WORDS:
                continue

            # Build full URL
            job_url = href
            if not href.startswith("http"):
                job_url = urljoin(base_url, href)

            # Extract location from parent text
            location = _extract_location(parent_text) or "India"

            jobs.append({
                "title": _clean_title(text),
                "company": company_name,
                "location": location,
                "description": _clean_text(parent_text) if parent_text else f"{text} at {company_name}",
                "requirements": "",
                "job_url": job_url,
                "source": f"career_{company_name.lower().replace(' ', '_')}",
                "job_type": "full-time",
                "is_remote": "remote" in (text + parent_text).lower(),
                "country": "India",
                "salary_range": "",
                "posted_at": datetime.now(timezone.utc),
            })

            if len(jobs) >= max_jobs:
                break

    except Exception as exc:
        logger.warning("Error browsing %s: %s", portal["name"], exc)
    finally:
        await page.close()

    return jobs


async def _search_google_jobs(browser: Browser, keywords: str,
                              max_results: int = 20) -> list[dict]:
    """
    Search Google for job listings — like a real person typing in the search bar.
    Uses Google's regular search (not APIs) and extracts job-related links.
    """
    jobs: list[dict] = []
    page = await browser.new_page()
    page.set_default_timeout(15000)

    try:
        query = f"{keywords} jobs India careers apply"
        await page.goto(
            f"https://www.google.com/search?q={quote_plus(query)}&num=30",
            wait_until="domcontentloaded",
            timeout=20000,
        )
        await page.wait_for_timeout(2000)

        # Extract search result links
        links = await page.evaluate("""() => {
            const results = [];
            // Google organic results
            document.querySelectorAll('a[href]').forEach(a => {
                const href = a.href;
                const h3 = a.querySelector('h3');
                const text = h3 ? h3.innerText.trim() : '';
                if (href && text && !href.includes('google.com') &&
                    !href.includes('youtube.com') && !href.includes('accounts.google')) {
                    results.push({ href, text });
                }
            });
            return results;
        }""")

        for link in links[:max_results]:
            href = link["href"]
            text = link["text"]

            # Only keep links that look like job listings
            href_lower = href.lower()
            text_lower = text.lower()
            is_job = any(
                w in href_lower
                for w in ["/job", "/career", "/requisition", "/position", "/opening", "/apply"]
            ) or any(
                w in text_lower
                for w in ["developer", "engineer", "analyst", "manager", "hiring", "opening"]
            )

            if not is_job:
                continue

            # Extract company from URL domain
            domain_match = re.search(r"https?://(?:www\.)?([^/]+)", href)
            domain = domain_match.group(1) if domain_match else ""
            company = domain.split(".")[0].title() if domain else ""

            jobs.append({
                "title": text,
                "company": company,
                "location": "India",
                "description": text,
                "requirements": "",
                "job_url": href,
                "source": "google_search",
                "job_type": "full-time",
                "is_remote": "remote" in text_lower,
                "country": "India",
                "salary_range": "",
                "posted_at": datetime.now(timezone.utc),
            })

    except Exception as exc:
        logger.warning("Google search failed: %s", exc)
    finally:
        await page.close()

    return jobs


def _clean_title(text: str) -> str:
    """Clean up a job title extracted from a link."""
    # Remove extra whitespace
    text = re.sub(r"\s+", " ", text).strip()
    # Remove common prefixes/suffixes
    text = re.sub(r"^(Apply for|View|Open)\s+", "", text, flags=re.IGNORECASE)
    # Truncate at location-like suffixes (e.g., "... United States, Washington, Redmond Posted ...")
    text = re.sub(r"\s+(United States|India|Posted \d+).*$", "", text, flags=re.IGNORECASE)
    # Cap length
    if len(text) > 150:
        text = text[:150].rsplit(" ", 1)[0] + "…"
    return text


def _clean_text(text: str) -> str:
    """Clean extracted text, removing excessive whitespace."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 2000:
        text = text[:2000]
    return text


def _extract_location(text: str) -> str:
    """Try to extract a location string from surrounding text."""
    # Common Indian cities
    cities = [
        "Bangalore", "Bengaluru", "Mumbai", "Hyderabad", "Chennai", "Pune",
        "Delhi", "Gurgaon", "Gurugram", "Noida", "Kolkata", "Ahmedabad",
        "Jaipur", "Thiruvananthapuram", "Kochi", "Chandigarh", "Lucknow",
        "Indore", "Coimbatore", "Mysore", "Nagpur", "Bhubaneswar",
    ]
    found = []
    for city in cities:
        if re.search(rf"\b{city}\b", text, re.IGNORECASE):
            found.append(city)
    if found:
        return ", ".join(found[:3])

    if "remote" in text.lower():
        return "Remote"
    if "india" in text.lower():
        return "India"
    return ""
