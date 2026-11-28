from __future__ import annotations

import os
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

# Safety: restrict file operations to these roots by default.
DEFAULT_ALLOWED_ROOTS = [
    Path.home(),
    Path(__file__).resolve().parent,
]


def _allowed_roots() -> list[Path]:
    extra = os.getenv("JARVIS_ALLOWED_ROOTS", "")
    roots = list(DEFAULT_ALLOWED_ROOTS)
    for part in extra.split(os.pathsep):
        part = part.strip()
        if part:
            roots.append(Path(part).expanduser())
    # dedupe, resolve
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
    roots = _allowed_roots()
    for root in roots:
        try:
            p.relative_to(root)
            return True, p, ""
        except Exception:
            pass
    return False, p, f"Path outside allowed roots: {p}"


def desktop_tool_specs() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "open_url",
                "description": "Open a URL in the default browser on this PC.",
                "parameters": {
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "open_path",
                "description": "Open a file or folder with the default Windows application. Path must be within allowed roots.",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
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
                "description": "Read a text file within allowed roots.",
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
                "description": "Write a text file within allowed roots. Use with care; overwrites existing file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "overwrite": {"type": "boolean"},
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
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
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
    ]


def run_desktop_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "open_url":
            url = args["url"].strip()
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
            os.startfile(str(p))  # Windows
            return {"ok": True, "path": str(p)}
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
            max_chars = int(args.get("max_chars", 6000))
            text = p.read_text(encoding="utf-8", errors="replace")
            truncated = len(text) > max_chars
            return {"ok": True, "path": str(p), "content": text[:max_chars], "truncated": truncated}
        if name == "write_text_file":
            ok, p, err = _is_allowed(args["path"])
            if not ok or p is None:
                return {"ok": False, "error": err}
            overwrite = bool(args.get("overwrite", False))
            if p.exists() and not overwrite:
                return {"ok": False, "error": f"File exists (set overwrite=true to replace): {p}"}
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"], encoding="utf-8")
            return {"ok": True, "path": str(p), "bytes": len(args["content"].encode("utf-8"))}
        if name == "clipboard_get":
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()}
            return {"ok": True, "text": r.stdout}
        if name == "clipboard_set":
            text = args["text"]
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"], input=text, capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()}
            return {"ok": True}
        if name == "send_notification":
            title = (args.get("title") or "Jarvis").replace("'", "''")
            message = (args.get("message") or "").replace("'", "''")
            ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$textNodes = $template.GetElementsByTagName('text')
$textNodes.Item(0).AppendChild($template.CreateTextNode('{title}')) > $null
$textNodes.Item(1).AppendChild($template.CreateTextNode('{message}')) > $null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Jarvis').Show($toast)
"""
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout).strip()[:500]}
            return {"ok": True}
        return {"ok": False, "error": f"Unknown desktop tool: {name}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}