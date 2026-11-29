"""
Desktop launcher for Jarvis.
Starts the local FastAPI backend and opens a native window (pywebview) or browser fallback.
"""
from __future__ import annotations

import os
import socket
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from env_setup import ensure_env_file

# Create a starter .env only if one does not exist. Never overwrite user config.
ensure_env_file()

from app import app as fastapi_app  # noqa: E402


def _find_free_port(start: int = 8765) -> int:
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start


def run_server(port: int) -> None:
    os.environ.setdefault("JARVIS_DB", str(Path(__file__).resolve().parent / "data" / "jarvis.db"))
    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="info")


def main() -> None:
    port = int(os.getenv("JARVIS_PORT", "0")) or _find_free_port()
    url = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=run_server, args=(port,), daemon=True)
    t.start()

    # wait for server
    for _ in range(60):
        try:
            import urllib.request
            urllib.request.urlopen(f"{url}/api/health", timeout=1).read()
            break
        except Exception:
            time.sleep(0.5)

    try:
        import webview  # pywebview
        webview.create_window("CARLA", url, width=1200, height=800, min_size=(900, 600))
        webview.start()
    except Exception:
        webbrowser.open(url)
        t.join()


if __name__ == "__main__":
    main()