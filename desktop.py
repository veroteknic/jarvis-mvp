from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

try:
    from desktop_agent_client import agent_enabled, call_agent
except Exception:  # pragma: no cover
    def agent_enabled() -> bool:
        return False

    def call_agent(cmd: str, args: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
        return {"ok": False, "error": "desktop_agent_client unavailable", "fallback": True}

# Safety: restrict file operations to these roots by default.
DEFAULT_ALLOWED_ROOTS = [
    Path.home(),
    Path(__file__).resolve().parent,
]

TEXT_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".csv", ".log", ".html", ".css", ".xml",
    ".bat", ".ps1", ".sh", ".env", ".gitignore", ".rst",
}

# Safe app allowlist. Only verified executable paths or safe URI schemes.
DEFAULT_ALLOWED_APPS: dict[str, dict[str, Any]] = {
    "notepad": {"type": "exe", "path": r"C:\Windows\System32\notepad.exe"},
    "calculator": {"type": "exe", "path": r"C:\Windows\System32\calc.exe"},
    "calc": {"type": "exe", "path": r"C:\Windows\System32\calc.exe"},
    "paint": {"type": "exe", "path": r"C:\Windows\System32\mspaint.exe"},
    "explorer": {"type": "exe", "path": r"C:\Windows\explorer.exe"},
    "cmd": {"type": "exe", "path": r"C:\Windows\System32\cmd.exe"},
    "powershell": {"type": "exe", "path": r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"},
    "task manager": {"type": "exe", "path": r"C:\Windows\System32\Taskmgr.exe"},
    "settings": {"type": "uri", "path": "ms-settings:"},
}


def _allowed_roots() -> list[Path]:
    extra = os.getenv("JARVIS_ALLOWED_ROOTS", "")
    roots = list(DEFAULT_ALLOWED_ROOTS)
    for part in extra.split(os.pathsep):
        part = part.strip()
        if part:
            roots.append(Path(part).expanduser())
    out = []
    seen = set()
    for r in roots:
        try:
            rr = r.resolve()
        except Exception:
            continue
        k = str(rr).lower()
        if k not in seen:
            seen.add(k)
            out.append(rr)
    return out


def _is_allowed(path: str | Path) -> tuple[bool, Path | None, str]:
    try:
        p = Path(path).expanduser().resolve()
    except Exception as e:
        return False, None, f"Invalid path: {e}"
    for root in _allowed_roots():
        try:
            p.relative_to(root)
            return True, p, ""
        except Exception:
            pass
    return False, p, f"Path outside allowed roots: {p}"


def _load_allowed_apps() -> dict[str, dict[str, Any]]:
    apps = dict(DEFAULT_ALLOWED_APPS)
    local = os.environ.get("LOCALAPPDATA", "")
    appdata = os.environ.get("APPDATA", "")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    candidates: dict[str, list[tuple[str, Path, list[str] | None]]] = {
        "discord": [("exe_args", Path(local) / "Discord" / "Update.exe", ["--processStart", "Discord.exe"])],
        "spotify": [("exe", Path(appdata) / "Spotify" / "Spotify.exe", None)],
        "vscode": [
            ("exe", Path(local) / "Programs" / "Microsoft VS Code" / "Code.exe", None),
            ("exe", Path(pf) / "Microsoft VS Code" / "Code.exe", None),
        ],
        "visual studio code": [
            ("exe", Path(local) / "Programs" / "Microsoft VS Code" / "Code.exe", None),
            ("exe", Path(pf) / "Microsoft VS Code" / "Code.exe", None),
        ],
        "chrome": [
            ("exe", Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe", None),
            ("exe", Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe", None),
        ],
        "edge": [
            ("exe", Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe", None),
            ("exe", Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe", None),
        ],
        "firefox": [
            ("exe", Path(pf) / "Mozilla Firefox" / "firefox.exe", None),
            ("exe", Path(pf86) / "Mozilla Firefox" / "firefox.exe", None),
        ],
    }
    for name, opts in candidates.items():
        for typ, p, args in opts:
            try:
                if p.exists():
                    apps[name] = {"type": typ, "path": str(p)}
                    if args:
                        apps[name]["args"] = args
                    break
            except Exception:
                pass

    extra_path = os.getenv("JARVIS_ALLOWED_APPS_JSON", "").strip()
    if extra_path:
        try:
            p = Path(extra_path).expanduser().resolve()
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if not isinstance(k, str) or not isinstance(v, dict):
                        continue
                    typ = str(v.get("type", "")).strip().lower()
                    path = str(v.get("path", "")).strip()
                    if typ in {"exe", "uri"} and path:
                        apps[k.strip().lower()] = {"type": typ, "path": path}
                    elif typ == "exe_args" and path and isinstance(v.get("args"), list):
                        apps[k.strip().lower()] = {"type": "exe_args", "path": path, "args": [str(a) for a in v["args"]]}
        except Exception:
            pass
    return apps


def desktop_tool_specs() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "launch_app",
                "description": "Launch an approved application by name on this Windows PC. Only allowlisted/verified apps can be launched.",
                "parameters": {
                    "type": "object",
                    "properties": {"app_name": {"type": "string", "description": "App name, e.g. discord, notepad, calculator, chrome"}},
                    "required": ["app_name"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "open_url",
                "description": "Open a URL in the default browser on this PC.",
                "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "open_path",
                "description": "Open a file or folder with the default Windows application. Path must be within allowed roots.",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_files",
                "description": "Search for files/folders by name within approved directories.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "root": {"type": "string", "description": "Optional approved directory to search within"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_directory",
                "description": "List files/folders in a directory within allowed roots.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_text_file",
                "description": "Read a supported text file within allowed roots.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer", "minimum": 100, "maximum": 20000}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "write_text_file",
                "description": "Create or edit a text file within allowed roots. Overwriting requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "overwrite": {"type": "boolean"},
                        "confirmed": {"type": "boolean", "description": "Must be true only after user confirmation for overwrites/sensitive writes."},
                    },
                    "required": ["path", "content"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "clipboard_get",
                "description": "Get current clipboard text from this PC.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "clipboard_set",
                "description": "Set clipboard text on this PC.",
                "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "send_notification",
                "description": "Send a local desktop notification on this PC.",
                "parameters": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "message": {"type": "string"}},
                    "required": ["message"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_system_info",
                "description": "Read basic system information from this Windows PC.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_volume",
                "description": "Get the current system master volume level on Windows.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "set_volume",
                "description": "Set the Windows system master volume level (0-100). Sensitive action; requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}, "confirmed": {"type": "boolean"}},
                    "required": ["level"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_windows",
                "description": "List visible top-level windows on this PC.",
                "parameters": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "focus_window",
                "description": "Bring a window to foreground by title substring or PID.",
                "parameters": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "pid": {"type": "integer"}},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "close_window",
                "description": "Request a window to close by title substring or PID. Sensitive action; requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "pid": {"type": "integer"}, "confirmed": {"type": "boolean"}},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_processes",
                "description": "List running processes (top by CPU) on this PC.",
                "parameters": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "kill_process",
                "description": "Force stop a process by PID. Sensitive action; requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {"pid": {"type": "integer"}, "confirmed": {"type": "boolean"}},
                    "required": ["pid"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_directory",
                "description": "Create a directory within allowed roots.",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "move_path",
                "description": "Move/rename a file or folder within allowed roots. Sensitive action; requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {"src": {"type": "string"}, "dst": {"type": "string"}, "confirmed": {"type": "boolean"}},
                    "required": ["src", "dst"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "copy_path",
                "description": "Copy a file or folder within allowed roots.",
                "parameters": {
                    "type": "object",
                    "properties": {"src": {"type": "string"}, "dst": {"type": "string"}},
                    "required": ["src", "dst"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "delete_path",
                "description": "Delete a file or folder within allowed roots by sending it to Recycle Bin. Sensitive action; requires confirmation.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}, "confirmed": {"type": "boolean"}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
        },
    ]


def _ps_json(script: str, timeout: int = 20) -> dict[str, Any]:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout).strip()[:500]}
    out = (r.stdout or "").strip()
    if not out:
        return {"ok": True}
    try:
        return {"ok": True, "data": json.loads(out)}
    except Exception:
        return {"ok": True, "data": out}


def _launch_app(app_name: str) -> dict[str, Any]:
    apps = _load_allowed_apps()
    key = (app_name or "").strip().lower()
    # normalize common phrases
    key = re.sub(r"^(open|launch|start)\s+", "", key).strip()
    app = apps.get(key)
    if not app:
        # fuzzy contains match on known keys
        matches = [k for k in apps if key and (key in k or k in key)]
        if len(matches) == 1:
            key = matches[0]
            app = apps[key]
        else:
            return {"ok": False, "error": f"App not in allowlist or not found: {app_name}", "allowed_apps": sorted(apps.keys())}
    typ = app.get("type")
    path = str(app.get("path", ""))
    if typ == "uri":
        if not re.match(r"^[a-z][a-z0-9+\-.]*:", path, re.I):
            return {"ok": False, "error": "Invalid app URI"}
        os.startfile(path)  # type: ignore[attr-defined]
        return {"ok": True, "app": key, "launched": path}
    if typ in {"exe", "exe_args"}:
        p = Path(path)
        if not p.exists():
            return {"ok": False, "error": f"Verified app path not found: {p}"}
        args = app.get("args") if typ == "exe_args" else []
        cmd = [str(p)] + [str(a) for a in (args or [])]
        subprocess.Popen(cmd, cwd=str(p.parent))  # noqa: S603,S607 - allowlisted verified path only
        return {"ok": True, "app": key, "launched": str(p), "args": args or []}
    return {"ok": False, "error": "Unsupported app type"}


def _normalize_agent_response(resp: dict[str, Any], name: str) -> dict[str, Any]:
    if resp.get("ok"):
        result = resp.get("result")
        if isinstance(result, dict):
            out = {"ok": True, **result}
        else:
            out = {"ok": True, "result": result}
        out["agent"] = "rust"
        out["tool"] = name
        return out
    err = resp.get("error")
    if isinstance(err, dict):
        err = err.get("message") or err.get("code") or "Rust agent error"
    err = str(err or "Rust agent error")
    return {"ok": False, "error": err, "agent": "rust", "tool": name, "fallback": bool(resp.get("fallback")), "status": resp.get("status")}


BROKER_COMMANDS = {
    "launch_app", "open_url", "open_path", "list_windows", "focus_window",
    "list_directory", "search_files", "get_system_info",
}


def run_desktop_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if name in BROKER_COMMANDS and agent_enabled():
            cmd = {
                "list_directory": "fs.list",
                "get_system_info": "system.info",
            }.get(name, name)
            agent_resp = call_agent(cmd, args)
            if agent_resp.get("ok"):
                out = _normalize_agent_response(agent_resp, name)
                # shape compat
                if name == "list_directory" and "items" not in out and isinstance(out.get("result"), dict):
                    out.update(out["result"])
                if name == "get_system_info" and "system" not in out:
                    out = {"ok": True, "agent": "rust", "tool": name, "system": out.get("result", out)}
                return out
            if not agent_resp.get("fallback"):
                return _normalize_agent_response(agent_resp, name)
        if name == "launch_app":
            return _launch_app(str(args.get("app_name", "")))
        if name == "open_url":
            url = str(args.get("url", "")).strip()
            if not (url.startswith("http://") or url.startswith("https://")):
                return {"ok": False, "error": "Only http/https URLs are allowed"}
            webbrowser.open(url)
            return {"ok": True, "url": url}
        if name == "open_path":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            if not p.exists():
                return {"ok": False, "error": f"Path not found: {p}"}
            os.startfile(str(p))  # type: ignore[attr-defined]
            return {"ok": True, "path": str(p)}
        if name == "search_files":
            query = str(args.get("query", "")).strip().lower()
            if not query:
                return {"ok": False, "error": "query is required"}
            limit = int(args.get("limit", 20))
            root_arg = args.get("root")
            roots = [_is_allowed(root_arg)[1]] if root_arg else _allowed_roots()
            results = []
            for root in roots:
                if root is None or not root.exists():
                    continue
                # shallow recursive walk with cap
                for dirpath, dirnames, filenames in os.walk(root):
                    # skip noisy/system-ish dirs
                    base = os.path.basename(dirpath).lower()
                    if base in {".git", "node_modules", "__pycache__", "appdata"}:
                        dirnames[:] = []
                        continue
                    for name in dirnames + filenames:
                        if query in name.lower():
                            full = Path(dirpath) / name
                            try:
                                ok, rp, _ = _is_allowed(full)
                                if not ok or rp is None:
                                    continue
                                results.append({"name": name, "path": str(rp), "type": "dir" if rp.is_dir() else "file"})
                                if len(results) >= limit:
                                    return {"ok": True, "query": query, "results": results}
                            except Exception:
                                pass
            return {"ok": True, "query": query, "results": results}
        if name == "list_directory":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            if not p.exists() or not p.is_dir():
                return {"ok": False, "error": f"Not a directory: {p}"}
            limit = int(args.get("limit", 50))
            items = []
            for child in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:limit]:
                items.append({"name": child.name, "path": str(child), "type": "dir" if child.is_dir() else "file"})
            return {"ok": True, "path": str(p), "items": items}
        if name == "read_text_file":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            if not p.exists() or not p.is_file():
                return {"ok": False, "error": f"Not a file: {p}"}
            if p.suffix.lower() not in TEXT_EXTENSIONS and p.name.lower() not in {".env", ".gitignore"}:
                return {"ok": False, "error": f"Unsupported file type for read_text_file: {p.suffix}"}
            max_chars = int(args.get("max_chars", 6000))
            text = p.read_text(encoding="utf-8", errors="replace")
            truncated = len(text) > max_chars
            return {"ok": True, "path": str(p), "content": text[:max_chars], "truncated": truncated}
        if name == "write_text_file":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            if p.suffix.lower() not in TEXT_EXTENSIONS and p.name.lower() not in {".env", ".gitignore"}:
                return {"ok": False, "error": f"Unsupported file type for write_text_file: {p.suffix}"}
            overwrite = bool(args.get("overwrite", False))
            if p.exists() and not overwrite:
                return {"ok": False, "error": f"File exists (set overwrite=true and confirmed=true after user approval): {p}"}
            if p.exists() and overwrite and not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: overwriting an existing file requires confirmed=true after user approval"}
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(args.get("content", "")), encoding="utf-8")
            return {"ok": True, "path": str(p), "bytes": len(str(args.get("content", "")).encode("utf-8"))}
        if name == "clipboard_get":
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()}
            return {"ok": True, "text": r.stdout}
        if name == "clipboard_set":
            text = str(args.get("text", ""))
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"], input=text, capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()}
            return {"ok": True}
        if name == "send_notification":
            title = str(args.get("title") or "CARLA").replace("'", "''")
            message = str(args.get("message") or "").replace("'", "''")
            ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$textNodes = $template.GetElementsByTagName('text')
$textNodes.Item(0).AppendChild($template.CreateTextNode('{title}')) > $null
$textNodes.Item(1).AppendChild($template.CreateTextNode('{message}')) > $null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('CARLA').Show($toast)
"""
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()[:500]}
            return {"ok": True}
        if name == "list_windows":
            limit = int(args.get("limit", 30))
            limit = max(1, min(limit, 100))
            ps = f"Get-Process | Where-Object {{$_.MainWindowTitle}} | Select-Object -First {limit} Id,ProcessName,MainWindowTitle | ConvertTo-Json -Compress"
            res = _ps_json(ps, timeout=15)
            if not res.get("ok"):
                return res
            data = res.get("data", [])
            if isinstance(data, dict):
                data = [data]
            if not isinstance(data, list):
                data = []
            windows = [{"pid": d.get("Id"), "process": d.get("ProcessName"), "title": d.get("MainWindowTitle")} for d in data if isinstance(d, dict)]
            return {"ok": True, "windows": windows}

        if name == "focus_window":
            title = str(args.get("title", "")).strip()
            pid = args.get("pid")
            if not title and not pid:
                return {"ok": False, "error": "title or pid required"}
            if pid is not None:
                ps = f"$p=Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue; if($p -and $p.MainWindowTitle){{ $ws=New-Object -ComObject WScript.Shell; $null=$ws.AppActivate($p.Id); @{{ok=$true;pid=$p.Id;title=$p.MainWindowTitle}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='window not found'}} | ConvertTo-Json -Compress }}"
            else:
                safe = title.replace("'", "''")
                ps = f"$p=Get-Process | Where-Object {{$_.MainWindowTitle -like '*{safe}*'}} | Select-Object -First 1; if($p){{ $ws=New-Object -ComObject WScript.Shell; $null=$ws.AppActivate($p.Id); @{{ok=$true;pid=$p.Id;title=$p.MainWindowTitle}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='window not found'}} | ConvertTo-Json -Compress }}"
            res = _ps_json(ps, timeout=15)
            if not res.get("ok"):
                return res
            data = res.get("data", {})
            if isinstance(data, dict):
                data.setdefault("tool", "focus_window")
                return data
            return {"ok": False, "error": "Unexpected focus_window result"}

        if name == "close_window":
            if not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: close_window requires confirmed=true after user approval"}
            title = str(args.get("title", "")).strip()
            pid = args.get("pid")
            if not title and not pid:
                return {"ok": False, "error": "title or pid required"}
            if pid is not None:
                ps = f"$p=Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue; if($p){{ $ok=$p.CloseMainWindow(); Start-Sleep -Milliseconds 500; @{{ok=[bool]$ok;pid=$p.Id;title=$p.MainWindowTitle;exited=$p.HasExited}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='process not found'}} | ConvertTo-Json -Compress }}"
            else:
                safe = title.replace("'", "''")
                ps = f"$p=Get-Process | Where-Object {{$_.MainWindowTitle -like '*{safe}*'}} | Select-Object -First 1; if($p){{ $ok=$p.CloseMainWindow(); Start-Sleep -Milliseconds 500; @{{ok=[bool]$ok;pid=$p.Id;title=$p.MainWindowTitle;exited=$p.HasExited}} | ConvertTo-Json -Compress }} else {{ @{{ok=$false;error='window not found'}} | ConvertTo-Json -Compress }}"
            res = _ps_json(ps, timeout=20)
            if not res.get("ok"):
                return res
            data = res.get("data", {})
            return data if isinstance(data, dict) else {"ok": False, "error": "Unexpected close_window result"}

        if name == "list_processes":
            limit = int(args.get("limit", 30))
            limit = max(1, min(limit, 100))
            ps = f"Get-Process | Sort-Object CPU -Descending | Select-Object -First {limit} Id,ProcessName,CPU,WorkingSet64,Path | ConvertTo-Json -Compress"
            res = _ps_json(ps, timeout=20)
            if not res.get("ok"):
                return res
            data = res.get("data", [])
            if isinstance(data, dict):
                data = [data]
            if not isinstance(data, list):
                data = []
            procs = []
            for d in data:
                if not isinstance(d, dict):
                    continue
                procs.append({"pid": d.get("Id"), "name": d.get("ProcessName"), "cpu": d.get("CPU"), "memory_bytes": d.get("WorkingSet64"), "path": d.get("Path")})
            return {"ok": True, "processes": procs}

        if name == "kill_process":
            if not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: kill_process requires confirmed=true after user approval"}
            pid = args.get("pid")
            if pid is None:
                return {"ok": False, "error": "pid required"}
            pid = int(pid)
            ps = f"Stop-Process -Id {pid} -Force -ErrorAction Stop; @{{ok=$true;pid={pid}}} | ConvertTo-Json -Compress"
            res = _ps_json(ps, timeout=20)
            if not res.get("ok"):
                return res
            data = res.get("data", {"ok": True, "pid": pid})
            return data if isinstance(data, dict) else {"ok": True, "pid": pid}

        if name == "create_directory":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            p.mkdir(parents=True, exist_ok=True)
            return {"ok": True, "path": str(p), "created": True}

        if name == "move_path":
            if not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: move_path requires confirmed=true after user approval"}
            ok1, src, err1 = _is_allowed(args["src"])
            ok2, dst, err2 = _is_allowed(args["dst"])
            if not ok1 or src is None:
                return {"ok": False, "error": err1}
            if not ok2 or dst is None:
                return {"ok": False, "error": err2}
            if not src.exists():
                return {"ok": False, "error": f"Source not found: {src}"}
            if dst.exists():
                return {"ok": False, "error": f"Destination exists: {dst}"}
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return {"ok": True, "src": str(src), "dst": str(dst), "moved": True}

        if name == "copy_path":
            ok1, src, err1 = _is_allowed(args["src"])
            ok2, dst, err2 = _is_allowed(args["dst"])
            if not ok1 or src is None:
                return {"ok": False, "error": err1}
            if not ok2 or dst is None:
                return {"ok": False, "error": err2}
            if not src.exists():
                return {"ok": False, "error": f"Source not found: {src}"}
            if dst.exists():
                return {"ok": False, "error": f"Destination exists: {dst}"}
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(str(src), str(dst))
            else:
                shutil.copy2(str(src), str(dst))
            return {"ok": True, "src": str(src), "dst": str(dst), "copied": True}

        if name == "delete_path":
            if not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: delete_path requires confirmed=true after user approval"}
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            if not p.exists():
                return {"ok": False, "error": f"Path not found: {p}"}
            ps_path = str(p).replace("'", "''")
            if p.is_dir():
                ps = f"Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('{ps_path}','OnlyErrorDialogs','SendToRecycleBin'); @{{ok=$true}} | ConvertTo-Json -Compress"
            else:
                ps = f"Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{ps_path}','OnlyErrorDialogs','SendToRecycleBin'); @{{ok=$true}} | ConvertTo-Json -Compress"
            res = _ps_json(ps, timeout=20)
            if not res.get("ok"):
                return res
            return {"ok": True, "path": str(p), "recycled": True}

        if name == "get_system_info":
            info = {
                "platform": platform.platform(),
                "system": platform.system(),
                "release": platform.release(),
                "version": platform.version(),
                "machine": platform.machine(),
                "processor": platform.processor(),
                "python": platform.python_version(),
                "user": os.environ.get("USERNAME") or os.environ.get("USER"),
                "hostname": platform.node(),
            }
            return {"ok": True, "system": info}
        if name == "get_volume":
            ps = r"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumerator {}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator { int NotImpl1(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice { int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface); }
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
  int NotImpl1(); int NotImpl2(); int GetChannelCount(out uint pnChannelCount);
  int SetMasterVolumeLevel(float fLevelDB, ref Guid pguidEventContext);
  int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);
  int GetMasterVolumeLevel(out float pfLevelDB);
  int GetMasterVolumeLevelScalar(out float pfLevel);
}
public class Vol {
  public static float Get() {
    var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumerator();
    IMMDevice dev; enumerator.GetDefaultAudioEndpoint(0,1,out dev);
    var iid = typeof(IAudioEndpointVolume).GUID;
    object ep; dev.Activate(ref iid,23,IntPtr.Zero,out ep);
    float v; Guid g = Guid.Empty; ((IAudioEndpointVolume)ep).GetMasterVolumeLevelScalar(out v); return v;
  }
}
"@
[Vol]::Get() | ConvertTo-Json -Compress
"""
            res = _ps_json(ps, timeout=25)
            if not res.get("ok"):
                return res
            try:
                scalar = float(res.get("data"))
                return {"ok": True, "volume": int(round(scalar * 100))}
            except Exception:
                return {"ok": False, "error": f"Could not parse volume: {res.get('data')}"}
        if name == "set_volume":
            if not bool(args.get("confirmed")):
                return {"ok": False, "error": "confirmation required: set_volume requires confirmed=true after user approval"}
            level = int(args.get("level", 0))
            level = max(0, min(100, level))
            scalar = level / 100.0
            ps = f"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumerator {{}}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int NotImpl1(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice); }}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface); }}
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
  int NotImpl1(); int NotImpl2(); int GetChannelCount(out uint pnChannelCount);
  int SetMasterVolumeLevel(float fLevelDB, ref Guid pguidEventContext);
  int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);
  int GetMasterVolumeLevel(out float pfLevelDB);
  int GetMasterVolumeLevelScalar(out float pfLevel);
}}
public class VolSet {{
  public static void Set(float v) {{
    var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumerator();
    IMMDevice dev; enumerator.GetDefaultAudioEndpoint(0,1,out dev);
    var iid = typeof(IAudioEndpointVolume).GUID;
    object ep; dev.Activate(ref iid,23,IntPtr.Zero,out ep);
    Guid g = Guid.Empty; ((IAudioEndpointVolume)ep).SetMasterVolumeLevelScalar(v, ref g);
  }}
}}
"@
[VolSet]::Set([float]{scalar})
"ok" | ConvertTo-Json -Compress
"""
            res = _ps_json(ps, timeout=25)
            if not res.get("ok"):
                return res
            return {"ok": True, "volume": level}
        return {"ok": False, "error": f"Unknown desktop tool: {name}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
