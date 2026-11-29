import json
import asyncio
import os
import sys

import pytest


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert d["name"] == "C.A.R.L.A"
    assert d["mode"] == "local"
    assert d["provider_status"] == "not_configured"
    assert d["generation"]["temperature"] == 0.5
    assert d["generation"]["max_tokens"] == 512


def test_chat_creates_conversation_and_persists(client):
    r = client.post("/api/chat", json={"message": "hello", "device_id": "dev1", "device_name": "Test", "device_kind": "web"})
    assert r.status_code == 200
    d = r.json()
    assert d["reply"]
    assert d["conversation_id"] is not None
    conv_id = d["conversation_id"]

    r2 = client.get(f"/api/conversations/{conv_id}/messages", params={"device_id": "dev1"})
    assert r2.status_code == 200
    msgs = r2.json()["messages"]
    roles = [m["role"] for m in msgs]
    assert "user" in roles
    assert "assistant" in roles
    assert any(m["content"] == "hello" for m in msgs if m["role"] == "user")


def test_conversation_list_and_create(client):
    r = client.post("/api/conversations", json={"device_id": "dev1", "title": "Test chat"})
    assert r.status_code == 200
    conv = r.json()["conversation"]
    assert conv["title"] == "Test chat"
    r2 = client.get("/api/conversations", params={"device_id": "dev1"})
    assert r2.status_code == 200
    ids = [c["id"] for c in r2.json()["conversations"]]
    assert conv["id"] in ids


def test_memory_crud(client):
    # create
    r = client.post("/api/memories", json={"device_id": "dev1", "content": "likes short replies", "memory_type": "preference"})
    assert r.status_code == 200
    mem = r.json()["memory"]
    assert mem["content"] == "likes short replies"
    assert mem["status"] == "confirmed"
    mid = mem["id"]

    # list
    r = client.get("/api/memories", params={"device_id": "dev1"})
    assert r.status_code == 200
    assert any(m["id"] == mid for m in r.json()["memories"])

    # update
    r = client.put(f"/api/memories/{mid}", json={"device_id": "dev1", "content": "likes very short replies"})
    assert r.status_code == 200
    assert r.json()["memory"]["content"] == "likes very short replies"

    # delete
    r = client.delete(f"/api/memories/{mid}", params={"device_id": "dev1"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    r = client.get("/api/memories", params={"device_id": "dev1"})
    assert all(m["id"] != mid for m in r.json()["memories"])


def test_memory_not_silently_created_from_chat(client):
    client.post("/api/chat", json={"message": "i like pizza", "device_id": "dev1"})
    r = client.get("/api/memories", params={"device_id": "dev1"})
    assert r.status_code == 200
    assert r.json()["memories"] == []


def test_personality_prompt_composition(client):
    import app
    persona = "casual and brief"
    prompt = app.build_system_prompt(
        name="C.A.R.L.A",
        persona=persona,
        memories="- [preference] likes tea",
        utc="2026-01-01 00:00:00 UTC",
        device_name="Test",
        device_kind="web",
        device_id="dev1",
    )
    assert "C.A.R.L.A" in prompt
    assert "AI assistant persona" in prompt
    assert "Never claim to be any real person" in prompt
    assert persona in prompt
    assert "likes tea" in prompt
    assert "server-side" in prompt
    assert "Interaction mechanics" in prompt


def test_context_retention_local_mode(client):
    # local mode echoes behavior through tool/rule path; verify history persists across turns
    r1 = client.post("/api/chat", json={"message": "add note: buy milk", "device_id": "dev1"})
    assert r1.status_code == 200
    conv_id = r1.json()["conversation_id"]
    r2 = client.post("/api/chat", json={"message": "list notes", "device_id": "dev1", "conversation_id": conv_id})
    assert "buy milk" in r2.json()["reply"]
    # history endpoint should contain both turns
    r3 = client.get(f"/api/conversations/{conv_id}/messages", params={"device_id": "dev1"})
    msgs = r3.json()["messages"]
    assert len(msgs) >= 4  # 2 user + 2 assistant


def test_tool_permission_enforcement():
    import tools
    allowed, _ = tools.check_tool_permission("get_time", {})
    assert allowed is True
    allowed, reason = tools.check_tool_permission("write_text_file", {"path": "x.txt", "content": "hi", "overwrite": True})
    assert allowed is False
    assert "confirmation required" in reason
    allowed, _ = tools.check_tool_permission("write_text_file", {"path": "x.txt", "content": "hi", "overwrite": True, "confirmed": True})
    assert allowed is True
    allowed, _ = tools.check_tool_permission("open_url", {"url": "javascript:alert(1)"})
    assert allowed is False


def test_provider_failure_handling(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("JARVIS_NAME", "C.A.R.L.A")
    monkeypatch.setenv("JARVIS_PERSONA_FILE", "persona.md")
    for mod in ["db", "tools", "desktop", "app"]:
        if mod in sys.modules:
            del sys.modules[mod]
    import db, app
    db.DB_PATH = tmp_path / "test.db"
    db.init_db()
    from fastapi.testclient import TestClient
    with TestClient(app.app) as c:
        r = c.post("/api/chat", json={"message": "hello", "device_id": "dev1"})
        assert r.status_code == 200
        reply = r.json()["reply"]
        assert reply
        # Raw endpoint/key/exception details must never reach the chat UI.
        assert "127.0.0.1" not in reply
        assert "test-key" not in reply
        assert "configured model" in reply.lower()


def test_existing_functionality_regressions(client):
    # notes
    r = client.post("/api/chat", json={"message": "add note: test note", "device_id": "dev1"})
    assert "Saved note" in r.json()["reply"] or "note" in r.json()["reply"].lower()
    r = client.get("/api/notes", params={"device_id": "dev1"})
    assert any("test note" == n["content"] for n in r.json()["notes"])

    # reminders
    r = client.post("/api/chat", json={"message": "remind me to test reminder at 6pm", "device_id": "dev1"})
    assert "Reminder" in r.json()["reply"] or "reminder" in r.json()["reply"].lower()
    r = client.get("/api/reminders", params={"device_id": "dev1"})
    assert any("test reminder" in n["content"] for n in r.json()["reminders"])

    # devices
    r = client.get("/api/devices")
    assert r.status_code == 200

    # messages endpoint
    r = client.get("/api/messages", params={"device_id": "dev1"})
    assert r.status_code == 200
    assert "messages" in r.json()
