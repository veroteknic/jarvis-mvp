# Desktop Capability Architecture

**Status:** Draft design (pre-implementation)  
**Scope:** Windows desktop operations - files, windows, applications, workflows  
**Goal:** Move CARLA from ad hoc Python desktop tools to a secure, auditable, plan-driven capability system without a broad rewrite.

## 1. Purpose

CARLA needs reliable day-to-day PC control for practical workflows, not just isolated commands. The first target workflow is:

- understand desktop state (apps, windows, files, basic system context),
- manage applications (launch, open, switch/focus, minimize/maximize, close),
- manage files (find, inspect, create, copy, move, rename, safely delete),
- complete multi-step workflows (e.g. “organize my Downloads folder”, “find project and open it in VS Code”),
- make actions recoverable (preview, approval, audit, undo where safe).

This document defines the architecture to do that safely through the **actual installed CARLA desktop app**.

## 2. Design Principles

1. **No rewrite.** Existing working operations migrate behind the broker incrementally. Existing API/UI behavior is preserved where possible.
2. **Separation of responsibilities.**
   - **Python/CARLA**: understands intent, gathers context, builds plans, asks for approval, reports outcomes.
   - **Rust/Tauri capability broker**: validates requests, enforces policy, executes capabilities, emits audit metadata.
   - **UI**: shows plans/previews, approvals, progress, audit history, and undo/recovery options.
3. **Typed capabilities, not shell.** No arbitrary shell execution. Every operation is a named capability with a typed schema and policy.
4. **Permission at execution boundary.** Model prompts are not security. The broker enforces permissions on every execution.
5. **Approval binds to exact intent.** Approvals are tied to a specific plan/capability request, not a vague permission grant.
6. **Recoverability over speed.** Mutating actions produce previews/audit/undo metadata. If undo is unsafe, CARLA explains why.
7. **Local-first.** User data, plans, audit, and undo journals remain local by default (`%LOCALAPPDATA%\CARLA` in packaged mode).

## 3. Current State (Baseline)

| Layer | Current behavior | Limitation |
|---|---|---|
| `desktop.py` | Implements most desktop tools in Python; PowerShell for some Windows operations; path allowlist checks; Recycle Bin delete | Execution/policy mixed in tool implementations; no plan/undo model; limited Windows path hardening |
| `tools.py` | Tool schemas, server-side permission checks, confirmation gate for some actions, action audit logging | Confirmation is arg-based (`confirmed=true`), not bound to exact plan/token/expiry |
| `desktop_agent_rs` | Rust named-pipe agent for `ping`, `launch_app`, `open_url`, `open_path` | Narrow scope; no policy broker contract; no auth/capability versioning; no audit/plan model |
| `desktop_agent_client.py` | Python pipe client, fallback to Python | Simple request/response; no local client auth, no cancellation contract |
| `db.py` / `app.py` | `action_audit`, `pending_actions`, confirm endpoints/UI | Pending actions are not cryptographically bound to immutable plan hash; no undo journal |
| UI | Shows pending actions, basic confirm flow | No bulk preview/diff, no workflow progress, no undo UI |

This baseline is usable but not sufficient for reliable workflow-level PC control.

## 4. Target Architecture

```text
+---------------------+        +---------------------------+        +------------------------------+
|   CARLA UI          |<------>|      FastAPI / Python     |<------>|   Rust/Tauri Capability      |
| - chat              |        | - intent/context          |        |   Broker                     |
| - plan preview      |        | - plan construction       |        | - schema validation          |
| - approval          |        | - approval requests       |        | - policy decision enforcement|
| - progress/audit    |        | - workflow orchestration  |        | - path/resource validation   |
| - undo              |        | - existing API surface    |        | - execution adapters         |
+---------------------+        +---------------------------+        | - audit metadata             |
                                             |                        | - undo journal entries       |
                                             | typed IPC              +------------------------------+
                                             v                                      |
                                 +---------------------------+                      v
                                 | Broker client (Python)    |              Windows / FS / Shell APIs
                                 | - request envelope        |              (no arbitrary shell)
                                 | - local auth              |
                                 | - timeout/cancel          |
                                 +---------------------------+
```

### 4.1 Responsibility boundaries

#### Python/CARLA (Intent + Planning)
- Interprets user intent.
- Reads desktop/file context via read-only capabilities.
- Builds a **typed plan** with preview and risk metadata.
- Requests approval when policy requires it.
- Orchestrates multi-step workflows and handles conversational reporting.
- Does **not** directly perform privileged OS actions once migrated; it requests broker capabilities.

#### Rust/Tauri Capability Broker (Execution Boundary)
- Accepts only known capability requests.
- Validates schema, version, auth, session/user/device context, and policy.
- Performs execution-time path/resource validation.
- Executes capability via narrow adapters (filesystem, window/app, process, clipboard, etc.).
- Emits structured result + audit metadata.
- Writes/returns undo journal data for recoverable mutating operations.

#### UI (Visibility + Control)
- Displays plan preview before execution.
- Shows exactly what will change (files moved, windows closed, app launched).
- Collects explicit approval for sensitive/destructive plans.
- Shows progress, per-step results, and audit history.
- Offers undo only when undo is safe/available.

## 5. Capability Model

Capabilities are typed, named operations. They are *not* raw commands.

### 5.1 Capability categories

| Category | Examples | Default policy |
|---|---|---|
| `desktop.read` | `desktop.snapshot`, `window.list`, `process.list`, `fs.list`, `fs.inspect`, `fs.search`, `clipboard.read`, `system.info` | Auto-allow in normal local mode; audit optional/sampled per capability |
| `desktop.app` | `app.launch`, `app.open_target`, `window.focus`, `window.set_state` | Usually auto-allow if target is allowlisted/resolved; confirm for risky targets |
| `desktop.file.mutate` | `fs.mkdir`, `fs.copy`, `fs.move`, `fs.rename`, `fs.write_text`, `fs.delete_recycle` | Confirm depending on scope/risk; bulk always preview+confirm |
| `desktop.destructive` | `process.kill`, bulk delete/recycle, overwrite sensitive files | Explicit confirmation bound to exact plan |
| `desktop.workflow` | `plan.preview`, `plan.execute`, `plan.cancel`, `plan.undo` | Plan preview read-only; execute/undo policy-driven |

### 5.2 Capability request schema

All broker requests use a versioned envelope:

```json
{
  "v": 1,
  "request_id": "req_01J...",
  "ts": "2026-11-29T12:00:00Z",
  "client": {
    "kind": "python-backend",
    "pid": 1234,
    "session_id": "ses_...",
    "device_id": "web-default",
    "user_id": 1
  },
  "auth": {
    "mode": "local_pipe",
    "token": "<ephemeral-local-token>"
  },
  "capability": "fs.move",
  "args": {
    "src": "C:\\Users\\johnn\\Downloads\\report.pdf",
    "dst": "C:\\Users\\johnn\\Downloads\\Documents\\report.pdf"
  },
  "context": {
    "conversation_id": 42,
    "plan_id": "plan_01J...",
    "step_id": "step_003",
    "approval_token": "apr_..."
  },
  "constraints": {
    "timeout_ms": 15000,
    "dry_run": false,
    "allow_undo": true
  }
}
```

### 5.3 Capability result schema

```json
{
  "v": 1,
  "request_id": "req_01J...",
  "ok": true,
  "capability": "fs.move",
  "status": "ok",
  "result": {
    "src": "C:\\Users\\johnn\\Downloads\\report.pdf",
    "dst": "C:\\Users\\johnn\\Downloads\\Documents\\report.pdf",
    "moved": true
  },
  "warnings": [],
  "error": null,
  "audit": {
    "ts": "2026-11-29T12:00:01Z",
    "duration_ms": 31,
    "policy_decision": "allow_with_approval",
    "approval_id": "apr_...",
    "risk": "medium",
    "executor": "rust-broker",
    "target_fingerprint": "sha256:..."
  },
  "undo": {
    "available": true,
    "undo_id": "undo_01J...",
    "expires_at": "2026-12-06T12:00:01Z"
  }
}
```

Error result example:

```json
{
  "v": 1,
  "request_id": "req_01J...",
  "ok": false,
  "capability": "fs.move",
  "status": "denied",
  "error": {
    "code": "APPROVAL_INVALID",
    "message": "Approval token does not match plan hash.",
    "details": {"plan_id": "plan_01J..."}
  },
  "audit": {
    "policy_decision": "deny",
    "risk": "medium"
  }
}
```

### 5.4 Capability versioning

- `v` in envelope is protocol version.
- Each capability has `capability_version` in broker registry (implicit v1 initially).
- Broker returns `UNSUPPORTED_CAPABILITY` or `UNSUPPORTED_VERSION` for unknown/old requests.
- Additive arg changes are backward-compatible; breaking changes require new capability version or new capability name.
- Python client should negotiate via `broker.info` on startup.

## 6. Permission Model

### 6.1 Policy tiers

| Tier | Examples | UI/approval behavior |
|---|---|---|
| **Read-only / low risk** | list windows, inspect folder, search files, system info | Auto-execute; audit as needed |
| **Ordinary reversible** | create folder, copy within allowed roots, focus window | Auto-execute or light notification; audited |
| **Sensitive / contextual** | move/rename many files, close app, write/overwrite text file, clipboard read in sensitive context | Preview/confirmation depending on context |
| **Destructive / externally consequential** | delete/recycle, kill process, bulk organize, future browser submit/send | Explicit approval bound to exact plan/token |

### 6.2 Policy inputs

Broker evaluates:
- capability name + args
- normalized/canonical target paths/resources
- user/session/device identity
- risk classification
- approval token validity (if required)
- environment constraints (allowed roots, app allowlist, protected paths)
- runtime state (path exists, target changed, reparse point detected)

### 6.3 Approval bound to exact plan

When approval is required, approval is **not** “organize Downloads allowed”. It is an approval for a specific immutable plan.

Approval record:

```json
{
  "approval_id": "apr_01J...",
  "plan_id": "plan_01J...",
  "plan_hash": "sha256:...",
  "user_id": 1,
  "device_id": "web-default",
  "conversation_id": 42,
  "requested_at": "2026-11-29T12:00:00Z",
  "expires_at": "2026-11-29T12:10:00Z",
  "status": "approved",
  "scope": {
    "capabilities": ["fs.move", "fs.mkdir"],
    "targets": ["C:\\Users\\johnn\\Downloads\\..."],
    "max_steps": 24
  },
  "execution_token": "tok_...one-time...",
  "used_at": null
}
```

Rules:
- **Plan hash binds content/args.** Hash covers plan version, steps, normalized args, risk, targets, and policy-relevant metadata.
- **Bound to user/session/device.** Token cannot be reused by another session/device/user.
- **Expiry required.** Short TTL (e.g. 5-10 min) for mutating plans.
- **One-time execution token.** Token is consumed on first accepted execution attempt (or first step batch, depending on plan mode). Reuse => `APPROVAL_ALREADY_USED`.
- **Plan change invalidates approval.** Any step/arg/target/risk change produces new plan hash => old approval invalid.
- **Execution-time revalidation.** Even with valid approval, broker rechecks targets/policy before each mutating step.

## 7. Plan Format

The plan is the unit for workflow execution and approval.

```json
{
  "v": 1,
  "plan_id": "plan_01J...",
  "created_at": "2026-11-29T12:00:00Z",
  "created_by": {"user_id": 1, "device_id": "web-default", "conversation_id": 42},
  "intent": "Organize Downloads folder by file type",
  "summary": "Create 4 folders and move 23 files in Downloads.",
  "risk": "medium",
  "requires_approval": true,
  "approval_id": null,
  "plan_hash": "sha256:...",
  "preflight": {
    "root": "C:\\Users\\johnn\\Downloads",
    "matched_files": 23,
    "conflicts": [],
    "skipped": [],
    "estimated_steps": 27
  },
  "steps": [
    {
      "step_id": "step_001",
      "capability": "fs.mkdir",
      "args": {"path": "C:\\Users\\johnn\\Downloads\\Images"},
      "risk": "low",
      "requires_approval": false,
      "undo_strategy": "rmdir_if_empty",
      "preconditions": [{"type": "path_parent_allowed", "path": "C:\\Users\\johnn\\Downloads\\Images"}],
      "postconditions": [{"type": "path_exists", "path": "C:\\Users\\johnn\\Downloads\\Images"}]
    },
    {
      "step_id": "step_002",
      "capability": "fs.move",
      "args": {
        "src": "C:\\Users\\johnn\\Downloads\\photo.png",
        "dst": "C:\\Users\\johnn\\Downloads\\Images\\photo.png"
      },
      "risk": "medium",
      "requires_approval": true,
      "undo_strategy": "move_back_if_unchanged",
      "preconditions": [
        {"type": "path_exists", "path": "C:\\Users\\johnn\\Downloads\\photo.png"},
        {"type": "path_not_exists", "path": "C:\\Users\\johnn\\Downloads\\Images\\photo.png"}
      ]
    }
  ],
  "rollback_policy": {
    "mode": "best_effort",
    "stop_on_error": true,
    "offer_undo": true
  }
}
```

### 7.1 Plan lifecycle

`draft -> previewed -> approval_required? -> approved -> executing -> completed|partial_failure|failed|cancelled`

- **Previewed**: read-only preflight done; no mutating steps executed.
- **Approved**: approval record bound to `plan_hash`.
- **Executing**: broker executes step-by-step; each step emits audit.
- **Partial failure**: some steps succeeded; report includes completed/failed/skipped and undo availability.

### 7.2 Plan hash

`plan_hash = sha256(canonical_json({v, intent, created_by.user_id/device_id, steps_normalized, policy_relevant_preflight, risk, rollback_policy}))`

Canonicalization rules must be deterministic (sorted keys, normalized paths, normalized whitespace for text args where relevant, explicit defaults).

## 8. Windows Path Safety

Path checks must be correct on Windows, not just string-prefix checks.

### 8.1 Rules

1. **Canonicalize with Windows-aware logic.** Resolve path, normalize case/separators, handle drive roots and UNC paths explicitly.
2. **Enforce allowed roots at execution time.** Do not rely on preflight validation alone.
3. **No unsafe reparse points in mutating scope.** For mutating file ops, reject symlinks/junctions/reparse points inside the target path or parent traversal unless explicitly allowed by policy. At minimum, reject and report; later we can add opt-in advanced policy.
4. **TOCTOU mitigation.** Validate immediately before operation; where possible, use handles/open options that reduce race windows. After operation, record observed metadata fingerprint.
5. **Protected/sensitive paths.** Deny or require explicit high-risk approval for system dirs, Windows dirs, Program Files, app install dir, CARLA data dir internals, and credential stores. Default allow roots remain user-home/project/data as configured.
6. **No path traversal through user text.** Broker never passes raw user path to shell. All operations use typed APIs.
7. **Conflict handling.** Never silently overwrite. `dst exists` => conflict; plan must include resolution (skip/rename/ask).

### 8.2 Path validation result

Broker path validation returns:

```json
{
  "input": "C:\\Users\\johnn\\Downloads\\..\\Downloads\\file.txt",
  "canonical": "C:\\Users\\johnn\\Downloads\\file.txt",
  "root": "C:\\Users\\johnn",
  "allowed": true,
  "reparse_point": false,
  "exists": true,
  "kind": "file"
}
```

If validation fails: `PATH_DENIED`, `PATH_NOT_FOUND`, `PATH_REPARSE_UNSAFE`, `PATH_CONFLICT`, or `PATH_INVALID`.

## 9. Undo Journal

Undo is best-effort and resource-aware. CARLA must never claim undo if it cannot do it safely.

### 9.1 Journal entry schema

```json
{
  "undo_id": "undo_01J...",
  "plan_id": "plan_01J...",
  "step_id": "step_002",
  "capability": "fs.move",
  "created_at": "2026-11-29T12:00:01Z",
  "expires_at": "2026-12-06T12:00:01Z",
  "status": "available",
  "forward": {
    "src": "C:\\Users\\johnn\\Downloads\\photo.png",
    "dst": "C:\\Users\\johnn\\Downloads\\Images\\photo.png"
  },
  "inverse": {
    "capability": "fs.move",
    "args": {
      "src": "C:\\Users\\johnn\\Downloads\\Images\\photo.png",
      "dst": "C:\\Users\\johnn\\Downloads\\photo.png"
    }
  },
  "preconditions": [
    {"type": "path_exists", "path": "C:\\Users\\johnn\\Downloads\\Images\\photo.png"},
    {"type": "path_not_exists", "path": "C:\\Users\\johnn\\Downloads\\photo.png"},
    {"type": "fingerprint_matches", "path": "C:\\Users\\johnn\\Downloads\\Images\\photo.png", "fingerprint": "sha256:..."}
  ],
  "resource_checks": {
    "same_volume": true,
    "reparse_point": false
  }
}
```

### 9.2 Resource-aware undo rules

- **Move/rename undo**: verify destination file exists, original path is free, fingerprint/hash/size+mtime (or stronger handle-based check where available) matches expected value. If changed/replaced/missing, mark undo unavailable and explain.
- **Copy undo**: can remove copied artifact only if it still matches the created fingerprint and user confirms if risky. Never delete a different file that happens to occupy the path.
- **Mkdir undo**: only remove if directory is empty (or contains only broker-created empty markers, if used); never recursive delete as implicit undo.
- **Delete/recycle undo**: best effort via Recycle Bin recovery when possible; if not reliably restorable programmatically, report as “recoverable via Recycle Bin” not “undo”.
- **Overwrite write undo**: only if previous content snapshot was captured and restoring is safe; snapshots must be stored locally, access-controlled, size-limited, and redacted from normal logs.

### 9.3 Undo safety outcomes

`available | unavailable | requires_confirmation | expired | conflicted`

If not `available`, UI shows reason: “Original location now contains a different file”, “File changed since action”, “Recycle Bin restore not verifiable”, etc.

## 10. IPC Protocol (Python <-> Rust Broker)

### 10.1 Transport

- **Primary local transport**: Windows named pipe (`\\.\pipe\carla-desktop-broker`) with JSON request/response frames.
- **Scope**: local machine only. No TCP listener by default.
- **Framing**: one JSON object per message (pipe message mode initially, matching existing agent pattern); future: length-prefixed framing if needed.

The existing `desktop_agent_rs` pipe can be evolved into the broker or replaced by a new broker binary; migration should keep compatibility shim until cutover.

### 10.2 Local client authentication

Even on localhost, authenticate the client:

- Broker generates an ephemeral per-session secret on startup and stores it in a protected local runtime file/pipe handshake mechanism accessible only to the same user session (exact mechanism documented in implementation; minimum: user-profile ACL + random token).
- Python backend presents token in `auth.token`.
- Broker rejects missing/invalid auth: `AUTH_REQUIRED`, `AUTH_INVALID`.
- Requests include `client.pid/session_id/device_id/user_id` for audit; broker may verify PID liveness where practical.

This is local IPC hardening, not remote auth; M2 remote auth remains separate.

### 10.3 Request/response contract

- Every request has `request_id`; responses echo it.
- Broker is synchronous per connection initially; Python client may use multiple connections or a request queue. Long-term: async request IDs.
- **Timeouts**: client sets `constraints.timeout_ms`; broker enforces max timeout and returns `TIMEOUT`.
- **Cancellation**: `broker.cancel` capability with `target_request_id`; broker cancels if operation is cancellable, else returns `NOT_CANCELLABLE`. File copy/move may be stage-cancellable; atomic ops may not be.
- **Idempotency**: mutating requests may include `idempotency_key`; broker stores recent keys to avoid duplicate execution on retry.

### 10.4 Error codes

| Code | Meaning |
|---|---|
| `INVALID_REQUEST` | Schema/JSON/args invalid |
| `UNSUPPORTED_VERSION` | Protocol/capability version unsupported |
| `UNSUPPORTED_CAPABILITY` | Unknown capability |
| `AUTH_REQUIRED` / `AUTH_INVALID` | Local client auth failed |
| `POLICY_DENIED` | Policy disallows operation |
| `APPROVAL_REQUIRED` | Needs valid bound approval |
| `APPROVAL_INVALID` / `APPROVAL_EXPIRED` / `APPROVAL_ALREADY_USED` | Approval token/plan binding invalid |
| `PATH_DENIED` / `PATH_INVALID` / `PATH_NOT_FOUND` / `PATH_CONFLICT` / `PATH_REPARSE_UNSAFE` | Path safety/validation failure |
| `TARGET_NOT_FOUND` | Window/app/process/resource missing |
| `PRECONDITION_FAILED` | Plan precondition no longer true |
| `EXECUTION_FAILED` | OS/API call failed |
| `TIMEOUT` | Exceeded timeout |
| `CANCELLED` | Cancelled by request |
| `UNDO_UNAVAILABLE` | Undo preconditions failed |
| `INTERNAL_ERROR` | Unexpected broker error (sanitized) |

### 10.5 Audit metadata

Every broker response includes audit metadata (or audit event ID). Minimum fields:

- timestamp, request_id, capability, plan_id/step_id
- user/device/session/conversation IDs (as available)
- policy decision, risk, approval_id/token use
- normalized target summary (redacted; no raw sensitive file contents)
- result status/error code
- duration, executor, broker version
- undo availability/id

Sensitive content (file contents, clipboard secrets, tokens) must not be written to audit logs.

## 11. Data Model / Storage

Use existing SQLite in `%LOCALAPPDATA%\CARLA\data\jarvis.db` (or configured data dir). Add tables via migration; no destructive migration.

### 11.1 Proposed tables

- `capability_audit` (or extend `action_audit` carefully): immutable audit events for capability/plan steps.
- `plans`: plan JSON, hash, status, intent, owner, created/updated/expiry.
- `plan_approvals`: approval_id, plan_id, plan_hash, user/device/session, expires_at, used_at, token_hash, scope.
- `undo_journal`: undo_id, plan_id, step_id, inverse capability/args, preconditions, fingerprint, status, expiry.
- `broker_sessions` (optional): local broker client sessions/tokens metadata if persisted.

Existing `pending_actions` can be retained for backward compatibility and gradually mapped to plan approvals. New UI can prefer plans; old confirm API can wrap single-step plans.

## 12. API / UI Compatibility

Preserve existing API contracts while introducing plan-based operations.

- Existing tool calls (`list_windows`, `move_path`, etc.) continue to work through Python tool layer.
- Internally, migrated tools call broker capabilities.
- Existing `/api/actions/pending`, `/api/actions/audit`, `/api/actions/confirm` remain; they can be backed by plan/approval records.
- Add plan endpoints incrementally:
  - `POST /api/plans/preview`
  - `POST /api/plans/{id}/approve`
  - `POST /api/plans/{id}/execute`
  - `POST /api/plans/{id}/cancel`
  - `GET /api/plans/{id}`
  - `POST /api/undo/{undo_id}`
  - `GET /api/audit`

UI changes are additive: plan preview card, step progress, undo button/history.

## 13. Incremental Migration from `desktop.py`

No big-bang rewrite. Migrate in slices:

### Phase 0 - Design & scaffolding
- This document.
- Broker protocol/types crate/module.
- Python broker client with feature flag (`JARVIS_CAPABILITY_BROKER=off` default initially).

### Phase 1 - Broker skeleton + read-only capabilities
- Rust broker process/binary with `broker.info`, `desktop.snapshot`, `window.list`, `fs.list`, `fs.inspect`.
- Python client + fallback to existing `desktop.py` if broker unavailable (dev only; installed app should require broker once stable).
- Audit schema additions.

### Phase 2 - Existing safe operations
- Migrate `launch_app`, `open_url`, `open_path`, `focus_window`, `set_window_state` through broker.
- Keep old tool names and response shape compatibility.

### Phase 3 - File mutation primitives
- `fs.mkdir`, `fs.copy`, `fs.move`, `fs.rename`, `fs.delete_recycle`, `fs.write_text`.
- Preflight + approval + undo journal for mutating ops.
- Replace Python `shutil`/PowerShell execution paths behind same tool API.

### Phase 4 - Plan engine
- Plan preview/execute/cancel endpoints.
- “Organize Downloads” workflow as first real plan.
- UI plan preview/approval/progress.

### Phase 5 - Workflow reliability
- Undo UI/history, conflict handling, better window/app targeting, project-aware open flows.
- Hardening: timeouts, cancellation, broker restart recovery.

### Migration rule
For each migrated operation:
1. Add broker capability.
2. Add Python adapter.
3. Keep existing tool name/args compatible.
4. Add tests for parity + policy + audit.
5. Switch default in installed Tauri app.
6. Remove old Python execution path only after confidence.

## 14. First Implementation Milestone

**Milestone: “Brokered Desktop Basics in Installed App”**

Deliver a working Rust capability broker handling a small existing set of operations, called by the installed Tauri CARLA app, with no regression in user-visible behavior.

### Minimum capabilities
- `broker.info`
- `desktop.snapshot` (windows + basic process summary)
- `fs.list`
- `fs.inspect`
- `app.launch` (allowlisted)
- `window.focus`

### Acceptance criteria
- Broker starts/stops with CARLA Tauri app lifecycle; no orphan process.
- Python backend talks to broker over local authenticated named pipe.
- Existing UI/chat commands for launch/focus/list still work.
- Policy checks enforced in broker; invalid requests denied with typed errors.
- Audit events recorded for broker-executed operations.
- Fallback to legacy Python path is disabled in installed release build once broker is healthy (dev may retain fallback behind flag).
- Tests: unit tests for schema/policy/path validation; integration smoke for request/response and installed-app flow.

## 15. Test & Verification Strategy

- **Unit (Rust)**: schema validation, path normalization, reparse/junction rejection, allowlist policy, approval token binding, undo precondition checks.
- **Unit (Python)**: plan builder, plan hash canonicalization, approval lifecycle, broker client timeout/cancel handling, API compatibility.
- **Integration**: Python -> broker IPC over named pipe; simulated approval/expiry/reuse; mutating file ops in temp dirs.
- **Windows smoke (installed app)**: launch/focus/list, organize-downloads preview, approve+execute, undo move, failure report, no orphan processes.
- **Security checks**: path escape attempts, reparse point inside allowed root, approval replay, expired token, plan tampering, unauthenticated pipe client.

## 16. Open Questions / Follow-ups

- **Broker packaging**: separate binary vs. Tauri sidecar vs. integrated Rust module. Sidecar/binary is easiest incremental path from `desktop_agent_rs`.
- **Snapshot fidelity**: how much window/process metadata can be collected reliably without expensive PowerShell polling.
- **Undo storage limits**: size/retention for text snapshots; default retention policy.
- **Remote mode**: when M2 Secure Central Host is enabled, broker authorization must include remote session context and stricter policy.
- **Non-Windows**: keep contracts OS-neutral where possible; Windows adapters first.

---

This design intentionally starts with file/app/window reliability. Once this is solid, screen understanding and UI automation can be added as new capabilities behind the same broker, plan, approval, and audit model.