# The AI Tech Consultant

A two-service AI system grounded in the **Brilliant Directories** knowledge base (`support.brilliantdirectories.com`), pairing a multimodal help-center memory service (**Task 1**) with a self-improving customer inbox agent (**Task 2**) over a strict HTTP boundary.

---

## Architecture Overview

```text
+-----------------------------------+          HTTP Only           +---------------------------------------+
|  Task 2: The Inbox Agent          |  (POST /ask, GET /health)    |  Task 1: Knowledge Brain              |
|  TypeScript + Express (:3001)     | ---------------------------> |  Python + FastAPI (:8000)             |
|                                   |                              |                                       |
|  - Intent classification          |                              |  - Polite resumable sitemap crawler   |
|  - Grounded reply drafting        |                              |  - Multimodal screenshot vision       |
|  - Follow-up & escalation holds   |                              |  - Hybrid search + verified_qa loop   |
|  - Levenshtein edit learning loop |                              |  - Human-in-the-loop ticket queue     |
|  - sql.js WASM (data/inbox.db)    |                              |  - SQLite (data/knowledge.db)         |
+-----------------------------------+                              +---------------------------------------+
                  |                                                                    |
                  +-----------------> Gemini 2.5 Flash & Embedding 001 <---------------+
```

- **Strict Isolation:** Task 2 never imports Python code or reads `knowledge.db` directly; all product knowledge flows exclusively through Task 1's HTTP OpenAPI contract ([ARCHITECTURE.md](file:///D:/nxtwave_jobs_assignment/business_labs/ai-tech-consultant/ARCHITECTURE.md)).
- **Zero External Infrastructure:** No Docker, Redis, or external vector DB servers. All state persists locally in SQLite.

---

## Prerequisites & Quickstart (Single Run)

- **Python 3.11+** (tested with 3.13)
- **Node.js 20+** (tested with v20.15.1)
- A **Gemini API Key** (`GEMINI_API_KEY`)

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
# Edit .env and set GEMINI_API_KEY=your_key_here
```

### 2. Install Dependencies
```powershell
make setup
```
*(Or manually without `make`:)*
```powershell
python -m venv task1-knowledge-brain/.venv
task1-knowledge-brain\.venv\Scripts\pip.exe install -r task1-knowledge-brain/requirements.txt
cd task2-inbox-agent; npm install; cd ..
```

*(Optional — Seed the local knowledge base with 15 Brilliant Directories articles before starting:)*
```powershell
task1-knowledge-brain\.venv\Scripts\python.exe -m app.crawler --limit 15
```

### 3. Launch Both Services (One Command)
```powershell
npm start
```
`npm start` (via [scripts/run-all.mjs](file:///D:/nxtwave_jobs_assignment/business_labs/ai-tech-consultant/scripts/run-all.mjs)) validates `.env` and `GEMINI_API_KEY`, boots **Task 1** (`:8000`), polls `/health` until ready, and launches **Task 2** (`:3001`) in the same terminal with prefixed `[task1-kb]` and `[task2-inbox]` logs. Pressing `Ctrl+C` cleanly kills both child process trees with zero orphan ports. *(Alternatives: `.\start.ps1` or `make start`.)*

In a second terminal, run the end-to-end HTTP smoke test:
```powershell
npm run demo
```
*(Or `.\demo.ps1` directly.)*

---

## Key Engineering Decisions & Trade-offs

| Decision | Why / Trade-off |
| :--- | :--- |
| **SQLite (`knowledge.db`) + `sql.js` WASM (`inbox.db`)** | Eliminates Docker, Redis, external vector servers, and Windows native C++ build-tool errors (`node-gyp` / `better-sqlite3`), while supporting Node.js v20+ cleanly by persisting `db.export()` to disk on every write. |
| **Polite Resumable Crawler + Multimodal Vision** | `httpx.AsyncClient` caps concurrency at `2` (`1.2s–2.2s` jitter, 429/503 backoff) and commits each page atomically so `--limit N` runs resume after `Ctrl+C`. Screenshots are analyzed via `gemini-2.5-flash` alongside surrounding HTML headings so Admin UI toggles and menu paths are searchable. |
| **Safe `--limit N` Incremental Diffing** | Deleted URL detection diffs against the *complete* sitemap `<loc>` set before applying `--limit N`, purging chunks immediately for `DELETED` pages so stale docs never leak into `/ask`. |
| **Hybrid Retrieval + `verified_qa` Escalation Loop** | Combines 768-dim `gemini-embedding-001` cosine similarity (`0.80`) with keyword overlap (`0.20`). Queries below `0.65` escalate to `OPEN` `human_tasks`; resolved expert answers are embedded into `verified_qa` and prioritized (`>= 0.78`) on future asks. |
| **Edit-Distance Learning & Auto-Send Gate** | Tracks normalized Levenshtein distance between AI drafts and human-sent text. `EDIT`/`REWRITE` feedback extracts a 1-sentence `learned_rule` and stores a `golden_example` for future prompts. Auto-send unlocks **only** when an intent reaches `>= 5` sends, `>= 85%` untouched approval, and `kb_confidence >= 0.75`. |

---

## Evaluations & Proof of Learning

Run all automated tests with one command (uses fast offline HTTP/Gemini mocks):
```powershell
npm test
```
*(Or `make test`.)*
Or per service:
- **Task 1 (`task1-knowledge-brain/.venv\Scripts\python.exe -m pytest -v`):**
  - `tests/test_module1a.py`: Sitemap index recursion, 429 backoff, resumable `--limit N` crawl, incremental `added`/`updated`/`removed`/`unchanged`/`failed` sync, and schema checks.
  - `tests/test_module1b.py`: Grounded citations with screenshot UI descriptions, `DELETED` page exclusion, `< 0.65` escalation to `OPEN` `human_tasks`, and `POST /human-tasks/{id}/resolve` recall via `verified_qa`.
- **Task 2 (`cd task2-inbox-agent; npm test`):**
  - `tests/inbox.test.ts`: Live HTTP calls to a mock Task 1 server, `NEEDS_HUMAN` escalation on unknown policies, `EDIT` rule extraction injected into subsequent drafts, `sql.js` disk persistence, and `GET /metrics` verifying lower second-half edit distance (`avg_edit_distance_second_half < avg_edit_distance_first_half`, `edit_distance_reduction > 0`).

---

## Future Roadmap (Task 3: Meeting-to-SOW)

Task 3 (`task3-meeting-to-sow/`, `:8002`) is deferred to the next milestone and will consume Task 1's existing `POST /ask` HTTP contract directly to:
1. Convert discovery meeting transcripts into structured requirements and replace custom development with built-in Brilliant Directories settings whenever Task 1 confirms native support.
2. Diff follow-up meeting transcripts against the baseline SOW to flag scope creep.
3. Enforce a hard human-approval gate before exporting final developer task lists and client proposals.
