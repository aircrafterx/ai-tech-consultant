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
│   │   ├── db.py                     # SQLite schema (pages, chunks, sync_runs, human_tasks, verified_qa)
│   │   ├── crawler.py                # Polite resumable sitemap & HTML crawler (--limit N)
│   │   ├── vision.py                 # Hierarchy/img extraction, gemini-2.5-flash vision, gemini-embedding-001
│   │   ├── sync.py                   # Daily incremental diff engine + CLI entrypoint
│   │   └── qa_engine.py              # Hybrid retrieval, grounded Q&A & human escalation
│   ├── data/
│   │   └── knowledge.db              # Local SQLite DB & embeddings (gitignored)
│   └── tests/
│       ├── test_module1a.py
│       └── test_module1b.py
│
├── task2-inbox-agent/                # Service 2: TypeScript + Node/Express (Port 3001)
│   ├── package.json
│   ├── tsconfig.json
│   ├── src/
│   │   ├── index.ts                  # Express entrypoint & REST routes
│   │   ├── config.ts                 # Env loading (TASK2_PORT, TASK1_BASE_URL, GEMINI_API_KEY)
│   │   ├── types.ts                  # Shared interfaces & request/response types
│   │   ├── kbClient.ts               # Strict HTTP client for Task 1 OpenAPI endpoints
│   │   ├── db.ts                     # sql.js store (emails, drafts, learned_rules, golden_examples)
│   │   ├── levenshtein.ts            # Normalized Levenshtein edit distance (0.0-1.0)
│   │   ├── gemini.ts                 # @google/genai wrapper (intent, drafting, rule extraction)
│   │   └── agent.ts                  # Ingest pipeline, escalation hold, feedback & metrics
│   ├── data/
│   │   └── inbox.db                  # Local SQLite DB (gitignored)
│   └── tests/
│       └── inbox.test.ts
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
              "enum": ["OPEN", "RESOLVED"]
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
          "context_hint": { "type": ["string", "null"], "default": null },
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
      "SourceCitation": {
        "type": "object",
        "required": ["title", "url", "snippet", "image_descriptions"],
        "properties": {
          "title": { "type": "string" },
          "url": { "type": "string", "format": "uri" },
          "snippet": { "type": "string" },
          "image_descriptions": {
            "type": "array",
            "items": { "type": "string" }
          }
        }
      },
      "AskResponse": {
        "type": "object",
        "required": [
          "answer",
          "confidence",
          "sources",
          "needs_human",
          "human_task_id"
        ],
        "properties": {
          "answer": { "type": "string" },
          "confidence": { "type": "number", "minimum": 0.0, "maximum": 1.0 },
          "sources": {
            "type": "array",
            "items": { "$ref": "#/components/schemas/SourceCitation" }
          },
          "needs_human": { "type": "boolean" },
          "human_task_id": { "type": ["string", "null"] }
        }
      },
      "HumanTask": {
        "type": "object",
        "required": [
          "id",
          "question",
          "context_hint",
          "status",
          "expert_answer",
          "resolved_by",
          "created_at",
          "resolved_at"
        ],
        "properties": {
          "id": { "type": "string" },
          "question": { "type": "string" },
          "context_hint": { "type": ["string", "null"] },
          "status": { "type": "string", "enum": ["OPEN", "RESOLVED"] },
          "expert_answer": { "type": ["string", "null"] },
          "resolved_by": { "type": ["string", "null"] },
          "created_at": { "type": "string", "format": "date-time" },
          "resolved_at": { "type": ["string", "null"], "format": "date-time" }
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
        "required": ["expert_answer"],
        "properties": {
          "expert_answer": { "type": "string", "minLength": 1 },
          "resolved_by": { "type": "string", "default": "human-reviewer" }
        }
      },
      "ResolveHumanTaskResponse": {
        "type": "object",
        "required": ["task", "verified_qa_id"],
        "properties": {
          "task": { "$ref": "#/components/schemas/HumanTask" },
          "verified_qa_id": { "type": "string" }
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
2. **Product Fact Lookup:** When analyzing an inbound customer email, `knowledgeClient.ts` sends `POST /ask` with `"caller": "task2-inbox-agent"`, the extracted product question, and sanitized email `context_hint`.
3. **Grounded Drafting vs. Escalation:**
   - If `needs_human === false`, Task 2 drafts a reply in company voice using `answer` and `sources` (including `image_descriptions` when UI steps from screenshots help explain settings).
   - If `needs_human === true`, Task 2 flags the draft as **Blocked / Needs Human Input**, stores `human_task_id`, and polls `GET /human-tasks?status=OPEN` (waiting for `POST /human-tasks/{id}/resolve`) before finalizing the draft.
4. **Learning Loop:** Human edits and final sends are recorded in Task 2's own SQLite DB to refine company voice without altering Task 1's KB.

### Task 3 (`task3-meeting-to-sow`, Python)
1. **Startup / Pre-flight:** Calls `GET /health` to ensure Task 1 is online.
2. **Built-In vs. Custom Dev Verification:** For each extracted client requirement from a meeting transcript, `bd_advisor.py` calls `POST /ask` with `"caller": "task3-meeting-to-sow"` (asking whether Brilliant Directories supports the requirement natively via Admin settings, add-ons, or configuration).
   - If `needs_human === false` and `sources` confirm native support, Task 3 replaces custom development estimates with configuration tasks and attaches the Task 1 source URL.
   - If `needs_human === true`, Task 3 marks the requirement as an open technical assumption linked to `human_task_id` rather than guessing feasibility.
3. **Scope Creep Diff & Approval Gate:** Follow-up transcripts are diffed against the approved baseline SOW, re-checking any new requirements against Task 1 over HTTP. Final SOW, developer task list, and client proposal outputs remain blocked until explicitly approved by a human reviewer.
