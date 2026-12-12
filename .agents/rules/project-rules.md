---
trigger: always_on
description: Non-negotiable architectural boundaries, local startup rules, and module-by-module delivery constraints for The AI Tech Consultant.
---

# The AI Tech Consultant — Project Rules

These rules apply to all services and all future agent threads in this monorepo.

## 1. Monorepo Service Isolation

This repository contains three isolated services built around Brilliant Directories (`support.brilliantdirectories.com`):

1. `task1-knowledge-brain/` (Python + FastAPI): Public help-center memory, multimodal screenshot understanding, daily incremental sitemap sync, grounded Q&A, and human-in-the-loop escalation.
2. `task2-inbox-agent/` (TypeScript + Node/Express): Reads customer emails, fetches product facts via Task 1's HTTP API, drafts replies in company voice, tracks follow-ups, and learns from human edits/sends.
3. `task3-meeting-to-sow/` (Python): Multi-agent workflow turning client meeting transcripts into a Scope of Work, developer task list with hour estimates, and client proposal; replaces custom dev with built-in settings via Task 1's HTTP API, diffs follow-up meetings for scope creep, and blocks output until human-approved.

## 2. Strict HTTP Boundary (Non-Negotiable)

- Tasks 2 and 3 **MUST** communicate with Task 1 **exclusively over HTTP** (`http://localhost:8000` / `TASK1_BASE_URL`).
- **NEVER** import, symlink, or copy Task 1's Python files, modules, SQLite database, or vector indexes into `task2-inbox-agent/` or `task3-meeting-to-sow/`.
- All cross-service interactions must conform to the OpenAPI JSON contract defined in `ARCHITECTURE.md`. Update `ARCHITECTURE.md` first if any contract field changes.

## 3. Local-Only Infrastructure & One-Command Startup

- Use **SQLite** + local vector embeddings via `google-genai` (`GEMINI_API_KEY`).
- **NO** Docker, Redis, external databases, or external vector DB servers.
- All configuration lives in the root `.env` (templated by `.env.example`).
- Root `start.ps1` and `Makefile` must allow a reviewer to clone the repo, set `GEMINI_API_KEY` in `.env`, and run **one command** to launch all services and verify `/health`.

## 4. Grounded Answers & Human-in-the-Loop Gates

- Never invent Brilliant Directories settings, URLs, or capabilities. Ground product claims in Task 1 citations.
- When Task 1 returns `status: "escalated"` or `grounded: false`, downstream services must surface or wait for human resolution rather than fabricating facts.
- Task 2 must preserve human review/edit learning loops.
- Task 3 must block final SOW/proposal export until explicitly approved by a human.

## 5. Module-by-Module Delivery

- Build and verify **one module at a time**; confirm decisions and test results with the user before moving to the next module.
- Record major prompts, architectural decisions, and rejected AI outputs in `AI_LOG.md` (keep `AI_LOG.md` strictly under 1 page).
