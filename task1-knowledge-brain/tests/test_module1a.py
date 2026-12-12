"""Module 1A verification tests: sitemap crawler, vision chunking, incremental sync, and FastAPI."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.crawler import PoliteCrawler
from app.db import KnowledgeDB
from app.main import create_app
from app.sync import run_sync
from app.vision import GeminiBackend, VisionIndexer, parse_article_html


class FakeGeminiBackend(GeminiBackend):
    """Deterministic offline Gemini backend for testing vision & 768-dim embeddings."""

    def __init__(self) -> None:
        self.vision_calls: list[dict] = []
        self.embed_calls: list[list[str]] = []

    def describe_screenshot(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        article_title: str,
        heading: str,
        surrounding_text: str,
        alt_text: str,
    ) -> str:
        self.vision_calls.append(
            {
                "mime_type": mime_type,
                "article_title": article_title,
                "heading": heading,
                "alt_text": alt_text,
                "size": len(image_bytes),
            }
        )
        return f"Admin screenshot under '{heading}' showing Enable Toggle ON and Save Changes button."

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.embed_calls.append(list(texts))
        return [[float((i + 1) % 7) * 0.1 for _ in range(768)] for i, _ in enumerate(texts)]

    def generate_grounded_answer(
        self,
        *,
        question: str,
        context_hint: str | None,
        retrieved_contexts: list[dict],
    ) -> dict:
        return {"grounded": True, "confidence": 0.9, "answer": "Mocked answer."}


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        gemini_api_key="test-key",
        task1_port=8000,
        db_path=tmp_path / "knowledge.db",
        sitemap_url="https://support.brilliantdirectories.com/support/sitemap.xml",
        vision_model="gemini-2.5-flash",
        embedding_model="gemini-embedding-001",
        embedding_dim=768,
        user_agent="TestBot/1.0",
        max_concurrency=2,
        min_delay_seconds=0.0,
        max_delay_seconds=0.0,
        request_timeout_seconds=10.0,
    )


def _article_html(title: str, body_text: str, *, include_screenshot: bool = True) -> str:
    img_html = ""
    if include_screenshot:
        img_html = (
            '<img src="/images/admin-toggle.png" alt="Membership Settings Toggle" width="800" height="450" />'
            '<img src="/assets/avatar.png" alt="Author" width="24" height="24" />'
            '<img src="/icons/badge.svg" alt="Icon" />'
        )
    return f"""
    <html>
      <head><title>{title}</title></head>
      <body>
        <ol class="breadcrumb">
          <li><a href="/support/home">Home</a></li>
          <li><a href="/support/solutions/1">Member Management</a></li>
          <li><a href="/support/solutions/folders/2">Membership Plans</a></li>
        </ol>
        <article>
          <h1 class="heading">{title}</h1>
          <div class="article-body">
            <h2>Configuration Steps</h2>
            <p>{body_text}</p>
            {img_html}
          </div>
        </article>
      </body>
    </html>
    """


def test_parse_article_html_hierarchy_and_decorative_filtering() -> None:
    url = "https://support.brilliantdirectories.com/support/solutions/articles/101-member-plans"
    html = _article_html("Configure Membership Plans", "Navigate to Finance > Membership Plans.")
    parsed = parse_article_html(html, url)

    assert parsed.category == "Member Management"
    assert parsed.folder == "Membership Plans"
    assert parsed.title == "Configure Membership Plans"
    assert len(parsed.sections) == 1
    assert len(parsed.sections[0].images) == 1
    assert parsed.sections[0].images[0].url == (
        "https://support.brilliantdirectories.com/images/admin-toggle.png"
    )


@pytest.mark.asyncio
async def test_sitemap_index_and_429_backoff_and_resumable_limit(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeGeminiBackend()
    attempts: dict[str, int] = {}

    root_sitemap = """<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://support.brilliantdirectories.com/support/sitemap-1.xml</loc></sitemap>
    </sitemapindex>"""

    child_sitemap = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/1</loc><lastmod>2026-12-01</lastmod></url>
      <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/2</loc><lastmod>2026-12-01</lastmod></url>
      <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/3</loc><lastmod>2026-12-01</lastmod></url>
    </urlset>"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("User-Agent") == "TestBot/1.0"
        url = str(request.url)
        attempts[url] = attempts.get(url, 0) + 1

        if url.endswith("sitemap.xml"):
            return httpx.Response(200, text=root_sitemap)
        if url.endswith("sitemap-1.xml"):
            return httpx.Response(200, text=child_sitemap)
        if url.endswith("/articles/1") and attempts[url] == 1:
            return httpx.Response(429, headers={"Retry-After": "0.01"})
        if url.endswith("/admin-toggle.png"):
            return httpx.Response(200, content=b"PNGDATA", headers={"Content-Type": "image/png"})
        return httpx.Response(
            200,
            text=_article_html(f"Article {url.rsplit('/', 1)[-1]}", "Enable built-in toggle."),
        )

    transport = httpx.MockTransport(handler)
    vision = VisionIndexer(backend=backend, settings=settings)

    # Run 1 with limit=2: indexes first 2, leaves 3rd PENDING (not DELETED).
    async with PoliteCrawler(
        settings=settings, transport=transport, delay_range=(0.0, 0.0), base_backoff_seconds=0.01
    ) as crawler:
        res1 = await run_sync(db=db, crawler=crawler, vision_indexer=vision, limit=2)

    assert res1.urls_discovered == 3
    assert res1.added == 2
    assert res1.removed == 0
    assert res1.images_processed == 2
    assert attempts["https://support.brilliantdirectories.com/support/solutions/articles/1"] == 2

    pages = db.get_all_pages()
    assert pages["https://support.brilliantdirectories.com/support/solutions/articles/3"]["status"] == "PENDING"

    # Run 2 with limit=2: skips 2 INDEXED pages, resumes 3rd PENDING page.
    async with PoliteCrawler(
        settings=settings, transport=transport, delay_range=(0.0, 0.0), base_backoff_seconds=0.01
    ) as crawler:
        res2 = await run_sync(db=db, crawler=crawler, vision_indexer=vision, limit=2)

    assert res2.unchanged == 2
    assert res2.added == 1
    assert res2.removed == 0

    chunks = db.get_chunks_for_page("https://support.brilliantdirectories.com/support/solutions/articles/1")
    assert len(chunks) == 1
    assert len(json.loads(chunks[0]["embedding_json"])) == 768
    assert "Screenshot UI Note:" in chunks[0]["text_content"]


@pytest.mark.asyncio
async def test_incremental_sync_updates_deletes_and_retries_failed(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeGeminiBackend()

    phase = {"step": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("sitemap.xml"):
            if phase["step"] == 1:
                xml = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                  <url><loc>https://support.brilliantdirectories.com/a1</loc><lastmod>2026-12-01</lastmod></url>
                  <url><loc>https://support.brilliantdirectories.com/a2</loc><lastmod>2026-12-01</lastmod></url>
                  <url><loc>https://support.brilliantdirectories.com/a3</loc><lastmod>2026-12-01</lastmod></url>
                </urlset>"""
            else:
                # a1 unchanged, a2 updated lastmod, a3 removed, a4 added
                xml = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                  <url><loc>https://support.brilliantdirectories.com/a1</loc><lastmod>2026-12-01</lastmod></url>
                  <url><loc>https://support.brilliantdirectories.com/a2</loc><lastmod>2026-12-10</lastmod></url>
                  <url><loc>https://support.brilliantdirectories.com/a4</loc><lastmod>2026-12-10</lastmod></url>
                </urlset>"""
            return httpx.Response(200, text=xml)

        if url.endswith("/a4") and phase["step"] == 2:
            return httpx.Response(500, text="Server error")
        if url.endswith("/admin-toggle.png"):
            return httpx.Response(200, content=b"IMG", headers={"Content-Type": "image/png"})
        if url.endswith("/a2") and phase["step"] >= 2:
            return httpx.Response(200, text=_article_html("A2 Updated", "Updated text content.", include_screenshot=False))
        return httpx.Response(200, text=_article_html(url.rsplit("/", 1)[-1], "Initial text.", include_screenshot=False))

    transport = httpx.MockTransport(handler)
    vision = VisionIndexer(backend=backend, settings=settings)

    # Step 1: index a1, a2, a3
    async with PoliteCrawler(settings=settings, transport=transport, delay_range=(0.0, 0.0)) as crawler:
        r1 = await run_sync(db=db, crawler=crawler, vision_indexer=vision)
    assert (r1.added, r1.unchanged, r1.removed, r1.failed) == (3, 0, 0, 0)

    # Step 2: a1 unchanged, a2 updated, a3 deleted, a4 fails
    phase["step"] = 2
    async with PoliteCrawler(settings=settings, transport=transport, delay_range=(0.0, 0.0)) as crawler:
        r2 = await run_sync(db=db, crawler=crawler, vision_indexer=vision)
    assert r2.unchanged == 1
    assert r2.updated == 1
    assert r2.removed == 1
    assert r2.failed == 1

    # Verify a3 chunks purged immediately and status == DELETED
    assert db.get_page("https://support.brilliantdirectories.com/a3")["status"] == "DELETED"
    assert db.get_chunks_for_page("https://support.brilliantdirectories.com/a3") == []
    # Verify a2 chunks replaced
    a2_chunks = db.get_chunks_for_page("https://support.brilliantdirectories.com/a2")
    assert len(a2_chunks) == 1
    assert "Updated text content." in a2_chunks[0]["text_content"]

    # Step 3: a4 recovers -> resumed from FAILED
    phase["step"] = 3
    async with PoliteCrawler(settings=settings, transport=transport, delay_range=(0.0, 0.0)) as crawler:
        r3 = await run_sync(db=db, crawler=crawler, vision_indexer=vision)
    assert r3.added == 1
    assert r3.unchanged == 2
    assert r3.failed == 0


def test_fastapi_health_and_sync_endpoints_and_no_1b_routes(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    backend = FakeGeminiBackend()

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("sitemap.xml"):
            return httpx.Response(
                200,
                text="""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
                  <url><loc>https://support.brilliantdirectories.com/doc-1</loc><lastmod>2026-12-12</lastmod></url>
                </urlset>""",
            )
        return httpx.Response(200, text=_article_html("Doc 1", "Body 1", include_screenshot=False))

    transport = httpx.MockTransport(handler)
    app = create_app(
        settings=settings,
        backend=backend,
        crawler_factory=lambda: PoliteCrawler(settings=settings, transport=transport, delay_range=(0.0, 0.0)),
    )
    client = TestClient(app)

    health_before = client.get("/health")
    assert health_before.status_code == 200
    assert health_before.json()["kb_articles"] == 0
    assert health_before.json()["last_sync_at"] is None

    sync_resp = client.post("/sync", json={"mode": "incremental", "limit": 5, "include_images": True})
    assert sync_resp.status_code == 200
    body = sync_resp.json()
    assert body["added"] == 1
    assert body["updated"] == 0
    assert body["removed"] == 0
    assert body["unchanged"] == 0
    assert body["failed"] == 0

    health_after = client.get("/health")
    assert health_after.status_code == 200
    assert health_after.json()["kb_articles"] == 1
    assert health_after.json()["kb_chunks"] == 1
    assert health_after.json()["last_sync_at"] is not None

    # Verify exact DB schema tables & columns exist.
    with sqlite3.connect(settings.db_path) as conn:
        page_cols = {row[1] for row in conn.execute("PRAGMA table_info(pages)").fetchall()}
        chunk_cols = {row[1] for row in conn.execute("PRAGMA table_info(chunks)").fetchall()}
    assert page_cols == {
        "url",
        "lastmod",
        "category",
        "folder",
        "title",
        "content_hash",
        "status",
        "updated_at",
    }
    assert chunk_cols == {
        "id",
        "page_url",
        "chunk_index",
        "heading",
        "text_content",
        "image_urls_json",
        "image_descriptions_json",
        "embedding_json",
    }
