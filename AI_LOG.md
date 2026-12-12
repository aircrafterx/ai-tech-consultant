# AI Prompt & Decision Log

## Prompt #1 — Project Alignment & HTTP Boundary Contract
- **Goal:** Establish monorepo foundation, strict service isolation, OpenAPI contract, and one-command local startup constraints before writing feature code.
- **Key Decisions:**
  - Monorepo with 3 isolated services: `task1-knowledge-brain` (Python/FastAPI, `:8000`), `task2-inbox-agent` (TS/Express, `:3001`), `task3-meeting-to-sow` (Python, `:8002`).
  - Strict HTTP-only boundary between Tasks 2/3 and Task 1 (`GET /health`, `POST /sync`, `POST /ask`, `GET /human-tasks`, `POST /human-tasks/{id}/resolve`).
  - Local-only state via SQLite + `google-genai` embeddings; no Docker, Redis, or external vector DBs.
- **Artifacts Created:** `.agents/rules/project-rules.md`, `ARCHITECTURE.md`, `AI_LOG.md`, `.env.example`.

## Prompt #2 — _[Pending: Task 1 Knowledge Brain]_
- **Goal:** _TBD_

## Prompt #3 — _[Pending: Task 2 Inbox Agent]_
- **Goal:** _TBD_

## Prompt #4 — _[Pending: Task 3 Meeting-to-SOW]_
- **Goal:** _TBD_

## Prompt #5 — _[Pending: One-Command Startup & End-to-End Verification]_
- **Goal:** _TBD_

## Rejected AI Answer
- **Prompt / Context:** _Pending — will record any rejected model output, why it failed (e.g., ungrounded claim, boundary violation, or bad estimate), and the verified correction._
