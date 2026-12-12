"""Polite, rate-limited, resumable sitemap and article crawler."""

from __future__ import annotations

import argparse
import asyncio
import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterable

import httpx

from .config import Settings, get_settings

RETRYABLE_STATUS_CODES = {429, 503}


@dataclass(frozen=True)
class SitemapEntry:
    """Single URL entry extracted from an XML sitemap."""

    url: str
    lastmod: str | None = None


def _local_name(tag: str) -> str:
    """Strip XML namespace prefix from an ElementTree tag."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Parse XML sitemap into (child_sitemap_urls, page_entries)."""
    root = ET.fromstring(xml_text)
    root_name = _local_name(root.tag)

    child_sitemaps: list[str] = []
    entries: list[SitemapEntry] = []

    if root_name == "sitemapindex":
        for child in root:
            if _local_name(child.tag) != "sitemap":
                continue
            loc = _find_child_text(child, "loc")
            if loc:
                child_sitemaps.append(loc)
    elif root_name == "urlset":
        for child in root:
            if _local_name(child.tag) != "url":
                continue
            loc = _find_child_text(child, "loc")
            if loc:
                lastmod = _find_child_text(child, "lastmod")
                entries.append(SitemapEntry(url=loc, lastmod=lastmod))

    return child_sitemaps, entries


def _find_child_text(element: ET.Element, target_name: str) -> str | None:
    """Return stripped text of the first child whose local tag matches target_name."""
    for child in element:
        if _local_name(child.tag) == target_name and child.text:
            cleaned = child.text.strip()
            if cleaned:
                return cleaned
    return None


class PoliteCrawler:
    """Async HTTP crawler with concurrency cap, jittered delay, and 429/503 backoff."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        delay_range: tuple[float, float] | None = None,
        max_retries: int = 4,
        base_backoff_seconds: float = 1.5,
    ) -> None:
        self.settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self.settings.max_concurrency)
        self._delay_range = (
            (self.settings.min_delay_seconds, self.settings.max_delay_seconds)
            if delay_range is None
            else delay_range
        )
        self._max_retries = max_retries
        self._base_backoff_seconds = base_backoff_seconds
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._rate_lock = asyncio.Lock()
        self._has_requested = False

    async def __aenter__(self) -> PoliteCrawler:
        headers = {
            "User-Agent": self.settings.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*;q=0.8,*/*;q=0.7",
        }
        self._client = httpx.AsyncClient(
            headers=headers,
            timeout=self.settings.request_timeout_seconds,
            follow_redirects=True,
            transport=self._transport,
        )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _polite_wait(self) -> None:
        """Apply randomized 1.2s-2.2s delay between outbound requests."""
        min_delay, max_delay = self._delay_range
        if max_delay <= 0:
            return
        async with self._rate_lock:
            if self._has_requested:
                await asyncio.sleep(random.uniform(min_delay, max_delay))
            self._has_requested = True

    def _compute_backoff(self, response: httpx.Response | None, attempt: int) -> float:
        """Calculate exponential backoff delay, honoring Retry-After when numeric."""
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return max(0.1, float(retry_after))
                except ValueError:
                    pass
        jitter = random.uniform(0.1, 0.5) if self._delay_range[1] > 0 else 0.0
        return self._base_backoff_seconds * (2**attempt) + jitter

    async def fetch_bytes(self, url: str) -> tuple[bytes, str]:
        """Fetch raw bytes and content-type with semaphore concurrency cap and backoff."""
        if self._client is None:
            raise RuntimeError("PoliteCrawler must be used inside an async context manager.")

        last_exc: Exception | None = None
        async with self._semaphore:
            for attempt in range(self._max_retries + 1):
                await self._polite_wait()
                try:
                    response = await self._client.get(url)
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt >= self._max_retries:
                        raise
                    await asyncio.sleep(self._compute_backoff(None, attempt))
                    continue

                if response.status_code in RETRYABLE_STATUS_CODES:
                    if attempt >= self._max_retries:
                        response.raise_for_status()
                    await asyncio.sleep(self._compute_backoff(response, attempt))
                    continue

                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip()
                return response.content, content_type

        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"Failed to fetch URL after retries: {url}")

    async def fetch_text(self, url: str) -> str:
        """Fetch UTF-8/decoded text content from a URL."""
        raw_bytes, _ = await self.fetch_bytes(url)
        return raw_bytes.decode("utf-8", errors="replace")

    async def discover_sitemap(self, sitemap_url: str | None = None) -> list[SitemapEntry]:
        """Fetch root sitemap and recursively expand any child sitemapindex documents."""
        start_url = sitemap_url or self.settings.sitemap_url
        pending_sitemaps = [start_url]
        visited_sitemaps: set[str] = set()
        entries_by_url: dict[str, SitemapEntry] = {}

        while pending_sitemaps:
            current_url = pending_sitemaps.pop(0)
            if current_url in visited_sitemaps:
                continue
            visited_sitemaps.add(current_url)

            xml_text = await self.fetch_text(current_url)
            child_sitemaps, entries = parse_sitemap_xml(xml_text)

            for child_url in child_sitemaps:
                if child_url not in visited_sitemaps:
                    pending_sitemaps.append(child_url)

            for entry in entries:
                if entry.url.startswith(("http://", "https://")):
                    entries_by_url[entry.url] = entry

        return list(entries_by_url.values())


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Polite resumable Brilliant Directories help-center crawler & sync."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of pending/updated pages to index in this run (e.g. --limit 15).",
    )
    parser.add_argument(
        "--mode",
        choices=["incremental", "full"],
        default="incremental",
        help="Sync mode: incremental (default) or full.",
    )
    parser.add_argument(
        "--no-images",
        action="store_true",
        help="Skip multimodal screenshot analysis.",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    """CLI entrypoint supporting `python -m app.crawler --limit 15`."""
    from .sync import run_sync_cli

    args = _build_arg_parser().parse_args(list(argv) if argv is not None else None)
    return run_sync_cli(
        mode=args.mode,
        limit=args.limit,
        include_images=not args.no_images,
    )


if __name__ == "__main__":
    raise SystemExit(main())
