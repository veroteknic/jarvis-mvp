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

## Tauri desktop app (primary release)

The Tauri shell is the primary Windows desktop application. It starts/manages the bundled Python backend, loads the existing CARLA UI, and supports signed auto-updates via GitHub Releases.

See [`docs/RELEASE_AND_UPDATES.md`](docs/RELEASE_AND_UPDATES.md) for release, signing, updater channels, and GitHub Secrets.

### Dev run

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

Desktop behavior:
- **Close window** hides CARLA to the system tray (backend keeps running).
- **Tray icon**: left-click to show; menu has Show, Restart Backend, Quit.
- **Quit** from tray exits cleanly and stops the Python backend.
- **Single instance**: launching CARLA again focuses the existing window.

Notes:
- Tauri logs backend output under `data/logs/tauri-backend-*.log`.
- If the app shows a startup error, check that `.venv` exists and dependencies are installed.
- Lifecycle is improved (Job Object + taskkill fallback), but still being stabilised; report orphaned processes if seen.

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

## Downloads / Releases

**Primary Windows download:** [GitHub Releases](https://github.com/veroteknic/jarvis-mvp/releases) — get the latest `CARLA_*_x64-setup.exe` (Tauri installer).

- **Stable/beta channels**: releases include signed updater metadata (`latest.json` / `latest-beta.json`). The installed app can check for updates.
- **Legacy fallback**: `.github/workflows/release-exe.yml` is manual-only and produces `Jarvis-Windows-legacy.zip` (old PyInstaller launcher, not primary).
- **Release/signing docs**: [`docs/RELEASE_AND_UPDATES.md`](docs/RELEASE_AND_UPDATES.md).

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

## Develop and use CARLA on your laptop (step by step)

Use this when you want to pick up work on another Windows machine.

### 1. Install prerequisites

1. **Git**: install [Git for Windows](https://git-scm.com/download/win).
2. **Python 3.10+**: install from [python.org](https://www.python.org/downloads/) and check **Add Python to PATH**.
3. **Node.js/npm** (optional, for Tauri/frontend tooling): [nodejs.org](https://nodejs.org/).
4. **Rust stable MSVC** (optional, for Rust agent/Tauri shell): install from [rustup.rs](https://rustup.rs/). After install, restart terminal and check:
   ```powershell
   rustc --version
   cargo --version
   ```
5. **Ollama** (optional, for local LLM): [ollama.com](https://ollama.com/).

### 2. Clone the repo

```powershell
cd $HOME\Documents
git clone https://github.com/veroteknic/jarvis-mvp.git
cd jarvis-mvp
```

If you already cloned it:

```powershell
cd $HOME\Documents\jarvis-mvp
git checkout master
git pull origin master
```

### 3. Set up Python

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

If PowerShell blocks activation, run once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### 4. Create local config

```powershell
python env_setup.py
```

- Creates `.env` from `.env.example` **only if missing**.
- **Never overwrites** an existing `.env`.
- `.env` is gitignored; put secrets/config there.

Edit `.env` for Ollama/local LLM:

```env
OPENAI_API_KEY=ollama
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=llama3.2:3b
```

If you don’t set an LLM, CARLA still runs in local rule/tool mode.

### 5. Run CARLA (pick one)

**A. Stable Python desktop app (recommended for normal use):**

```powershell
.\.venv\Scripts\Activate.ps1
python desktop_app.py
```

**B. Backend + browser (dev):**

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

**C. Tauri desktop shell (native shell, in progress):**

```powershell
.\.venv\Scripts\Activate.ps1
$env:Path="$env:USERPROFILE\.cargo\bin;$env:Path"
cargo build --manifest-path src-tauri/Cargo.toml
$env:CARLA_PROJECT_DIR=(Get-Location).Path
$env:CARLA_PYTHON=(Join-Path (Get-Location) ".venv\Scripts\python.exe")
.\src-tauri\target\debug\carla-tauri.exe
```

Tauri behavior: closing the window hides to tray; use tray **Quit** to fully exit.

### 6. Use CARLA

In chat, try:

```text
system info
get volume
set volume 30 confirm
search files README.md
Open Discord
launch notepad confirm
remember: I prefer short replies
add note: buy milk
```

Sensitive/PC-changing actions should ask for confirmation.

### 7. Make changes safely

1. Create a branch:
   ```powershell
   git checkout -b my-laptop-change
   ```
2. Run tests before commit:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   python -m pytest tests -q
   ```
3. Check what changed:
   ```powershell
   git status
   git diff
   ```
4. Commit only relevant files:
   ```powershell
   git add <files>
   git commit -m "Describe change"
   ```
5. Push:
   ```powershell
   git push -u origin my-laptop-change
   ```

### 8. What does NOT sync through GitHub

- `.env` - secrets and local config (gitignored).
- `data/` - local SQLite DB, conversations, memories, logs (gitignored).
- `.venv/`, Rust `target/`, build outputs (gitignored).

If you want to move local state to laptop, copy `data/` manually. Do **not** commit it.

### 9. Quick troubleshooting

- **`python` not found** - reinstall Python with PATH enabled.
- **Activation blocked** - `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- **`cargo` not found** - install Rust, restart terminal.
- **Ollama errors** - start Ollama; check `OPENAI_BASE_URL=http://localhost:11434/v1`.
- **Tauri backend fails** - check `data/logs/tauri-backend-*.log`; ensure venv deps installed.
- **Orphaned processes** - Task Manager or `taskkill /IM carla-tauri.exe /T /F`.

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