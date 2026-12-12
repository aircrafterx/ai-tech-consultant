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


class AskRequest(BaseModel):
    """POST /ask request payload."""

    question: str = Field(min_length=1)
    context_hint: str | None = None
    caller: Literal["user", "task2-inbox-agent", "task3-meeting-to-sow"] = "user"
    top_k: int = Field(default=5, ge=1, le=20)
    min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)


class SourceItem(BaseModel):
    """Source article citation returned by POST /ask."""

    title: str
    url: str
    snippet: str
    image_descriptions: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    """POST /ask response payload."""

    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    sources: list[SourceItem] = Field(default_factory=list)
    needs_human: bool
    human_task_id: str | None = None


class HumanTaskItem(BaseModel):
    """Single human escalation task record."""

    id: str
    question: str
    context_hint: str | None = None
    status: Literal["OPEN", "RESOLVED"]
    expert_answer: str | None = None
    resolved_by: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class HumanTaskListResponse(BaseModel):
    """GET /human-tasks response payload."""

    tasks: list[HumanTaskItem]
    total: int = Field(ge=0)


class ResolveHumanTaskRequest(BaseModel):
    """POST /human-tasks/{id}/resolve request payload."""

    expert_answer: str = Field(min_length=1)
    resolved_by: str = Field(default="human-reviewer", min_length=1)


class ResolveHumanTaskResponse(BaseModel):
    """POST /human-tasks/{id}/resolve response payload."""

    task: HumanTaskItem
    verified_qa_id: str
