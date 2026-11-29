import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("JARVIS_DB", str(db_path))
    monkeypatch.setenv("OPENAI_API_KEY", "")  # force local mode for deterministic tests
    monkeypatch.setenv("JARVIS_NAME", "C.A.R.L.A")
    monkeypatch.setenv("JARVIS_PERSONA_FILE", "persona.md")

    # reload modules to pick up env/db path
    for mod in ["db", "tools", "desktop", "app"]:
        if mod in sys.modules:
            del sys.modules[mod]
    import db
    import app

    db.DB_PATH = db_path
    db.init_db()
    with TestClient(app.app) as c:
        yield c
