import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(os.getenv("JARVIS_DB", "./data/jarvis.db"))


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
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
            """
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_device(device_id: str, name: str, kind: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO devices (id, name, kind, last_seen)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name, kind=excluded.kind, last_seen=excluded.last_seen
            """,
            (device_id, name, kind, now_iso()),
        )


def add_message(device_id: str, role: str, content: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO messages (device_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (device_id, role, content, now_iso()),
        )


def get_recent_messages(device_id: str, limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT role, content, created_at FROM messages WHERE device_id = ? ORDER BY id DESC LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_note(device_id: str, content: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO notes (device_id, content, created_at) VALUES (?, ?, ?)",
            (device_id, content, now_iso()),
        )
        return int(cur.lastrowid)


def list_notes(device_id: str, limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, content, created_at FROM notes WHERE device_id = ? ORDER BY id DESC LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def add_reminder(device_id: str, content: str, due_at: str | None = None) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO reminders (device_id, content, due_at, created_at, done) VALUES (?, ?, ?, ?, 0)",
            (device_id, content, due_at, now_iso()),
        )
        return int(cur.lastrowid)


def list_reminders(device_id: str, include_done: bool = False) -> list[dict]:
    query = "SELECT id, content, due_at, created_at, done FROM reminders WHERE device_id = ?"
    if not include_done:
        query += " AND done = 0"
    query += " ORDER BY id DESC"
    with get_conn() as conn:
        rows = conn.execute(query, (device_id,)).fetchall()
    return [dict(r) for r in rows]


def complete_reminder(device_id: str, reminder_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE reminders SET done = 1 WHERE id = ? AND device_id = ? AND done = 0",
            (reminder_id, device_id),
        )
        return cur.rowcount > 0


def list_devices() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT id, name, kind, last_seen FROM devices ORDER BY last_seen DESC").fetchall()
    return [dict(r) for r in rows]