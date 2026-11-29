# Project JARVIS — Development Roadmap

**Date:** 2026-11-29  
**Status:** Master roadmap (planning). Supersedes prior draft framing where conflicting; prior audit docs remain useful background.  
**Rule:** No milestone is complete unless verified end-to-end. Prefer working vertical slices.

## Milestone Overview

| Milestone | Goal | Depends on | Priority |
|---|---|---|---|
| M1 CARLA Foundation | Usable, consistent local assistant | Current MVP | **Now / highest** |
| M2 Central Host | Persistent host runtime on Windows | M1 stability, auth design | **Next major** |
| M3 Electron Desktop | Distributable Windows desktop app | M2 lifecycle boundaries | High |
| M4 Multi-Device & Tailscale | Same CARLA anywhere, private network | M2 + auth + device trust | High |
| M5 Memory & Continuity | Explainable long-term context | M1-M2 data model | Medium |
| M6 Tooling & Computer Interaction | Meaningful, policy-controlled actions | M1 permission engine | Medium |
| M7 Objectives & Initiative | Useful work over time | M2 scheduler + M6 permissions | Medium/Late |
| M8 Ambient Presence | Accessible throughout digital environment | M3-M7 | Late |

## M1 — CARLA Foundation

**Goal:** A usable, consistent personal assistant on the host.

### Scope
- Preserve working chat/notes/reminders/devices/memories/tools.
- Stabilise provider config/status/errors and generation settings (P0 baseline already implemented in working tree; verify and harden).
- Keep CARLA identity separate from provider/model.
- Maintain persona/interaction mechanics in active prompt.
- Add/maintain tests and synthetic conversation evals.

### Acceptance criteria
- Local mode works without API key; LLM mode works with configured OpenAI-compatible provider.
- `/api/health` accurately reports mode/provider/generation.
- No raw provider secrets/errors exposed to UI.
- Existing tool flows and memory CRUD work.
- Tests pass; manual smoke confirms core flows.

### Definition of done
Automated tests green, smoke test green, manual local check recorded, docs updated, no regression in v0.1 features.

## M2 — Central Host

**Goal:** One persistent CARLA installation on main Windows PC.

### Scope
- Backend runs independently of desktop UI (`host.py`/service entrypoint).
- Configurable bind: localhost default; explicit private LAN/Tailscale opt-in.
- Single-instance guard, PID/lock/status.
- Graceful startup/shutdown, DB init/migrations, recovery.
- `/api/health` + `/api/ready`.
- Scheduler/reminders independent of browser/UI.
- Windows startup via Task Scheduler (preferred no-admin) with restart-on-failure, logs, start/stop/restart/status commands.
- **Mandatory before remote bind:** authentication, server-bound sessions, device trust model, CSRF strategy as needed, audit logging basics.

### Dependencies
M1; security model decisions; Windows Task Scheduler/logging design.

### Acceptance criteria
1. CARLA starts automatically with Windows (verified).
2. Backend runs with no desktop UI open.
3. Host restart restores service; persisted data intact.
4. Unauthenticated remote access rejected.
5. No public exposure; bind/config documented.
6. Scheduled task fires while no browser connected (verified).

### Definition of done
End-to-end host lifecycle verified on Windows; logs/status commands work; remote auth enforced; docs for host management/LAN/firewall/Tailscale compatibility.

## M3 — Electron Desktop

**Goal:** Distributable Windows application.

### Scope
- Electron shell wrapping/reusing existing UI.
- Host and Client installation roles.
- Tray integration, open/hide/quit behavior preserving backend.
- Host status/config UI; backend management via controlled local interface.
- Windows installer, versioned GitHub Releases, checksums, update strategy.
- DB backup/migration compatibility; no silent destructive updates.

### Dependencies
M2 stable host lifecycle and APIs.

### Acceptance criteria
- Installer installs Host or Client role.
- Host role starts/manages backend; UI close does not kill backend.
- Client role connects to configured host after auth/pairing.
- Release artifact installable and versioned.

### Definition of done
Signed/hashed release artifacts, install/upgrade/rollback instructions tested, update preserves user data.

## M4 — Multi-Device & Tailscale

**Goal:** Access same CARLA from anywhere privately.

### Scope
- Authenticated client access over LAN/Tailscale.
- Device pairing, management, revocation.
- Shared conversations/memory/config from host DB.
- Responsive PWA/mobile access.
- Tailscale onboarding docs/flow; explicit user authorisation.
- Reconnection/offline/unavailable states.

### Dependencies
M2 auth/sessions/audit; M3 client role or PWA; Tailscale network.

### Acceptance criteria
- Second device connects over LAN/Tailscale (real end-to-end).
- Both devices see same conversations and memory.
- Closing one client does not stop CARLA.
- Revoked device/session denied immediately.
- No public port forwarding; host not publicly exposed.

### Definition of done
Verified from another physical/VM device; screenshots/logs/checklist captured; firewall/Tailscale docs complete.

## M5 — Memory & Continuity

**Goal:** Useful long-term context.

### Scope
- Memory extraction/retrieval with provenance, confidence, status.
- Correction/supersession; explainability.
- Context-aware retrieval and conversation summarisation.
- Memory management UI and retention/deletion controls.

### Dependencies
M1/M2 schema maturity; M4 identity consistency.

### Acceptance criteria
- User can inspect why memory exists and delete/correct it.
- Retrieval improves continuity without silent incorrect facts.
- Retention/deletion enforced.

## M6 — Tooling & Computer Interaction

**Goal:** Meaningful digital-environment interaction.

### Scope
- Expand tool registry with risk metadata.
- Permission Engine: allow/allow_with_constraints/require_confirmation/require_elevation/deny.
- Standing permissions, scoped/revocable/audited.
- App/file/desktop/service integrations; confirmation workflows; action history.

### Dependencies
M2 auth/audit; M1 tool baseline.

### Acceptance criteria
- Every tool call policy-evaluated and audited.
- LLM cannot grant permissions/bypass policy.
- High-risk/external actions require appropriate confirmation/elevation.

## M7 — Objectives & Initiative

**Goal:** Useful work over time.

### Scope
- Objective model separate from scheduled jobs.
- Progress tracking, checkpoints, approval gates, pause/resume/cancel.
- Event-driven triggers; activity dashboard.
- No fully autonomous unrestricted planner.

### Dependencies
M2 scheduler/runtime; M5 memory; M6 permissions.

### Acceptance criteria
- Objectives persist across restarts; state inspectable.
- Approval checkpoints enforced; user can pause/cancel.

## M8 — Ambient Presence

**Goal:** Accessible throughout digital environment.

### Scope
Widgets, notifications, global shortcuts, context-aware presence, mobile push/background notifications, optional voice, additional interfaces. Always controlled, never noisy by default.

### Dependencies
M3-M7 maturity.

## Cross-Cutting Definition of Done

- Working vertical slice demonstrated.
- Tests added/updated; results reported.
- Security/auth implications reviewed.
- Docs updated.
- No silent data loss; migration/backup considered.
- No claim of completion without verification.
