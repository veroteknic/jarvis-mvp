# Project JARVIS — Security Model

**Date:** 2026-11-28  
**Status:** Proposed security architecture (planning only)  
**Principle:** Trust is an architectural requirement. The LLM is never the sole authority for consequential actions.

## 1. Threat Model Summary

### Assets
- User conversations, notes, reminders, profile, memory.
- Credentials/API keys (LLM providers, future integrations).
- Local filesystem access via desktop tools.
- Device registry and session tokens.
- Audit logs and system configuration.

### Trust Boundaries

```mermaid
flowchart LR
    User[User] -->|trusted intent| UI[Client UI]
    UI -->|untrusted network/input| API[Jarvis API]
    API --> AUTH[AuthN/AuthZ]
    API --> LLM[LLM Provider\nlocal or cloud]
    LLM -->|untrusted suggestions/tool calls| POL[Permission Engine]
    POL -->|authorized only| TOOLS[Tool Executor]
    TOOLS --> FS[Filesystem/OS]
    TOOLS --> WEB[External Web]
    WEB -->|untrusted content| LLM
```

### Primary Threats
| Threat | Current exposure | Impact |
|---|---|---|
| Unauthenticated API access | High - no auth, CORS `*` | Data exposure, unauthorized tool use |
| Prompt injection via web/content/files | High - tool outputs fed to model | Unauthorized tool calls, data exfil |
| Unsafe desktop tool execution | Medium-High - path allowlist only | File overwrite/read, unwanted app launch |
| Credential leakage | Medium - `.env` local, no vault | API key compromise |
| Cross-device/session spoofing | High - client-supplied `device_id` | Impersonation, data access |
| Data loss/corruption | Medium - SQLite no backup/migrations | Memory/task loss |
| Supply-chain/dependency risk | Medium - unpinned minimum deps | Vulnerable builds |
| Malicious automation/agent loops | Future - no agent yet | Cost, damage, runaway actions |

## 2. Identity & Authentication

### Current State
- No users. `device_id` is client-generated and trusted.
- No sessions/tokens. Any caller can POST `/api/chat`.

### Target Model

**User identity**
- Local-first user account (single-user mode default for personal Jarvis).
- Optional password/PIN for local unlock; optional OAuth/OIDC for remote/cloud mode.
- User ID is the primary owner for all data.

**Device identity**
- Device record: `id`, `user_id`, `name`, `kind`, `capabilities`, `trust_level`, `public_key/fingerprint`, `created_at`, `last_seen`, `revoked_at`.
- Pairing flow: user approves new device via existing trusted device or local console; short-lived pairing code.
- Device tokens are scoped and revocable.

**Sessions**
- Desktop/local UI: secure local session token, bound to device.
- Remote API: short-lived JWT/access token + refresh token; HTTPS required.
- All API routes except health/pairing bootstrap require authentication.

## 3. Authorization & Permission Model

### Risk-Based, Capability-Scoped Policy

**Decision (settled):** Do not require confirmation for every tool invocation. The Permission Engine evaluates each action independently using policy inputs; the LLM may request actions but **cannot grant itself permissions** or bypass policy.

Every tool/action has metadata:

| Field | Purpose |
|---|---|
| `tool_name` | Stable identifier |
| `capabilities` | e.g. `fs.read`, `fs.write`, `network.open`, `os.notify`, `clipboard.read` |
| `resource_scope` | Allowed paths/domains/devices/accounts; arg-level scope checks |
| `base_risk` | `low`, `medium`, `high`, `critical` (starting point, not final decision) |
| `reversible` | Whether action can be rolled back/undone safely |
| `external_effect` | Whether it affects external parties/systems (email, web post, third-party API) |
| `data_sensitivity` | e.g. public, personal, secret |
| `audit_level` | minimal/full/redacted |

### Policy Inputs

The Permission Engine computes a decision from:

1. **Action risk** - base risk adjusted by arguments (e.g., write inside workspace vs. home config dir).
2. **Granted capabilities** - user/device/session capabilities explicitly granted.
3. **Resource scope** - path/domain/account/device within allowed scope.
4. **Standing permissions** - user-configured rules ("always allow reading files in ~/Documents for this device", "always confirm external sends").
5. **Reversibility** - reversible, partially reversible, or irreversible.
6. **External-party impact** - no external effect, local-only externality, or affects other people/systems.

### Decision Outcomes

| Outcome | Meaning |
|---|---|
| `allow` | Execute; audit |
| `allow_with_constraints` | Execute with redaction/scope/timeout limits; audit |
| `require_confirmation` | Ask user; bind approval to action fingerprint/scope/time |
| `require_elevation` | Require re-auth/admin approval |
| `deny` | Block; audit reason |

### Example Policy Matrix (Initial)

| Action | Typical decision | Rationale |
|---|---|---|
| `get_time`, `list_notes`, `list_devices` | Allow | Low risk, local/read-only, reversible N/A |
| `web_search` | Allow with constraints | External fetch but read-only; log query; treat results as untrusted |
| `read_text_file` in allowed workspace | Allow | Low-medium, scoped, reversible/no external effect |
| `read_text_file` in sensitive path (`~/.ssh`, credentials) | Deny | Sensitive scope, policy block |
| `write_text_file` new file in workspace | Allow or Confirm (by standing rule) | Reversible, local; default may confirm until user grants scoped standing permission |
| `write_text_file` overwrite existing | Require confirmation | Less reversible; show diff/target |
| `open_url` https known-safe workflow | Allow / Confirm by policy | External browser navigation; no direct data exfil by tool, but confirm for unknown/untrusted URLs |
| `clipboard_get` | Confirm or scoped allow | Sensitive data potential |
| `send_notification` | Allow | Local, reversible/low impact |
| Any action affecting external parties (future email/send/API post) | Require confirmation unless explicit standing permission | External impact |

### Policy Decision Flow

```mermaid
flowchart TD
    Req[Tool Request] --> Auth[Authenticated user/device?]
    Auth -->|No| Deny1[Deny + Audit]
    Auth -->|Yes| Schema[Validate schema/args]
    Schema -->|Invalid| Deny2[Deny + Audit]
    Schema --> Ctx[Build action context\nrisk, scope, reversibility, external effect]
    Ctx --> Pol[Permission Engine evaluates policy]
    Pol -->|Allow/Constrained| Audit1[Audit + Execute]
    Pol -->|Confirm| UIConfirm[User confirmation\nfingerprinted approval]
    Pol -->|Elevate| Elevate[Re-auth / admin approval]
    Pol -->|Deny| Audit2[Deny + Audit reason]
    UIConfirm -->|Approved once/scoped standing rule| Audit1
    UIConfirm -->|Rejected| Audit2
    Elevate -->|Approved| Audit1
    Elevate -->|Rejected| Audit2
```

### Standing Permissions

- Users may create scoped standing permissions (e.g., "allow `read_text_file` under `C:\Users\johnn\Documents\JarvisWorkspace` on this device").
- Standing permissions are explicit, inspectable, revocable, and audited.
- Standing permissions cannot escalate beyond user/device capabilities and cannot be created by the LLM.
- High-risk/external-party actions require stronger standing-permission scope or remain confirm-by-default.

### Confirmation UX
- UI displays: tool, args summary, risk, affected resources, reversibility, external impact, and requested scope.
- Options: "Allow once", "Allow for this session", "Allow for this scope" (if policy permits), "Deny".
- Approvals are bound to action fingerprint/scope, not blanket all-tools approval.
- Sensitive args (clipboard content, file contents, secrets) redacted in logs/UI previews where appropriate.

## 4. Tool Security Controls

### Current Desktop Tools - Required Hardening

| Tool | Current risk | Required policy/control |
|---|---|---|
| `open_url` | Opens arbitrary http/https | Risk-based: allow for trusted/known-safe URLs if user grants standing rule; otherwise confirm. Block `file:`, `javascript:`, `data:`. Audit URL/domain. |
| `open_path` | Opens any file in allowed roots | Risk-based by path/type. Confirm for executables/scripts/sensitive locations; allow for benign scoped paths with standing permission. Audit. |
| `list_directory` | Path disclosure within allowed roots | Low risk, read-only, scoped; allow by default within allowed roots; audit optional. |
| `read_text_file` | Reads files in allowed roots (home by default) | Risk-based by scope/sensitivity. Tighten default roots; deny sensitive dirs (`.ssh`, `.gnupg`, credential stores). Allow scoped reads with standing permission; audit. |
| `write_text_file` | Overwrites/creates files in allowed roots | Risk-based by reversibility/scope. New file in approved workspace may be allowed by standing rule; overwrite/executable/sensitive path requires confirmation. Backup/rollback option; audit. |
| `clipboard_get` | Reads sensitive clipboard data | Confirm by default; scoped standing permission possible for explicit workflows; redact in audit. |
| `clipboard_set` | Modifies clipboard | Low-medium local/reversible; allow or confirm based on standing rule; audit. |
| `send_notification` | UI spoofing/social engineering | Low local risk; allow by default with rate limit; audit. |

### Shell/Command Execution (Future)
- **Disabled by default.** Never expose generic shell tool without policy.
- Allowlist specific commands/scripts; no arbitrary shell string from LLM.
- Run with least privilege, timeout, captured output, working dir restriction.
- Explicit confirmation + audit + optional dry-run.

## 5. Prompt Injection & LLM Safety

- Treat all external content as untrusted: web search results, file contents, clipboard, emails, messages.
- Separate system/developer instructions from untrusted data in prompts.
- Tool outputs returned to model should be structured and size-limited.
- Never execute tool calls based solely on instructions found in retrieved content.
- Policy engine validates tool calls regardless of model intent.
- Add injection detection heuristics/logging for suspicious tool requests.
- For restricted tools, require human confirmation even if model requests.

## 6. Data Protection

- **At rest:** SQLite DB file permissions restricted to user; consider OS-level encryption/BitLocker reliance; optional SQLCipher later.
- **In transit:** HTTPS for any non-localhost exposure; localhost binding default.
- **Secrets:** move API keys/credentials to OS credential manager/keyring; `.env` only for local dev fallback.
- **Retention:** configurable message/memory retention; user can delete/export data.
- **Minimization:** do not store raw secrets in messages/audit logs; redact tokens/passwords.

## 7. Audit Logging

Audit events must be append-only and queryable.

| Event | Fields |
|---|---|
| `auth.login` / `device.pair` / `device.revoke` | user, device, IP/local, outcome |
| `policy.decision` | tool, args fingerprint/redacted, decision, reason inputs, standing-permission ref |
| `tool.executed` | tool, duration, outcome, error, resource refs |
| `permission.grant/revoke` | scope, capability/tool, actor, reason |
| `memory.write/update/delete` | memory type, id, source/provenance ref, actor, reason |
| `objective.create/update/pause/resume/cancel` | objective id, status change, actor, reason |
| `agent.action` | objective/task id, plan step, trigger, outcome |
| `config.change` | setting, old/new redacted, actor |

**Rules:** no raw secrets; redact sensitive file/clipboard content; include correlation/request ID.

## 8. Recovery & Rollback

- **DB backups:** scheduled local backups; pre-migration backup.
- **Migrations:** versioned, forward-only with tested rollback/restore procedure.
- **File writes:** optional backup copy / trash-before-overwrite for desktop tool.
- **Agent actions:** idempotent where possible; action journal for compensating actions.
- **Kill switch:** disable autonomous mode, disable tool classes, revoke device/session.

## 9. Security Roadmap Priorities

1. Add local user/session model + API auth middleware.
2. Add Tool Registry metadata (risk tiers) + server-side policy checks.
3. Add audit log table and log all tool executions.
4. Add confirmation workflow for confirm/restricted tools.
5. Tighten desktop file roots and sensitive-path denylist.
6. Add rate limiting, request size limits, CORS restriction.
7. Move secrets to keyring; add log redaction.
8. Add prompt-injection test cases and policy regression tests.