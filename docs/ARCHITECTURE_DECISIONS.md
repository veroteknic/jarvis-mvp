# Project JARVIS — Architecture Decisions

**Date:** 2026-11-29  
**Status:** Initial decision log. Captures observed current decisions, proposed target decisions, and open items requiring user input.

## Decision Log

| ID | Decision | Status | Date | Rationale | Alternatives considered | Consequences / Follow-up |
|---|---|---|---|---|---|---|
| AD-001 | Evolve existing FastAPI + SQLite + static UI MVP; no rewrite | **Accepted** | 2026-11-29 | Working vertical slice exists; tests pass; core flows functional | Full rewrite; microservices; new framework | Preserve behavior; refactor incrementally behind tests |
| AD-002 | CARLA identity separate from provider/model | **Accepted** | 2026-11-29 | User-visible consistency; provider is config | Hard-code model persona; provider-specific prompts | Prompt layering, provider status/config UI, no model name in persona |
| AD-003 | Hybrid AI: local + cloud OpenAI-compatible providers | **Accepted (direction)** | 2026-11-29 | Privacy/latency/capability tradeoff; hardware constraints | Local-only; cloud-only | Need routing policy, transparency, hardware benchmarking |
| AD-004 | Modular monolith first | **Accepted** | 2026-11-29 | Small codebase, local-first, low ops overhead | Microservices early | Enforce module boundaries; extract only when justified |
| AD-005 | SQLite as initial system of record | **Accepted for now** | 2026-11-29 | Simple, local, already used | Postgres now; distributed DB | Add WAL, backups, formal migrations; revisit for heavy concurrency/remote multi-user |
| AD-006 | Central host = authoritative source of truth | **Accepted** | 2026-11-29 | Multi-device consistency; avoids split-brain | Peer-to-peer sync; per-device DBs | Requires auth, host availability model, backup/restore discipline |
| AD-007 | Electron for desktop; PWA/browser for mobile | **Proposed** | 2026-11-29 | Electron fits Windows desktop/tray/installer; PWA avoids Electron-mobile mismatch | Tauri; native mobile; Electron everywhere | Evaluate Electron after M2 host stability; keep UI reusable |
| AD-008 | FastAPI backend retained | **Accepted** | 2026-11-29 | Already implemented, adequate for API/realtime extension | Node/Nest; Go; .NET | Add auth, readiness, background tasks, structured boundaries |
| AD-009 | Tailscale for private remote networking | **Proposed** | 2026-11-29 | No port forwarding/public exposure; user-friendly private mesh | VPN/manual WG; Cloudflare Tunnel; public HTTPS | Tailscale not auth substitute; explicit user setup; licensing/packaging review needed |
| AD-010 | Security before remote exposure | **Accepted** | 2026-11-29 | Current app has no auth/CORS wildcard | Bind 0.0.0.0 now, add auth later | M2 remote features blocked until auth/sessions/audit/device trust exist |
| AD-011 | Permission Engine is server-side authority | **Accepted** | 2026-11-29 | LLM/tool calls untrusted; desktop tools risky | Prompt-only safety; confirm everything | Implement risk-based allow/confirm/deny; audit all decisions |
| AD-012 | Memory must become provenance-aware | **Accepted (direction)** | 2026-11-29 | Trustworthy long-term memory requires explainability | Transcript-only memory; opaque embeddings | Add source/confidence/status/supersession/retention fields and UI |
| AD-013 | Objectives distinct from scheduled jobs | **Accepted (direction)** | 2026-11-29 | Long-running goals differ from cron/reminders | Single task table for all | Model objective state machine separately; scheduler can trigger objective steps |
| AD-014 | No fully autonomous planner in early milestones | **Accepted** | 2026-11-29 | Trust/safety/control not ready | Agent-first autonomy | Build objective model/checkpoints first; planner later |

## Open Decisions Requiring User Input

| ID | Question | Why it matters | Recommendation | Needed by |
|---|---|---|---|---|
| OD-001 | Windows background mechanism: Task Scheduler, NSSM/WinSW service wrapper, or custom service? | Determines startup/restart/admin requirements and reliability | Start with **Task Scheduler** + host PID/lock/logs; evaluate service wrapper if needed | M2 |
| OD-002 | Auth model: local username/password, PIN/passphrase, device-pairing code + session, or combo? | Remote access security and UX | Local account + password/passphrase, server sessions, device pairing for new clients; optional localhost convenience mode carefully scoped | M2 |
| OD-003 | Electron timing: start M3 before or after M2 host/auth? | Avoid building UI shell on unstable/unsafe backend | **After M2 host/auth baseline is stable** | M2/M3 boundary |
| OD-004 | Tailscale integration: manual documented setup only, guided checklist, or installer automation? | Licensing/distribution/UX | **Manual documented + guided in-app checklist first**; automation only after licensing review | M4 |
| OD-005 | Update strategy: GitHub Releases + in-app updater (electron-updater) vs manual downloads? | Security and maintenance | GitHub Releases + checksums first; auto-update after signing/update trust model proven | M3 |
| OD-006 | Local model default/profile for RX 6600 8GB? | Performance and UX | Benchmark small Ollama/llama.cpp models; keep cloud fallback; do not promise large local models | M1/M2 |
| OD-007 | Data backup location/format and restore UX? | Data safety | Versioned SQLite backup in `data/backups/` + export/import path; pre-migration auto-backup | M2 |

## Rejected / Deferred

| Decision | Status | Reason |
|---|---|---|
| Microservices now | Deferred | Premature for current scope/team size |
| Public internet exposure | Rejected | Security risk; no auth model ready |
| Client-authoritative local DBs | Rejected | Split-brain/conflict risk; host must be source of truth |
| Electron mobile app | Rejected | Poor fit; use PWA/responsive web |
| Full autonomous planner before permissions/objectives | Rejected | Unsafe and untrustworthy |
| Blanket "confirm every tool" | Rejected | Bad UX; use risk-based Permission Engine with scoped standing permissions |