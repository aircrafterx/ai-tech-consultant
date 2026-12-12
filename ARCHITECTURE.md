# Architecture — The AI Tech Consultant

**The AI Tech Consultant** is a three-service AI system grounded in the Brilliant Directories knowledge base (`support.brilliantdirectories.com`). Each service runs as an independent process, stores its own local state in SQLite, and communicates across service boundaries strictly over HTTP.

---

## 1. Monorepo Directory Tree

```text
ai-tech-consultant/
├── .agents/
│   └── rules/
│       └── project-rules.md          # Enforced monorepo rules for all agent threads
├── .env.example                      # Environment template (GEMINI_API_KEY + ports)
├── .gitignore
├── ARCHITECTURE.md                   # Monorepo layout, OpenAPI contract, service flows
├── AI_LOG.md                         # Concise (<1 page) prompt & decision log
├── Makefile                          # One-command startup & health check (POSIX/make)
├── start.ps1                         # One-command startup & health check (Windows PowerShell)
│
├── task1-knowledge-brain/            # Service 1: Python + FastAPI (Port 8000)
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                   # FastAPI app & route handlers
│   │   ├── config.py                 # Env loading (TASK1_PORT, GEMINI_API_KEY, knowledge.db path)
│   │   ├── schemas.py                # Pydantic models matching OpenAPI contract
│   │   ├── db.py                     # SQLite schema (pages, chunks, sync_runs, human_tasks)
│   │   ├── crawler.py                # Polite resumable sitemap & HTML crawler (--limit N)
│   │   ├── vision.py                 # Hierarchy/img extraction, gemini-2.5-flash vision, gemini-embedding-001
│   │   ├── sync.py                   # Daily incremental diff engine + CLI entrypoint
│   │   └── qa_engine.py              # Grounded Q&A, citation scoring & human escalation (Module 1B)
│   ├── data/
│   │   └── knowledge.db              # Local SQLite DB & embeddings (gitignored)
│   └── tests/
│       └── test_module1a.py
│
├── task2-inbox-agent/                # Service 2: TypeScript + Node/Express (Port 3001)
│   ├── package.json
│   ├── tsconfig.json
│   ├── src/
│   │   ├── index.ts                  # Express entrypoint & /health
│   │   ├── config.ts                 # Env loading (TASK2_PORT, TASK1_BASE_URL, GEMINI_API_KEY)
│   │   ├── clients/
│   │   │   └── knowledgeClient.ts    # Strict HTTP client for Task 1 OpenAPI endpoints
│   │   ├── db.ts                     # SQLite store (threads, drafts, followups, style_edits)
│   │   ├── voice.ts                  # Company voice + learned edit patterns
│   │   ├── drafter.ts                # Grounded reply drafting & citation attachment
│   │   └── followups.ts              # Follow-up tracking & human-edit learning loop
│   ├── data/                         # Local SQLite DB (gitignored)
│   └── tests/
│
└── task3-meeting-to-sow/             # Service 3: Python Multi-Agent Workflow (Port 8002)
    ├── requirements.txt
    ├── app/
    │   ├── __init__.py
    │   ├── main.py                   # HTTP API / CLI entrypoint & /health
    │   ├── config.py                 # Env loading (TASK3_PORT, TASK1_BASE_URL, GEMINI_API_KEY)
    │   ├── knowledge_client.py       # Strict HTTP client for Task 1 OpenAPI endpoints
    │   ├── db.py                     # SQLite store (projects, transcripts, sows, approvals)
    │   ├── agents/
    │   │   ├── extractor.py          # Extracts requirements from meeting transcripts
    │   │   ├── bd_advisor.py         # Queries Task 1 HTTP API to swap custom dev for built-in BD settings
    │   │   ├── estimator.py          # Generates SOW, developer task list & hour estimates
    │   │   └── scope_differ.py       # Diffs follow-up transcripts for scope creep
    │   └── approval_gate.py          # Blocks final client proposal export until human-approved
    ├── data/                         # Local SQLite DB (gitignored)
    └── tests/
```

---

## 2. Task 1 OpenAPI JSON Contract (`http://localhost:8000`)

Task 1 exposes the following authoritative OpenAPI 3.1.0 contract. Tasks 2 and 3 integrate against these exact JSON schemas over HTTP.

```json
{
  "openapi": "3.1.0",
  "info": {
    "title": "Task 1 — Knowledge Brain API",
    "version": "0.1.0",
    "description": "Grounded Brilliant Directories help-center memory, incremental sitemap sync, multimodal screenshot understanding, and human-in-the-loop escalation."
  },
  "servers": [
    {
      "url": "http://localhost:8000",
      "description": "Local Task 1 FastAPI service"
    }
  ],
  "paths": {
    "/health": {
      "get": {
        "summary": "Service health and knowledge base readiness",
        "operationId": "getHealth",
        "responses": {
          "200": {
            "description": "Service is healthy",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/HealthResponse" }
              }
            }
          }
        }
      }
    },
    "/sync": {
      "post": {
        "summary": "Run incremental or full sitemap sync from support.brilliantdirectories.com",
        "operationId": "runSync",
        "requestBody": {
          "required": false,
          "content": {
            "application/json": {
              "schema": { "$ref": "#/components/schemas/SyncRequest" }
            }
          }
        },
        "responses": {
          "200": {
            "description": "Sync run completed",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/SyncResponse" }
              }
            }
          },
          "500": {
            "description": "Sync failure",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/ErrorResponse" }
              }
            }
          }
        }
      }
    },
    "/ask": {
      "post": {
        "summary": "Ask a grounded product question or escalate to a human task when confidence is insufficient",
        "operationId": "askQuestion",
        "requestBody": {
          "required": true,
          "content": {
            "application/json": {
              "schema": { "$ref": "#/components/schemas/AskRequest" }
            }
          }
        },
        "responses": {
          "200": {
            "description": "Grounded answer or human-task escalation",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/AskResponse" }
              }
            }
          },
          "422": {
            "description": "Validation error",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/ErrorResponse" }
              }
            }
          }
        }
      }
    },
    "/human-tasks": {
      "get": {
        "summary": "List escalated human-in-the-loop tasks",
        "operationId": "listHumanTasks",
        "parameters": [
          {
            "name": "status",
            "in": "query",
            "required": false,
            "schema": {
              "type": "string",
              "enum": ["pending", "resolved", "all"],
              "default": "pending"
            }
          },
          {
            "name": "limit",
            "in": "query",
            "required": false,
            "schema": {
              "type": "integer",
              "minimum": 1,
              "maximum": 200,
              "default": 50
            }
          }
        ],
        "responses": {
          "200": {
            "description": "List of human tasks",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/HumanTaskListResponse" }
              }
            }
          }
        }
      }
    },
    "/human-tasks/{id}/resolve": {
      "post": {
        "summary": "Resolve a pending human task and optionally persist the verified answer into the knowledge base",
        "operationId": "resolveHumanTask",
        "parameters": [
          {
            "name": "id",
            "in": "path",
            "required": true,
            "schema": { "type": "string" }
          }
        ],
        "requestBody": {
          "required": true,
          "content": {
            "application/json": {
              "schema": { "$ref": "#/components/schemas/ResolveHumanTaskRequest" }
            }
          }
        },
        "responses": {
          "200": {
            "description": "Human task resolved",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/ResolveHumanTaskResponse" }
              }
            }
          },
          "404": {
            "description": "Human task not found",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/ErrorResponse" }
              }
            }
          },
          "409": {
            "description": "Human task already resolved",
            "content": {
              "application/json": {
                "schema": { "$ref": "#/components/schemas/ErrorResponse" }
              }
            }
          }
        }
      }
    }
  },
  "components": {
    "schemas": {
      "HealthResponse": {
        "type": "object",
        "required": [
          "status",
          "service",
          "version",
          "kb_articles",
          "kb_chunks",
          "pending_human_tasks",
          "last_sync_at"
        ],
        "properties": {
          "status": { "type": "string", "enum": ["ok", "degraded"] },
          "service": { "type": "string", "const": "task1-knowledge-brain" },
          "version": { "type": "string" },
          "kb_articles": { "type": "integer", "minimum": 0 },
          "kb_chunks": { "type": "integer", "minimum": 0 },
          "pending_human_tasks": { "type": "integer", "minimum": 0 },
          "last_sync_at": { "type": ["string", "null"], "format": "date-time" }
        }
      },
      "SyncRequest": {
        "type": "object",
        "properties": {
          "mode": {
            "type": "string",
            "enum": ["incremental", "full"],
            "default": "incremental"
          },
          "limit": {
            "type": ["integer", "null"],
            "minimum": 1,
            "maximum": 5000,
            "default": null
          },
          "include_images": {
            "type": "boolean",
            "default": true
          }
        }
      },
      "SyncError": {
        "type": "object",
        "required": ["url", "error"],
        "properties": {
          "url": { "type": "string" },
          "error": { "type": "string" }
        }
      },
      "SyncResponse": {
        "type": "object",
        "required": [
          "sync_id",
          "mode",
          "started_at",
          "completed_at",
          "urls_discovered",
          "added",
          "updated",
          "removed",
          "unchanged",
          "failed",
          "images_processed",
          "errors"
        ],
        "properties": {
          "sync_id": { "type": "string" },
          "mode": { "type": "string", "enum": ["incremental", "full"] },
          "started_at": { "type": "string", "format": "date-time" },
          "completed_at": { "type": "string", "format": "date-time" },
          "urls_discovered": { "type": "integer", "minimum": 0 },
          "added": { "type": "integer", "minimum": 0 },
          "updated": { "type": "integer", "minimum": 0 },
          "removed": { "type": "integer", "minimum": 0 },
          "unchanged": { "type": "integer", "minimum": 0 },
          "failed": { "type": "integer", "minimum": 0 },
          "images_processed": { "type": "integer", "minimum": 0 },
          "errors": {
            "type": "array",
            "items": { "$ref": "#/components/schemas/SyncError" }
          }
        }
      },
      "AskRequest": {
        "type": "object",
        "required": ["question"],
        "properties": {
          "question": { "type": "string", "minLength": 1 },
          "context": { "type": ["string", "null"], "default": null },
          "caller": {
            "type": "string",
            "enum": ["user", "task2-inbox-agent", "task3-meeting-to-sow"],
            "default": "user"
          },
          "top_k": {
            "type": "integer",
            "minimum": 1,
            "maximum": 20,
            "default": 5
          },
          "min_confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
            "default": 0.65
          }
        }
      },
      "Citation": {
        "type": "object",
        "required": ["article_id", "title", "url", "section", "snippet", "score", "image_notes"],
        "properties": {
          "article_id": { "type": "string" },
          "title": { "type": "string" },
          "url": { "type": "string", "format": "uri" },
          "section": { "type": ["string", "null"] },
          "snippet": { "type": "string" },
          "score": { "type": "number", "minimum": 0.0, "maximum": 1.0 },
          "image_notes": {
            "type": "array",
            "items": { "type": "string" }
          }
        }
      },
      "AskResponse": {
        "type": "object",
        "required": [
          "answer",
          "grounded",
          "confidence",
          "status",
          "citations",
          "built_in_capabilities",
          "human_task_id"
        ],
        "properties": {
          "answer": { "type": "string" },
          "grounded": { "type": "boolean" },
          "confidence": { "type": "number", "minimum": 0.0, "maximum": 1.0 },
          "status": { "type": "string", "enum": ["answered", "escalated"] },
          "citations": {
            "type": "array",
            "items": { "$ref": "#/components/schemas/Citation" }
          },
          "built_in_capabilities": {
            "type": "array",
            "items": { "type": "string" }
          },
          "human_task_id": { "type": ["string", "null"] }
        }
      },
      "HumanTask": {
        "type": "object",
        "required": [
          "id",
          "question",
          "context",
          "caller",
          "reason",
          "status",
          "created_at",
          "resolved_at",
          "resolution_answer",
          "resolver",
          "kb_article_id"
        ],
        "properties": {
          "id": { "type": "string" },
          "question": { "type": "string" },
          "context": { "type": ["string", "null"] },
          "caller": { "type": "string" },
          "reason": { "type": "string" },
          "status": { "type": "string", "enum": ["pending", "resolved"] },
          "created_at": { "type": "string", "format": "date-time" },
          "resolved_at": { "type": ["string", "null"], "format": "date-time" },
          "resolution_answer": { "type": ["string", "null"] },
          "resolver": { "type": ["string", "null"] },
          "kb_article_id": { "type": ["string", "null"] }
        }
      },
      "HumanTaskListResponse": {
        "type": "object",
        "required": ["tasks", "total"],
        "properties": {
          "tasks": {
            "type": "array",
            "items": { "$ref": "#/components/schemas/HumanTask" }
          },
          "total": { "type": "integer", "minimum": 0 }
        }
      },
      "ResolveHumanTaskRequest": {
        "type": "object",
        "required": ["answer"],
        "properties": {
          "answer": { "type": "string", "minLength": 1 },
          "resolver": { "type": "string", "default": "human-reviewer" },
          "save_to_kb": { "type": "boolean", "default": true },
          "reference_urls": {
            "type": "array",
            "items": { "type": "string", "format": "uri" },
            "default": []
          }
        }
      },
      "ResolveHumanTaskResponse": {
        "type": "object",
        "required": ["task", "kb_updated", "kb_article_id"],
        "properties": {
          "task": { "$ref": "#/components/schemas/HumanTask" },
          "kb_updated": { "type": "boolean" },
          "kb_article_id": { "type": ["string", "null"] }
        }
      },
      "ErrorResponse": {
        "type": "object",
        "required": ["detail", "code"],
        "properties": {
          "detail": { "type": "string" },
          "code": { "type": "string" }
        }
      }
    }
  }
}
```

---

## 3. How Tasks 2 and 3 Consume Task 1

Both downstream services treat Task 1 (`TASK1_BASE_URL`, default `http://localhost:8000`) as an opaque HTTP dependency with zero shared Python code or database access.

### Task 2 (`task2-inbox-agent`, TypeScript/Node)
1. **Startup / Pre-flight:** Calls `GET /health` to verify Task 1 is reachable and reports `kb_articles > 0`.
2. **Product Fact Lookup:** When analyzing an inbound customer email, `knowledgeClient.ts` sends `POST /ask` with `"caller": "task2-inbox-agent"`, the extracted product question, and sanitized email `context`.
3. **Grounded Drafting vs. Escalation:**
   - If `status === "answered"` and `grounded === true`, Task 2 drafts a reply in company voice using `answer` and `citations` (including `image_notes` when UI steps from screenshots help explain settings).
   - If `status === "escalated"`, Task 2 flags the draft as **Blocked / Needs Human Input**, stores `human_task_id`, and polls `GET /human-tasks?status=all` (or waits for `POST /human-tasks/{id}/resolve` by a reviewer) before finalizing the draft.
4. **Learning Loop:** Human edits and final sends are recorded in Task 2's own SQLite DB to refine company voice without altering Task 1's KB.

### Task 3 (`task3-meeting-to-sow`, Python)
1. **Startup / Pre-flight:** Calls `GET /health` to ensure Task 1 is online.
2. **Built-In vs. Custom Dev Verification:** For each extracted client requirement from a meeting transcript, `bd_advisor.py` calls `POST /ask` with `"caller": "task3-meeting-to-sow"` (e.g., asking whether Brilliant Directories supports the requirement natively via Admin settings, add-ons, or configuration).
   - If `status === "answered"` and `built_in_capabilities` / `citations` confirm native support, Task 3 replaces custom development estimates with configuration tasks and attaches the Task 1 citation URL.
   - If `status === "escalated"`, Task 3 marks the requirement as an open technical assumption linked to `human_task_id` rather than guessing feasibility.
3. **Scope Creep Diff & Approval Gate:** Follow-up transcripts are diffed against the approved baseline SOW, re-checking any new requirements against Task 1 over HTTP. Final SOW, developer task list, and client proposal outputs remain blocked until explicitly approved by a human reviewer.
