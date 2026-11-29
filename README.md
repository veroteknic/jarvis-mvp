# CARLA (Jarvis MVP)

A local-first Windows desktop assistant prototype. **Python/FastAPI** owns AI, personality, memory, tool orchestration and the existing API/UI. **Tauri 2/Rust** is being added as the native desktop shell. The existing Python launch path still works.

> Status: active development. The Tauri desktop shell is a working foundation (builds, starts backend, loads UI) but still being stabilised. Some features described below are in-progress.

## What's included

- **Backend/API** (`app.py`) - chat, conversations, memories, notes/reminders/devices, tool calling, health/readiness.
- **Web UI** (`static/index.html`) - existing CARLA chat interface served by FastAPI.
- **Python desktop launcher** (`desktop_app.py`) - starts backend locally and opens CARLA in pywebview/browser fallback.
- **Tauri 2 desktop shell** (`src-tauri/`, `tauri-shell/`) - native Windows shell that manages Python backend lifecycle and loads the existing CARLA UI. *Foundation in progress.*
- **Optional Rust desktop agent** (`desktop_agent_rs/`, `desktop_agent_client.py`) - small named-pipe Windows agent for `launch_app`, `open_url`, `open_path`; Python fallback remains.
- **SQLite persistence** - local DB (`data/jarvis.db` in dev, or user data dir outside install dir).
- **Modes**
  - **LLM mode**: OpenAI-compatible endpoint (Ollama recommended).
  - **Fallback local mode**: rule-based tool routing when no LLM configured.

## Prerequisites

- **Windows** (primary dev target).
- **Python 3.10+** (3.11 recommended).
- **Node.js/npm** - only needed for Tauri tooling / frontend work.
- **Rust stable MSVC toolchain** - only needed for Rust agent or Tauri shell: [rustup.rs](https://rustup.rs/).
- **Ollama** (optional, for local LLM): [ollama.com](https://ollama.com/).

## Quick start (Python desktop app - stable path)

```powershell
git clone https://github.com/veroteknic/jarvis-mvp.git
cd jarvis-mvp

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# Safe: creates .env only if missing; never overwrites existing .env
python env_setup.py

python desktop_app.py
```

This starts the local backend and opens CARLA in a desktop window (or browser fallback).

## Run backend only (dev/web)

```powershell
cd jarvis-mvp
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python env_setup.py
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

## Run Tauri desktop shell (foundation, in progress)

The Tauri shell starts/manages the Python backend and loads the existing CARLA UI. Keep the Python launch path available as fallback.

```powershell
# 1) Python deps ready
cd jarvis-mvp
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python env_setup.py

# 2) Build Tauri shell
$env:Path="$env:USERPROFILE\.cargo\bin;$env:Path"
cargo build --manifest-path src-tauri/Cargo.toml

# 3) Run
$env:CARLA_PROJECT_DIR=(Get-Location).Path
$env:CARLA_PYTHON=(Join-Path (Get-Location) ".venv\Scripts\python.exe")
.\src-tauri\target\debug\carla-tauri.exe
```

Notes:
- Tauri logs backend output under `data/logs/tauri-backend-*.log`.
- If the app shows a startup error, check that `.venv` exists and dependencies are installed.
- Tauri lifecycle is still being stabilised; if you see orphaned processes, kill them with Task Manager or `taskkill /IM carla-tauri.exe /T /F`.

## Optional: Rust desktop agent (Phase 1 slice)

The Rust agent is **optional**. It currently handles only `launch_app`, `open_url`, `open_path`. Other desktop tools still use Python.

```powershell
# Build
cd jarvis-mvp\desktop_agent_rs
$env:Path="$env:USERPROFILE\.cargo\bin;$env:Path"
cargo build --release

# Run agent (leave terminal open)
.\target\release\carla_desktop_agent.exe
```

In another terminal, enable it for CARLA:

```powershell
cd jarvis-mvp
$env:JARVIS_DESKTOP_AGENT="rust"
.\.venv\Scripts\Activate.ps1
python desktop_app.py
```

Disable by unsetting `JARVIS_DESKTOP_AGENT` or closing the agent. Python fallback remains.

## Local AI with Ollama (Windows)

```powershell
winget install Ollama.Ollama
ollama pull llama3.2:3b
```

Set in `.env`:

```env
OPENAI_API_KEY=ollama
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=llama3.2:3b
```

If no LLM is configured, CARLA falls back to local rule/tool mode.

## Configuration and provider status

`python env_setup.py` creates `.env` from `.env.example` only when `.env` is missing. Your existing `.env` is never overwritten. The desktop launcher calls this automatically.

Optional generation settings:

| Variable | Default | Purpose |
|---|---:|---|
| `JARVIS_TEMPERATURE` | `0.5` | Conversation generation temperature |
| `JARVIS_MAX_TOKENS` | `512` | Maximum reply tokens |
| `JARVIS_TOP_P` | unset | Optional nucleus sampling |
| `JARVIS_LLM_TIMEOUT` | `30` | Provider request timeout in seconds |

`GET /api/health` reports `mode` plus `provider_status`:

- `not_configured` — no API key; CARLA uses local rule/tool mode.
- `configured_unreachable` — key exists, provider did not respond.
- `reachable` — key exists and provider models endpoint responded.

Provider errors shown in chat are sanitised; raw exceptions, URLs, and keys are not exposed.

## Windows EXE releases
GitHub Actions workflow (`.github/workflows/release-exe.yml`) builds a Windows EXE on release publish / manual dispatch using PyInstaller and attaches `Jarvis-Windows.zip` to the release.

Local build:
```powershell
pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --name Jarvis --windowed --add-data "static;static" --add-data ".env.example;." --hidden-import app --hidden-import db --hidden-import tools --hidden-import desktop --collect-submodules uvicorn --collect-submodules fastapi --collect-submodules starlette --collect-submodules anyio desktop_app.py
```

## API
- `GET /api/health` — includes `mode`, `provider_status`, model, and generation config
- `POST /api/chat` `{message, device_id, device_name, device_kind}`
- `GET /api/devices`
- `GET /api/notes?device_id=...`
- `GET /api/reminders?device_id=...`
- `GET /api/messages?device_id=...`

## Desktop control & safety

- **No arbitrary shell command execution**. Desktop actions go through specific validated tools.
- **App launch allowlist**: `launch_app` only launches approved/verified apps.
- **File restrictions**: file tools restricted to allowed roots (home dir + project dir by default). Configure extra roots with `JARVIS_ALLOWED_ROOTS` (OS path separator).
- **Supported text types only** for read/write text tools.
- **Confirmation required** for sensitive/destructive actions:
  - overwriting existing files requires `overwrite=true` and `confirmed=true`
  - `set_volume` requires `confirmed=true`
  - chat flow should ask before PC-state-changing actions
- **Do not expose publicly** without auth, HTTPS, rate limits, and audit controls. Current auth is M2-scaffolded and disabled by default for local MVP.

## Continuing development on another machine (laptop)

1. **Clone and pull**:
   ```powershell
   git clone https://github.com/veroteknic/jarvis-mvp.git
   cd jarvis-mvp
   git pull
   ```
2. **Create a venv and install deps**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```
3. **Create local config (safe)**:
   ```powershell
   python env_setup.py
   ```
   This creates `.env` from `.env.example` only if missing. It never overwrites an existing `.env`.
4. **Copy over secrets/settings manually** if needed: `.env` is gitignored - set your `OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL` on the laptop.
5. **Data is local**: `data/` is gitignored. Your conversations/memories/DB do not sync through git. Copy `data/` only if you intentionally want to move local state.
6. **Rust/Tauri (optional)**: install Rust via [rustup.rs](https://rustup.rs/), then build `desktop_agent_rs` and/or `src-tauri` as above.
7. **Before pushing changes**:
   ```powershell
   python -m pytest tests -q
   ```

## Useful env vars

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | OpenAI-compatible provider config |
| `JARVIS_DB` | Override SQLite DB path |
| `JARVIS_DATA_DIR` | Override data directory |
| `JARVIS_ALLOWED_ROOTS` | Extra allowed file roots (OS path separator) |
| `JARVIS_ALLOWED_APPS_JSON` | Optional JSON file extending approved app allowlist |
| `JARVIS_DESKTOP_AGENT` | `rust`/`on` to use Rust desktop agent for supported commands |
| `CARLA_AGENT_PIPE` | Named pipe for Rust desktop agent |
| `CARLA_PROJECT_DIR` / `CARLA_PYTHON` | Tauri shell dev overrides |
| `JARVIS_AUTH_MODE` | `off` by default in local MVP; M2 auth not complete |

## Troubleshooting

- **`python` or `pip` not found** - install Python and ensure "Add to PATH" was selected.
- **PowerShell script activation blocked** - run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use `.\.venv\Scripts\activate.bat` in cmd.
- **Rust commands not found** - install rustup and restart terminal; check `%USERPROFILE%\.cargo\bin`.
- **Tauri starts but backend fails** - check `data/logs/tauri-backend-*.log`, confirm `.venv` deps installed, and confirm `CARLA_PYTHON` points to the venv python.
- **Port already in use** - stop old CARLA/uvicorn processes, or let Tauri pick a free port.
- **Ollama unreachable** - ensure Ollama is running and `OPENAI_BASE_URL=http://localhost:11434/v1`.