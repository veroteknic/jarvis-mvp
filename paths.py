from __future__ import annotations

import os
import shutil
from pathlib import Path


APP_NAME = "CARLA"
BASE_DIR = Path(__file__).resolve().parent


def _windows_localappdata() -> Path:
    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
    if base:
        return Path(base)
    return Path.home() / "AppData" / "Local"


def default_data_dir() -> Path:
    """User data lives outside the app install dir by default.

    Override with JARVIS_DATA_DIR for dev/test/portable setups.
    """
    override = os.getenv("JARVIS_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    # Dev-friendly fallback: if legacy local data exists in repo, keep using it
    legacy = BASE_DIR / "data"
    if (legacy / "jarvis.db").exists() and not os.getenv("JARVIS_FORCE_USER_DATA_DIR"):
        return legacy.resolve()
    if os.name == "nt":
        return (_windows_localappdata() / APP_NAME).resolve()
    xdg = os.getenv("XDG_DATA_HOME", "").strip()
    if xdg:
        return (Path(xdg).expanduser() / "carla").resolve()
    return (Path.home() / ".local" / "share" / "carla").resolve()


def data_dir() -> Path:
    p = default_data_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    override = os.getenv("JARVIS_DB", "").strip()
    if override:
        p = Path(override).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return data_dir() / "jarvis.db"


def logs_dir() -> Path:
    override = os.getenv("JARVIS_LOG_DIR", "").strip()
    p = Path(override).expanduser().resolve() if override else data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def backups_dir() -> Path:
    override = os.getenv("JARVIS_BACKUP_DIR", "").strip()
    p = Path(override).expanduser().resolve() if override else data_dir() / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def pid_file() -> Path:
    override = os.getenv("JARVIS_PID_FILE", "").strip()
    p = Path(override).expanduser().resolve() if override else data_dir() / "carla.pid"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def ensure_data_layout() -> dict[str, str]:
    d = data_dir()
    paths = {
        "data_dir": str(d),
        "db_path": str(db_path()),
        "logs_dir": str(logs_dir()),
        "backups_dir": str(backups_dir()),
        "pid_file": str(pid_file()),
    }
    return paths


def backup_db(reason: str = "manual") -> Path | None:
    src = db_path()
    if not src.exists():
        return None
    ts = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_reason = "".join(ch for ch in reason if ch.isalnum() or ch in {"-", "_"}).strip("_") or "backup"
    dst = backups_dir() / f"jarvis-{safe_reason}-{ts}.db"
    # SQLite backup API is safer, but copy is acceptable for pre-migration when DB not heavily used.
    shutil.copy2(src, dst)
    return dst
