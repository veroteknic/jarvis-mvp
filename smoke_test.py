import asyncio
import os
from pathlib import Path

# Use a temp test DB
os.environ["JARVIS_DB"] = str(Path(__file__).resolve().parent / "data" / "smoke_test.db")
import db  # noqa: E402
from tools import run_tool  # noqa: E402


async def main():
    db.DB_PATH = Path(os.environ["JARVIS_DB"])
    if db.DB_PATH.exists():
        db.DB_PATH.unlink()
    db.init_db()
    device = "test-device"
    db.upsert_device(device, "Smoke Test", "cli")

    r1 = await run_tool("add_note", {"content": "buy milk"}, device)
    print("add_note:", r1)
    r2 = await run_tool("list_notes", {"limit": 5}, device)
    print("list_notes:", r2)
    r3 = await run_tool("add_reminder", {"content": "call mom", "due_at": "2026-11-28T18:00:00Z"}, device)
    print("add_reminder:", r3)
    r4 = await run_tool("list_reminders", {}, device)
    print("list_reminders:", r4)
    r5 = await run_tool("complete_reminder", {"reminder_id": 1}, device)
    print("complete_reminder:", r5)
    r6 = await run_tool("get_time", {}, device)
    print("get_time:", r6)
    r7 = await run_tool("list_devices", {}, device)
    print("list_devices:", r7)
    print("SMOKE_OK")


if __name__ == "__main__":
    asyncio.run(main())