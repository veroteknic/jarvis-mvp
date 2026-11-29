from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

DEFAULT_PIPE = r"\\.\pipe\carla-desktop-agent"
AGENT_COMMANDS = {
    "launch_app", "open_url", "open_path", "ping",
    "broker.info", "desktop.snapshot", "window.list", "fs.list", "fs.inspect", "window.focus", "system.info",
    "app.launch", "app.open_url", "app.open_path",
}


def agent_enabled() -> bool:
    return os.getenv("JARVIS_DESKTOP_AGENT", "off").strip().lower() in {"1", "true", "on", "rust", "pipe", "broker"}


def pipe_name() -> str:
    return os.getenv("CARLA_AGENT_PIPE", DEFAULT_PIPE)


def agent_executable() -> Path:
    override = os.getenv("CARLA_AGENT_EXE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parent / "desktop_agent_rs" / "target" / "release" / "carla_desktop_agent.exe"


def _session_file(pipe: str) -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    safe = "".join(c if c.isalnum() else "_" for c in pipe)
    return base / "CARLA" / "runtime" / f"broker-{safe}.json"


def _read_token(pipe: str) -> str | None:
    try:
        p = _session_file(pipe)
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        tok = data.get("token")
        return str(tok) if tok else None
    except Exception:
        return None


def call_agent(cmd: str, args: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    if cmd not in AGENT_COMMANDS:
        return {"ok": False, "error": f"Command not supported by Rust agent: {cmd}"}
    name = pipe_name()
    token = _read_token(name)
    payload = {
        "v": 1,
        "request_id": f"py-{int(time.time()*1000)}",
        "capability": cmd,
        "cmd": cmd,  # legacy compat
        "args": args or {},
        "auth": {"mode": "local_pipe_token", "token": token},
    }
    deadline = time.time() + timeout
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with open(name, "r+b", buffering=0) as f:
                f.write(json.dumps(payload).encode("utf-8"))
                data = b""
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    data += chunk
                    try:
                        resp = json.loads(data.decode("utf-8"))
                        if isinstance(resp, dict):
                            return resp
                    except Exception:
                        continue
                if data:
                    try:
                        resp = json.loads(data.decode("utf-8"))
                        if isinstance(resp, dict):
                            return resp
                    except Exception as e:
                        last_err = e
        except Exception as e:
            last_err = e
            time.sleep(0.1)
    return {"ok": False, "error": f"Rust agent unavailable: {last_err}", "fallback": True}
