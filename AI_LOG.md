# AI Prompt & Decision Log

## Prompt #1 — Project Alignment & HTTP Boundary Contract
- **Goal:** Establish monorepo foundation, strict service isolation, OpenAPI contract, and one-command local startup constraints before writing feature code.
- **Key Decisions:**
  - Monorepo with 3 isolated services: `task1-knowledge-brain` (Python/FastAPI, `:8000`), `task2-inbox-agent` (TS/Express, `:3001`), `task3-meeting-to-sow` (Python, `:8002`).
  - Strict HTTP-only boundary between Tasks 2/3 and Task 1 (`GET /health`, `POST /sync`, `POST /ask`, `GET /human-tasks`, `POST /human-tasks/{id}/resolve`).
  - Local-only state via SQLite + `google-genai` embeddings; no Docker, Redis, or external vector DBs.
- **Artifacts Created:** `.agents/rules/project-rules.md`, `ARCHITECTURE.md`, `AI_LOG.md`, `.env.example`.

## Prompt #2 — Module 1A: Knowledge Brain Ingestion, Vision & Sync
- **Goal:** Build SQLite schema (`knowledge.db`), polite resumable sitemap crawler, `gemini-2.5-flash` screenshot understanding, `gemini-embedding-001` 768-dim chunk indexing, and `POST /sync` incremental diffing (`added`, `updated`, `removed`, `unchanged`, `failed`).
- **Key Decisions:** Aligned `ARCHITECTURE.md` `SyncResponse` schema; enforced `--limit N` deletion safety by diffing removed URLs against the full sitemap `<loc>` set rather than the limited slice.

## Prompt #3 — Module 1B: Hybrid Q&A & Human Escalation Loop
- **Goal:** Complete Task 1 REST API with `human_tasks` and `verified_qa` SQLite tables, hybrid retrieval (`verified_qa >= 0.78` priority + `pages.status != 'DELETED'` filtering), strict `gemini-2.5-flash` grounding (`0.65` escalation threshold), and `POST /ask`, `GET /human-tasks`, `POST /human-tasks/{id}/resolve`.
- **Key Decisions:** Updated `ARCHITECTURE.md` OpenAPI schemas (`sources`, `needs_human`, `OPEN`/`RESOLVED`) and fixed SQLite connection closing in `db.py` to prevent WAL handle locks.

## Prompt #4 — Task 2: Inbox Agent & Continuous Learning Loop
- **Goal:** Build TypeScript/Express service (`:3001`) using `sql.js`, strict HTTP calls to Task 1 `POST /ask`, intent classification, grounded drafting, follow-up tracking, auto-send gating (`>= 5` sends, `>= 85%` untouched, `kb_confidence >= 0.75`), and edit-driven rule learning.
- **Key Decisions:** Switched from `node:sqlite` to `sql.js` (WASM SQLite persisted on writes) for Node v20 compatibility with zero C++ build dependencies; kept `kbClient.ts` strictly HTTP-only.

## Prompt #5 — _[Pending: Task 3 Meeting-to-SOW & One-Command Startup]_
- **Goal:** _TBD_

## Rejected AI Answer
- **Prompt / Context:** _Pending — will record any rejected model output, why it failed (e.g., ungrounded claim, boundary violation, or bad estimate), and the verified correction._
