import json

from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("JARVIS_DB", str(db_path))
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("JARVIS_ALLOWED_ROOTS", str(tmp_path / "allowed"))
    monkeypatch.setenv("JARVIS_DESKTOP_AGENT", "off")
    (tmp_path / "allowed").mkdir()
    # Import after env
    import app
    return TestClient(app.app), tmp_path


def test_pending_actions_flow_for_destructive_file(tmp_path, monkeypatch):
    client, base = _client(tmp_path, monkeypatch)
    target = base / "allowed" / "todelete.txt"
    target.write_text("bye", encoding="utf-8")

    # Ask chat endpoint in fallback mode by direct tool call simulation through confirm flow is not trivial;
    # instead test action confirm endpoint behavior by creating pending action via DB and run_tool.
    import db, asyncio

    device = "web-test"
    db.init_db()
    db.upsert_device(device, "test", "desktop", user_id=None)
    db.create_pending_action("act-1", device, "delete_path", {"path": str(target)}, f"delete_path {target}", risk="high")
    r = client.post("/api/actions/confirm", json={"id": "act-1", "device_id": device, "approved": True})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["status"] == "executed"
    assert not target.exists()

    audit = client.get(f"/api/actions/audit?device_id={device}").json()
    assert "actions" in audit
    assert any(a["action"] == "delete_path" for a in audit["actions"])


def test_pending_actions_reject(tmp_path, monkeypatch):
    client, base = _client(tmp_path, monkeypatch)
    target = base / "allowed" / "keep.txt"
    target.write_text("keep", encoding="utf-8")
    import db
    device = "web-test"
    db.init_db()
    db.upsert_device(device, "test", "desktop", user_id=None)
    db.create_pending_action("act-2", device, "delete_path", {"path": str(target)}, f"delete_path {target}", risk="high")
    r = client.post("/api/actions/confirm", json={"id": "act-2", "device_id": device, "approved": False})
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "rejected"
    assert target.exists()
