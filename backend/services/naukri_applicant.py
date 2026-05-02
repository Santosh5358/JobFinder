"""
Naukri Auto-Apply — Uses Playwright to apply to Naukri jobs.
Requires the user to be logged into Naukri in Chrome.
"""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from backend.services.browser_automation import browser_manager

logger = logging.getLogger(__name__)

ACTION_DELAY_MS = 1500
PAGE_LOAD_TIMEOUT = 20000


async def apply_naukri_job(job_url: str, resume_pdf_path: Optional[str] = None) -> dict:
    """
    Navigate to a Naukri job posting and attempt to apply.

    Returns:
        {"success": bool, "message": str, "method": "naukri_apply"|"redirect"|"skipped"}
    """
    page = None
    try:
        page = await browser_manager.new_page()
        await page.goto(job_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
        await page.wait_for_timeout(2000)

        # Check if on Naukri
        if "naukri.com" not in page.url:
            return {"success": False, "message": "Not a Naukri URL", "method": "skipped"}

        # Check login
        login_prompt = page.locator(".login-layer, :text('Login'), #login_Layer")
        if await login_prompt.count() > 0:
            visible = False
            try:
                visible = await login_prompt.first.is_visible(timeout=1000)
            except Exception:
                pass
            if visible:
                return {"success": False, "message": "Not logged into Naukri. Please log in first.", "method": "skipped"}

        # Look for Apply button
        apply_btn = await _find_apply_button(page)

        if apply_btn:
            return await _handle_naukri_apply(page, apply_btn, resume_pdf_path)
        else:
            # Check if already applied
            already = page.locator(":text('Already Applied'), :text('already applied'), .already-applied")
            if await already.count() > 0:
                return {"success": True, "message": "Already applied to this job on Naukri", "method": "naukri_apply"}
            return {"success": False, "message": "No Apply button found", "method": "skipped"}

    except PlaywrightTimeout:
        return {"success": False, "message": "Page load timed out", "method": "skipped"}
    except Exception as e:
        logger.error("Naukri apply error for %s: %s", job_url, e)
        return {"success": False, "message": str(e), "method": "skipped"}
    finally:
        if page:
            try:
                await page.close()
            except Exception:
                pass


async def _find_apply_button(page: Page):
    """Find the Apply button on a Naukri job page."""
    selectors = [
        "#apply-button",
        "button.apply-button",
        "button:has-text('Apply')",
        ".styles_jhc__apply-button-container button",
        "button:has-text('Apply on company site')",
        "a:has-text('Apply on company site')",
    ]
    for sel in selectors:
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=2000):
                return btn
        except Exception:
            continue
    return None


async def _handle_naukri_apply(page: Page, button, resume_pdf_path: Optional[str]) -> dict:
    """Handle the Naukri apply flow."""
    try:
        await button.click()
        await page.wait_for_timeout(ACTION_DELAY_MS)

        # Check if it opened an external company page (Apply on company site)
        pages = page.context.pages
        if len(pages) > 1:
            new_page = pages[-1]
            new_url = new_page.url
            return {
                "success": True,
                "message": f"Redirected to company site: {new_url}",
                "method": "redirect",
            }

        # Check for chatbot/questionnaire popup
        chatbot = page.locator(".chatbot_DrawerContentWrapper, .apply-dialog, .chatbot-container")
        try:
            await chatbot.wait_for(state="visible", timeout=5000)
        except PlaywrightTimeout:
            # No chatbot — check for success or if already applied directly
            success = page.locator(":text('applied successfully'), :text('Application Submitted')")
            if await success.count() > 0:
                return {"success": True, "message": "Applied successfully on Naukri!", "method": "naukri_apply"}
            return {"success": True, "message": "Apply clicked — verify on Naukri", "method": "naukri_apply"}

        # If chatbot/questionnaire appeared, try to fill it
        return await _handle_naukri_chatbot(page, resume_pdf_path)

    except Exception as e:
        logger.error("Naukri apply flow error: %s", e)
        return {"success": False, "message": f"Apply error: {e}", "method": "naukri_apply"}


async def _handle_naukri_chatbot(page: Page, resume_pdf_path: Optional[str]) -> dict:
    """Handle Naukri's chatbot-style application questionnaire."""
    max_steps = 15
    for step in range(max_steps):
        await page.wait_for_timeout(ACTION_DELAY_MS)

        # Try uploading resume if file input visible
        if resume_pdf_path:
            try:
                file_input = page.locator("input[type='file']")
                if await file_input.count() > 0 and await file_input.first.is_visible(timeout=500):
                    path = Path(resume_pdf_path)
                    if path.exists():
                        await file_input.first.set_input_files(str(path))
                        await page.wait_for_timeout(1000)
            except Exception:
                pass

        # Check for Submit/Apply final button
        submit_selectors = [
            "button:has-text('Submit')",
            "button:has-text('Apply')",
            "button:has-text('Send')",
            ".chatbot_SubmitButton",
        ]
        for sel in submit_selectors:
            try:
                btn = page.locator(sel).first
                text = (await btn.text_content() or "").strip().lower()
                if text in ("submit", "apply", "send application") and await btn.is_visible(timeout=500):
                    await btn.click()
                    await page.wait_for_timeout(2000)
                    success = page.locator(":text('applied successfully'), :text('Application Submitted')")
                    if await success.count() > 0:
                        return {"success": True, "message": "Applied via Naukri chatbot!", "method": "naukri_apply"}
                    return {"success": True, "message": "Submit clicked — verify on Naukri", "method": "naukri_apply"}
            except Exception:
                continue

        # Try clicking Next/Continue
        next_btn = page.locator("button:has-text('Next'), button:has-text('Continue'), button:has-text('Proceed')")
        if await next_btn.count() > 0:
            try:
                if await next_btn.first.is_enabled(timeout=500):
                    await next_btn.first.click()
                    continue
            except Exception:
                pass

        # If stuck, user may need to fill fields manually
        required = page.locator("input[required]:not([value]), textarea[required]:empty")
        if await required.count() > 0:
            return {
                "success": False,
                "message": f"Naukri chatbot step {step+1}: requires manual input. Browser left open.",
                "method": "naukri_apply",
            }

    return {"success": False, "message": "Chatbot had too many steps — complete manually", "method": "naukri_apply"}


async def update_naukri_profile(resume_pdf_path: str) -> dict:
    """Upload updated resume to Naukri profile to keep it active."""
    page = None
    try:
        page = await browser_manager.new_page()
        await page.goto("https://www.naukri.com/mnjuser/profile", wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
        await page.wait_for_timeout(2000)

        if "login" in page.url.lower():
            return {"success": False, "message": "Not logged into Naukri"}

        # Find resume upload section
        upload_btn = page.locator(
            "input[type='file'][name='attachCV'], "
            "#attachCV, "
            ".widgetHead :text('Resume')"
        )
        file_input = page.locator("input[type='file']")

        if await file_input.count() > 0:
            path = Path(resume_pdf_path)
            if path.exists():
                await file_input.first.set_input_files(str(path))
                await page.wait_for_timeout(3000)
                return {"success": True, "message": "Resume uploaded to Naukri profile"}

        return {"success": False, "message": "Could not find resume upload on Naukri"}

    except Exception as e:
        logger.error("Naukri profile update error: %s", e)
        return {"success": False, "message": str(e)}
    finally:
        if page:
            try:
                await page.close()
            except Exception:
                pass
