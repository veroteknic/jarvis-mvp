from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
from tools import run_tool, tool_specs, utc_now

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")  # fallback

JARVIS_NAME = os.getenv("JARVIS_NAME", "Jarvis")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL")

app = FastAPI(title="Jarvis MVP", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    device_id: str = "web-default"
    device_name: str = "Web Client"
    device_kind: str = "web"


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[dict[str, Any]] = []
    device_id: str


@app.on_event("startup")
def startup() -> None:
    os.environ.setdefault("JARVIS_DB", str(BASE_DIR / "data" / "jarvis.db"))
    db.DB_PATH = Path(os.environ["JARVIS_DB"])
    db.init_db()


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "name": JARVIS_NAME,
        "mode": "llm" if OPENAI_API_KEY else "local",
        "model": OPENAI_MODEL if OPENAI_API_KEY else None,
        "utc": utc_now(),
    }


@app.get("/api/devices")
def devices() -> dict:
    return {"devices": db.list_devices()}


@app.get("/api/notes")
def notes(device_id: str = "web-default", limit: int = 20) -> dict:
    return {"notes": db.list_notes(device_id, limit)}


@app.get("/api/reminders")
def reminders(device_id: str = "web-default", include_done: bool = False) -> dict:
    return {"reminders": db.list_reminders(device_id, include_done)}


@app.get("/api/messages")
def messages(device_id: str = "web-default", limit: int = 50) -> dict:
    return {"messages": db.get_recent_messages(device_id, limit)}


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    db.upsert_device(req.device_id, req.device_name, req.device_kind)
    db.add_message(req.device_id, "user", req.message)

    if OPENAI_API_KEY:
        reply, calls = await chat_with_llm(req)
    else:
        reply, calls = await chat_local(req)

    db.add_message(req.device_id, "assistant", reply)
    return ChatResponse(reply=reply, tool_calls=calls, device_id=req.device_id)


SYSTEM_PROMPT = """You are {name}, a personal AI assistant running locally on the user's devices. You are NOT a fictional character.
Be concise, helpful, and action-oriented. Only use tools when the user asks for something that needs them (notes, reminders, time, search, devices).
For casual greetings or conversation, reply naturally without tools.
If an action is destructive or sensitive, ask for confirmation before taking it.
Current UTC time: {utc}
Device: {device_name} ({device_kind}, id={device_id})
"""


async def chat_with_llm(req: ChatRequest) -> tuple[str, list[dict[str, Any]]]:
    try:
        from openai import AsyncOpenAI
    except Exception as e:
        return (f"LLM client unavailable ({e}). Falling back to local mode.\n\n" + (await chat_local(req))[0], [])

    kwargs = {"api_key": OPENAI_API_KEY}
    if OPENAI_BASE_URL:
        kwargs["base_url"] = OPENAI_BASE_URL
    client = AsyncOpenAI(**kwargs)

    history = db.get_recent_messages(req.device_id, limit=20)
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT.format(
                name=JARVIS_NAME,
                utc=utc_now(),
                device_name=req.device_name,
                device_kind=req.device_kind,
                device_id=req.device_id,
            ),
        }
    ]
    for m in history:
        messages.append({"role": m["role"], "content": m["content"]})

    calls_log: list[dict[str, Any]] = []
    for _ in range(6):
        resp = await client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            tools=tool_specs(),
            tool_choice="auto",
            temperature=0.3,
        )
        msg = resp.choices[0].message
        if msg.tool_calls:
            messages.append(msg.model_dump(exclude_none=True))
            for tc in msg.tool_calls:
                fn = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                # Normalize malformed tool args from small/local models
                if isinstance(args, dict):
                    if "parameters" in args and isinstance(args["parameters"], dict):
                        args = args["parameters"]
                    if "arguments" in args and isinstance(args["arguments"], dict):
                        args = args["arguments"]
                    # Heuristic: map common wrong keys to expected keys
                    key_map = {
                        "web_search": ["query", "q", "search", "text", "value", "input"],
                        "add_note": ["content", "text", "note", "value", "message"],
                        "add_reminder": ["content", "text", "reminder", "value", "message"],
                        "complete_reminder": ["reminder_id", "id", "reminderId"],
                        "list_notes": ["limit"],
                        "list_reminders": ["include_done"],
                    }
                    expected = key_map.get(fn, [])
                    for k in expected:
                        if k in args:
                            break
                    else:
                        # no expected key found; try to salvage first string/int value
                        for v in args.values():
                            if isinstance(v, (str, int, bool)) and not isinstance(v, bool):
                                if fn in ("web_search",) and "query" not in args:
                                    args = {"query": str(v)}
                                elif fn in ("add_note", "add_reminder") and "content" not in args:
                                    args = {"content": str(v)}
                                elif fn == "complete_reminder" and "reminder_id" not in args:
                                    try:
                                        args = {"reminder_id": int(v)}
                                    except Exception:
                                        pass
                                break
                result = await run_tool(fn, args, req.device_id)
                calls_log.append({"tool": fn, "args": args, "result": json.loads(result) if result.startswith("{") else result})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
            continue
        return (msg.content or "I completed the action.", calls_log)

    return ("I hit the tool-step limit while working on that request. Please try a simpler request.", calls_log)


async def chat_local(req: ChatRequest) -> tuple[str, list[dict[str, Any]]]:
    text = req.message.strip()
    low = text.lower()
    calls: list[dict[str, Any]] = []

    async def do(name: str, args: dict[str, Any]) -> Any:
        raw = await run_tool(name, args, req.device_id)
        parsed = json.loads(raw)
        calls.append({"tool": name, "args": args, "result": parsed})
        return parsed

    if any(k in low for k in ["what time", "current time", "time now", "utc time"]):
        r = await do("get_time", {})
        return (f"The current time is {r.get('utc')}.", calls)

    m = re.match(r"^(?:add|save|create)\s+note[:\s]+(.+)$", text, re.I)
    if m:
        r = await do("add_note", {"content": m.group(1).strip()})
        return (f"Saved note #{r.get('id')}: {r.get('content')}", calls)

    if "list notes" in low or "show notes" in low or low == "notes":
        r = await do("list_notes", {"limit": 10})
        items = r.get("notes", [])
        if not items:
            return ("You have no saved notes.", calls)
        lines = [f"#{n['id']}: {n['content']}" for n in items]
        return ("Your recent notes:\n" + "\n".join(lines), calls)

    m = re.match(r"^(?:remind me to|add reminder|create reminder)[:\s]+(.+)$", text, re.I)
    if m:
        content = m.group(1).strip()
        due_at = None
        # naive "at <time>" extraction
        at = re.search(r"\s+at\s+(.+)$", content, re.I)
        if at:
            due_at = at.group(1).strip()
            content = content[: at.start()].strip()
        r = await do("add_reminder", {"content": content, "due_at": due_at})
        return (f"Reminder #{r.get('id')} set: {r.get('content')}" + (f" (due {due_at})" if due_at else ""), calls)

    if "list reminders" in low or "show reminders" in low or low == "reminders":
        r = await do("list_reminders", {"include_done": "all" in low})
        items = r.get("reminders", [])
        if not items:
            return ("You have no active reminders.", calls)
        lines = []
        for n in items:
            status = "done" if n.get("done") else "open"
            due = f" due {n['due_at']}" if n.get("due_at") else ""
            lines.append(f"#{n['id']} [{status}]: {n['content']}{due}")
        return ("Your reminders:\n" + "\n".join(lines), calls)

    m = re.match(r"^(?:complete|done|finish)\s+reminder\s+#?(\d+)$", text, re.I)
    if m:
        rid = int(m.group(1))
        r = await do("complete_reminder", {"reminder_id": rid})
        if r.get("ok"):
            return (f"Marked reminder #{rid} as done.", calls)
        return (f"I couldn't find an open reminder #{rid}.", calls)

    if "devices" in low and ("list" in low or "show" in low or low == "devices"):
        r = await do("list_devices", {})
        items = r.get("devices", [])
        if not items:
            return ("No devices registered yet.", calls)
        lines = [f"{d['name']} ({d['kind']}, id={d['id']}, last seen {d['last_seen']})" for d in items]
        return ("Registered devices:\n" + "\n".join(lines), calls)

    m = re.match(r"^(?:search|look up|find)\s+(.+)$", text, re.I)
    if m or low.startswith("search:"):
        query = m.group(1).strip() if m else text.split(":", 1)[1].strip()
        r = await do("web_search", {"query": query})
        results = r.get("results", [])
        if not results:
            return (f"No results found for '{query}'.", calls)
        lines = []
        for i, item in enumerate(results[:5], 1):
            snippet = item.get("snippet") or item.get("title") or ""
            url = item.get("url") or ""
            lines.append(f"{i}. {snippet}" + (f"\n   {url}" if url else ""))
        return (f"Search results for '{query}':\n" + "\n".join(lines), calls)

    m = re.match(r"^(?:open url|open)\s+(https?://\S+)$", text, re.I)
    if m:
        r = await do("open_url", {"url": m.group(1).strip()})
        return (f"Opened {r.get('url')}" if r.get("ok") else f"Failed to open URL: {r.get('error')}", calls)

    m = re.match(r"^(?:open path|open folder|open file)\s+(.+)$", text, re.I)
    if m:
        r = await do("open_path", {"path": m.group(1).strip().strip('"')})
        return (f"Opened {r.get('path')}" if r.get("ok") else f"Failed to open path: {r.get('error')}", calls)

    m = re.match(r"^(?:list dir|list directory|ls)\s+(.+)$", text, re.I)
    if m:
        r = await do("list_directory", {"path": m.group(1).strip().strip('"'), "limit": 50})
        if not r.get("ok"):
            return (f"Failed to list directory: {r.get('error')}", calls)
        items = r.get("items", [])
        lines = [f"[{'D' if i['type']=='dir' else 'F'}] {i['name']}" for i in items[:30]]
        return (f"Directory {r.get('path')}:\n" + ("\n".join(lines) if lines else "(empty)"), calls)

    m = re.match(r"^(?:read file)\s+(.+)$", text, re.I)
    if m:
        r = await do("read_text_file", {"path": m.group(1).strip().strip('"'), "max_chars": 4000})
        if not r.get("ok"):
            return (f"Failed to read file: {r.get('error')}", calls)
        return (f"File {r.get('path')}:\n\n{r.get('content', '')}", calls)

    m = re.match(r"^(?:notify|send notification)\s*[:\-]\s*(.+)$", text, re.I)
    if m:
        r = await do("send_notification", {"title": "Jarvis", "message": m.group(1).strip()})
        return ("Notification sent." if r.get("ok") else f"Notification failed: {r.get('error')}", calls)

    # Default help
    return (
        "I'm running in local mode (no LLM API key configured). I can help with:\n"
        "- `what time is it`\n"
        "- `add note: ...` / `list notes`\n"
        "- `remind me to ... at <time>` / `list reminders` / `complete reminder <id>`\n"
        "- `search <query>`\n"
        "- `list devices`\n"
        "- `open https://...` / `open path <path>`\n"
        "- `list dir <path>` / `read file <path>`\n"
        "- `notify: <message>`\n\n"
        "Set OPENAI_API_KEY in jarvis/.env for full conversational AI.",
        calls,
    )


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")