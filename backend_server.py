"""Frozen-backend entrypoint for packaged CARLA desktop app.
Runs the FastAPI/uvicorn backend. Used by PyInstaller and Tauri bundle.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("CARLA_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("CARLA_PORT", "8765")))
    parser.add_argument("--data-dir", default=os.getenv("JARVIS_DATA_DIR", ""))
    parser.add_argument("--log-level", default=os.getenv("CARLA_LOG_LEVEL", "info"))
    args = parser.parse_args()

    base = _base_dir()
    # Ensure bundled source/modules are importable
    for candidate in [base, base / "_internal", base.parent]:
        s = str(candidate)
        if s not in sys.path:
            sys.path.insert(0, s)

    if args.data_dir:
        os.environ["JARVIS_DATA_DIR"] = args.data_dir
    os.environ.setdefault("PYTHONUNBUFFERED", "1")

    # Load .env from user data dir or bundled example location if present (never overwrite)
    try:
        from env_setup import ensure_env_file
        data_dir = Path(os.environ.get("JARVIS_DATA_DIR", "")).expanduser() if os.environ.get("JARVIS_DATA_DIR") else None
        if data_dir:
            ensure_env_file(data_dir)
        ensure_env_file(base)
    except Exception:
        pass

    import uvicorn
    from app import app

    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level, access_log=False)


if __name__ == "__main__":
    main()
