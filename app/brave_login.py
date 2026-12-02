
from __future__ import annotations

import asyncio

from playwright.async_api import async_playwright

from .config import settings


async def main() -> None:
    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            str(settings.brave_profile),
            executable_path=str(settings.brave_path),
            headless=False,
            viewport=None,
            args=["--no-first-run", "--no-default-browser-check"],
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://search.brave.com")
        print("Log into the sites the agent should use, then close the Brave window.")
        await ctx.wait_for_event("close", timeout=0)


if __name__ == "__main__":
    asyncio.run(main())
