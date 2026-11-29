# Project JARVIS — Architecture Audit

**Date:** 2026-11-28  
**Scope:** Repository audit of `veroteknic/jarvis-mvp` (local workspace `jarvis/`)  
**Phase:** Audit and planning only — no application code changed.

## 1. Executive Summary

The repository is a functional **Jarvis MVP slice**: a single-process FastAPI backend with SQLite persistence, OpenAI-compatible tool calling, a static browser UI, a pywebview desktop launcher, and a Windows PyInstaller release workflow. It proves the basic chat → tool → persistence loop and already includes early desktop/local-PC actions.

It is **not yet** the intended JARVIS system. The current implementation is a reactive chatbot with tools, not a persistent/autonomous/cross-device personal assistant. The most significant gaps are: no real identity/auth, no permission/audit model for tool execution, no memory architecture beyond recent chat history, no scheduler/agent runtime, no event system, and no reliable cross-device state model.

The codebase is small and salvageable. The recommended path is an incremental modular-monolith evolution, not a rewrite.

## 2. Repository Inventory

| Path | Role | Notes |
|---|---|---|
| `app.py` | FastAPI app, routes, chat orchestration, LLM/local fallback | Main orchestration; mixes API, prompt, tool loop, rule-based NLU |
| `db.py` | SQLite access/helpers | Simple table creation; no migrations, no user identity, no indexes beyond PKs |
| `tools.py` | Tool schemas + dispatch | OpenAI function schemas; web search via DuckDuckGo Instant Answer |
| `desktop.py` | Local desktop/PC tools | File/clipboard/notification/open actions; path allowlist guard |
| `desktop_app.py` | Desktop launcher | Starts uvicorn in thread, opens pywebview/browser |
| `static/index.html` | Browser UI | Single-file HTML/CSS/JS chat client |
| `smoke_test.py` | Smoke test script | Manual script, not pytest; covers core DB/tools only |
| `requirements.txt` | Runtime deps | FastAPI, uvicorn, pydantic, dotenv, httpx, openai |
| `requirements-dev.txt` | Dev/build deps | Adds pywebview, pyinstaller |
| `.github/workflows/release-exe.yml` | Windows EXE build | PyInstaller on release/dispatch |
| `README.md` | Usage docs | Basic run/build instructions |
| `.env.example` | Config template | Ollama/OpenAI-compatible settings |

**Runtime shape:** one Python process, one SQLite file (`data/jarvis.db`), one static UI, optional local LLM via OpenAI-compatible API.

## 3. Current Architecture

```mermaid
flowchart LR
    UI[Browser UI\nstatic/index.html] -->|POST /api/chat| API[FastAPI app.py]
    Desk[desktop_app.py\npywebview] --> UI
    API --> DB[(SQLite db.py)]
    API --> LLM[OpenAI-compatible LLM\nOllama/cloud]
    API --> Tools[tools.py]
    Tools --> DB
    Tools --> Web[DuckDuckGo Instant Answer]
    Tools --> DT[desktop.py\nlocal PC actions]
    DT --> OS[Windows OS / filesystem / clipboard / browser]
```

### 3.1 Strengths

- **Clear MVP loop works:** user message → persist → LLM/tool or local rule fallback → persist → respond. Verified by `smoke_test.py` and manual runtime checks.
- **Tool interface is already explicit:** `tool_specs()` and `run_tool()` provide a simple registry/dispatch seam that can evolve into a proper Tool Registry.
- **Local-first LLM path exists:** OpenAI-compatible config supports Ollama/local providers; fallback local rule mode keeps app usable without model.
- **Desktop capability seed exists:** `desktop.py` already separates local-PC actions and includes a basic allowed-root check for file operations.
- **Simple deployment story:** single-process backend, static UI, desktop launcher, PyInstaller workflow.
- **Low dependency surface:** standard Python stack, easy to run on target dev machine.

### 3.2 Weaknesses / Risks

- **No authentication/authorization:** all API endpoints are open; `device_id` is client-supplied and trusted. CORS is `allow_origins=["*"]`.
- **LLM has too much implicit authority:** model can call exposed tools; no policy engine, no confirmation gate, no per-tool risk classification enforced server-side.
- **No audit trail:** tool calls are returned to UI but not durably recorded as structured audit events.
- **Memory is only recent chat log:** `messages` table stores per-device recent messages; no user profile, episodic summarization, semantic facts, procedural memory, retrieval, or cross-device continuity.
- **No agent runtime:** no scheduler, background jobs, event bus, objective tracking, or autonomous/proactive behavior.
- **Data model is device-scoped, not user-scoped:** notes/reminders/messages keyed by `device_id`; this blocks true cross-device identity.
- **SQLite used without lifecycle hardening:** no migrations, no connection strategy beyond per-call connect, no WAL/timeout config, no indexes, no backup/retention policy.
- **Error handling/logging is minimal:** broad exceptions return strings; no structured logging, trace IDs, metrics, or tool execution telemetry.
- **Rule-based fallback duplicates intent logic:** `chat_local()` hardcodes regex intent parsing while LLM path uses tools; behavior diverges.
- **Frontend is a prototype:** no auth, no state management, no offline support, no streaming, no notification center, no settings/permissions UI.
- **Security-sensitive desktop tools:** `write_text_file` can overwrite within allowed roots (including home dir by default); `open_path`/clipboard/notification have no confirmation or audit; no prompt-injection boundary around tool outputs.
- **Testing is thin:** one smoke script; no pytest, no API tests, no permission tests, no regression tests, no CI test workflow.

## 4. Audit by Area

### A. Architecture

**Current structure:** flat module layout in `jarvis/`. `app.py` is the composition root and also contains API models, routes, prompt construction, LLM loop, tool-call normalization, and rule-based fallback. `db.py` is a simple data-access module. `tools.py` defines schemas and dispatch. `desktop.py` implements OS actions.

**Separation of concerns:** weak. Orchestration, transport, policy, model integration, and fallback NLU are coupled in `app.py`. DB schema and queries are coupled to raw SQLite calls.

**Extensibility:** moderate for adding simple tools; poor for adding auth, memory, scheduler, events, or multi-client sync. Adding new capabilities will increase `app.py` complexity quickly.

**Dependency management:** acceptable for MVP. `requirements.txt` pins minimums only; no lockfile. PyInstaller workflow installs dev deps on CI.

**Error handling/logging:** minimal. Most tool errors become JSON error strings; API has no global exception handler, no structured logs, no request IDs.

**Bottlenecks:**
1. `app.py` god-module risk.
2. No domain model / service layer.
3. SQLite access pattern not ready for concurrent background workers + API.
4. No migration system for schema evolution.
5. No config object; env vars read at import/runtime ad hoc.

### B. Memory

**Current state:** only `messages` table (device-scoped, last 20 used in prompt), plus `notes` and `reminders` as simple task stores. No user profile, no summarization, no semantic retrieval, no deduplication, no retention policy.

**Gaps against required memory types:**

| Memory type | Current state | Gap |
|---|---|---|
| Working memory | Last 20 device messages injected into prompt | No token budgeting, no conversation summary, no task state |
| Episodic memory | Raw message rows | No episode boundaries, summaries, timestamps/importance, retrieval |
| Semantic memory | None | No facts/preferences/knowledge store, no embeddings/vector index |
| Procedural memory | None | No workflow/routine capture, no reusable plans/macros |
| User profile | None | No stable user model; device registry is not a user profile |

**Key risks:** memory will become noisy, expensive, and privacy-sensitive as it grows. Cross-device memory is impossible without user identity.

### C. Autonomous Agency

**Current state:** none. System is purely reactive to `/api/chat` requests. There is no scheduler, no background worker, no event ingestion, no objective store, no proactive notification path.

**Gaps:** cannot maintain long-running objectives, resume tasks, monitor events, or act independently. The only "automation-adjacent" behavior is manual reminders stored in DB but never triggered.

**Required distinction:**
- **Reactive:** respond to user requests (exists partially).
- **Scheduled:** execute time-based jobs like reminder firing, digests (missing).
- **Autonomous:** propose/execute goal-directed actions under policy (missing).

### D. Trust and Security

**Current state:** minimal. No authn/authz. `device_id` is client-controlled. CORS wildcard. No audit log table. No credential vault. No prompt-injection defenses beyond a basic system prompt. Desktop tools have path allowlist but no user confirmation workflow, no per-action approval, no audit record.

**Critical findings:**
1. Any reachable client can call API endpoints and invoke tools exposed through chat.
2. File write/read/open are powerful local actions; `write_text_file` can overwrite within allowed roots.
3. `web_search` fetches external content; results are injected into model context with no untrusted-content boundary.
4. No rate limiting, no request size controls beyond defaults, no CSRF/session model.
5. Secrets are env vars in `.env`; acceptable for local MVP, not a credential management strategy.

### E. AI Infrastructure

**Current state:** OpenAI-compatible chat completions in `app.py` using `openai` SDK; local Ollama supported via `OPENAI_BASE_URL`. No model routing, no streaming, no embeddings, no STT/TTS, no hardware-aware model selection.

**Target dev hardware (Ryzen 5 5600, RX 6600 8GB, Windows):**
- **Reality:** 8GB VRAM is workable for small/quantized models, but AMD on Windows is less smooth than NVIDIA/CUDA. 
- **Ollama on Windows:** practical for local use; GPU acceleration/support depends on Ollama/AMD runtime; CPU fallback is possible but slower. Small models (3B-8B quantized) are realistic; larger models will be slow or not fit comfortably.
- **llama.cpp:** viable path with Vulkan on Windows for AMD GPUs; requires more setup but often better portability than ROCm-on-Windows assumptions.
- **Cloud fallback:** keep OpenAI-compatible remote providers for heavier reasoning.

**Recommendation:** hybrid provider manager: local small model for routine tasks, remote/cloud model for complex reasoning; explicit model routing and timeouts.

### F. Cross-device Presence

**Current state:** browser UI generates random `device_id` in localStorage; backend stores devices in `devices` table. No user accounts, no pairing, no sync protocol, no push notifications, no capability negotiation, no conflict handling.

**Gap:** "device registry" exists, but identity is device-only. Same person on phone/desktop/web would be separate unverified device IDs with separate notes/reminders/messages unless manually reused.

### G. Testing and Reliability

**Current state:** `smoke_test.py` is a manual script covering core tool happy paths. No pytest suite, no CI test job, no lint/type checks, no API integration tests, no security tests.

**Reliability gaps:** no migrations, no backup/restore, no health checks beyond `/api/health`, no observability, no job retry/idempotency, no graceful degradation for model/provider failures beyond simple fallback.

## 5. Architectural Bottlenecks (Prioritized)

1. **Identity & trust foundation missing** — blocks safe cross-device and tool expansion.
2. **No policy/audit around tool execution** — current desktop tools are risky if exposed.
3. **No durable memory model** — blocks "comprehensive memory" vision.
4. **No agent/scheduler runtime** — blocks autonomy/initiative.
5. **Monolithic `app.py` growth** — will slow all future work.
6. **SQLite operational limits** — needs migration/WAL/backup strategy before more background writes.

## 6. Recommended Near-Term Direction

- Evolve into a **modular monolith** inside `jarvis/` (packages for `api`, `core`, `memory`, `tools`, `agents`, `security`, `providers`, `db`).
- Introduce **user identity + device pairing + capability-based tool policy** before expanding tools.
- Add **structured audit log** for every tool/model/action decision.
- Build **memory as explicit subsystems** with SQLite first, optional vector index later.
- Add **scheduler/worker** (APScheduler or simple asyncio/cron worker) for reminders and proactive jobs.
- Keep **OpenAI-compatible provider abstraction**; default local Ollama/llama.cpp, optional cloud.

## 7. Audit Verdict

| Area | Maturity | Verdict |
|---|---:|---|
| Basic chat/tool MVP | Medium | Usable foundation |
| Architecture modularity | Low-Medium | Needs refactor seams |
| Memory | Low | Major redesign required |
| Autonomy/agency | Very Low | Not implemented |
| Security/trust | Very Low | Critical before expansion |
| AI infra flexibility | Medium | Good start, needs provider manager/routing |
| Cross-device presence | Low | Device ID only, no real identity |
| Testing/reliability | Low | Smoke test only |