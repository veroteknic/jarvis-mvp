# Project JARVIS — Master Architecture

**Date:** 2026-11-29  
**Status:** Target architecture proposal grounded in current repo. Planning only.  
**Decision stance:** Modular monolith first; central host; Electron desktop; PWA/mobile web; FastAPI backend; Tailscale private networking; app-level auth mandatory.

## 1. Current Baseline (Observed)

| Area | Current implementation | Evidence |
|---|---|---|
| Backend | Single FastAPI app in `app.py`, lifespan-less startup event, routes for health/chat/notes/reminders/conversations/memories | `app.py` |
| Persistence | SQLite (`data/jarvis.db`), tables for messages/notes/reminders/devices/conversations/memories; simple migrations via `_ensure_column` | `db.py` |
| Identity | Client-supplied `device_id`; no users/sessions/auth | `app.py`, `static/index.html` |
| AI | OpenAI-compatible client; local fallback rule mode; provider status/timeout/gen settings added in P0 | `app.py`, `.env.example` |
| Tools | Tool specs + dispatch; desktop tools with allowed-root checks and basic permission checks | `tools.py`, `desktop.py` |
| UI | Single static HTML page served by FastAPI | `static/index.html` |
| Desktop | `desktop_app.py` starts uvicorn in thread + pywebview/browser; binds localhost | `desktop_app.py` |
| Distribution | PyInstaller GitHub Actions workflow for Windows EXE | `.github/workflows/release-exe.yml` |
| Tests | pytest suite for v0.1 + P0 + synthetic conversation eval | `tests/*`, pytest run: 30 passed |

## 2. Target System Shape

```mermaid
flowchart TB
    subgraph Clients[Client Interfaces]
        HostUI[Electron Host UI]
        ClientUI[Electron Client UI]
        PWA[Responsive PWA / Mobile Browser]
    end

    subgraph Host[Central CARLA Host - Windows PC]
        API[FastAPI API + Auth + Realtime]
        ORCH[Conversation/Task Orchestrator]
        PERSONA[CARLA Identity/Persona/Context]
        MEM[Memory Engine]
        TOOLS[Tool Registry + Permission Engine + Executor]
        SCHED[Scheduler + Objective Runner]
        PROV[AI Provider Manager]
        OBS[Audit/Logs/Activity]
        DB[(SQLite system of record)]
        FILES[Local files/artifacts/backups]
    end

    subgraph External[External/Optional]
        LocalLLM[Local OpenAI-compatible model\nOllama/llama.cpp]
        CloudLLM[Cloud OpenAI-compatible provider]
        TS[Tailscale private network]
    end

    HostUI <-->|localhost/auth| API
    ClientUI <-->|LAN/Tailscale HTTPS/auth| API
    PWA <-->|LAN/Tailscale HTTPS/auth| API
    API --> ORCH --> PERSONA
    ORCH --> MEM --> DB
    ORCH --> TOOLS --> OBS
    TOOLS --> FILES
    ORCH --> PROV --> LocalLLM
    PROV --> CloudLLM
    SCHED --> ORCH
    SCHED --> DB
    API --> OBS --> DB
    TS -. private network .- ClientUI
    TS -. private network .- PWA
```

## 3. Central Host

The primary Windows PC is the initial source of truth. It owns:

- Backend process and API.
- SQLite database, backups, migrations.
- AI provider configuration and keys.
- Tool execution and OS/app integrations.
- Scheduler, reminders, background jobs, objectives.
- Device/session management and audit logs.

### Host runtime requirements
- **Independent lifecycle:** backend runs as a Windows service-like background process (Task Scheduler/startup mechanism preferred for no-admin MVP) separate from Electron UI.
- **Configurable bind:** default `127.0.0.1`; explicit opt-in to private LAN/Tailscale interface. Never default to public exposure.
- **Single instance:** PID/lock + port guard; clear already-running status.
- **Startup recovery:** DB init/migrations on startup; incomplete jobs marked recoverable; no silent data loss.
- **Health/readiness:** `/api/health` (liveness/basic status) and `/api/ready` (DB/auth/provider/scheduler checks).
- **Graceful shutdown:** stop accepting new work, flush logs/audit, checkpoint scheduler.

## 4. Electron Desktop

### Role split
- **Host installation:** Electron UI + bundled/managed backend + local DB + host config.
- **Client installation:** Electron UI only + pairing/login to host; no authoritative DB/backend.

### Lifecycle
Electron UI must not own backend lifetime. Tray close hides window; explicit "Quit UI" leaves host running; host management commands control backend.

### Responsibilities
Chat, system tray, notifications, host status, provider config, device/memory/permission/objective management, settings, updates. Reuse existing static UI initially by embedding it or migrating incrementally; avoid unnecessary rewrite.

## 5. Mobile / PWA / Browser Clients

Responsive PWA/browser is the initial mobile path. It uses the same authenticated API and realtime channel. No Electron on mobile. PWA should handle reconnect/offline state, read-only cached view only if explicitly implemented; authoritative state remains host DB.

## 6. FastAPI Backend Boundaries

Keep FastAPI, evolve into modular monolith packages over time:

| Boundary | Responsibility | Current seed |
|---|---|---|
| `api/auth` | users, sessions, device pairing, CSRF/auth middleware | missing |
| `conversation` | chat endpoint, prompt assembly, history/context budgeting | `app.py` |
| `persona` | CARLA identity, style, interaction mechanics | `persona.md`, `app.py` |
| `memory` | explicit memories, retrieval, provenance, retention | `db.py`, `app.py` |
| `providers` | OpenAI-compatible adapters, routing, health, fallback | `app.py` |
| `tools` | schemas, permission checks, executor, audit | `tools.py`, `desktop.py` |
| `scheduler` | reminders, jobs, objective ticks | missing |
| `devices` | registered devices, trust, capabilities, revocation | partial in `db.py` |
| `audit` | append-only activity/decision logs | missing |
| `persistence` | migrations, repos, backups | `db.py` |

## 7. AI Provider Layer

- **Provider abstraction:** OpenAI-compatible chat now; add embeddings/STT/TTS later behind interfaces.
- **Hybrid routing:** local for privacy-sensitive/routine tasks where feasible; cloud for heavier tasks with explicit policy.
- **Transparency:** record provider/model used per response/action; never silently send private content externally.
- **Hardware realism:** RX 6600 8GB/Windows means small quantized local models; benchmark before defaulting. CPU fallback and cloud opt-in required.
- **Identity isolation:** model/provider never injected into persona as identity.

## 8. Security Boundaries & Trust Model

```mermaid
flowchart LR
    Client[Remote Client] -->|HTTPS + session + CSRF| API[FastAPI Auth]
    API --> PE[Permission Engine]
    LLM[LLM Provider\nuntrusted output] --> PE
    PE -->|allow/confirm/deny| Tools[Host Tool Executor]
    Tools --> OS[Windows/Files/Apps]
    Tools --> Audit[Audit Log]
```

### Mandatory controls before remote exposure
- Real user authentication (local account bootstrap) and server-side sessions.
- Device pairing/binding; do not trust client-supplied device IDs for authorization.
- CSRF protection for cookie-auth web clients; token/bearer strategy for trusted clients as designed.
- Permission Engine as server-side authority; LLM cannot grant permissions.
- Audit log for auth, policy decisions, tool execution, memory/config/objective changes.
- Host firewall rules limiting LAN/Tailscale access; no public bind by default.
- Secrets/keys/DB/provider config never exposed to clients.

## 9. Tailscale Networking

Tailscale is the preferred private networking layer, not app auth.

- Host joins tailnet; CARLA binds to localhost and/or tailnet interface as explicitly configured.
- Clients connect via tailnet IP/MagicDNS to authenticated CARLA endpoint.
- No router port forwarding, no public internet exposure.
- Tailscale setup is explicit and user-authorised; investigate packaging/licensing before bundling installer automation.
- App-level pairing/auth/permissions still required on tailnet.

## 10. Data Ownership & Persistence

- **Authoritative DB:** host-only SQLite initially (WAL, migrations, backups).
- **No client DB authority:** clients may cache UI state only; no independent CARLA state.
- **Memory provenance:** every persistent memory record needs source, timestamps, confidence/status, supersession/correction, retention/deletion, explainability.
- **Backups/migrations:** pre-migration backup, versioned migrations, restore path. Updates must not silently destroy user data.

## 11. Key Architectural Decisions (Summary)

- **Keep:** FastAPI, SQLite, static UI seed, tool registry pattern, local/cloud OpenAI-compatible config, pywebview/Electron-compatible direction.
- **Add next:** host runtime/auth/session/device trust/audit/scheduler separation.
- **Defer:** microservices, full autonomous planner, broad plugin ecosystem, mobile native app, complex vector DB until needed.
- **Decision needed:** exact Windows background mechanism (Task Scheduler vs service wrapper), auth/session model details, Electron packaging/update stack, Tailscale integration/distribution mode.
