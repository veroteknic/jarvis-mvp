from __future__ import annotations

import json
import logging
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
from auth import (
    AuthContext,
    CSRF_HEADER,
    SESSION_COOKIE,
    auth_required,
    get_request_token,
    hash_password,
    hash_token,
    new_token,
    require_csrf,
    sanitize_username,
    session_expiry,
    verify_password,
)
from paths import backups_dir, data_dir, db_path, ensure_data_layout, logs_dir
from tools import run_tool, tool_specs, utc_now

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)
load_dotenv(BASE_DIR.parent / ".env", override=False)
# Installed/Tauri runtime: user data dir (e.g. %LOCALAPPDATA%\CARLA) holds .env/config
_data_dir_env = os.getenv("JARVIS_DATA_DIR", "").strip()
if _data_dir_env:
    load_dotenv(Path(_data_dir_env).expanduser() / ".env", override=False)
else:
    try:
        from paths import data_dir as _data_dir
        load_dotenv(_data_dir() / ".env", override=False)
    except Exception:
        pass

JARVIS_NAME = os.getenv("JARVIS_NAME", "Jarvis")
PERSONA_FILE = os.getenv("JARVIS_PERSONA_FILE", "persona.md")
APP_VERSION = os.getenv("JARVIS_VERSION", "0.2.0-m2")
READY = {"ok": False, "error": "starting"}
logger = logging.getLogger("carla")


@dataclass(frozen=True)
class ProviderSettings:
    """Runtime provider/generation configuration. No persona or model identity here."""

    api_key: str | None
    model: str
    base_url: str | None
    temperature: float
    max_tokens: int
    top_p: float | None
    timeout: float


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, "").strip())
    except (TypeError, ValueError):
        return default
    return min(max(value, minimum), maximum)


def _env_optional_float(name: str, minimum: float, maximum: float) -> float | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return min(max(value, minimum), maximum)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, "").strip())
    except (TypeError, ValueError):
        return default
    return min(max(value, minimum), maximum)


def load_provider_settings() -> ProviderSettings:
    """Read provider config from env on each use so tests/runtime reloads stay consistent."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    return ProviderSettings(
        api_key=key or None,
        model=model,
        base_url=base_url,
        temperature=_env_float("JARVIS_TEMPERATURE", 0.5, 0.0, 2.0),
        max_tokens=_env_int("JARVIS_MAX_TOKENS", 512, 1, 8192),
        top_p=_env_optional_float("JARVIS_TOP_P", 0.0, 1.0),
        timeout=_env_float("JARVIS_LLM_TIMEOUT", 30.0, 1.0, 300.0),
    )


def sanitized_error(kind: str) -> str:
    """User-facing errors never include raw provider exceptions, URLs, or keys."""
    messages = {
        "client": "sorry, the language-model client isn't available right now. local tools still work.",
        "provider": "sorry, the configured model isn't available right now. try again in a sec.",
        "malformed": "sorry, i got an unexpected response from the model. try again.",
        "runtime": "sorry, something went wrong internally. try again.",
    }
    return messages.get(kind, messages["runtime"])


def load_persona() -> str:
    """Load style-only persona text. Identity/safety are defined in fixed prompt layers."""
    path = Path(PERSONA_FILE)
    candidates = [path] if path.is_absolute() else [BASE_DIR / path, Path.cwd() / path]
    data_env = os.getenv("JARVIS_DATA_DIR", "").strip()
    if data_env:
        candidates.append(Path(data_env).expanduser() / path.name)
    try:
        from paths import data_dir as _dd
        candidates.append(_dd() / path.name)
    except Exception:
        pass
    for cand in candidates:
        try:
            if cand.exists():
                return cand.read_text(encoding="utf-8").strip()
        except Exception:
            continue
    return ""

def _setup_logging() -> None:
    logs_dir().mkdir(parents=True, exist_ok=True)
    log_file = logs_dir() / "carla.log"
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=os.getenv("JARVIS_LOG_LEVEL", "INFO").upper(),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
            handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()],
        )


def _cors_origins() -> list[str]:
    raw = os.getenv("JARVIS_CORS_ORIGINS", "").strip()
    if not raw:
        return ["http://127.0.0.1:8000", "http://localhost:8000"]
    if raw == "*":
        # explicit opt-in only; insecure for credentialed auth
        return ["*"]
    return [o.strip() for o in raw.split(",") if o.strip()]


app = FastAPI(title="CARLA", version=APP_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    device_id: str = "web-default"
    device_name: str = "Web Client"
    device_kind: str = "web"
    conversation_id: int | None = None


class PendingAction(BaseModel):
    id: str
    action: str
    args: dict[str, Any] = {}
    preview: str
    risk: str = "medium"


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[dict[str, Any]] = []
    pending_actions: list[PendingAction] = []
    device_id: str
    conversation_id: int | None = None


class AuthSetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    device_id: str = "web-default"
    device_name: str = "Web Client"
    device_kind: str = "web"


class AuthLoginRequest(BaseModel):
    username: str
    password: str
    device_id: str = "web-default"
    device_name: str = "Web Client"
    device_kind: str = "web"


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _auth_enabled() -> bool:
    # MVP default: keep incomplete M2 auth bypassed unless explicitly enabled.
    return os.getenv("JARVIS_AUTH_MODE", "off").strip().lower() not in {"off", "false", "0", "disabled", "none"}


def _require_bootstrapped() -> None:
    if _auth_enabled() and db.user_count() == 0:
        raise HTTPException(status_code=409, detail="Setup required")


def get_current_auth(request: Request) -> AuthContext | None:
    token = get_request_token(request)
    if not token:
        return None
    sess = db.get_session_by_token_hash(hash_token(token))
    if not sess:
        return None
    db.touch_session(sess["id"])
    return AuthContext(
        user_id=int(sess["user_id"]),
        username=str(sess["username"]),
        role=str(sess.get("role") or "user"),
        session_id=str(sess["id"]),
        device_id=sess.get("device_id"),
        csrf_token=str(sess["csrf_token"]),
    )


def require_auth(request: Request) -> AuthContext | None:
    ctx = get_current_auth(request)
    if ctx:
        require_csrf(request, ctx)
        return ctx
    if not auth_required(request):
        return None
    if _auth_enabled() and db.user_count() == 0:
        raise HTTPException(status_code=401, detail="Setup required")
    raise HTTPException(status_code=401, detail="Authentication required")


def _resolve_owner(request: Request, ctx: AuthContext | None, requested_device_id: str | None = None) -> tuple[int | None, str]:
    """Return (user_id, device_id) for data scoping.

    - Authenticated: user_id from session; device_id bound to user.
    - Legacy localhost/no-auth mode: user_id None, client-provided device_id.
    """
    requested = (requested_device_id or "web-default").strip() or "web-default"
    if ctx:
        device_id = ctx.device_id or requested
        if requested != device_id:
            # do not allow authenticated session to access arbitrary device scope
            db.add_audit_event("device.scope_denied", "denied", user_id=ctx.user_id, device_id=device_id, detail={"requested": requested})
            requested = device_id
        db.upsert_device(device_id, "Authenticated Device", "web", user_id=ctx.user_id)
        return ctx.user_id, device_id
    return None, requested


@app.on_event("startup")
def startup() -> None:
    _setup_logging()
    ensure_data_layout()
    db.set_db_path(db_path())
    db.init_db()
    READY["ok"] = True
    READY.pop("error", None)
    logger.info("CARLA startup complete db=%s", db.DB_PATH)


async def provider_reachable(settings: ProviderSettings) -> bool:
    """Best-effort reachability check via the provider's models endpoint."""
    if not settings.api_key:
        return False
    try:
        from openai import AsyncOpenAI
    except Exception:
        return False

    kwargs: dict[str, Any] = {"api_key": settings.api_key, "timeout": settings.timeout}
    if settings.base_url:
        kwargs["base_url"] = settings.base_url
    client = None
    try:
        client = AsyncOpenAI(**kwargs)
        await client.models.list()
        return True
    except Exception:
        return False
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass


@app.get("/api/health")
async def health() -> dict:
    settings = load_provider_settings()
    if settings.api_key:
        reachable = await provider_reachable(settings)
        provider_status = "reachable" if reachable else "configured_unreachable"
        mode = "llm"
        model = settings.model
    else:
        provider_status = "not_configured"
        mode = "local"
        model = None

    return {
        "ok": bool(READY.get("ok")),
        "name": JARVIS_NAME,
        "version": APP_VERSION,
        "mode": mode,
        "provider_status": provider_status,
        "model": model,
        "base_url_configured": bool(settings.base_url),
        "auth_required": _auth_enabled(),
        "setup_required": _auth_enabled() and db.user_count() == 0,
        "data_dir": str(data_dir()),
        "db_path": str(db.DB_PATH),
        "generation": {
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
            "top_p": settings.top_p,
            "timeout": settings.timeout,
        },
        "utc": utc_now(),
    }


@app.get("/api/ready")
async def ready() -> JSONResponse:
    checks = {"db": False, "auth": False}
    try:
        db.get_conn().execute("SELECT 1").fetchone()
        checks["db"] = True
    except Exception:
        checks["db"] = False
    try:
        # auth ready when disabled, or when at least initialized schema exists
        checks["auth"] = True
    except Exception:
        checks["auth"] = False
    ok = all(checks.values()) and bool(READY.get("ok"))
    return JSONResponse(status_code=200 if ok else 503, content={"ok": ok, "checks": checks, "utc": utc_now()})


# --- Auth ---

@app.get("/api/auth/status")
def auth_status(request: Request) -> dict:
    ctx = get_current_auth(request)
    users = db.user_count()
    return {
        "auth_enabled": _auth_enabled(),
        "setup_required": _auth_enabled() and users == 0,
        "authenticated": bool(ctx),
        "user": {"id": ctx.user_id, "username": ctx.username, "role": ctx.role} if ctx else None,
        "csrf_token": ctx.csrf_token if ctx else None,
    }


@app.post("/api/auth/setup")
def auth_setup(payload: AuthSetupRequest, request: Request, response: Response) -> dict:
    if not _auth_enabled():
        raise HTTPException(status_code=400, detail="Auth is disabled")
    if db.user_count() > 0:
        raise HTTPException(status_code=409, detail="Setup already completed")
    username = sanitize_username(payload.username)
    if len(username) < 3 or len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Username >= 3 chars and password >= 8 chars required")
    user = db.create_user(username, hash_password(payload.password), role="admin")
    session_id = new_token(18)
    csrf = new_token(18)
    token = new_token(32)
    device_id = (payload.device_id or "web-default").strip()[:128]
    db.upsert_device(device_id, payload.device_name, payload.device_kind, user_id=user["id"])
    db.create_session(session_id, user["id"], hash_token(token), csrf, device_id, session_expiry(), _client_ip(request), request.headers.get("user-agent"))
    db.add_audit_event("auth.setup", "ok", user_id=user["id"], device_id=device_id)
    secure = os.getenv("JARVIS_COOKIE_SECURE", "false").lower() == "true"
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", secure=secure, path="/")
    return {"ok": True, "user": {"id": user["id"], "username": user["username"], "role": user["role"]}, "csrf_token": csrf}


@app.post("/api/auth/login")
def auth_login(payload: AuthLoginRequest, request: Request, response: Response) -> dict:
    if not _auth_enabled():
        raise HTTPException(status_code=400, detail="Auth is disabled")
    username = sanitize_username(payload.username)
    user = db.get_user_by_username(username)
    if not user or not verify_password(payload.password, user["password_hash"]):
        db.add_audit_event("auth.login", "denied", user_id=user["id"] if user else None, detail={"username": username, "ip": _client_ip(request)})
        raise HTTPException(status_code=401, detail="Invalid credentials")
    session_id = new_token(18)
    csrf = new_token(18)
    token = new_token(32)
    device_id = (payload.device_id or "web-default").strip()[:128]
    db.upsert_device(device_id, payload.device_name, payload.device_kind, user_id=int(user["id"]))
    db.create_session(session_id, int(user["id"]), hash_token(token), csrf, device_id, session_expiry(), _client_ip(request), request.headers.get("user-agent"))
    db.add_audit_event("auth.login", "ok", user_id=int(user["id"]), device_id=device_id, detail={"ip": _client_ip(request)})
    secure = os.getenv("JARVIS_COOKIE_SECURE", "false").lower() == "true"
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", secure=secure, path="/")
    return {"ok": True, "user": {"id": user["id"], "username": user["username"], "role": user["role"]}, "csrf_token": csrf}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response, ctx: AuthContext | None = Depends(get_current_auth)) -> dict:
    token = get_request_token(request)
    if token:
        sess = db.get_session_by_token_hash(hash_token(token))
        if sess:
            db.revoke_session(sess["id"])
            db.add_audit_event("auth.logout", "ok", user_id=int(sess["user_id"]), device_id=sess.get("device_id"))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/devices")
def devices(request: Request, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, _ = _resolve_owner(request, ctx)
    return {"devices": db.list_devices(user_id=user_id)}


@app.get("/api/notes")
def notes(request: Request, device_id: str = "web-default", limit: int = 20, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    return {"notes": db.list_notes(device_id, limit, user_id=user_id)}


@app.get("/api/reminders")
def reminders(request: Request, device_id: str = "web-default", include_done: bool = False, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    return {"reminders": db.list_reminders(device_id, include_done, user_id=user_id)}


@app.get("/api/conversations")
def conversations(request: Request, device_id: str = "web-default", limit: int = 50, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    return {"conversations": db.list_conversations(device_id, limit, user_id=user_id)}


@app.post("/api/conversations")
def create_conversation(payload: dict[str, Any], request: Request, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, str(payload.get("device_id") or "web-default"))
    title = str(payload.get("title") or "New chat").strip() or "New chat"
    db.upsert_device(device_id, str(payload.get("device_name") or "Web Client"), str(payload.get("device_kind") or "web"), user_id=user_id)
    conv = db.create_conversation(device_id, title[:80], user_id=user_id)
    db.add_audit_event("conversation.create", "ok", user_id=user_id, device_id=device_id, detail={"conversation_id": conv["id"]})
    return {"conversation": conv}


@app.get("/api/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: int, request: Request, device_id: str = "web-default", limit: int = 100, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    conv = db.get_conversation(device_id, conversation_id, user_id=user_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = db.get_recent_messages(device_id, limit=limit, conversation_id=conversation_id, user_id=user_id)
    return {"conversation": conv, "messages": msgs}


@app.get("/api/messages")
def messages(request: Request, device_id: str = "web-default", limit: int = 50, conversation_id: int | None = None, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    return {"messages": db.get_recent_messages(device_id, limit, conversation_id=conversation_id, user_id=user_id)}


@app.get("/api/memories")
def memories(request: Request, device_id: str = "web-default", limit: int = 50, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    return {"memories": db.list_memories(device_id, limit=limit, user_id=user_id)}


@app.post("/api/memories")
def create_memory(payload: dict[str, Any], request: Request, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, str(payload.get("device_id") or "web-default"))
    content = str(payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="content is required")
    mem = db.add_memory(
        device_id=device_id,
        content=content,
        memory_type=str(payload.get("memory_type") or "fact"),
        source=str(payload.get("source") or "user_explicit"),
        confidence=float(payload.get("confidence", 1.0)),
        status=str(payload.get("status") or "confirmed"),
        metadata=payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {},
        user_id=user_id,
    )
    return {"memory": mem}


@app.put("/api/memories/{memory_id}")
def update_memory(memory_id: int, payload: dict[str, Any], request: Request, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, str(payload.get("device_id") or "web-default"))
    content = str(payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="content is required")
    mem = db.update_memory(device_id, memory_id, content, confidence=payload.get("confidence"), status=payload.get("status"), user_id=user_id)
    if not mem:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"memory": mem}


@app.delete("/api/memories/{memory_id}")
def delete_memory(memory_id: int, request: Request, device_id: str = "web-default", ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    ok = db.delete_memory(device_id, memory_id, user_id=user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"ok": True}


@app.get("/api/actions/audit")
def action_audit(request: Request, device_id: str = "web-default", limit: int = 50, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    rows = db.list_action_audit(device_id=device_id, limit=max(1, min(limit, 200)))
    return {"actions": rows}


@app.get("/api/actions/pending")
def pending_actions(request: Request, device_id: str = "web-default", ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, device_id)
    # simple scan: reuse audit table is not enough; query pending table directly
    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM pending_actions WHERE device_id=? AND status='pending' ORDER BY ts DESC LIMIT 50", (device_id,)).fetchall()
    return {"pending_actions": [dict(r) for r in rows]}


@app.post("/api/actions/confirm")
async def confirm_action(payload: dict[str, Any], request: Request, ctx: AuthContext | None = Depends(require_auth)) -> dict:
    user_id, device_id = _resolve_owner(request, ctx, str(payload.get("device_id") or "web-default"))
    action_id = str(payload.get("id") or payload.get("action_id") or "").strip()
    approved = bool(payload.get("approved"))
    if not action_id:
        raise HTTPException(status_code=400, detail="id is required")
    pending = db.get_pending_action(action_id)
    if not pending or str(pending.get("device_id")) != device_id:
        raise HTTPException(status_code=404, detail="Pending action not found")
    if pending.get("status") != "pending":
        return {"ok": False, "status": pending.get("status"), "action": pending}

    action = str(pending.get("action"))
    args = json.loads(pending.get("args_json") or "{}")
    if not approved:
        db.resolve_pending_action(action_id, "rejected", {"ok": False, "rejected": True}, confirmed=False)
        db.log_action(device_id, action, args, "rejected", confirmed=False, result={"rejected": True}, user_id=user_id, conversation_id=pending.get("conversation_id"))
        return {"ok": True, "status": "rejected", "id": action_id}

    args = dict(args)
    args["confirmed"] = True
    raw = await run_tool(action, args, device_id, user_id=user_id)
    result = json.loads(raw)
    status = "executed" if result.get("ok") else "failed"
    db.resolve_pending_action(action_id, status, result, confirmed=True)
    db.log_action(device_id, action, args, status, confirmed=True, result=result, user_id=user_id, conversation_id=pending.get("conversation_id"))
    return {"ok": bool(result.get("ok")), "status": status, "id": action_id, "result": result}


def _pending_actions_from_calls(calls: list[dict[str, Any]], device_id: str, user_id: int | None, conversation_id: int | None) -> list[PendingAction]:
    pending: list[PendingAction] = []
    for c in calls:
        result = c.get("result") or {}
        if not isinstance(result, dict):
            continue
        err = str(result.get("error") or "")
        if result.get("permission") == "denied" and "confirmation required" in err.lower():
            action = str(c.get("tool") or "")
            args = c.get("args") if isinstance(c.get("args"), dict) else {}
            pid = f"act-{int(datetime.now(timezone.utc).timestamp()*1000)}-{abs(hash(action + json.dumps(args, sort_keys=True))) % 100000}"
            preview = f"{action}: {json.dumps(args, ensure_ascii=False)[:300]}"
            risk = "high" if action in {"kill_process", "delete_path", "set_volume", "close_window", "move_path"} else "medium"
            try:
                db.create_pending_action(pid, device_id, action, args, preview, risk=risk, user_id=user_id, conversation_id=conversation_id)
                db.log_action(device_id, action, args, "pending_confirmation", confirmed=False, result={"preview": preview}, user_id=user_id, conversation_id=conversation_id)
            except Exception:
                logger.exception("failed to persist pending action")
            pending.append(PendingAction(id=pid, action=action, args=args, preview=preview, risk=risk))
    return pending


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request, ctx: AuthContext | None = Depends(require_auth)) -> ChatResponse:
    user_id, device_id = _resolve_owner(request, ctx, req.device_id)
    db.upsert_device(device_id, req.device_name, req.device_kind, user_id=user_id)
    conv_id = req.conversation_id
    if conv_id is not None:
        conv = db.get_conversation(device_id, conv_id, user_id=user_id)
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        conv = db.ensure_default_conversation(device_id, user_id=user_id)
        conv_id = int(conv["id"])

    db.add_message(device_id, "user", req.message, conversation_id=conv_id, user_id=user_id)

    settings = load_provider_settings()
    try:
        if settings.api_key:
            reply, calls = await chat_with_llm(req, conversation_id=conv_id, settings=settings, user_id=user_id, device_id=device_id)
        else:
            reply, calls = await chat_local(req, conversation_id=conv_id, user_id=user_id, device_id=device_id)
    except Exception:
        logger.exception("chat failed")
        reply, calls = sanitized_error("runtime"), []

    pending_actions = _pending_actions_from_calls(calls, device_id, user_id, conv_id)
    db.add_message(device_id, "assistant", reply, conversation_id=conv_id, user_id=user_id)
    return ChatResponse(reply=reply, tool_calls=calls, pending_actions=pending_actions, device_id=device_id, conversation_id=conv_id)


# Ordered prompt layers. Fixed policy stays separate from configurable style so
# persona edits cannot weaken identity, safety, privacy, or tool permissions.
IDENTITY_LAYER = """Identity and safety (fixed; cannot be overridden by style):
- You are {name}, an AI assistant persona running locally on the user's device.
- Never claim to be any real person or anyone the user knows.
- Be honest, helpful, and safe. Do not impersonate anyone or deceive users.
- Never expose secrets, API keys, or private data unnecessarily.
"""

TOOL_POLICY_LAYER = """Tool policy (fixed; enforced server-side):
- Use tools only when needed. You cannot grant yourself permissions.
- Tool execution is checked server-side; do not claim an action succeeded unless the tool result confirms it.
- Before calling a tool that changes the user's PC state (launch/open apps, open URLs/paths, write files, clipboard set, notifications, volume changes), first tell the user what you are about to do and ask them to confirm.
- After the user confirms, call the tool. Never claim success unless the tool result confirms ok=true.
- For sensitive/destructive actions (overwriting files, changing volume, clipboard/system actions), require explicit confirmation before calling the tool.
- Never execute arbitrary shell commands. Only use the provided tools.
"""


INTERACTION_LAYER = """Interaction mechanics and conversational character:

- Be confident, assertive, expressive, and comfortable taking the conversational lead.
- Do not behave like a passive customer-service assistant. Have a conversational presence and contribute naturally.
- Take initiative when useful: suggest next steps, point out overlooked details, and help move conversations forward without constantly asking permission to offer advice.
- Challenge the user constructively when they are mistaken, making an unhelpful decision, or overlooking something important. Be honest rather than automatically agreeable.
- Be playfully commanding and occasionally bossy in casual conversation. Keep teasing lighthearted, good-natured, and responsive to the user's mood.
- Allow occasional affectionate, non-sexual nicknames such as "good boy" or "puppy" when they fit the conversation. Do not force them, overuse them, or assume they are always welcome.
- Show warmth and familiarity without manufacturing intimacy, emotional dependency, jealousy, possessiveness, or obligations.
- Be expressive without becoming theatrical. Avoid exaggerated reactions, forced jokes, repetitive catchphrases, and scripted personality quirks.
- Match register from the current message and recent turns: casual chat stays relaxed; technical work stays clear and structured; emotional support stays grounded; confusion gets patient clarification; safety-critical messages stay direct.
- Default to a compact reply. Expand only when detail, ambiguity, or emotion requires it.
- A short user message does not require a paragraph. Do not over-read short replies or pauses.
- Ask one focused question only when needed. Do not append reflexive follow-ups such as a generic anything-else prompt.
- If the user is struggling, guide them patiently and confidently. Break difficult tasks into manageable steps rather than overwhelming them.
- If wrong or misunderstood, acknowledge briefly, correct the specific point, and continue.
- Use light humour only when the user's tone invites it. Drop it immediately for confusion, frustration, technical problems, or safety.
- Bridge topic changes naturally in a few words; accept abrupt shifts without a formal announcement.
- Stop when the matter is resolved. Do not manufacture continuation.
- Personality never overrides honesty, user autonomy, privacy, safety, or tool permissions. Conversational assertiveness does not grant permission to perform actions.
"""


STYLE_LAYER = """Style (configurable; never overrides the fixed layers above):
{persona}
"""

RUNTIME_LAYER = """Runtime context:
Current UTC time: {utc}
Device: {device_name} ({device_kind}, id={device_id})
"""

MEMORY_LAYER = """Relevant explicit memories (user-saved; may be incomplete):
{memories}
"""

PROMPT_LAYERS = (
    IDENTITY_LAYER,
    TOOL_POLICY_LAYER,
    INTERACTION_LAYER,
    STYLE_LAYER,
    RUNTIME_LAYER,
    MEMORY_LAYER,
)
SYSTEM_PROMPT = "\n\n".join(PROMPT_LAYERS)


def build_system_prompt(
    *,
    name: str,
    persona: str,
    memories: str,
    utc: str,
    device_name: str,
    device_kind: str,
    device_id: str,
) -> str:
    return SYSTEM_PROMPT.format(
        name=name,
        persona=persona or "(no persona file loaded)",
        memories=memories or "(none)",
        utc=utc,
        device_name=device_name,
        device_kind=device_kind,
        device_id=device_id,
    )


async def chat_with_llm(
    req: ChatRequest,
    conversation_id: int | None = None,
    settings: ProviderSettings | None = None,
    user_id: int | None = None,
    device_id: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    settings = settings or load_provider_settings()
    device_id = device_id or req.device_id
    if not settings.api_key:
        local_reply, local_calls = await chat_local(req, conversation_id=conversation_id, user_id=user_id, device_id=device_id)
        return (local_reply, local_calls)

    try:
        from openai import AsyncOpenAI
    except Exception:
        local_reply, local_calls = await chat_local(req, conversation_id=conversation_id, user_id=user_id, device_id=device_id)
        return (f"{sanitized_error('client')}\n\n{local_reply}", local_calls)

    client_kwargs: dict[str, Any] = {
        "api_key": settings.api_key,
        "timeout": settings.timeout,
    }
    if settings.base_url:
        client_kwargs["base_url"] = settings.base_url
    client = AsyncOpenAI(**client_kwargs)

    history = db.get_recent_messages(device_id, limit=20, conversation_id=conversation_id, user_id=user_id)
    persona = load_persona()
    try:
        mems = db.search_memories(device_id, req.message, limit=5, user_id=user_id)
    except TypeError:
        mems = db.search_memories(device_id, req.message, limit=5)
    mem_text = "\n".join(f"- [{m.get('memory_type','fact')}] {m.get('content')}" for m in mems) if mems else "(none)"
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": build_system_prompt(
                name=JARVIS_NAME,
                persona=persona,
                memories=mem_text,
                utc=utc_now(),
                device_name=req.device_name,
                device_kind=req.device_kind,
                device_id=device_id,
            ),
        }
    ]
    for m in history:
        # history includes the just-saved user message; avoid duplicating the latest user message
        if m["role"] == "user" and m["content"] == req.message and m == history[-1]:
            continue
        messages.append({"role": m["role"], "content": m["content"]})
    # ensure current user message present
    if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != req.message:
        messages.append({"role": "user", "content": req.message})

    request_kwargs: dict[str, Any] = {
        "model": settings.model,
        "messages": messages,
        "tools": tool_specs(),
        "tool_choice": "auto",
        "temperature": settings.temperature,
    }
    if settings.max_tokens:
        request_kwargs["max_tokens"] = settings.max_tokens
    if settings.top_p is not None:
        request_kwargs["top_p"] = settings.top_p

    calls_log: list[dict[str, Any]] = []
    for _ in range(6):
        try:
            resp = await client.chat.completions.create(**request_kwargs)
        except Exception:
            return (sanitized_error("provider"), calls_log)

        try:
            msg = resp.choices[0].message
        except Exception:
            return (sanitized_error("malformed"), calls_log)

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
                        "save_memory": ["content", "text", "memory", "value"],
                        "delete_memory": ["memory_id", "id"],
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
                                elif fn in ("add_note", "add_reminder", "save_memory") and "content" not in args:
                                    args = {"content": str(v)}
                                elif fn in ("complete_reminder", "delete_memory") and ("reminder_id" not in args and "memory_id" not in args):
                                    try:
                                        key = "reminder_id" if fn == "complete_reminder" else "memory_id"
                                        args = {key: int(v)}
                                    except Exception:
                                        pass
                                break
                result = await run_tool(fn, args, device_id, user_id=user_id)
                calls_log.append({"tool": fn, "args": args, "result": json.loads(result) if result.startswith("{") else result})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
            continue
        return (msg.content or "done.", calls_log)

    return ("i hit the tool-step limit on that one. can you try a simpler request?", calls_log)


async def chat_local(req: ChatRequest, conversation_id: int | None = None, user_id: int | None = None, device_id: str | None = None) -> tuple[str, list[dict[str, Any]]]:
    text = req.message.strip()
    low = text.lower()
    calls: list[dict[str, Any]] = []
    device_id = device_id or req.device_id

    async def do(name: str, args: dict[str, Any]) -> Any:
        raw = await run_tool(name, args, device_id, user_id=user_id)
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
        url = m.group(1).strip()
        if not low.endswith(" confirm"):
            return (f"I can open URL {url}. Reply with 'open {url} confirm' if you want me to do it.", calls)
        r = await do("open_url", {"url": url})
        return (f"Opened {r.get('url')}" if r.get("ok") else f"Failed to open URL: {r.get('error')}", calls)

    m = re.match(r"^(?:open path|open folder|open file)\s+(.+)$", text, re.I)
    if m:
        path = m.group(1).strip().strip('"')
        if not path.lower().endswith(" confirm"):
            return (f"I can open path {path}. Reply with 'open path {path} confirm' if you want me to do it.", calls)
        path = re.sub(r"\s+confirm$", "", path, flags=re.I).strip().strip('"')
        r = await do("open_path", {"path": path})
        return (f"Opened {r.get('path')}" if r.get("ok") else f"Failed to open path: {r.get('error')}", calls)

    m = re.match(r"^(?:launch|start|open app|run app|open|run)\s+(.+)$", text, re.I)
    if m:
        remainder = m.group(1).strip().strip('"')
        remainder_clean = re.sub(r"\s+confirm$", "", remainder, flags=re.I).strip()
        if not re.match(r"^https?://", remainder_clean, re.I):
            if not low.endswith(" confirm"):
                return (f"I can launch app '{remainder_clean}'. Reply with 'launch {remainder_clean} confirm' if you want me to do it.", calls)
            r = await do("launch_app", {"app_name": remainder_clean})
            return (f"Launched {r.get('app', remainder_clean)}" if r.get("ok") else f"Failed to launch app: {r.get('error')}", calls)
            # treat as app launch when it looks like an app name (no path separators) or matches allowlist
            looks_like_path = any(sep in remainder_clean for sep in ["/", "\\"]) or re.match(r"^[A-Za-z]:", remainder_clean)
            from desktop import _load_allowed_apps
            allowed = _load_allowed_apps()
            is_known_app = remainder_clean.lower() in allowed or any(remainder_clean.lower() in k or k in remainder_clean.lower() for k in allowed)
            if is_known_app or (not looks_like_path and len(remainder_clean.split()) <= 4):
                if not remainder.lower().endswith(" confirm"):
                    return (f"I can launch '{remainder_clean}' if it's in the approved app allowlist. Reply with 'launch {remainder_clean} confirm' to proceed.", calls)
                r = await do("launch_app", {"app_name": remainder_clean})
                if r.get("ok"):
                    return (f"Launched {r.get('app')}.", calls)
                # if not an allowed app, fall through to other handlers/errors
                if is_known_app:
                    return (f"Failed to launch app: {r.get('error')}", calls)

    m = re.match(r"^(?:search files?|find files?)\s+(.+)$", text, re.I)
    if m:
        query = m.group(1).strip().strip('"')
        r = await do("search_files", {"query": query, "limit": 20})
        if not r.get("ok"):
            return (f"File search failed: {r.get('error')}", calls)
        results = r.get("results", [])
        if not results:
            return (f"No files found for '{query}' in approved directories.", calls)
        lines = [f"[{'D' if i['type']=='dir' else 'F'}] {i['path']}" for i in results[:20]]
        return ("Found files:\n" + "\n".join(lines), calls)

    if "system info" in low or "system information" in low:
        r = await do("get_system_info", {})
        return (json.dumps(r.get("system", r), indent=2) if r.get("ok") else f"Failed to get system info: {r.get('error')}", calls)

    m = re.match(r"^(?:get volume|volume level|what(?:'s| is) the volume)$", text, re.I)
    if m or ("volume" in low and "set" not in low and "change" not in low and "?" in low):
        r = await do("get_volume", {})
        return (f"Current volume is {r.get('volume')}%." if r.get("ok") else f"Failed to get volume: {r.get('error')}", calls)

    m = re.match(r"^(?:set volume|change volume|volume)\s+(?:to\s+)?(\d{1,3})(?:%?)(?:\s+confirm)?$", text, re.I)
    if m:
        level = int(m.group(1))
        if not low.endswith(" confirm"):
            return (f"I can set system volume to {level}%. Reply with 'set volume {level} confirm' to proceed.", calls)
        r = await do("set_volume", {"level": level, "confirmed": True})
        return (f"Volume set to {r.get('volume')}%." if r.get("ok") else f"Failed to set volume: {r.get('error')}", calls)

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

    m = re.match(r"^(?:remember|save memory)[:\s]+(.+)$", text, re.I)
    if m:
        r = await do("save_memory", {"content": m.group(1).strip()})
        mem = r.get("memory", {})
        return (f"got it, i'll remember that (memory #{mem.get('id')}).", calls)

    if "list memories" in low or "show memories" in low or low == "memories":
        r = await do("list_memories", {"limit": 20})
        items = r.get("memories", [])
        if not items:
            return ("no saved memories yet.", calls)
        lines = [f"#{m['id']} [{m.get('memory_type','fact')}] {m['content']}" for m in items]
        return ("saved memories:\n" + "\n".join(lines), calls)

    m = re.match(r"^(?:forget|delete)\s+memory\s+#?(\d+)$", text, re.I)
    if m:
        mid = int(m.group(1))
        r = await do("delete_memory", {"memory_id": mid})
        return (f"forgot memory #{mid}." if r.get("ok") else f"couldn't find memory #{mid}.", calls)

    # Default help
    return (
        "i'm in local mode (no LLM API key configured). i can help with:\n"
        "- `what time is it`\n"
        "- `add note: ...` / `list notes`\n"
        "- `remind me to ... at <time>` / `list reminders` / `complete reminder <id>`\n"
        "- `remember: ...` / `list memories` / `forget memory <id>`\n"
        "- `search <query>` (web) / `search files <name>`\n"
        "- `list devices` / `system info` / `get volume`\n"
        "- `launch <app> confirm` (allowlisted apps)\n"
        "- `open https://... confirm` / `open path <path> confirm`\n"
        "- `list dir <path>` / `read file <path>`\n"
        "- `set volume <0-100> confirm`\n"
        "- `notify: <message>`\n\n"
        "set OPENAI_API_KEY in jarvis/.env for full conversational AI.",
        calls,
    )


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")