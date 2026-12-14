# AI Prompt & Decision Log

## Prompt #1 — Project Alignment & HTTP Boundary Contract
- **Goal:** Establish monorepo foundation, strict HTTP isolation (`:8000` <-> `:3001`), OpenAPI contract, and zero-Docker local SQLite stack.
- **Artifacts:** `.agents/rules/project-rules.md`, `ARCHITECTURE.md`, `AI_LOG.md`, `.env.example`.

## Prompt #2 — Module 1A: Knowledge Brain Ingestion, Vision & Sync
- **Goal:** Build `knowledge.db` (`pages`, `chunks`), polite resumable sitemap crawler (`--limit N`), `gemini-2.5-flash` screenshot descriptions, `gemini-embedding-001` 768-dim vectors, and `POST /sync`.
- **Key Decision:** Diffed removed URLs against the full sitemap `<loc>` set before applying `--limit N` so partial crawls never falsely delete unvisited pages.

## Prompt #3 — Module 1B: Hybrid Q&A & Human Escalation Loop
- **Goal:** Implement `human_tasks`, `verified_qa` (`>= 0.78` priority), hybrid retrieval excluding `DELETED` pages, `0.65` escalation gate, and `/ask` + `/human-tasks` endpoints.
- **Key Decision:** Aligned `ARCHITECTURE.md` schemas (`sources`, `needs_human`, `OPEN`/`RESOLVED`) and added fast offline mocked tests (`test_module1b.py`).

## Prompt #4 — Task 2: Inbox Agent & Continuous Learning Loop
- **Goal:** Build TypeScript/Express agent (`:3001`) calling Task 1 over HTTP (`kbClient.ts`), intent classification, grounded drafting, follow-ups, Levenshtein tracking, rule extraction, auto-send gate (`>= 5` sends, `>= 85%` untouched, `kb_confidence >= 0.75`), and `/metrics`.

## Prompt #5 — Single-Run Packaging, Demo & Submission Polish
- **Goal:** Create root `package.json`, `scripts/run-all.mjs` (`npm start`), `scripts/test-all.mjs` (`npm test`), `start.ps1`, `Makefile`, `demo.ps1`, and evaluator-ready `README.md` for one-terminal startup and end-to-end verification.

## Rejected AI Answers & Corrections
- **`node:sqlite` (`DatabaseSync`) on Node v20.15.1:** Initial Task 2 DB failed locally with `ERR_UNKNOWN_BUILTIN_MODULE`. **Fix:** Replaced with `sql.js` WASM + `fs.writeFileSync` persistence on every write, keeping zero C++ build dependencies.
- **Unclosed `sqlite3` WAL Handles & Bare Python Calls on Windows:** Initial `db.py` context blocks left SQLite WAL connections open and tests invoked bare `python`. **Fix:** Wrapped connections in `@contextmanager` calling `conn.close()` and standardized explicit `.venv\Scripts\...` paths in `start.ps1`/`Makefile`.
