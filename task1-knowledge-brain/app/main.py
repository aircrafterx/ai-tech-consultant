"""FastAPI entrypoint for Task 1 (/health, /sync, /ask, /human-tasks)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Query

from .config import Settings, get_settings
from .crawler import PoliteCrawler
from .db import KnowledgeDB
from .qa_engine import QAEngine
from .schemas import (
    AskRequest,
    AskResponse,
    HealthResponse,
    HumanTaskListResponse,
    ResolveHumanTaskRequest,
    ResolveHumanTaskResponse,
    SyncRequest,
    SyncResponse,
)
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
    qa_engine = QAEngine(db=db, backend=backend, settings=cfg)

    app = FastAPI(
        title="Task 1 — Knowledge Brain API",
        version="0.1.0",
        description=(
            "Brilliant Directories help-center memory, multimodal screenshot understanding, "
            "incremental sync, grounded Q&A, and human-in-the-loop escalation."
        ),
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

    @app.post("/ask", response_model=AskResponse)
    async def ask_question(payload: AskRequest) -> AskResponse:
        try:
            return await qa_engine.answer_question(payload)
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Q&A failed: {exc}") from exc

    @app.get("/human-tasks", response_model=HumanTaskListResponse)
    async def get_human_tasks(
        status: Literal["OPEN", "RESOLVED"] | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> HumanTaskListResponse:
        tasks = qa_engine.list_human_tasks(status=status, limit=limit)
        return HumanTaskListResponse(tasks=tasks, total=len(tasks))

    @app.post("/human-tasks/{task_id}/resolve", response_model=ResolveHumanTaskResponse)
    async def resolve_human_task(
        task_id: str,
        payload: ResolveHumanTaskRequest,
    ) -> ResolveHumanTaskResponse:
        try:
            return await qa_engine.resolve_human_task(task_id=task_id, req=payload)
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"Human task '{task_id}' not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail=f"Human task '{task_id}' is already resolved.",
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return app


app = create_app()
