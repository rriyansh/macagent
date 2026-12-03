from __future__ import annotations

import asyncio
import ipaddress
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

from ..config import settings
from ..safety import ToolError, rel
from .base import Tool, prop

IDLE_SECONDS = 300
CGNAT = ipaddress.ip_network("100.64.0.0/10")
Args = dict[str, Any]

JS_BRAVE = """() => [...document.querySelectorAll('#results .snippet')].slice(0, 14).map(el => {
  const a = el.querySelector('a[href^="http"]');
  const t = el.querySelector('.title, .snippet-title');
  const d = el.querySelector('.snippet-description, .generic-snippet .content, .content');
  return a ? {title: (t ? t.innerText : a.innerText).trim(), url: a.href, snippet: (d ? d.innerText : '').trim().slice(0, 240)} : null;
}).filter(Boolean)"""

JS_DDG = """() => [...document.querySelectorAll('.result')].slice(0, 14).map(el => {
  const a = el.querySelector('a.result__a');
  const s = el.querySelector('.result__snippet');
  return a ? {title: a.innerText.trim(), url: a.href, snippet: (s ? s.innerText : '').trim().slice(0, 240)} : null;
}).filter(Boolean)"""

JS_TEXT = """() => {
  const c = document.body.cloneNode(true);
  c.querySelectorAll('script,style,noscript,nav,footer,header,aside,form,svg,iframe').forEach(e => e.remove());
  const m = c.querySelector('article,main,[role=main]') || c;
  const text = (m.textContent || '').replace(/[ \\t]+/g, ' ').replace(/\\s*\\n\\s*/g, '\\n').replace(/\\n{3,}/g, '\\n\\n').trim();
  return document.title + '\\n\\n' + text;
}"""


def _check_url(raw: str) -> str:
    url = raw.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".ts.net")):
        raise ToolError("blocked host")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip in CGNAT:
        raise ToolError("blocked address")
    return url


def _clean_ddg(url: str) -> str:
    if "uddg=" in url:
        q = parse_qs(urlparse(url).query).get("uddg")
        if q:
            return unquote(q[0])
    return url


def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w.\- ]", "_", name).strip(" .")[:120]
    return name or "download.bin"


class BraveBrowser:
    def __init__(self) -> None:
        self._pw: Any = None
        self._ctx: Any = None
        self._lock = asyncio.Lock()
        self._last = time.monotonic()

    async def _ensure(self) -> Any:
        if self._ctx is not None:
            return self._ctx
        if not settings.brave_path.exists():
            raise ToolError(f"Brave not found at {settings.brave_path}")
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self._ctx = await self._pw.chromium.launch_persistent_context(
            str(settings.brave_profile),
            executable_path=str(settings.brave_path),
            headless=settings.brave_headless,
            accept_downloads=True,
            viewport={"width": 1280, "height": 900},
            args=["--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-background-networking"],
        )
        self._ctx.set_default_timeout(20000)
        return self._ctx

    async def close(self) -> None:
        ctx, pw, self._ctx, self._pw = self._ctx, self._pw, None, None
        try:
            if ctx is not None:
                await ctx.close()
        finally:
            if pw is not None:
                await pw.stop()

    async def close_if_idle(self) -> None:
        if self._ctx is not None and not self._lock.locked() and time.monotonic() - self._last > IDLE_SECONDS:
            await self.close()

    @asynccontextmanager
    async def context(self) -> AsyncIterator[Any]:
        async with self._lock:
            try:
                yield await self._ensure()
            finally:
                self._last = time.monotonic()

    @asynccontextmanager
    async def page(self) -> AsyncIterator[Any]:
        async with self.context() as ctx:
            try:
                pg = await ctx.new_page()
            except Exception:
                await self.close()
                ctx = await self._ensure()
                pg = await ctx.new_page()
            try:
                yield pg
            finally:
                await pg.close()


BROWSER = BraveBrowser()


async def web_search(a: Args) -> str:
    query = str(a["query"]).strip()
    limit = max(1, min(int(a.get("max_results") or 5), 8))
    results: list[dict[str, str]] = []
    async with BROWSER.page() as pg:
        await pg.goto("https://search.brave.com/search?q=" + quote_plus(query), wait_until="domcontentloaded")
        await pg.wait_for_timeout(1200)
        results = await pg.evaluate(JS_BRAVE)
        if not results:
            await pg.goto("https://html.duckduckgo.com/html/?q=" + quote_plus(query), wait_until="domcontentloaded")
            results = await pg.evaluate(JS_DDG)
            for r in results:
                r["url"] = _clean_ddg(r["url"])
    seen: set[str] = set()
    lines: list[str] = []
    for r in results:
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        lines.append(f"{len(lines) + 1}. {r['title']}\n   {r['url']}\n   {r['snippet']}")
        if len(lines) >= limit:
            break
    return "\n".join(lines) if lines else "no results (search page layout may have changed)"


async def read_webpage(a: Args) -> str:
    url = _check_url(str(a["url"]))
    limit = max(500, min(int(a.get("max_chars") or 5000), 12000))
    async with BROWSER.page() as pg:
        await pg.goto(url, wait_until="domcontentloaded", timeout=30000)
        await pg.wait_for_timeout(800)
        text = await pg.evaluate(JS_TEXT)
    text = text.strip()
    if len(text) < 40:
        raise ToolError("page has no readable text")
    return f"{url}\n{text[:limit]}"


async def download_file(a: Args) -> str:
    url = _check_url(str(a["url"]))
    cap = settings.max_download_mb * 1024 * 1024
    async with BROWSER.context() as ctx:
        resp = await ctx.request.get(url, timeout=90000)
        if not resp.ok:
            raise ToolError(f"HTTP {resp.status}")
        declared = int(resp.headers.get("content-length", "0") or 0)
        if declared > cap:
            raise ToolError(f"file larger than {settings.max_download_mb}MB")
        body = await resp.body()
        disposition = resp.headers.get("content-disposition", "")
    if len(body) > cap:
        raise ToolError(f"file larger than {settings.max_download_mb}MB")
    match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disposition)
    name = _safe_name(str(a.get("filename") or (match.group(1) if match else "") or Path(unquote(urlparse(url).path)).name))
    settings.downloads.mkdir(parents=True, exist_ok=True)
    target = settings.downloads / name
    n = 1
    while target.exists():
        target = settings.downloads / f"{target.stem}-{n}{target.suffix}"
        n += 1
    await asyncio.to_thread(target.write_bytes, body)
    return f"Downloaded {len(body) / 1024:.0f}KB to {rel(target)} [file: {rel(target)}]"


async def screenshot_page(a: Args) -> str:
    url = _check_url(str(a["url"]))
    settings.screenshots.mkdir(parents=True, exist_ok=True)
    target = settings.screenshots / f"shot-{int(time.time())}.png"
    async with BROWSER.page() as pg:
        await pg.goto(url, wait_until="domcontentloaded", timeout=30000)
        await pg.wait_for_timeout(1500)
        await pg.screenshot(path=str(target), full_page=bool(a.get("full_page", False)))
    return f"Saved screenshot [file: {rel(target)}]"


TOOLS = [
    Tool("web_search", "USE when user asks to search the web. Requires 'query'. Optional 'max_results' (1-8). Uses Brave browser search. Returns titles, URLs, and snippets. DO NOT use for opening specific URLs (use open_url from macapps) or reading webpage content (use read_webpage).", {"query": prop("string", "search terms"), "max_results": prop("integer", "1-8")}, ("query",), "searching web", web_search),
    Tool("read_webpage", "USE when user asks to read the contents of a webpage. Requires 'url'. Optional 'max_chars' to limit output. Extracts readable text from the page. DO NOT use for search (use web_search) or downloading (use download_file).", {"url": prop("string", "page url"), "max_chars": prop("integer", "limit")}, ("url",), "reading page", read_webpage),
    Tool("download_file", "USE when user asks to download a file from a URL. Requires 'url'. Optional 'filename'. Saves to workspace/downloads/. Uses logged-in browser session. DO NOT use for reading webpage content (use read_webpage).", {"url": prop("string", "file url"), "filename": prop("string", "optional name")}, ("url",), "downloading", download_file),
    Tool("screenshot_page", "USE when user asks to take a screenshot of a webpage. Requires 'url'. Optional 'full_page' (boolean). Saves to workspace/screenshots/. DO NOT use for screen capture of local apps (use screenshot_app from macapps).", {"url": prop("string", "page url"), "full_page": prop("boolean", "whole page")}, ("url",), "taking screenshot", screenshot_page),
]
