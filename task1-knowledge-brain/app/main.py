"""FastAPI entrypoint for Task 1 (Module 1A: /health and /sync)."""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import FastAPI, HTTPException

from .config import Settings, get_settings
from .crawler import PoliteCrawler
from .db import KnowledgeDB
from .schemas import HealthResponse, SyncRequest, SyncResponse
from .sync import run_sync
from .vision import GeminiBackend, VisionIndexer


def create_app(
    *,
    settings: Settings | None = None,
    backend: GeminiBackend | None = None,
    crawler_factory=None,
) -> FastAPI:
    """Create configured FastAPI app (supports dependency injection for tests)."""
    cfg = settings or get_settings()
    db = KnowledgeDB(cfg.db_path)
    sync_lock = asyncio.Lock()

    app = FastAPI(
        title="Task 1 — Knowledge Brain API",
        version="0.1.0",
        description="Brilliant Directories help-center ingestion, multimodal indexing, and incremental sync.",
    )

    @app.get("/health", response_model=HealthResponse)
    async def get_health() -> HealthResponse:
        stats = db.get_health_stats()
        last_sync_raw = stats["last_sync_at"]
        last_sync_dt = datetime.fromisoformat(last_sync_raw) if last_sync_raw else None
        return HealthResponse(
            status="ok",
            kb_articles=stats["kb_articles"],
            kb_chunks=stats["kb_chunks"],
            pending_human_tasks=stats["pending_human_tasks"],
            last_sync_at=last_sync_dt,
        )

    @app.post("/sync", response_model=SyncResponse)
    async def trigger_sync(payload: SyncRequest | None = None) -> SyncResponse:
        req = payload or SyncRequest()
        if sync_lock.locked():
            raise HTTPException(
                status_code=409,
                detail="A sync job is already in progress.",
            )

        async with sync_lock:
            vision_indexer = VisionIndexer(backend=backend, settings=cfg)
            factory = crawler_factory or (lambda: PoliteCrawler(settings=cfg))
            try:
                async with factory() as crawler:
                    return await run_sync(
                        db=db,
                        crawler=crawler,
                        vision_indexer=vision_indexer,
                        mode=req.mode,
                        limit=req.limit,
                        include_images=req.include_images,
                    )
            except RuntimeError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Sync failed: {exc}") from exc

    return app


app = create_app()
