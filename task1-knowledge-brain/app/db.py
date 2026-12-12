"""SQLite persistence layer for Task 1 (knowledge.db)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ChunkRecord:
    """Semantic chunk ready for persistence in the chunks table."""

    chunk_index: int
    heading: str
    text_content: str
    image_urls: list[str]
    image_descriptions: list[str]
    embedding: list[float]


class KnowledgeDB:
    """Manages SQLite schema and transactional page/chunk operations."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create required Module 1A and 1B tables if they do not exist."""
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pages (
                    url TEXT PRIMARY KEY,
                    lastmod TEXT,
                    category TEXT,
                    folder TEXT,
                    title TEXT,
                    content_hash TEXT,
                    status TEXT NOT NULL CHECK(status IN ('PENDING', 'INDEXED', 'FAILED', 'DELETED')),
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    page_url TEXT NOT NULL REFERENCES pages(url) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    heading TEXT,
                    text_content TEXT NOT NULL,
                    image_urls_json TEXT NOT NULL,
                    image_descriptions_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_pages_status ON pages(status);
                CREATE INDEX IF NOT EXISTS idx_chunks_page_url ON chunks(page_url);

                CREATE TABLE IF NOT EXISTS sync_runs (
                    sync_id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    urls_discovered INTEGER NOT NULL,
                    added INTEGER NOT NULL,
                    updated INTEGER NOT NULL,
                    removed INTEGER NOT NULL,
                    unchanged INTEGER NOT NULL,
                    failed INTEGER NOT NULL,
                    images_processed INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS human_tasks (
                    id TEXT PRIMARY KEY,
                    question TEXT NOT NULL,
                    context_hint TEXT,
                    status TEXT NOT NULL CHECK(status IN ('OPEN', 'RESOLVED')),
                    expert_answer TEXT,
                    resolved_by TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS verified_qa (
                    id TEXT PRIMARY KEY,
                    human_task_id TEXT NOT NULL REFERENCES human_tasks(id) ON DELETE CASCADE,
                    question TEXT NOT NULL,
                    expert_answer TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_human_tasks_status ON human_tasks(status);
                """
            )

    def get_all_pages(self) -> dict[str, dict[str, Any]]:
        """Return all tracked pages keyed by URL."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT url, lastmod, category, folder, title, content_hash, status, updated_at FROM pages"
            ).fetchall()
        return {row["url"]: dict(row) for row in rows}

    def get_page(self, url: str) -> dict[str, Any] | None:
        """Fetch a single page row by URL."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT url, lastmod, category, folder, title, content_hash, status, updated_at FROM pages WHERE url = ?",
                (url,),
            ).fetchone()
        return dict(row) if row else None

    def upsert_page_pending(self, url: str, lastmod: str | None) -> None:
        """Insert or reset a page to PENDING status."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pages (url, lastmod, status, updated_at)
                VALUES (?, ?, 'PENDING', ?)
                ON CONFLICT(url) DO UPDATE SET
                    lastmod = excluded.lastmod,
                    status = 'PENDING',
                    updated_at = excluded.updated_at
                """,
                (url, lastmod, now),
            )

    def delete_chunks_for_page(self, url: str) -> None:
        """Delete all existing chunks associated with a page URL."""
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks WHERE page_url = ?", (url,))

    def save_indexed_page(
        self,
        *,
        url: str,
        lastmod: str | None,
        category: str,
        folder: str,
        title: str,
        content_hash: str,
        chunks: list[ChunkRecord],
    ) -> None:
        """Atomically replace chunks and mark a page as INDEXED."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pages (url, lastmod, category, folder, title, content_hash, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'INDEXED', ?)
                ON CONFLICT(url) DO UPDATE SET
                    lastmod = excluded.lastmod,
                    category = excluded.category,
                    folder = excluded.folder,
                    title = excluded.title,
                    content_hash = excluded.content_hash,
                    status = 'INDEXED',
                    updated_at = excluded.updated_at
                """,
                (url, lastmod, category, folder, title, content_hash, now),
            )
            conn.execute("DELETE FROM chunks WHERE page_url = ?", (url,))
            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO chunks (
                        page_url,
                        chunk_index,
                        heading,
                        text_content,
                        image_urls_json,
                        image_descriptions_json,
                        embedding_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        url,
                        chunk.chunk_index,
                        chunk.heading,
                        chunk.text_content,
                        json.dumps(chunk.image_urls),
                        json.dumps(chunk.image_descriptions),
                        json.dumps(chunk.embedding),
                    ),
                )

    def mark_page_failed(self, url: str, lastmod: str | None = None) -> None:
        """Mark a page as FAILED so subsequent runs can retry it."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pages (url, lastmod, status, updated_at)
                VALUES (?, ?, 'FAILED', ?)
                ON CONFLICT(url) DO UPDATE SET
                    lastmod = COALESCE(excluded.lastmod, pages.lastmod),
                    status = 'FAILED',
                    updated_at = excluded.updated_at
                """,
                (url, lastmod, now),
            )

    def mark_page_deleted(self, url: str) -> None:
        """Delete chunks immediately and mark the page as DELETED."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks WHERE page_url = ?", (url,))
            conn.execute(
                """
                UPDATE pages
                SET status = 'DELETED', updated_at = ?
                WHERE url = ?
                """,
                (now, url),
            )

    def get_chunks_for_page(self, url: str) -> list[dict[str, Any]]:
        """Return persisted chunks for a page URL ordered by chunk_index."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, page_url, chunk_index, heading, text_content,
                       image_urls_json, image_descriptions_json, embedding_json
                FROM chunks
                WHERE page_url = ?
                ORDER BY chunk_index ASC
                """,
                (url,),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_sync_run(
        self,
        *,
        sync_id: str,
        mode: str,
        started_at: str,
        completed_at: str,
        urls_discovered: int,
        added: int,
        updated: int,
        removed: int,
        unchanged: int,
        failed: int,
        images_processed: int,
    ) -> None:
        """Persist summary metadata for a sync run."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_runs (
                    sync_id, mode, started_at, completed_at, urls_discovered,
                    added, updated, removed, unchanged, failed, images_processed
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sync_id,
                    mode,
                    started_at,
                    completed_at,
                    urls_discovered,
                    added,
                    updated,
                    removed,
                    unchanged,
                    failed,
                    images_processed,
                ),
            )

    def get_health_stats(self) -> dict[str, Any]:
        """Collect health counts from SQLite."""
        with self._connect() as conn:
            articles_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM pages WHERE status = 'INDEXED'"
            ).fetchone()
            chunks_row = conn.execute("SELECT COUNT(*) AS cnt FROM chunks").fetchone()
            sync_row = conn.execute(
                "SELECT MAX(completed_at) AS last_sync_at FROM sync_runs"
            ).fetchone()

            ht_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM human_tasks WHERE status = 'OPEN'"
            ).fetchone()
            pending_human_tasks = int(ht_row["cnt"]) if ht_row else 0

        return {
            "kb_articles": int(articles_row["cnt"]) if articles_row else 0,
            "kb_chunks": int(chunks_row["cnt"]) if chunks_row else 0,
            "pending_human_tasks": pending_human_tasks,
            "last_sync_at": sync_row["last_sync_at"] if sync_row else None,
        }

    def get_active_chunks_with_pages(self) -> list[dict[str, Any]]:
        """Return chunks joined with parent page metadata, excluding DELETED pages."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.id,
                    c.page_url,
                    c.chunk_index,
                    c.heading,
                    c.text_content,
                    c.image_urls_json,
                    c.image_descriptions_json,
                    c.embedding_json,
                    p.title AS page_title,
                    p.category AS page_category,
                    p.folder AS page_folder
                FROM chunks c
                INNER JOIN pages p ON c.page_url = p.url
                WHERE p.status != 'DELETED'
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def create_human_task(
        self,
        *,
        question: str,
        context_hint: str | None = None,
    ) -> dict[str, Any]:
        """Insert a new OPEN human escalation ticket and return it."""
        task_id = str(uuid.uuid4())
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO human_tasks (
                    id, question, context_hint, status, expert_answer, resolved_by, created_at, resolved_at
                )
                VALUES (?, ?, ?, 'OPEN', NULL, NULL, ?, NULL)
                """,
                (task_id, question, context_hint, now),
            )
            row = conn.execute(
                "SELECT * FROM human_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return dict(row)

    def get_human_task(self, task_id: str) -> dict[str, Any] | None:
        """Fetch a single human task by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM human_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_human_tasks(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List human tasks ordered newest first, optionally filtered by status."""
        with self._connect() as conn:
            if status in ("OPEN", "RESOLVED"):
                rows = conn.execute(
                    """
                    SELECT * FROM human_tasks
                    WHERE status = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM human_tasks
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def resolve_human_task_and_store_qa(
        self,
        *,
        task_id: str,
        expert_answer: str,
        resolved_by: str,
        embedding: list[float],
    ) -> tuple[dict[str, Any], str]:
        """Atomically mark human task RESOLVED and store embedded answer in verified_qa."""
        now = utc_now_iso()
        verified_qa_id = str(uuid.uuid4())
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM human_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if existing is None:
                raise KeyError(task_id)
            if existing["status"] == "RESOLVED":
                raise ValueError(task_id)

            conn.execute(
                """
                UPDATE human_tasks
                SET status = 'RESOLVED',
                    expert_answer = ?,
                    resolved_by = ?,
                    resolved_at = ?
                WHERE id = ?
                """,
                (expert_answer, resolved_by, now, task_id),
            )
            conn.execute(
                """
                INSERT INTO verified_qa (
                    id, human_task_id, question, expert_answer, embedding_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    verified_qa_id,
                    task_id,
                    existing["question"],
                    expert_answer,
                    json.dumps(embedding),
                    now,
                ),
            )
            updated_row = conn.execute(
                "SELECT * FROM human_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return dict(updated_row), verified_qa_id

    def get_all_verified_qa(self) -> list[dict[str, Any]]:
        """Return all expert-verified Q&A records."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, human_task_id, question, expert_answer, embedding_json, created_at
                FROM verified_qa
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]
