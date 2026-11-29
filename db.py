import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from paths import backup_db, db_path

DB_PATH = db_path()
SCHEMA_VERSION = 3


def set_db_path(path: str | Path) -> None:
    global DB_PATH
    DB_PATH = Path(path).expanduser().resolve()


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return bool(row)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    if not _table_exists(conn, table):
        return
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def _schema_version(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    row = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
    try:
        return int(row["value"]) if row else 0
    except Exception:
        return 0


def _set_schema_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute(
        "INSERT INTO schema_meta(key,value) VALUES('schema_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(version),),
    )


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        current = _schema_version(conn)
        if current < SCHEMA_VERSION and DB_PATH.exists() and DB_PATH.stat().st_size > 0:
            # Pre-migration backup; outside app dir by default.
            try:
                backup_db(f"pre-migrate-v{current}-to-v{SCHEMA_VERSION}")
            except Exception:
                pass
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                created_at TEXT NOT NULL,
                disabled INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                csrf_token TEXT NOT NULL,
                device_id TEXT,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                ip TEXT,
                user_agent TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                user_id INTEGER,
                device_id TEXT,
                action TEXT NOT NULL,
                outcome TEXT NOT NULL,
                detail_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS action_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                user_id INTEGER,
                device_id TEXT,
                conversation_id INTEGER,
                action TEXT NOT NULL,
                args_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                confirmed INTEGER NOT NULL DEFAULT 0,
                result_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS pending_actions (
                id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                user_id INTEGER,
                device_id TEXT NOT NULL,
                conversation_id INTEGER,
                action TEXT NOT NULL,
                args_json TEXT NOT NULL DEFAULT '{}',
                preview TEXT NOT NULL DEFAULT '',
                risk TEXT NOT NULL DEFAULT 'medium',
                status TEXT NOT NULL DEFAULT 'pending',
                confirmed_at TEXT,
                executed_at TEXT,
                result_json TEXT
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                content TEXT NOT NULL,
                due_at TEXT,
                created_at TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                content TEXT NOT NULL,
                memory_type TEXT NOT NULL DEFAULT 'fact',
                source TEXT NOT NULL DEFAULT 'user',
                confidence REAL NOT NULL DEFAULT 1.0,
                status TEXT NOT NULL DEFAULT 'confirmed',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_verified_at TEXT,
                superseded_by INTEGER,
                metadata TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        # v0.1/v0.2 columns
        _ensure_column(conn, "messages", "conversation_id", "conversation_id INTEGER")
        _ensure_column(conn, "messages", "user_id", "user_id INTEGER")
        _ensure_column(conn, "conversations", "user_id", "user_id INTEGER")
        _ensure_column(conn, "notes", "user_id", "user_id INTEGER")
        _ensure_column(conn, "reminders", "user_id", "user_id INTEGER")
        _ensure_column(conn, "memories", "user_id", "user_id INTEGER")
        _ensure_column(conn, "devices", "user_id", "user_id INTEGER")
        _ensure_column(conn, "devices", "revoked_at", "revoked_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_device_conv ON messages(device_id, conversation_id, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_user_conv ON messages(user_id, conversation_id, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_device ON memories(device_id, status, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_user ON memories(user_id, status, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token_hash)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, revoked_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_events(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_action_audit_ts ON action_audit(ts DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_action_audit_device ON action_audit(device_id, ts DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pending_actions_device ON pending_actions(device_id, ts DESC)")
        _set_schema_version(conn, SCHEMA_VERSION)


# --- Users / Auth ---

def user_count() -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM users WHERE disabled = 0").fetchone()
    return int(row["c"] if row else 0)


def create_user(username: str, password_hash: str, role: str = "admin") -> dict:
    ts = now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at, disabled) VALUES (?, ?, ?, ?, 0)",
            (username, password_hash, role, ts),
        )
        uid = int(cur.lastrowid)
    return {"id": uid, "username": username, "role": role, "created_at": ts}


def get_user_by_username(username: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? AND disabled = 0", (username,)).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ? AND disabled = 0", (user_id,)).fetchone()
    return dict(row) if row else None


def create_session(session_id: str, user_id: int, token_hash: str, csrf_token: str, device_id: str | None, expires_at: str, ip: str | None, user_agent: str | None) -> dict:
    ts = now_iso()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sessions (id, user_id, token_hash, csrf_token, device_id, created_at, last_seen_at, expires_at, revoked_at, ip, user_agent)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)""",
            (session_id, user_id, token_hash, csrf_token, device_id, ts, ts, expires_at, ip, user_agent),
        )
    return {"id": session_id, "user_id": user_id, "device_id": device_id, "expires_at": expires_at, "csrf_token": csrf_token}


def get_session_by_token_hash(token_hash: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT s.*, u.username, u.role, u.disabled
               FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ?""",
            (token_hash,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    if d.get("disabled") or d.get("revoked_at"):
        return None
    try:
        exp = datetime.fromisoformat(str(d["expires_at"]))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            return None
    except Exception:
        return None
    return d


def touch_session(session_id: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id = ?", (now_iso(), session_id))


def revoke_session(session_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (now_iso(), session_id))
        return cur.rowcount > 0


def revoke_user_sessions(user_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now_iso(), user_id))
        return cur.rowcount


def add_audit_event(action: str, outcome: str, user_id: int | None = None, device_id: str | None = None, detail: dict[str, Any] | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_events (ts, user_id, device_id, action, outcome, detail_json) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso(), user_id, device_id, action, outcome, json.dumps(detail or {}, ensure_ascii=False)),
        )


def list_audit_events(limit: int = 100) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d.get("detail_json") or "{}")
        except Exception:
            d["detail"] = {}
        out.append(d)
    return out


# --- Devices ---

def upsert_device(device_id: str, name: str, kind: str, user_id: int | None = None) -> None:
    with get_conn() as conn:
        existing = conn.execute("SELECT user_id, revoked_at FROM devices WHERE id = ?", (device_id,)).fetchone()
        if existing and existing["revoked_at"]:
            return
        owner = user_id if user_id is not None else (existing["user_id"] if existing else None)
        conn.execute(
            """
            INSERT INTO devices (id, name, kind, last_seen, user_id, revoked_at)
            VALUES (?, ?, ?, ?, ?, NULL)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              kind=excluded.kind,
              last_seen=excluded.last_seen,
              user_id=COALESCE(excluded.user_id, devices.user_id)
            """,
            (device_id, name, kind, now_iso(), owner),
        )


def list_devices(user_id: int | None = None) -> list[dict]:
    q = "SELECT id, name, kind, last_seen, user_id, revoked_at FROM devices"
    params: list[Any] = []
    if user_id is not None:
        q += " WHERE user_id = ?"
        params.append(user_id)
    q += " ORDER BY last_seen DESC"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def device_owned_by_user(device_id: str, user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT user_id, revoked_at FROM devices WHERE id = ?", (device_id,)).fetchone()
    if not row or row["revoked_at"]:
        return False
    return row["user_id"] is None or int(row["user_id"]) == int(user_id)


# --- Conversations ---

def create_conversation(device_id: str, title: str = "New chat", user_id: int | None = None) -> dict:
    ts = now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO conversations (device_id, user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (device_id, user_id, title, ts, ts),
        )
        cid = int(cur.lastrowid)
    return {"id": cid, "device_id": device_id, "user_id": user_id, "title": title, "created_at": ts, "updated_at": ts}


def list_conversations(device_id: str, limit: int = 50, user_id: int | None = None) -> list[dict]:
    q = "SELECT id, device_id, user_id, title, created_at, updated_at FROM conversations WHERE "
    params: list[Any] = []
    if user_id is not None:
        q += "user_id = ?"
        params.append(user_id)
    else:
        q += "device_id = ?"
        params.append(device_id)
    q += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def get_conversation(device_id: str, conversation_id: int, user_id: int | None = None) -> dict | None:
    q = "SELECT id, device_id, user_id, title, created_at, updated_at FROM conversations WHERE id = ? AND "
    params: list[Any] = [conversation_id]
    if user_id is not None:
        q += "user_id = ?"
        params.append(user_id)
    else:
        q += "device_id = ?"
        params.append(device_id)
    with get_conn() as conn:
        row = conn.execute(q, params).fetchone()
    return dict(row) if row else None


def touch_conversation(conversation_id: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conversation_id))


def ensure_default_conversation(device_id: str, user_id: int | None = None) -> dict:
    convs = list_conversations(device_id, limit=1, user_id=user_id)
    if convs:
        return convs[0]
    return create_conversation(device_id, "Main chat", user_id=user_id)


# --- Messages ---

def add_message(device_id: str, role: str, content: str, conversation_id: int | None = None, user_id: int | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO messages (device_id, user_id, role, content, created_at, conversation_id) VALUES (?, ?, ?, ?, ?, ?)",
            (device_id, user_id, role, content, now_iso(), conversation_id),
        )
        if conversation_id:
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conversation_id))
        return int(cur.lastrowid)


def get_recent_messages(device_id: str, limit: int = 20, conversation_id: int | None = None, user_id: int | None = None) -> list[dict]:
    q = "SELECT role, content, created_at, conversation_id FROM messages WHERE "
    params: list[Any] = []
    if user_id is not None:
        q += "user_id = ?"
        params.append(user_id)
    else:
        q += "device_id = ?"
        params.append(device_id)
    if conversation_id is not None:
        q += " AND conversation_id = ?"
        params.append(conversation_id)
    q += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in reversed(rows)]


# --- Notes ---

def add_note(device_id: str, content: str, user_id: int | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO notes (device_id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
            (device_id, user_id, content, now_iso()),
        )
        return int(cur.lastrowid)


def list_notes(device_id: str, limit: int = 20, user_id: int | None = None) -> list[dict]:
    q = "SELECT id, content, created_at FROM notes WHERE "
    params=[]
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    q += " ORDER BY id DESC LIMIT ?"; params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


# --- Reminders ---

def add_reminder(device_id: str, content: str, due_at: str | None = None, user_id: int | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO reminders (device_id, user_id, content, due_at, created_at, done) VALUES (?, ?, ?, ?, ?, 0)",
            (device_id, user_id, content, due_at, now_iso()),
        )
        return int(cur.lastrowid)


def list_reminders(device_id: str, include_done: bool = False, user_id: int | None = None) -> list[dict]:
    query = "SELECT id, content, due_at, created_at, done FROM reminders WHERE "
    params=[]
    if user_id is not None:
        query += "user_id = ?"; params.append(user_id)
    else:
        query += "device_id = ?"; params.append(device_id)
    if not include_done:
        query += " AND done = 0"
    query += " ORDER BY id DESC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def complete_reminder(device_id: str, reminder_id: int, user_id: int | None = None) -> bool:
    q = "UPDATE reminders SET done = 1 WHERE id = ? AND done = 0 AND "
    params=[reminder_id]
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    with get_conn() as conn:
        cur = conn.execute(q, params)
        return cur.rowcount > 0


# --- Memories ---

def add_memory(
    device_id: str,
    content: str,
    memory_type: str = "fact",
    source: str = "user_explicit",
    confidence: float = 1.0,
    status: str = "confirmed",
    metadata: dict[str, Any] | None = None,
    user_id: int | None = None,
) -> dict:
    ts = now_iso()
    meta = json.dumps(metadata or {}, ensure_ascii=False)
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO memories (device_id, user_id, content, memory_type, source, confidence, status, created_at, updated_at, last_verified_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (device_id, user_id, content, memory_type, source, float(confidence), status, ts, ts, ts if status == "confirmed" else None, meta),
        )
        mid = int(cur.lastrowid)
    return get_memory(device_id, mid, user_id=user_id) or {"id": mid, "content": content}


def get_memory(device_id: str, memory_id: int, user_id: int | None = None) -> dict | None:
    q = "SELECT * FROM memories WHERE id = ? AND "
    params=[memory_id]
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    with get_conn() as conn:
        row = conn.execute(q, params).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["metadata"] = json.loads(d.get("metadata") or "{}")
    except Exception:
        d["metadata"] = {}
    return d


def list_memories(device_id: str, limit: int = 50, include_superseded: bool = False, user_id: int | None = None) -> list[dict]:
    q = "SELECT * FROM memories WHERE "
    params: list[Any] = []
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    if not include_superseded:
        q += " AND status != 'superseded' AND status != 'deleted'"
    q += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["metadata"] = json.loads(d.get("metadata") or "{}")
        except Exception:
            d["metadata"] = {}
        out.append(d)
    return out


def update_memory(device_id: str, memory_id: int, content: str, confidence: float | None = None, status: str | None = None, user_id: int | None = None) -> dict | None:
    existing = get_memory(device_id, memory_id, user_id=user_id)
    if not existing or existing.get("status") == "deleted":
        return None
    ts = now_iso()
    new_conf = float(confidence) if confidence is not None else float(existing.get("confidence", 1.0))
    new_status = status or existing.get("status", "confirmed")
    q = "UPDATE memories SET content = ?, confidence = ?, status = ?, updated_at = ?, last_verified_at = ? WHERE id = ? AND "
    params=[content, new_conf, new_status, ts, ts if new_status == "confirmed" else existing.get("last_verified_at"), memory_id]
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    with get_conn() as conn:
        conn.execute(q, params)
    return get_memory(device_id, memory_id, user_id=user_id)


def delete_memory(device_id: str, memory_id: int, user_id: int | None = None) -> bool:
    ts = now_iso()
    q = "UPDATE memories SET status = 'deleted', updated_at = ? WHERE id = ? AND status != 'deleted' AND "
    params=[ts, memory_id]
    if user_id is not None:
        q += "user_id = ?"; params.append(user_id)
    else:
        q += "device_id = ?"; params.append(device_id)
    with get_conn() as conn:
        cur = conn.execute(q, params)
        return cur.rowcount > 0


def search_memories(device_id: str, query: str, limit: int = 5, user_id: int | None = None) -> list[dict]:
    # Simple keyword retrieval for v0.1; transparent and local.
    terms = [t.lower() for t in re_split_terms(query) if len(t) > 2]
    if not terms:
        return list_memories(device_id, limit=limit, user_id=user_id)
    candidates = list_memories(device_id, limit=100, user_id=user_id)
    scored = []
    for m in candidates:
        text = (m.get("content") or "").lower()
        score = sum(1 for t in terms if t in text)
        if score > 0:
            scored.append((score, m.get("updated_at", ""), m))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [m for _, _, m in scored[:limit]]


def re_split_terms(query: str) -> list[str]:
    import re
    return re.findall(r"[A-Za-z0-9_']+", query or "")

# --- Action audit / pending confirmations ---

def log_action(device_id: str | None, action: str, args: dict | None, status: str, confirmed: bool = False, result: dict | None = None, user_id: int | None = None, conversation_id: int | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO action_audit(ts, user_id, device_id, conversation_id, action, args_json, status, confirmed, result_json)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (now_iso(), user_id, device_id, conversation_id, action, json.dumps(args or {}), status, 1 if confirmed else 0, json.dumps(result or {})),
        )
        return int(cur.lastrowid)


def create_pending_action(action_id: str, device_id: str, action: str, args: dict | None, preview: str, risk: str = "medium", user_id: int | None = None, conversation_id: int | None = None) -> dict:
    ts = now_iso()
    with get_conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO pending_actions(id, ts, user_id, device_id, conversation_id, action, args_json, preview, risk, status)
               VALUES (?,?,?,?,?,?,?,?,?, 'pending')""",
            (action_id, ts, user_id, device_id, conversation_id, action, json.dumps(args or {}), preview, risk),
        )
        row = conn.execute("SELECT * FROM pending_actions WHERE id = ?", (action_id,)).fetchone()
    return dict(row) if row else {"id": action_id}


def get_pending_action(action_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pending_actions WHERE id = ?", (action_id,)).fetchone()
    return dict(row) if row else None


def resolve_pending_action(action_id: str, status: str, result: dict | None = None, confirmed: bool = False) -> None:
    ts = now_iso()
    with get_conn() as conn:
        if confirmed:
            conn.execute("UPDATE pending_actions SET status=?, confirmed_at=?, executed_at=?, result_json=? WHERE id=?", (status, ts, ts, json.dumps(result or {}), action_id))
        else:
            conn.execute("UPDATE pending_actions SET status=?, executed_at=?, result_json=? WHERE id=?", (status, ts, json.dumps(result or {}), action_id))


def list_action_audit(device_id: str | None = None, limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        if device_id:
            rows = conn.execute("SELECT * FROM action_audit WHERE device_id=? ORDER BY id DESC LIMIT ?", (device_id, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM action_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
