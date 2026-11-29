# Project JARVIS — Proposed Architecture

**Date:** 2026-11-28  
**Status:** Proposed target architecture (planning only)  
**Constraint:** Evolve from current `jarvis/` MVP; avoid premature microservices.

## 1. Architecture Principles

1. **Modular monolith first.** Keep one deployable local service initially; enforce module boundaries internally.
2. **Trust before capability.** Every tool/action passes identity, policy, and audit checks.
3. **Memory is a product subsystem.** Not just chat logs; explicit memory types with lifecycle.
4. **Provider-agnostic AI.** Local-first, cloud-capable, model-routed.
5. **User-centric, device-aware.** User identity is primary; devices are authorized clients/capabilities.
6. **Observable by default.** Structured logs, audit events, traces, and job state.
7. **Graceful degradation.** If LLM unavailable, core notes/reminders/device/local rules still work.

## 2. Target High-Level Architecture

```mermaid
flowchart TB
    subgraph Clients[Interface Layer]
        Web[Web UI]
        Desktop[Desktop App / Tray]
        Mobile[Mobile App - future]
        APIClient[CLI/API Client]
    end

    subgraph Core[Jarvis Core - Modular Monolith]
        GW[API Gateway / FastAPI]
        AUTH[Identity & Auth]
        POL[Permission Engine]
        ORCH[Agent Orchestrator]
        SCHED[Scheduler]
        EVT[Event System]
        MEM[Memory Engine]
        TOOLS[Tool Registry & Executors]
        PROV[AI Provider Manager]
        DEV[Device Manager]
        OBS[Observability & Audit]
    end

    subgraph Data[Data Layer]
        SQL[(SQLite/Postgres\nsystem of record)]
        VEC[(Vector Index\nsqlite-vec/pgvector/lancedb)]
        FILES[(Object/File Store\nartifacts/backups)]
        VAULT[(Credential Vault\nOS keyring/encrypted store)]
    end

    subgraph AI[AI Providers]
        Local[Local: Ollama / llama.cpp]
        Cloud[Cloud: OpenAI-compatible APIs]
        STT[Speech-to-text]
        TTS[Text-to-speech]
    end

    Clients --> GW
    GW --> AUTH
    AUTH --> POL
    GW --> ORCH
    ORCH --> MEM
    ORCH --> TOOLS
    ORCH --> PROV
    ORCH --> EVT
    SCHED --> ORCH
    EVT --> ORCH
    TOOLS --> POL
    TOOLS --> OBS
    ORCH --> OBS
    AUTH --> DEV
    MEM --> SQL
    MEM --> VEC
    TOOLS --> FILES
    AUTH --> VAULT
    PROV --> Local
    PROV --> Cloud
    PROV --> STT
    PROV --> TTS
```

## 3. Proposed Module Layout

Evolve from flat files to packages while preserving entry points.

```text
jarvis/
  app.py                    # compatibility bootstrap; later thin entrypoint
  jarvis_core/
    __init__.py
    config.py               # typed settings (pydantic-settings)
    logging.py              # structured logging, request IDs
    api/
      routes_chat.py
      routes_memory.py
      routes_devices.py
      routes_tasks.py
      routes_admin.py
    auth/
      users.py
      sessions.py
      device_pairing.py
      permissions.py
    memory/
      working.py
      episodic.py
      semantic.py
      procedural.py
      profile.py
      retrieval.py
      summarizer.py
    agents/
      orchestrator.py
      planner.py
      task_runner.py
      policies.py
    scheduler/
      jobs.py
      dispatcher.py
    events/
      bus.py
      handlers.py
      sources.py
    tools/
      registry.py
      executor.py
      schemas.py
      builtin/
        notes.py
        reminders.py
        web.py
        desktop.py
        filesystem.py
    providers/
      manager.py
      openai_compat.py
      ollama.py
      stt.py
      tts.py
    devices/
      registry.py
      capabilities.py
    audit/
      logger.py
      models.py
    db/
      engine.py
      migrations/
      repositories/
  static/
  desktop_app.py
  tests/
```

**Migration strategy:** keep `app.py`, `db.py`, `tools.py`, `desktop.py` working initially; wrap/re-export into new packages; move logic incrementally with tests.

## 4. Subsystem Responsibilities

### 4.1 JARVIS Core / API Gateway
- FastAPI app factory, middleware, request IDs, auth dependencies.
- Versioned API (`/api/v1`), WebSocket/SSE for streaming and events.
- Compatibility layer for existing endpoints during migration.

### 4.2 Identity and Authentication
- **User identity:** local account first; optional OAuth/OIDC later.
- **Device identity:** device record bound to user; pairing flow (code/QR/local approval).
- **Sessions/tokens:** short-lived access token + refresh/session cookie; desktop app uses local secure session.
- **Local single-user mode:** supported for MVP migration, but modeled as a real user.

### 4.3 Permission Engine
- Capability-based policies per tool/action.
- Risk tiers: `safe`, `confirm`, `restricted`, `admin`.
- Policy inputs: user, device, tool, args, context, data sensitivity.
- Decision outputs: `allow`, `deny`, `require_confirmation`, `require_elevation`.
- LLM may request tools; Permission Engine authorizes execution.

### 4.4 Memory Engine
- **Working memory:** current conversation window + active task state; token-budgeted.
- **Episodic memory:** conversation/session summaries, important events, outcomes.
- **Semantic memory:** facts, preferences, entities, relationships; searchable.
- **Procedural memory:** reusable routines/playbooks ("when X, do Y"), user-approved.
- **User profile:** stable preferences, timezone, communication style, consent settings.
- **Retrieval:** hybrid keyword + vector + recency/importance scoring.
- **Lifecycle:** summarization, dedupe, update/supersede, retention, user deletion/export.

**Memory provenance (settled):** Every persistent memory record must support explainability. Minimum fields:

| Field | Purpose |
|---|---|
| `source_type` / `source_ref` | Origin: user message, tool result, file, integration, system inference |
| `created_at` | When record was created |
| `last_verified_at` | When fact was last confirmed/validated (nullable) |
| `confidence` | 0-1 or calibrated band |
| `status` | `confirmed`, `inferred`, `uncertain`, `superseded`, `retracted` |
| `supersedes_id` / `correction_history` | Provenance chain for updates/corrections |
| `retention_policy` / `deleted_at` | User-controlled retention and deletion/tombstone |
| `explanation` | Human-readable why-Jarvis-believes-this summary |

Design rule: Jarvis should be able to answer "why do you believe this?" by tracing a memory record to its source, confidence, and correction history.

### 4.5 Agent Orchestrator
- Handles reactive requests, scheduled jobs, and event-driven objectives.
- Produces plans as explicit step objects; executes through Tool Executor and Permission Engine.
- Supports pause/resume/cancel; persists task/objective state.
- Bounded loops: max steps, max tool calls, timeouts, budget limits.
- **M1-M4 boundary:** no fully autonomous planner yet. Establish objective/task data model, state machine, approval checkpoints, and execution history first; planner can be simple/rule-based or user-confirmed.

### 4.6 Scheduler
- Persistent job store; cron/time/interval triggers.
- Reminder firing, daily briefings, memory consolidation, health checks.
- Idempotent job execution; retry/backoff; dead-letter logging.
- **Distinct from objectives:** scheduled jobs are time/trigger-based executions. Objectives are long-running desired outcomes that may generate schedules, tasks, and approvals over time.

### 4.6a Persistent Objectives (Settled Model)

Objectives are first-class records, separate from scheduled jobs.

| Field | Purpose |
|---|---|
| `desired_outcome` | What success looks like |
| `status` / `progress` | e.g. active, paused, blocked, completed, cancelled; progress metrics |
| `current_plan` / `next_action` | Current plan snapshot and next actionable step |
| `context_refs` | Links to conversations, memory items, files, devices, events |
| `required_capabilities` | Tools/capabilities needed to proceed |
| `approval_requirements` | What needs user confirmation/elevation |
| `execution_history` | Step/action log with timestamps, outcomes, audit refs |
| `completion_criteria` | Measurable/explicit done conditions |
| `pause_resume_cancel` | User controls and system state transitions |

### 4.7 Event System
- Internal event bus for `message.received`, `reminder.due`, `device.paired`, `tool.executed`, `memory.updated`.
- Future sources: file watchers, calendar, email, webhooks, device notifications.
- Event handlers are policy-checked and auditable.

### 4.8 Tool Registry & Executor
- Tool metadata: name, schema, risk tier, capabilities, idempotency, timeout, audit level.
- Executor enforces schema validation, policy decision, confirmation, logging, and result redaction.
- Supports sync/async tools and sandboxed execution for risky operations.

### 4.9 AI Provider Manager
- Provider abstraction: `chat`, `embed`, `transcribe`, `speak`.
- Model routing by task type, latency, privacy, cost, hardware.
- Local-first default; cloud fallback/opt-in.
- Prompt templates versioned; tool-calling compatibility layer.

### 4.10 Device Manager
- Device registration/pairing, capabilities, last seen, trust level.
- Distinguishes user identity from device identity.
- Routes notifications/actions to capable devices.

### 4.11 Observability, Audit & Transparency
- Structured JSON logs with request/job/task IDs.
- Audit table for auth events, policy decisions, tool calls, memory mutations, agent actions.
- Metrics: latency, tool success/failure, model token/cost, job outcomes.

**User-facing transparency (settled):** Provide an activity/decision history that users can inspect in UI/API.

| View | Contents |
|---|---|
| Activity timeline | Actions performed, timestamps, device, outcome |
| Decision log | Why action was taken/suggested, policy decision, model/tool rationale summary |
| Memory provenance | Why Jarvis believes a fact; source/confidence/correction history |
| Permissions used | Capability, scope, standing rule or one-time approval |
| Pending approvals | Confirm/elevation requests with risk/context |
| Active objectives | Status, progress, next action, blockers, history, pause/resume/cancel |

Transparency data is derived from audit events, objective state, memory provenance, and policy decisions; sensitive fields are redacted by policy.

## 5. Data Architecture (Target)

```mermaid
erDiagram
    users ||--o{ devices : owns
    users ||--o{ sessions : has
    users ||--o{ conversations : has
    conversations ||--o{ messages : contains
    users ||--o{ notes : owns
    users ||--o{ reminders : owns
    users ||--o{ objectives : owns
    objectives ||--o{ objective_steps : contains
    users ||--o{ memory_items : owns
    memory_items ||--o{ memory_items : supersedes
    users ||--o{ audit_events : generates
    users ||--o{ standing_permissions : grants
    users ||--o{ tool_approvals : grants

    users {
      uuid id
      string email_or_local_name
      string status
      datetime created_at
    }
    devices {
      uuid id
      uuid user_id
      string name
      string kind
      string trust_level
      json capabilities
      datetime last_seen
    }
    memory_items {
      uuid id
      uuid user_id
      string type
      string content
      string source_type
      string source_ref
      float confidence
      string status
      datetime created_at
      datetime last_verified_at
      uuid supersedes_id
      json correction_history
      json retention_policy
      datetime deleted_at
    }
    objectives {
      uuid id
      uuid user_id
      string desired_outcome
      string status
      json progress
      json current_plan
      string next_action
      json context_refs
      json required_capabilities
      json approval_requirements
      json completion_criteria
      datetime created_at
      datetime updated_at
    }
    standing_permissions {
      uuid id
      uuid user_id
      uuid device_id
      string tool_or_capability
      json scope
      string decision
      string created_by
      datetime created_at
      datetime revoked_at
    }
    audit_events {
      uuid id
      uuid user_id
      uuid device_id
      string event_type
      string actor
      json payload
      datetime created_at
    }
```

**Storage choice:** start with SQLite + WAL + migrations. Add `sqlite-vec` or local vector index file when semantic memory is implemented. Migrate to Postgres/pgvector only when multi-user/concurrent remote deployment requires it.

## 6. AI Infrastructure (Target)

| Capability | Default local | Fallback/optional | Notes |
|---|---|---|---|
| Chat/reasoning | Ollama `llama3.2:3b` / `qwen2.5:3b-instruct` | OpenAI-compatible cloud | 3B for speed; 7B Q4 possible but tight on 8GB VRAM |
| Embeddings | local embedding model via Ollama/llama.cpp | cloud embeddings | needed for semantic memory |
| STT | whisper.cpp/faster-whisper small | cloud STT | push-to-talk first |
| TTS | Piper/Windows SAPI | cloud TTS | local low-latency |
| Routing | rule+policy based | — | privacy-sensitive/local-only tasks stay local |

**AMD RX 6600 / Windows reality:** no blanket ROCm assumption. Prefer Ollama Windows support where available, or llama.cpp Vulkan backend. Benchmark on target machine before committing to larger models.

## 7. Cross-Device Presence Model

- **Central core:** local-first server on primary machine; later optionally hosted.
- **Clients:** web UI, desktop tray app, mobile later.
- **Sync:** REST for CRUD, WebSocket/SSE for realtime events/notifications.
- **Consistency:** user profile/memory/tasks are canonical in core DB; devices cache minimally.
- **Device capabilities:** desktop can run local tools; mobile can send notifications/location (future, permissioned).

## 8. Key Technical Decisions

| Decision | Recommendation | Rationale |
|---|---|---|
| Service shape | Modular monolith | Small team, local-first, avoid ops overhead |
| DB now | SQLite + WAL + migrations | Simple, local, sufficient early |
| DB later | Postgres when multi-user/remote concurrency demands | Clear upgrade path |
| Vector store | sqlite-vec or LanceDB local | Avoid extra infra early |
| Scheduler | APScheduler or custom asyncio scheduler with DB persistence | Persistent jobs/reminders |
| Auth | Local user + session + device pairing | Required before exposure |
| Policy | Capability-based, server-side | LLM cannot be sole authority |
| Provider | OpenAI-compatible abstraction | Supports Ollama and cloud |
| UI | Keep web UI; evolve to componentized frontend later | Fast iteration |
| Desktop | Keep pywebview/EXE; add tray/hotkey/agent capabilities | Reuse existing path |