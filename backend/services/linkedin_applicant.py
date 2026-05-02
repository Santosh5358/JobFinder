"""
LinkedIn Auto-Apply — Uses Playwright to apply to LinkedIn jobs via Easy Apply.
Requires the user to be logged into LinkedIn in Chrome.
"""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from backend.services.browser_automation import browser_manager

logger = logging.getLogger(__name__)

# Delays between actions to be respectful
ACTION_DELAY_MS = 1500
PAGE_LOAD_TIMEOUT = 20000


async def apply_linkedin_job(job_url: str, resume_pdf_path: Optional[str] = None,
                             user_name: str = "", user_email: str = "",
                             user_phone: str = "") -> dict:
    """
    Navigate to a LinkedIn job posting and apply.
    - If Easy Apply → complete the multi-step form
    - If external company link → follow redirect and apply on company portal
    """
    page = None
    try:
        page = await browser_manager.new_page()
        await page.goto(job_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
        await page.wait_for_timeout(2000)

        if "linkedin.com" not in page.url:
            return {"success": False, "message": "Not a LinkedIn URL", "method": "skipped"}

        if "/login" in page.url or "/authwall" in page.url:
            return {"success": False, "message": "Not logged into LinkedIn. Go to Profile → 'Login to LinkedIn' first.", "method": "skipped"}

        # Try Easy Apply first
        easy_apply_btn = await _find_easy_apply_button(page)
        if easy_apply_btn:
            return await _handle_easy_apply(page, easy_apply_btn, resume_pdf_path)

        # No Easy Apply — follow external Apply link to company portal
        return await _handle_external_apply(page, resume_pdf_path, user_name, user_email, user_phone)

    except PlaywrightTimeout:
        return {"success": False, "message": "Page load timed out", "method": "skipped"}
    except Exception as e:
        logger.error("LinkedIn apply error for %s: %s", job_url, e)
        return {"success": False, "message": str(e), "method": "skipped"}
    finally:
        if page:
            try:
                await page.close()
            except Exception:
                pass


async def _find_easy_apply_button(page: Page):
    """Find the Easy Apply button on a LinkedIn job page."""
    selectors = [
        "button.jobs-apply-button",
        "button:has-text('Easy Apply')",
        "[data-control-name='jobdetails_topcard_inapply']",
        ".jobs-apply-button--top-card",
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                return btn
        except Exception:
            continue
    return None


async def _handle_easy_apply(page: Page, button, resume_pdf_path: Optional[str]) -> dict:
    """Handle the LinkedIn Easy Apply flow (multi-step modal)."""
    try:
        await button.click()
        await page.wait_for_timeout(ACTION_DELAY_MS)

        # Wait for the Easy Apply modal to appear
        modal = page.locator(".jobs-easy-apply-modal, .artdeco-modal")
        try:
            await modal.wait_for(state="visible", timeout=5000)
        except PlaywrightTimeout:
            return {"success": False, "message": "Easy Apply modal didn't open", "method": "easy_apply"}

        # Handle multi-step form
        max_steps = 10
        for step in range(max_steps):
            await page.wait_for_timeout(ACTION_DELAY_MS)

            # Check for resume upload step
            if resume_pdf_path:
                await _try_upload_resume(page, resume_pdf_path)

            # Check if there's a Submit button (final step)
            submit_btn = page.locator("button:has-text('Submit application'), button[aria-label='Submit application']")
            if await submit_btn.count() > 0 and await submit_btn.first.is_visible(timeout=1000):
                await submit_btn.first.click()
                await page.wait_for_timeout(2000)

                # Check for success confirmation
                success = page.locator(
                    ".artdeco-inline-feedback--success, "
                    ":text('Application submitted'), "
                    ":text('application was sent')"
                )
                if await success.count() > 0:
                    logger.info("LinkedIn Easy Apply submitted successfully")
                    return {"success": True, "message": "Application submitted via Easy Apply!", "method": "easy_apply"}
                else:
                    return {"success": True, "message": "Submit clicked — check LinkedIn for confirmation", "method": "easy_apply"}

            # Look for Next/Continue/Review button to go to next step
            next_btn = page.locator(
                "button:has-text('Next'), "
                "button:has-text('Continue'), "
                "button:has-text('Review'), "
                "button[aria-label='Continue to next step'], "
                "button[aria-label='Review your application']"
            )
            if await next_btn.count() > 0 and await next_btn.first.is_enabled(timeout=1000):
                await next_btn.first.click()
                continue

            # If neither Next nor Submit found, might need user input
            # Check for required fields that need filling
            required_empty = page.locator("input[required]:not([value]), select[required]")
            if await required_empty.count() > 0:
                return {
                    "success": False,
                    "message": f"Easy Apply step {step+1}: requires manual input for some fields. Browser left open.",
                    "method": "easy_apply",
                }

        return {"success": False, "message": "Too many steps — needs manual completion", "method": "easy_apply"}

    except Exception as e:
        logger.error("Easy Apply flow error: %s", e)
        return {"success": False, "message": f"Easy Apply error: {e}", "method": "easy_apply"}


async def _try_upload_resume(page: Page, resume_path: str):
    """Try to upload the optimized resume if there's a file input."""
    path = Path(resume_path)
    if not path.exists():
        return
    try:
        file_input = page.locator("input[type='file']")
        if await file_input.count() > 0:
            await file_input.first.set_input_files(str(path))
            logger.info("Uploaded resume: %s", path.name)
            await page.wait_for_timeout(1000)
    except Exception as e:
        logger.debug("Resume upload attempt: %s", e)


async def _handle_external_apply(page: Page, resume_pdf_path: Optional[str],
                                  user_name: str, user_email: str,
                                  user_phone: str) -> dict:
    """
    Handle LinkedIn jobs that redirect to a company's career portal.
    Clicks the Apply button, follows the redirect, and fills the company form.
    """
    try:
        # Find the external Apply button on LinkedIn
        apply_selectors = [
            "button:has-text('Apply')",
            "a:has-text('Apply')",
            "a.jobs-apply-button",
            "[data-control-name='jobdetails_topcard_inapply']",
        ]

        clicked = False
        for sel in apply_selectors:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=2000):
                    # Listen for new tab (company sites often open in new tab)
                    async with page.context.expect_page(timeout=10000) as new_page_info:
                        await btn.click()
                    company_page = await new_page_info.value
                    await company_page.wait_for_load_state("domcontentloaded")
                    await company_page.wait_for_timeout(2000)

                    logger.info("Redirected to company portal: %s", company_page.url)

                    # Now apply on the company portal
                    result = await _apply_on_company_portal(
                        company_page, resume_pdf_path,
                        user_name, user_email, user_phone,
                    )
                    try:
                        await company_page.close()
                    except Exception:
                        pass
                    return result
            except Exception:
                # No new tab opened — the page might have navigated in-place
                continue

        # Fallback: maybe the page navigated in the same tab
        await page.wait_for_timeout(1000)
        if "linkedin.com" not in page.url:
            logger.info("Navigated to company portal: %s", page.url)
            return await _apply_on_company_portal(
                page, resume_pdf_path,
                user_name, user_email, user_phone,
            )

        return {"success": False, "message": "No Apply button found on LinkedIn job page", "method": "skipped"}

    except Exception as e:
        logger.error("External apply error: %s", e)
        return {"success": False, "message": f"External apply error: {e}", "method": "company_portal"}


async def _apply_on_company_portal(page: Page, resume_pdf_path: Optional[str],
                                    user_name: str, user_email: str,
                                    user_phone: str) -> dict:
    """Apply on a company's career portal (Greenhouse, Lever, Workday, generic)."""
    try:
        url = page.url.lower()
        portal_name = "company portal"

        # Detect known ATS platforms
        if "greenhouse" in url:
            portal_name = "Greenhouse"
        elif "lever.co" in url:
            portal_name = "Lever"
        elif "workday" in url or "myworkdayjobs" in url:
            portal_name = "Workday"
        elif "smartrecruiters" in url:
            portal_name = "SmartRecruiters"
        elif "icims" in url:
            portal_name = "iCIMS"

        # Try to find and click "Apply" button on the career page
        apply_btns = [
            "a:has-text('Apply Now')",
            "a:has-text('Apply for this job')",
            "button:has-text('Apply Now')",
            "button:has-text('Apply')",
            "a:has-text('Apply')",
            "#apply-button",
            ".apply-button",
        ]
        for sel in apply_btns:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1500):
                    await btn.click()
                    await page.wait_for_timeout(ACTION_DELAY_MS)
                    break
            except Exception:
                continue

        # Fill form fields
        name_parts = (user_name or "").split()
        first_name = name_parts[0] if name_parts else ""
        last_name = name_parts[-1] if len(name_parts) > 1 else ""

        await _safe_fill(page, "input[name*='first_name'], input[id*='first_name'], input[placeholder*='First']", first_name)
        await _safe_fill(page, "input[name*='last_name'], input[id*='last_name'], input[placeholder*='Last']", last_name)
        await _safe_fill(page, "input[name*='name']:not([name*='first']):not([name*='last']), input[id*='name']", user_name)
        await _safe_fill(page, "input[name*='email'], input[type='email'], input[id*='email']", user_email)
        await _safe_fill(page, "input[name*='phone'], input[type='tel'], input[id*='phone']", user_phone)

        # Upload resume
        if resume_pdf_path:
            await _try_upload_resume(page, resume_pdf_path)

        # Try to submit
        submit_selectors = [
            "button[type='submit']",
            "input[type='submit']",
            "button:has-text('Submit Application')",
            "button:has-text('Submit')",
            "button:has-text('Apply')",
        ]
        for sel in submit_selectors:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1000):
                    await btn.click()
                    await page.wait_for_timeout(3000)
                    return {
                        "success": True,
                        "message": f"Applied on {portal_name} ({page.url})",
                        "method": "company_portal",
                    }
            except Exception:
                continue

        return {
            "success": True,
            "message": f"Opened {portal_name} career page — may need manual completion ({page.url})",
            "method": "company_portal",
        }

    except Exception as e:
        return {"success": False, "message": f"Company portal error: {e}", "method": "company_portal"}


async def _safe_fill(page: Page, selector: str, value: str):
    """Fill a form field if it exists and is empty."""
    if not value:
        return
    try:
        field = page.locator(selector).first
        if await field.is_visible(timeout=500):
            current = await field.input_value() or ""
            if not current.strip():
                await field.fill(value)
    except Exception:
        pass
