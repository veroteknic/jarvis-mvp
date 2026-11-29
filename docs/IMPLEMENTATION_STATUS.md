# Project JARVIS — Implementation Status

**Date:** 2026-11-29  
**Assessment method:** Code inspection, Git status/diff/log, existing docs review, pytest run.  
**Git:** `master` at `593d9d6` (origin/master), with significant uncommitted local changes.

## 1. Git / Workspace State

### Committed baseline (`593d9d6`)
- Initial Jarvis MVP: FastAPI backend, SQLite, static UI, desktop launcher, tool dispatch, local rule fallback, PyInstaller release workflow.

### Uncommitted (working tree)
- **Modified:** `.env.example`, `README.md`, `app.py`, `db.py`, `desktop_app.py`, `requirements-dev.txt`, `run.bat`, `static/index.html`, `tools.py`
- **Untracked:** `docs/`, `env_setup.py`, `persona.md`, `tests/`
- **Assessment:** Substantial P0 CARLA work and architecture/planning docs exist but are not committed. This is valuable work but should be reviewed/committed in logical slices.

## 2. What Currently Works (Verified / Observed)

| Area | Status | Evidence | Notes |
|---|---|---|---|
| FastAPI backend + static UI | **Works** | `app.py`, `static/index.html`, smoke test | Single-process app |
| SQLite persistence | **Works** | `db.py`, tests | WAL enabled in code; simple schema/init; no formal migrations |
| Chat endpoint + conversation persistence | **Works** | `/api/chat`, conversation/message tables, tests | Conversation IDs supported |
| Notes/reminders/devices CRUD | **Works** | `db.py`, `tools.py`, smoke test | Reminder due firing/scheduler not implemented |
| Explicit memories CRUD/API/tools | **Works** | `db.py`, `app.py`, `tools.py`, tests | Keyword retrieval; no provenance-rich model yet |
| Local rule fallback mode | **Works** | `app.py chat_local`, tests | No API key needed |
| OpenAI-compatible LLM mode | **Partially verified** | `app.py`, `.env` present locally, prior manual check | Depends on local Ollama/provider availability |
| Provider status/generation config | **Implemented in working tree** | `app.py`, tests | `provider_status`, timeout/temp/max_tokens/top_p; 30 tests pass |
| Safe env setup | **Implemented in working tree** | `env_setup.py`, `desktop_app.py`, `run.bat`, tests | No overwrite of existing `.env` |
| CARLA persona/interaction prompt layering | **Implemented in working tree** | `persona.md`, `app.py`, tests | Style-only persona; fixed identity/safety/tool layers |
| Desktop/local PC tools | **Works with caveats** | `desktop.py`, `tools.py` | Path allowlist exists; home dir still broad; permission model basic |
| Desktop launcher (pywebview/browser) | **Implemented** | `desktop_app.py` | Starts uvicorn thread, localhost only |
| PyInstaller release workflow | **Configured, not end-to-end verified here** | `.github/workflows/release-exe.yml` | Build workflow exists; not run in this assessment |
| Test suite | **Passes** | `python -m pytest tests -q` => 30 passed, 32 warnings | Warnings: FastAPI `on_event` deprecation, pytest-asyncio config |

## 3. Partially Implemented

| Area | Current state | Gap |
|---|---|---|
| CARLA identity | Good prompt/persona separation started | No formal identity/version/config model; no model-routing identity guarantee beyond design |
| Memory system | Explicit CRUD + simple keyword search | No provenance/confidence/supersession/retention/explainability; no summarisation; no "why believe this" |
| Permission/safety | Server-side `check_tool_permission` basic checks | Not a full Permission Engine; no auth, no standing permissions, no audit log, no confirmations UI flow |
| Device model | `devices` table keyed by client-supplied ID | No user identity, pairing, revocation, trust, or server-bound sessions |
| Cross-device support | UI stores device_id in localStorage; backend accepts device_id | **Not real multi-device support**: no auth, no shared-user model, no LAN/Tailscale verification, no conflict handling |
| Desktop app | pywebview launcher exists | Not Electron; backend lifecycle coupled to launcher process; no tray/startup/host-client roles |
| Scheduler/reminders | Reminders stored in DB | No background scheduler/trigger execution; due reminders not fired |
| Observability | Basic health and console logs | No structured audit log, no request IDs, no readiness, no persistent host logs/rotation |

## 4. Missing / Not Started

| Capability | Status | Priority |
|---|---|---|
| Real authentication & sessions | Missing | Critical before remote access |
| User identity model | Missing | Critical |
| Device pairing/revocation/trust | Missing | Critical for multi-device |
| Audit/activity log | Missing | Critical |
| Full Permission Engine & standing permissions | Missing | High |
| Central host runtime independent of UI | Missing | High |
| Windows startup/service/Task Scheduler integration | Missing | High |
| LAN/Tailscale authenticated remote access | Missing | High |
| PWA/mobile-optimised authenticated client | Missing | Medium/High |
| Scheduler/background job runner | Missing | High |
| Objective model/runner | Missing | Medium/Late |
| Memory provenance/explainability UI | Missing | Medium |
| Backup/restore/migration tooling | Missing | High before updates |
| Electron packaging/host-client roles/updates | Missing | Medium |
| STT/TTS/voice | Missing | Late |

## 5. Known Technical Debt / Risks

- **No auth:** all API endpoints trust client input; remote exposure unsafe.
- **CORS wildcard:** `allow_origins=["*"]` in `app.py`.
- **Client-supplied identity:** `device_id` and `conversation_id` ownership checks are device-scoped only; no user binding.
- **Desktop tool risk:** allowed roots default to home + project dir; broad read/write surface; no confirmation workflow/audit.
- **No scheduler:** reminders are passive data.
- **FastAPI deprecation:** `@app.on_event("startup")` used.
- **No migration framework:** `_ensure_column` is minimal; risky for future schema evolution.
- **No backup/recovery procedure:** DB in `data/jarvis.db`.
- **`run.bat` binds `0.0.0.0`** without auth — unsafe for non-isolated networks.
- **Uncommitted work:** risk of loss/confusion; needs disciplined commit slicing.
- **Local model behavior:** small local models may ignore tool-use/formatting instructions; needs evals and routing.

## 6. Current Blockers / Decisions Needed

- **Security model for M2:** auth/session/CSRF/token strategy before any LAN bind.
- **Windows host lifecycle:** Task Scheduler vs service wrapper vs NSSM/WinSW; prefer no-admin where possible.
- **Electron timing:** after M2 host/auth stability, not before.
- **Tailscale integration mode:** documented/manual first; evaluate bundling/licensing before automation.
- **Data migration strategy:** formal migration tool before M2/M4 rollout.

## 7. Verification Summary

| Check | Result |
|---|---|
| `python -m pytest tests -q` | **PASS** — 30 passed, 32 warnings |
| `python smoke_test.py` | **PASS** — `SMOKE_OK` (prior run in session context) |
| `python -m py_compile app.py env_setup.py desktop_app.py` | **PASS** |
| Git inspection | **Complete** — dirty working tree, uncommitted P0/docs/tests |
| End-to-end multi-device LAN/Tailscale | **Not verified / Not implemented** |
| Windows startup/Task Scheduler | **Not implemented** |
| Authenticated remote access | **Not implemented** |
