"""Daily incremental sitemap sync engine and CLI runner."""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Iterable, Literal

from .config import Settings, get_settings
from .crawler import PoliteCrawler, SitemapEntry
from .db import KnowledgeDB
from .schemas import SyncError, SyncResponse
from .vision import GeminiBackend, VisionIndexer, parse_article_html


async def run_sync(
    *,
    db: KnowledgeDB,
    crawler: PoliteCrawler,
    vision_indexer: VisionIndexer,
    mode: Literal["incremental", "full"] = "incremental",
    limit: int | None = None,
    include_images: bool = True,
) -> SyncResponse:
    """Execute a resumable, incremental (or full) sitemap sync."""
    sync_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)

    entries = await crawler.discover_sitemap()
    sitemap_urls = {entry.url: entry for entry in entries}
    existing_pages = db.get_all_pages()

    removed = 0
    unchanged = 0
    added = 0
    updated = 0
    failed = 0
    images_processed = 0
    errors: list[SyncError] = []

    # 1. Immediately purge chunks and mark DELETED for URLs removed from the full sitemap.
    for existing_url, page_row in existing_pages.items():
        if page_row["status"] != "DELETED" and existing_url not in sitemap_urls:
            db.mark_page_deleted(existing_url)
            removed += 1

    # 2. Classify all discovered sitemap URLs into unchanged vs work items.
    work_queue: list[tuple[SitemapEntry, Literal["added", "updated"]]] = []
    for entry in entries:
        prev = existing_pages.get(entry.url)

        if prev is None or prev["status"] == "DELETED":
            db.upsert_page_pending(entry.url, entry.lastmod)
            work_queue.append((entry, "added"))
            continue

        if mode == "full":
            db.delete_chunks_for_page(entry.url)
            db.upsert_page_pending(entry.url, entry.lastmod)
            kind: Literal["added", "updated"] = (
                "added" if not prev.get("content_hash") else "updated"
            )
            work_queue.append((entry, kind))
            continue

        if prev["status"] in ("PENDING", "FAILED"):
            if prev.get("lastmod") != entry.lastmod and prev.get("content_hash"):
                db.delete_chunks_for_page(entry.url)
            db.upsert_page_pending(entry.url, entry.lastmod)
            kind = "added" if not prev.get("content_hash") else "updated"
            work_queue.append((entry, kind))
            continue

        # Status is INDEXED.
        if prev.get("lastmod") != entry.lastmod:
            db.delete_chunks_for_page(entry.url)
            db.upsert_page_pending(entry.url, entry.lastmod)
            work_queue.append((entry, "updated"))
        else:
            unchanged += 1

    if limit is not None:
        work_queue = work_queue[:limit]

    # Ensure Gemini backend is initialized up front if there is indexing work to do.
    if work_queue:
        vision_indexer._get_backend()

    worker_sem = asyncio.Semaphore(crawler.settings.max_concurrency)

    async def process_one(
        entry: SitemapEntry, kind: Literal["added", "updated"]
    ) -> tuple[Literal["added", "updated"], int, SyncError | None]:
        async with worker_sem:
            try:
                html = await crawler.fetch_text(entry.url)
                article = parse_article_html(html, entry.url)
                chunks, img_count = await vision_indexer.build_chunks(
                    article=article,
                    crawler=crawler,
                    include_images=include_images,
                )
                db.save_indexed_page(
                    url=entry.url,
                    lastmod=entry.lastmod,
                    category=article.category,
                    folder=article.folder,
                    title=article.title,
                    content_hash=article.content_hash,
                    chunks=chunks,
                )
                return kind, img_count, None
            except Exception as exc:
                db.mark_page_failed(entry.url, entry.lastmod)
                return kind, 0, SyncError(url=entry.url, error=str(exc))

    results = await asyncio.gather(
        *(process_one(entry, kind) for entry, kind in work_queue)
    )

    for kind, img_count, err in results:
        if err is not None:
            failed += 1
            errors.append(err)
        else:
            images_processed += img_count
            if kind == "added":
                added += 1
            else:
                updated += 1

    completed_at = datetime.now(timezone.utc)
    response = SyncResponse(
        sync_id=sync_id,
        mode=mode,
        started_at=started_at,
        completed_at=completed_at,
        urls_discovered=len(entries),
        added=added,
        updated=updated,
        removed=removed,
        unchanged=unchanged,
        failed=failed,
        images_processed=images_processed,
        errors=errors,
    )
    db.record_sync_run(
        sync_id=response.sync_id,
        mode=response.mode,
        started_at=response.started_at.isoformat(),
        completed_at=response.completed_at.isoformat(),
        urls_discovered=response.urls_discovered,
        added=response.added,
        updated=response.updated,
        removed=response.removed,
        unchanged=response.unchanged,
        failed=response.failed,
        images_processed=response.images_processed,
    )
    return response


async def execute_sync_once(
    *,
    settings: Settings | None = None,
    backend: GeminiBackend | None = None,
    mode: Literal["incremental", "full"] = "incremental",
    limit: int | None = None,
    include_images: bool = True,
) -> SyncResponse:
    """Convenience runner initializing DB, PoliteCrawler, and VisionIndexer."""
    cfg = settings or get_settings()
    db = KnowledgeDB(cfg.db_path)
    vision_indexer = VisionIndexer(backend=backend, settings=cfg)
    async with PoliteCrawler(settings=cfg) as crawler:
        return await run_sync(
            db=db,
            crawler=crawler,
            vision_indexer=vision_indexer,
            mode=mode,
            limit=limit,
            include_images=include_images,
        )


def run_sync_cli(
    *,
    mode: Literal["incremental", "full"] = "incremental",
    limit: int | None = None,
    include_images: bool = True,
) -> int:
    """Run sync from CLI with graceful Ctrl+C handling."""
    try:
        result = asyncio.run(
            execute_sync_once(
                mode=mode,
                limit=limit,
                include_images=include_images,
            )
        )
        print(json.dumps(result.model_dump(mode="json"), indent=2))
        return 0
    except KeyboardInterrupt:
        print("\nSync interrupted. Completed pages are saved; re-run to resume.")
        return 130


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Daily incremental KB sync.")
    parser.add_argument("--mode", choices=["incremental", "full"], default="incremental")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-images", action="store_true")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(list(argv) if argv is not None else None)
    return run_sync_cli(
        mode=args.mode,
        limit=args.limit,
        include_images=not args.no_images,
    )


if __name__ == "__main__":
    raise SystemExit(main())
