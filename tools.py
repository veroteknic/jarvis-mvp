from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx

import db
from desktop import desktop_tool_specs, run_desktop_tool


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def tool_specs() -> list[dict[str, Any]]:
    """OpenAI-compatible tool schemas."""
    return [
        {
            "type": "function",
            "function": {
                "name": "get_time",
                "description": "Get the current UTC time.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "add_note",
                "description": "Save a note for the user on this device account.",
                "parameters": {
                    "type": "object",
                    "properties": {"content": {"type": "string", "description": "Note content"}},
                    "required": ["content"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_notes",
                "description": "List recent saved notes.",
                "parameters": {
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "add_reminder",
                "description": "Create a reminder. due_at should be an ISO datetime string when known.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string"},
                        "due_at": {"type": "string"},
                    },
                    "required": ["content"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_reminders",
                "description": "List reminders for the current device account.",
                "parameters": {
                    "type": "object",
                    "properties": {"include_done": {"type": "boolean"}},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "complete_reminder",
                "description": "Mark a reminder as done by ID.",
                "parameters": {
                    "type": "object",
                    "properties": {"reminder_id": {"type": "integer"}},
                    "required": ["reminder_id"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "web_search",
                "description": "Search the web for current information. Returns concise results.",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_devices",
                "description": "List devices registered to this Jarvis instance.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "save_memory",
                "description": "Explicitly save a user-approved long-term memory. Only use when the user asks to remember something.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "Memory content to save"},
                        "memory_type": {"type": "string", "description": "fact, preference, goal, or note"},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                    "required": ["content"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_memories",
                "description": "List saved long-term memories for this device/user context.",
                "parameters": {
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "delete_memory",
                "description": "Delete a saved memory by ID when the user asks to forget it.",
                "parameters": {
                    "type": "object",
                    "properties": {"memory_id": {"type": "integer"}},
                    "required": ["memory_id"],
                    "additionalProperties": False,
                },
            },
        },
    ] + desktop_tool_specs()


SENSITIVE_TOOLS = {
    "launch_app", "open_url", "open_path", "read_text_file", "write_text_file",
    "clipboard_get", "clipboard_set", "send_notification", "search_files",
    "get_system_info", "get_volume", "set_volume",
    "list_windows", "focus_window", "close_window", "list_processes", "kill_process",
    "create_directory", "move_path", "copy_path", "delete_path",
}

CONFIRM_REQUIRED = {"set_volume", "close_window", "kill_process", "delete_path", "move_path"}
CONFIRM_IF_OVERWRITE = {"write_text_file"}


def check_tool_permission(name: str, args: dict[str, Any]) -> tuple[bool, str]:
    # Server-side permission check - model cannot bypass.
    if name in {"get_time", "add_note", "list_notes", "add_reminder", "list_reminders", "complete_reminder", "list_devices", "web_search", "list_directory", "search_files", "save_memory", "list_memories", "delete_memory", "get_system_info", "get_volume"}:
        return True, "allowed"
    if name in CONFIRM_IF_OVERWRITE:
        if bool(args.get("overwrite")) and not bool(args.get("confirmed")):
            return False, "confirmation required: overwriting an existing file requires confirmed=true after user approval"
        return True, "allowed_with_caution"
    if name in CONFIRM_REQUIRED:
        if not bool(args.get("confirmed")):
            return False, f"confirmation required: {name} requires confirmed=true after user approval"
        return True, "allowed_with_caution"
    if name in {"launch_app", "open_path", "open_url", "clipboard_set", "send_notification", "clipboard_get", "read_text_file", "list_windows", "focus_window", "close_window", "list_processes", "kill_process", "create_directory", "move_path", "copy_path", "delete_path"}:
        if name == "open_url":
            url = str(args.get("url", ""))
            if not (url.startswith("http://") or url.startswith("https://")):
                return False, "only http/https URLs allowed"
        if name == "kill_process":
            # Never allow force-killing random system-critical processes by name-only heuristics; require pid.
            if not args.get("pid"):
                return False, "kill_process requires pid"
        return True, "allowed_with_caution"
    if name in SENSITIVE_TOOLS:
        return False, "unknown sensitive tool policy"
    return True, "allowed"


async def run_tool(name: str, args: dict[str, Any], device_id: str, user_id: int | None = None) -> str:
    try:
        allowed, reason = check_tool_permission(name, args)
        if not allowed:
            return json.dumps({"ok": False, "error": reason, "permission": "denied", "tool": name})

        if name == "get_time":
            return json.dumps({"utc": utc_now()})
        if name == "add_note":
            note_id = db.add_note(device_id, args["content"], user_id=user_id)
            return json.dumps({"ok": True, "id": note_id, "content": args["content"]})
        if name == "list_notes":
            return json.dumps({"notes": db.list_notes(device_id, int(args.get("limit", 10)), user_id=user_id)})
        if name == "add_reminder":
            reminder_id = db.add_reminder(device_id, args["content"], args.get("due_at"), user_id=user_id)
            return json.dumps({"ok": True, "id": reminder_id, "content": args["content"], "due_at": args.get("due_at")})
        if name == "list_reminders":
            return json.dumps({"reminders": db.list_reminders(device_id, bool(args.get("include_done", False)), user_id=user_id)})
        if name == "complete_reminder":
            ok = db.complete_reminder(device_id, int(args["reminder_id"]), user_id=user_id)
            return json.dumps({"ok": ok, "reminder_id": args["reminder_id"]})
        if name == "list_devices":
            return json.dumps({"devices": db.list_devices(user_id=user_id)})
        if name == "web_search":
            return await web_search(args["query"])
        if name == "save_memory":
            mem = db.add_memory(device_id, args["content"], memory_type=args.get("memory_type", "fact"), source="user_explicit", confidence=float(args.get("confidence", 1.0)), status="confirmed", user_id=user_id)
            return json.dumps({"ok": True, "memory": mem})
        if name == "list_memories":
            return json.dumps({"memories": db.list_memories(device_id, limit=int(args.get("limit", 20)), user_id=user_id)})
        if name == "delete_memory":
            ok = db.delete_memory(device_id, int(args["memory_id"]), user_id=user_id)
            return json.dumps({"ok": ok, "memory_id": args["memory_id"]})
        desktop_names = {
            "launch_app", "open_url", "open_path", "search_files", "list_directory", "read_text_file",
            "write_text_file", "clipboard_get", "clipboard_set", "send_notification",
            "get_system_info", "get_volume", "set_volume",
            "list_windows", "focus_window", "close_window", "list_processes", "kill_process",
            "create_directory", "move_path", "copy_path", "delete_path",
        }
        if name in desktop_names:
            result = run_desktop_tool(name, args)
            result.setdefault("ok", False)
            result["tool"] = name
            try:
                status = "ok" if result.get("ok") else "error"
                if result.get("status") == "denied":
                    status = "denied"
                db.log_action(device_id, name, args, status, confirmed=bool(args.get("confirmed")), result=result, user_id=user_id)
            except Exception:
                pass
            return json.dumps(result)
        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception as e:
        return json.dumps({"error": str(e)})


async def web_search(query: str) -> str:
    """Lightweight web search using DuckDuckGo Instant Answer API (no key required)."""
    url = "https://api.duckduckgo.com/"
    params = {"q": query, "format": "json", "no_redirect": 1, "no_html": 1, "skip_disambig": 1}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        return json.dumps({"query": query, "error": f"search failed: {e}"})

    results = []
    abstract = data.get("AbstractText")
    if abstract:
        results.append({"title": data.get("Heading") or query, "snippet": abstract, "url": data.get("AbstractURL")})
    for topic in data.get("RelatedTopics", [])[:5]:
        if isinstance(topic, dict) and topic.get("Text"):
            results.append({"title": topic.get("Text", "")[:80], "snippet": topic.get("Text"), "url": topic.get("FirstURL")})
    return json.dumps({"query": query, "results": results[:5] or [{"snippet": "No instant results found. Try a more specific query."}]})