"""
Career Page Auto-Applier — Uses Playwright to auto-apply on generic career pages.
Handles common ATS platforms (Greenhouse, Lever, Workday, etc.)
"""

import asyncio
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from backend.config import (
    ACCENTURE_EMAIL,
    ACCENTURE_PASSWORD,
    PORTAL_LOGIN_EMAIL,
    PORTAL_LOGIN_PASSWORD,
)
from backend.services.browser_automation import browser_manager

logger = logging.getLogger(__name__)

ACTION_DELAY_MS = 1500
PAGE_LOAD_TIMEOUT = 20000
DEBUG_DIR = Path("data") / "apply_debug"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)


async def apply_career_page(job_url: str, resume_pdf_path: Optional[str] = None,
                            user_name: str = "", user_email: str = "",
                            user_phone: str = "") -> dict:
    """
    Navigate to a career page and attempt to apply.
    Works best with common ATS platforms (Greenhouse, Lever, Workday, etc.)
    Runs on the browser_manager's dedicated event loop thread.

    Returns:
        {"success": bool, "message": str, "method": str}
    """
    def _do():
        return browser_manager._run(
            _apply_career_page_impl(job_url, resume_pdf_path, user_name, user_email, user_phone)
        )
    return await asyncio.to_thread(_do)


async def _apply_career_page_impl(job_url: str, resume_pdf_path: Optional[str] = None,
                                   user_name: str = "", user_email: str = "",
                                   user_phone: str = "") -> dict:
    page = None
    try:
        page = await browser_manager.new_page()
        await page.goto(job_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
        await page.wait_for_timeout(2000)
        await _clear_common_popups(page)
        await _login_if_needed(page, user_email)
        await page.goto(job_url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT)
        await page.wait_for_timeout(2000)
        return await _apply_universal(page, resume_pdf_path, user_name, user_email, user_phone)

    except PlaywrightTimeout:
        return {"success": False, "message": "Career page timed out", "method": "career_page"}
    except Exception as e:
        logger.error("Career page apply error for %s: %s", job_url, e)
        return {"success": False, "message": str(e), "method": "career_page"}
    finally:
        if page:
            try:
                await page.close()
            except Exception:
                pass


async def _apply_universal(page: Page, resume_path, name, email, phone) -> dict:
    """Portal-agnostic apply engine: login, fill, progress steps, submit, verify."""
    try:
        await _clear_common_popups(page)
        if await _is_already_applied(page):
            return {"success": True, "message": "Already applied on portal", "method": "career_page"}

        # Open the apply flow if the page is still at listing/details view.
        await _click_first_visible(
            page,
            [
                "a:has-text('Apply for this job')",
                "button:has-text('Apply for this job')",
                "a:has-text('Apply Now')",
                "button:has-text('Apply Now')",
                "a:has-text('Apply')",
                "button:has-text('Apply')",
                "a[href*='apply']",
                "button[id*='apply']",
            ],
            timeout_ms=1200,
        )
        await page.wait_for_timeout(ACTION_DELAY_MS)
        await _clear_common_popups(page)

        # Iterate through multi-step forms.
        for _ in range(8):
            await _fill_common_fields(page, name, email, phone)
            if resume_path:
                await _upload_file(page, resume_path)

            if await _has_success_confirmation(page) or await _is_already_applied(page):
                return {"success": True, "message": "Application submitted successfully", "method": "career_page"}

            # Prefer final submission if visible.
            submitted = await _click_first_visible(
                page,
                [
                    "form button[type='submit']:visible",
                    "form input[type='submit']:visible",
                    "button:has-text('Submit Application'):visible",
                    "button:has-text('Submit'):visible",
                    "button:has-text('Finish'):visible",
                    "button:has-text('Complete'):visible",
                    "button[type='submit']:visible",
                ],
                timeout_ms=900,
            )
            if submitted:
                await page.wait_for_timeout(2500)
                if await _has_success_confirmation(page) or await _is_already_applied(page):
                    return {"success": True, "message": "Application submitted successfully", "method": "career_page"}

            moved = await _click_first_visible(
                page,
                [
                    "button:has-text('Next'):visible",
                    "button:has-text('Continue'):visible",
                    "button:has-text('Save and continue'):visible",
                    "button:has-text('Review'):visible",
                    "a:has-text('Continue'):visible",
                ],
                timeout_ms=700,
            )
            if moved:
                await page.wait_for_timeout(1600)
                await _clear_common_popups(page)
                continue
            break

        if await _has_blocking_challenge(page):
            await _capture_debug_snapshot(page, "blocked_challenge")
            return {"success": False, "message": "Portal blocked automation (captcha/otp/mfa challenge)", "method": "career_page"}

        await _capture_debug_snapshot(page, "no_submission_confirmation")
        return {"success": False, "message": "Could not verify final submission on portal", "method": "career_page"}
    except Exception as e:
        try:
            await _capture_debug_snapshot(page, "universal_apply_exception")
        except Exception:
            pass
        return {"success": False, "message": f"Universal apply error: {e}", "method": "career_page"}


async def _login_if_needed(page: Page, fallback_email: str = "") -> None:
    """Attempt generic login flow on sign-in pages (Microsoft/Okta/enterprise SSO)."""
    login_email = PORTAL_LOGIN_EMAIL or fallback_email or ACCENTURE_EMAIL
    login_password = PORTAL_LOGIN_PASSWORD or ACCENTURE_PASSWORD
    if not login_email or not login_password:
        return

    # If no login markers are visible, skip.
    has_login_hint = False
    hint_selectors = [
        "input[type='password']",
        "input[type='email']",
        "input[name*='login']",
        "text=sign in",
        "text=log in",
        "text=login",
    ]
    for sel in hint_selectors:
        try:
            if await page.locator(sel).first.is_visible(timeout=800):
                has_login_hint = True
                break
        except Exception:
            continue
    if not has_login_hint:
        return

    try:
        email_field = page.locator("input[type='email'], input[name='loginfmt']").first
        if await email_field.is_visible(timeout=5000):
            await email_field.fill(login_email)
            next_btn = page.locator("input[type='submit'], button:has-text('Next')").first
            if await next_btn.count() > 0:
                await next_btn.click()
            await page.wait_for_timeout(1500)
    except Exception:
        pass

    try:
        pass_field = page.locator("input[type='password']").first
        if await pass_field.is_visible(timeout=7000):
            await pass_field.fill(login_password)
            sign_in_btn = page.locator("input[type='submit'], button:has-text('Sign in')").first
            if await sign_in_btn.count() > 0:
                await sign_in_btn.click()
            await page.wait_for_timeout(2000)
    except Exception:
        pass


async def _fill_common_fields(page: Page, name: str, email: str, phone: str) -> None:
    first = name.split()[0] if name else ""
    last = name.split()[-1] if name and len(name.split()) > 1 else ""
    await _fill_field(page, "input[name*='first'], input[id*='first']", first)
    await _fill_field(page, "input[name*='last'], input[id*='last']", last)
    await _fill_field(page, "input[name*='name'], input[placeholder*='name']", name)
    await _fill_field(page, "input[type='email'], input[name*='mail']", email)
    await _fill_field(page, "input[type='tel'], input[name*='phone']", phone)


async def _click_first_visible(page: Page, selectors: list[str], timeout_ms: int = 1000) -> bool:
    """Click the first visible selector; returns True if clicked."""
    for sel in selectors:
        btn = page.locator(sel).first
        try:
            if await btn.is_visible(timeout=timeout_ms):
                await btn.scroll_into_view_if_needed()
                await btn.click()
                return True
        except Exception:
            continue
    return False


async def _capture_debug_snapshot(page: Optional[Page], reason: str) -> None:
    """Save screenshot and HTML for failed apply attempts."""
    if not page:
        return
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    safe_reason = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in reason)
    base = DEBUG_DIR / f"{ts}_{safe_reason}"

    try:
        await page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
    except Exception:
        pass

    try:
        html = await page.content()
        base.with_suffix(".html").write_text(html, encoding="utf-8")
    except Exception:
        pass

    # Optional "Stay signed in?" prompt.
    try:
        no_btn = page.locator("button:has-text('No'), input[value='No']").first
        if await no_btn.is_visible(timeout=2000):
            await no_btn.click()
    except Exception:
        pass


async def _has_success_confirmation(page: Page) -> bool:
    """Check for visible success/thank-you confirmation text after submit."""
    success_selectors = [
        "text=application submitted",
        "text=thank you for applying",
        "text=your application has been received",
        "text=application received",
        "text=submitted successfully",
    ]
    for sel in success_selectors:
        try:
            if await page.locator(sel).first.is_visible(timeout=1000):
                return True
        except Exception:
            continue
    return False


async def _has_blocking_challenge(page: Page) -> bool:
    """Detect common bot-blockers that cannot be solved reliably in code."""
    blockers = [
        "text=captcha",
        "text=verify you are human",
        "text=multi-factor authentication",
        "text=enter verification code",
        "text=one-time passcode",
    ]
    for sel in blockers:
        try:
            if await page.locator(sel).first.is_visible(timeout=800):
                return True
        except Exception:
            continue
    return False


async def _is_already_applied(page: Page) -> bool:
    """Detect if portal indicates this job has already been applied for."""
    checks = [
        "text=already applied",
        "text=application already submitted",
        "text=you have already applied",
        "text=already submitted",
    ]
    for sel in checks:
        try:
            if await page.locator(sel).first.is_visible(timeout=800):
                return True
        except Exception:
            continue
    return False


async def _clear_common_popups(page: Page) -> None:
    """Dismiss frequent cookie/overlay modals that block button clicks."""
    selectors = [
        "button:has-text('Accept')",
        "button:has-text('Accept all')",
        "button:has-text('I agree')",
        "button:has-text('Got it')",
        "button:has-text('Close')",
        "[aria-label='Close']",
    ]
    for sel in selectors:
        btn = page.locator(sel).first
        try:
            if await btn.is_visible(timeout=400):
                await btn.click()
                await page.wait_for_timeout(250)
        except Exception:
            continue


async def _fill_field(page: Page, selector: str, value: str):
    """Safely fill a form field if it exists and has no value."""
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


async def _upload_file(page: Page, file_path: str):
    """Upload a file to any visible file input."""
    path = Path(file_path)
    if not path.exists():
        return
    try:
        file_input = page.locator("input[type='file']")
        if await file_input.count() > 0:
            await file_input.first.set_input_files(str(path))
            await page.wait_for_timeout(1000)
    except Exception as e:
        logger.debug("File upload attempt: %s", e)
