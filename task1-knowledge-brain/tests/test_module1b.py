"""Module 1B tests: hybrid retrieval, deleted-page exclusion, escalation, and human resolution loop."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import ChunkRecord, KnowledgeDB
from app.main import create_app
from app.vision import GeminiBackend


class FakeQAModelBackend(GeminiBackend):
    """Deterministic offline mock for Gemini embeddings and grounded Q&A."""

    def __init__(self) -> None:
        self.embed_calls: list[list[str]] = []
        self.llm_calls: list[dict[str, Any]] = []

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
        return "Mock screenshot description."

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.embed_calls.append(list(texts))
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            vec = [0.0] * 768
            if any(tok in lower for tok in ("membership", "trial", "finance", "plan")):
                vec[0] = 1.0
            elif any(tok in lower for tok in ("retired", "legacy", "deleted")):
                vec[1] = 1.0
            elif any(tok in lower for tok in ("quantum", "blockchain", "teleport")):
                vec[2] = 1.0
            elif any(tok in lower for tok in ("okta", "saml", "sso")):
                vec[3] = 1.0
            else:
                vec[4] = 1.0
            vectors.append(vec)
        return vectors

    def generate_grounded_answer(
        self,
        *,
        question: str,
        context_hint: str | None,
        retrieved_contexts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        self.llm_calls.append(
            {
                "question": question,
                "context_hint": context_hint,
                "retrieved_contexts": retrieved_contexts,
            }
        )
        if not retrieved_contexts:
            return {"grounded": False, "confidence": 0.0, "answer": ""}

        top = retrieved_contexts[0]
        img_note = (
            top["image_descriptions"][0]
            if top.get("image_descriptions")
            else "No screenshot notes."
        )
        return {
            "grounded": True,
            "confidence": 0.93,
            "answer": (
                f"According to {top['title']} ({top['url']}), {img_note}"
            ),
        }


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


def _seed_sample_kb(db: KnowledgeDB, backend: FakeQAModelBackend) -> None:
    active_url = "https://support.brilliantdirectories.com/support/solutions/articles/101-membership-plans"
    active_text = "Navigate to Finance > Membership Plans to configure free trials and billing."
    active_img_desc = "Admin screenshot: Finance > Membership Plans shows Enable Trial Toggle set to ON."
    [active_vec] = backend.embed_texts([active_text])

    db.save_indexed_page(
        url=active_url,
        lastmod="2026-12-10",
        category="Finance",
        folder="Membership Plans",
        title="Configure Membership Plans",
        content_hash="hash-active",
        chunks=[
            ChunkRecord(
                chunk_index=0,
                heading="Trial Settings",
                text_content=active_text,
                image_urls=["https://support.brilliantdirectories.com/img/trial.png"],
                image_descriptions=[active_img_desc],
                embedding=active_vec,
            )
        ],
    )

    # Seed a DELETED page while keeping a chunk row in SQLite to verify /ask excludes DELETED pages.
    deleted_url = "https://support.brilliantdirectories.com/support/solutions/articles/999-retired-legacy"
    deleted_text = "Configure the retired legacy widget under Legacy Settings."
    [deleted_vec] = backend.embed_texts([deleted_text])
    db.save_indexed_page(
        url=deleted_url,
        lastmod="2026-01-01",
        category="Legacy",
        folder="Retired",
        title="Retired Legacy Widget",
        content_hash="hash-deleted",
        chunks=[
            ChunkRecord(
                chunk_index=0,
                heading="Legacy Widget",
                text_content=deleted_text,
                image_urls=[],
                image_descriptions=[],
                embedding=deleted_vec,
            )
        ],
    )
    with closing(sqlite3.connect(db.db_path)) as conn:
        conn.execute("UPDATE pages SET status = 'DELETED' WHERE url = ?", (deleted_url,))
        conn.commit()


def test_grounded_answer_cites_url_and_screenshot_description(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeQAModelBackend()
    _seed_sample_kb(db, backend)

    app = create_app(settings=settings, backend=backend)
    client = TestClient(app)

    resp = client.post(
        "/ask",
        json={"question": "How do I enable the trial toggle in membership plans?"},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["needs_human"] is False
    assert body["human_task_id"] is None
    assert body["confidence"] >= 0.65
    assert "https://support.brilliantdirectories.com/support/solutions/articles/101-membership-plans" in body["answer"]
    assert len(body["sources"]) == 1
    assert body["sources"][0]["title"] == "Configure Membership Plans"
    assert body["sources"][0]["url"] == (
        "https://support.brilliantdirectories.com/support/solutions/articles/101-membership-plans"
    )
    assert body["sources"][0]["image_descriptions"] == [
        "Admin screenshot: Finance > Membership Plans shows Enable Trial Toggle set to ON."
    ]


def test_deleted_article_excluded_from_ask(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeQAModelBackend()
    _seed_sample_kb(db, backend)

    app = create_app(settings=settings, backend=backend)
    client = TestClient(app)

    resp = client.post(
        "/ask",
        json={"question": "How do I configure the retired legacy widget?"},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["needs_human"] is True
    assert body["human_task_id"] is not None
    assert body["sources"] == []
    assert "don't know" in body["answer"].lower()


def test_low_confidence_creates_open_human_task(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeQAModelBackend()
    _seed_sample_kb(db, backend)

    app = create_app(settings=settings, backend=backend)
    client = TestClient(app)

    resp = client.post(
        "/ask",
        json={
            "question": "Does Brilliant Directories support quantum blockchain teleportation?",
            "context_hint": "Client discovery call",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["needs_human"] is True
    assert body["confidence"] < 0.65
    assert body["sources"] == []
    assert "don't know" in body["answer"].lower()
    task_id = body["human_task_id"]
    assert task_id

    tasks_resp = client.get("/human-tasks", params={"status": "OPEN"})
    assert tasks_resp.status_code == 200
    tasks = tasks_resp.json()["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["id"] == task_id
    assert tasks[0]["status"] == "OPEN"
    assert tasks[0]["context_hint"] == "Client discovery call"

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["pending_human_tasks"] == 1


def test_resolve_human_task_flows_into_verified_qa_for_future_asks(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    db = KnowledgeDB(settings.db_path)
    backend = FakeQAModelBackend()
    _seed_sample_kb(db, backend)

    app = create_app(settings=settings, backend=backend)
    client = TestClient(app)

    question = "How do I configure Okta SAML SSO login?"
    ask_before = client.post("/ask", json={"question": question})
    assert ask_before.status_code == 200
    assert ask_before.json()["needs_human"] is True
    task_id = ask_before.json()["human_task_id"]

    expert_answer = (
        "Enable the SAML Single Sign-On Add-On and upload your Okta IdP Metadata XML "
        "under Settings > Integrations."
    )
    resolve_resp = client.post(
        f"/human-tasks/{task_id}/resolve",
        json={"expert_answer": expert_answer, "resolved_by": "bd-architect"},
    )
    assert resolve_resp.status_code == 200
    resolved_body = resolve_resp.json()
    assert resolved_body["task"]["status"] == "RESOLVED"
    assert resolved_body["task"]["expert_answer"] == expert_answer
    assert resolved_body["task"]["resolved_by"] == "bd-architect"
    assert resolved_body["verified_qa_id"]

    # Confirm OPEN list is now empty and RESOLVED list contains the task.
    assert client.get("/human-tasks", params={"status": "OPEN"}).json()["total"] == 0
    assert client.get("/human-tasks", params={"status": "RESOLVED"}).json()["total"] == 1

    # Duplicate resolve returns 409; unknown task returns 404.
    assert (
        client.post(
            f"/human-tasks/{task_id}/resolve",
            json={"expert_answer": "duplicate", "resolved_by": "bd-architect"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/human-tasks/non-existent-id/resolve",
            json={"expert_answer": "missing", "resolved_by": "bd-architect"},
        ).status_code
        == 404
    )

    llm_calls_before = len(backend.llm_calls)
    ask_after = client.post("/ask", json={"question": question})
    assert ask_after.status_code == 200
    after_body = ask_after.json()
    assert after_body["needs_human"] is False
    assert after_body["human_task_id"] is None
    assert after_body["answer"] == expert_answer
    assert after_body["confidence"] >= 0.78
    # Returned directly from verified_qa without calling LLM generation again.
    assert len(backend.llm_calls) == llm_calls_before

    # Verify Module 1B SQLite tables & columns exist.
    with closing(sqlite3.connect(settings.db_path)) as conn:
        ht_cols = {row[1] for row in conn.execute("PRAGMA table_info(human_tasks)").fetchall()}
        vq_cols = {row[1] for row in conn.execute("PRAGMA table_info(verified_qa)").fetchall()}
    assert ht_cols == {
        "id",
        "question",
        "context_hint",
        "status",
        "expert_answer",
        "resolved_by",
        "created_at",
        "resolved_at",
    }
    assert vq_cols == {
        "id",
        "human_task_id",
        "question",
        "expert_answer",
        "embedding_json",
        "created_at",
    }
