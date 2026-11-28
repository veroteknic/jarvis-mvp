# Jarvis MVP

A local-first Jarvis assistant prototype with a **FastAPI backend** and a **desktop app launcher**. Designed as the seed for a cross-device personal assistant.

## What's included
- **Backend/API** (`app.py`) - chat, device registry, notes/reminders/messages, health endpoints
- **Desktop app launcher** (`desktop_app.py`) - starts backend locally and opens Jarvis in a native window (pywebview) or browser fallback
- **Tool-enabled assistant**
  - Core: `get_time`, `add_note/list_notes`, `add_reminder/list_reminders/complete_reminder`, `web_search`, `list_devices`
  - Desktop/local PC: `open_url`, `open_path`, `list_directory`, `read_text_file`, `write_text_file`, `clipboard_get`, `clipboard_set`, `send_notification`
- **SQLite persistence** in `data/jarvis.db`
- **Modes**
  - **Local LLM mode**: OpenAI-compatible endpoint (Ollama recommended)
  - **Fallback local mode**: rule-based tool routing when no LLM configured

## Run as desktop app (dev)
```powershell
cd jarvis
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env   # configure OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL
python desktop_app.py
```

## Run backend only
```powershell
cd jarvis
pip install -r requirements.txt
copy .env.example .env
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000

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

## Windows EXE releases
GitHub Actions workflow (`.github/workflows/release-exe.yml`) builds a Windows EXE on release publish / manual dispatch using PyInstaller and attaches `Jarvis-Windows.zip` to the release.

Local build:
```powershell
pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --name Jarvis --windowed --add-data "static;static" --add-data ".env.example;." --hidden-import app --hidden-import db --hidden-import tools --hidden-import desktop --collect-submodules uvicorn --collect-submodules fastapi --collect-submodules starlette --collect-submodules anyio desktop_app.py
```

## API
- `GET /api/health`
- `POST /api/chat` `{message, device_id, device_name, device_kind}`
- `GET /api/devices`
- `GET /api/notes?device_id=...`
- `GET /api/reminders?device_id=...`
- `GET /api/messages?device_id=...`

## Safety notes
- Desktop file tools are restricted to allowed roots (home dir + jarvis dir by default). Configure extra roots with `JARVIS_ALLOWED_ROOTS` (OS path separator).
- `write_text_file` requires `overwrite=true` to replace existing files.
- Do not expose the current MVP publicly without adding auth, HTTPS, rate limits, and audit controls.