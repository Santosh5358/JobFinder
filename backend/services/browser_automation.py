"""
Browser Automation Service — Uses a dedicated Playwright browser profile.

Manages a persistent browser instance for auto-applying on company career pages.
Sessions persist in data/browser_profile/ across restarts.
"""

import asyncio
import logging
import os
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright, BrowserContext, Page

from backend.config import DATA_DIR

logger = logging.getLogger(__name__)

# Dedicated browser profile for JobFinder — persists sessions
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile"
BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)


def _run_pw_thread(coro_func, *args, **kwargs):
    """Run an async Playwright function in a thread with ProactorEventLoop (Windows)."""
    future: Future = Future()

    def _target():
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

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout=120)
    return future.result()


class BrowserManager:
    """Manages a persistent Playwright browser with its own profile directory.
    Runs Playwright in a dedicated thread with ProactorEventLoop on Windows."""

    def __init__(self):
        self._playwright = None
        self._context: Optional[BrowserContext] = None
        self._loop = None
        self._thread = None
        self._lock = threading.Lock()

    def _ensure_loop(self):
        """Start a dedicated event loop thread for Playwright."""
        if self._thread and self._thread.is_alive() and self._loop and self._loop.is_running():
            return
        ready = threading.Event()

        def _run_loop():
            if os.name == "nt":
                self._loop = asyncio.ProactorEventLoop()
            else:
                self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=_run_loop, daemon=True)
        self._thread.start()
        ready.wait(timeout=10)

    def _run(self, coro):
        """Schedule a coroutine on the dedicated loop and wait for result."""
        self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=120)

    async def _get_context(self) -> BrowserContext:
        """Get or create a persistent browser context (runs on dedicated loop)."""
        if self._context:
            try:
                _ = self._context.pages
                return self._context
            except Exception:
                pass

        await self._close_internal()
        self._playwright = await async_playwright().start()

        logger.info("Launching browser with profile: %s", BROWSER_PROFILE_DIR)
        try:
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_PROFILE_DIR),
                headless=False,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                viewport={"width": 1280, "height": 900},
                slow_mo=400,
                timeout=30000,
            )
        except Exception as e:
            logger.error("Browser launch failed: %s", e)
            await self._close_internal()
            raise
        logger.info("Browser launched successfully")
        return self._context

    async def get_context(self) -> BrowserContext:
        return await self._get_context()

    async def new_page(self) -> Page:
        ctx = await self._get_context()
        return await ctx.new_page()

    async def close(self):
        await self._close_internal()

    async def _close_internal(self):
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    async def _open_career_page(self, url: str) -> dict:
        try:
            page = await self.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            logger.info("Opened career page: %s", url)
            return {"success": True, "message": "Career page opened in browser."}
        except Exception as e:
            logger.error("Failed to open career page %s: %s", url, e)
            return {"success": False, "message": str(e)}

    async def _check_browser_status(self) -> dict:
        try:
            if self._context:
                _ = self._context.pages
                return {"status": "running", "pages": len(self._context.pages)}
        except Exception:
            pass
        return {"status": "stopped", "pages": 0}

    # ── Public sync-safe wrappers (called from FastAPI async handlers) ──

    def open_career_page_safe(self, url: str) -> dict:
        """Thread-safe wrapper for opening a career page."""
        return self._run(self._open_career_page(url))

    def check_browser_status_safe(self) -> dict:
        """Thread-safe wrapper for checking browser status."""
        return self._run(self._check_browser_status())

    def close_safe(self):
        """Thread-safe wrapper for closing the browser."""
        return self._run(self.close())


# Singleton browser manager
browser_manager = BrowserManager()
