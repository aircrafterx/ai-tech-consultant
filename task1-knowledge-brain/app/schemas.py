"""Pydantic schemas aligned with ARCHITECTURE.md OpenAPI contract."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """GET /health response payload."""

    status: Literal["ok", "degraded"]
    service: Literal["task1-knowledge-brain"] = "task1-knowledge-brain"
    version: str = "0.1.0"
    kb_articles: int = Field(ge=0)
    kb_chunks: int = Field(ge=0)
    pending_human_tasks: int = Field(ge=0)
    last_sync_at: datetime | None = None


class SyncRequest(BaseModel):
    """POST /sync request payload."""

    mode: Literal["incremental", "full"] = "incremental"
    limit: int | None = Field(default=None, ge=1, le=5000)
    include_images: bool = True


class SyncError(BaseModel):
    """Single URL error captured during sync."""

    url: str
    error: str


class SyncResponse(BaseModel):
    """POST /sync response payload."""

    sync_id: str
    mode: Literal["incremental", "full"]
    started_at: datetime
    completed_at: datetime
    urls_discovered: int = Field(ge=0)
    added: int = Field(ge=0)
    updated: int = Field(ge=0)
    removed: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    failed: int = Field(ge=0)
    images_processed: int = Field(ge=0)
    errors: list[SyncError] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """Standard error payload."""

    detail: str
    code: str
