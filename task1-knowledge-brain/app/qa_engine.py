"""Hybrid retrieval, grounded Q&A, and human-in-the-loop escalation engine."""

from __future__ import annotations

import asyncio
import json
import math
import re
from typing import Any

from .config import Settings, get_settings
from .db import KnowledgeDB
from .schemas import (
    AskRequest,
    AskResponse,
    HumanTaskItem,
    ResolveHumanTaskRequest,
    ResolveHumanTaskResponse,
    SourceItem,
)
from .vision import GeminiBackend, GoogleGenAIBackend

VERIFIED_QA_THRESHOLD = 0.78
DEFAULT_CONFIDENCE_THRESHOLD = 0.65
HONEST_ESCALATION_ANSWER = (
    "I don't know based on the current Brilliant Directories help center documentation. "
    "I have escalated this question for a human specialist to review."
)

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "where",
    "which",
    "with",
}


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity clamped to [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    score = dot / (norm_a * norm_b)
    return max(0.0, min(1.0, score))


def _tokenize(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]{2,}", text.lower()))
    return tokens - STOPWORDS


def keyword_overlap_score(query: str, document: str) -> float:
    """Compute normalized token overlap between query and document."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return 0.0
    d_tokens = _tokenize(document)
    if not d_tokens:
        return 0.0
    return len(q_tokens & d_tokens) / len(q_tokens)


def _row_to_human_task(row: dict[str, Any]) -> HumanTaskItem:
    return HumanTaskItem(
        id=row["id"],
        question=row["question"],
        context_hint=row["context_hint"],
        status=row["status"],
        expert_answer=row["expert_answer"],
        resolved_by=row["resolved_by"],
        created_at=row["created_at"],
        resolved_at=row["resolved_at"],
    )


class QAEngine:
    """Orchestrates verified_qa priority lookup, hybrid KB search, and escalation."""

    def __init__(
        self,
        *,
        db: KnowledgeDB,
        backend: GeminiBackend | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self._backend = backend

    def _get_backend(self) -> GeminiBackend:
        if self._backend is None:
            self._backend = GoogleGenAIBackend(self.settings)
        return self._backend

    async def answer_question(self, req: AskRequest) -> AskResponse:
        """Answer using verified_qa first, then hybrid active chunk retrieval + Gemini grounding."""
        backend = self._get_backend()
        threshold = req.min_confidence

        embeddings = await asyncio.to_thread(backend.embed_texts, [req.question])
        query_embedding = embeddings[0] if embeddings else []

        # 1. Priority check against expert-resolved verified_qa (>= 0.78).
        verified_rows = self.db.get_all_verified_qa()
        best_verified_score = 0.0
        best_verified: dict[str, Any] | None = None
        for row in verified_rows:
            vec = json.loads(row["embedding_json"])
            sim = cosine_similarity(query_embedding, vec)
            if sim > best_verified_score:
                best_verified_score = sim
                best_verified = row

        if best_verified is not None and best_verified_score >= VERIFIED_QA_THRESHOLD:
            return AskResponse(
                answer=best_verified["expert_answer"],
                confidence=round(best_verified_score, 4),
                sources=[
                    SourceItem(
                        title="Verified Expert Answer",
                        url=f"internal://verified-qa/{best_verified['id']}",
                        snippet=best_verified["expert_answer"][:240],
                        image_descriptions=[],
                    )
                ],
                needs_human=False,
                human_task_id=None,
            )

        # 2. Hybrid retrieval over active chunks (excluding DELETED pages).
        active_rows = self.db.get_active_chunks_with_pages()
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in active_rows:
            chunk_vec = json.loads(row["embedding_json"])
            vec_sim = cosine_similarity(query_embedding, chunk_vec)
            img_descs = json.loads(row["image_descriptions_json"])
            searchable = " ".join(
                [
                    row.get("page_title") or "",
                    row.get("heading") or "",
                    row["text_content"],
                    " ".join(img_descs),
                ]
            )
            kw_sim = keyword_overlap_score(req.question, searchable)
            hybrid_score = max(0.0, min(1.0, 0.80 * vec_sim + 0.20 * kw_sim))
            scored.append((hybrid_score, row))

        scored.sort(key=lambda item: item[0], reverse=True)
        top_hits = scored[: req.top_k]
        top_score = top_hits[0][0] if top_hits else 0.0

        if not top_hits or top_score < threshold:
            task = self.db.create_human_task(
                question=req.question,
                context_hint=req.context_hint,
            )
            return AskResponse(
                answer=HONEST_ESCALATION_ANSWER,
                confidence=round(top_score, 4),
                sources=[],
                needs_human=True,
                human_task_id=task["id"],
            )

        # 3. Grounded answer synthesis via gemini-2.5-flash.
        retrieved_contexts: list[dict[str, Any]] = []
        sources_by_url: dict[str, SourceItem] = {}
        for _, row in top_hits:
            img_descs = json.loads(row["image_descriptions_json"])
            title = row.get("page_title") or row.get("heading") or row["page_url"]
            retrieved_contexts.append(
                {
                    "title": title,
                    "url": row["page_url"],
                    "heading": row.get("heading") or "",
                    "text_content": row["text_content"],
                    "image_descriptions": img_descs,
                }
            )
            if row["page_url"] not in sources_by_url:
                sources_by_url[row["page_url"]] = SourceItem(
                    title=title,
                    url=row["page_url"],
                    snippet=row["text_content"][:280],
                    image_descriptions=list(img_descs),
                )
            else:
                existing_src = sources_by_url[row["page_url"]]
                for desc in img_descs:
                    if desc not in existing_src.image_descriptions:
                        existing_src.image_descriptions.append(desc)

        llm_result = await asyncio.to_thread(
            backend.generate_grounded_answer,
            question=req.question,
            context_hint=req.context_hint,
            retrieved_contexts=retrieved_contexts,
        )
        llm_grounded = bool(llm_result.get("grounded", False))
        llm_confidence = max(0.0, min(1.0, float(llm_result.get("confidence", 0.0))))
        llm_answer = str(llm_result.get("answer", "")).strip()

        if not llm_grounded or llm_confidence < threshold or not llm_answer:
            task = self.db.create_human_task(
                question=req.question,
                context_hint=req.context_hint,
            )
            return AskResponse(
                answer=HONEST_ESCALATION_ANSWER,
                confidence=round(min(top_score, llm_confidence), 4),
                sources=[],
                needs_human=True,
                human_task_id=task["id"],
            )

        return AskResponse(
            answer=llm_answer,
            confidence=round(llm_confidence, 4),
            sources=list(sources_by_url.values()),
            needs_human=False,
            human_task_id=None,
        )

    def list_human_tasks(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[HumanTaskItem]:
        """List human tasks with optional status filter."""
        rows = self.db.list_human_tasks(status=status, limit=limit)
        return [_row_to_human_task(row) for row in rows]

    async def resolve_human_task(
        self,
        *,
        task_id: str,
        req: ResolveHumanTaskRequest,
    ) -> ResolveHumanTaskResponse:
        """Mark a ticket RESOLVED, embed it with gemini-embedding-001, and store in verified_qa."""
        existing = self.db.get_human_task(task_id)
        if existing is None:
            raise KeyError(task_id)
        if existing["status"] == "RESOLVED":
            raise ValueError(task_id)

        backend = self._get_backend()
        embeddings = await asyncio.to_thread(
            backend.embed_texts, [existing["question"]]
        )
        embedding = embeddings[0] if embeddings else []

        updated_row, verified_qa_id = self.db.resolve_human_task_and_store_qa(
            task_id=task_id,
            expert_answer=req.expert_answer,
            resolved_by=req.resolved_by,
            embedding=embedding,
        )
        return ResolveHumanTaskResponse(
            task=_row_to_human_task(updated_row),
            verified_qa_id=verified_qa_id,
        )
