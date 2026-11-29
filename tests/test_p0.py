import asyncio
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def _reload_app(monkeypatch, tmp_path, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for mod in ["db", "tools", "desktop", "app"]:
        if mod in sys.modules:
            del sys.modules[mod]
    import db
    import app

    db.DB_PATH = tmp_path / "p0.db"
    db.init_db()
    return app


def _fake_openai_module(captured, *, error=None, response=None):
    module = types.ModuleType("openai")

    class FakeCompletions:
        async def create(self, **kwargs):
            captured["request"] = kwargs
            if error is not None:
                raise error
            return response

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.chat = SimpleNamespace(completions=FakeCompletions())

    module.AsyncOpenAI = FakeAsyncOpenAI
    return module


def _success_response(text="hello back"):
    message = SimpleNamespace(
        content=text,
        tool_calls=None,
        model_dump=lambda **kwargs: {"role": "assistant", "content": text},
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def test_provider_settings_defaults_and_overrides(client, monkeypatch):
    import app

    defaults = app.load_provider_settings()
    assert defaults.temperature == 0.5
    assert defaults.max_tokens == 512
    assert defaults.top_p is None
    assert defaults.timeout == 30.0

    monkeypatch.setenv("OPENAI_API_KEY", "  test-key  ")
    monkeypatch.setenv("OPENAI_BASE_URL", "  http://localhost:1234/v1  ")
    monkeypatch.setenv("JARVIS_TEMPERATURE", "9")
    monkeypatch.setenv("JARVIS_MAX_TOKENS", "-5")
    monkeypatch.setenv("JARVIS_TOP_P", "1.5")
    monkeypatch.setenv("JARVIS_LLM_TIMEOUT", "0")

    settings = app.load_provider_settings()
    assert settings.api_key == "test-key"
    assert settings.base_url == "http://localhost:1234/v1"
    assert settings.temperature == 2.0
    assert settings.max_tokens == 1
    assert settings.top_p == 1.0
    assert settings.timeout == 1.0


def test_persona_file_is_style_only():
    persona = (ROOT / "persona.md").read_text(encoding="utf-8")
    assert "Style Persona" in persona
    assert "Boundaries" not in persona
    assert "real person" not in persona.lower()
    assert "impersonate" not in persona.lower()
    assert "carlie" not in persona.lower()
    assert "ex" not in persona.lower().split()


def test_prompt_layer_order_and_no_provider_hardcoding(client):
    import app

    prompt = app.build_system_prompt(
        name="C.A.R.L.A",
        persona="test style",
        memories="(none)",
        utc="2026-01-01 00:00:00 UTC",
        device_name="Test",
        device_kind="web",
        device_id="dev1",
    )
    order = [
        "Identity and safety",
        "Tool policy",
        "Interaction mechanics",
        "Style (configurable",
        "Runtime context",
        "Relevant explicit memories",
    ]
    positions = [prompt.index(item) for item in order]
    assert positions == sorted(positions)
    assert prompt.count("Never claim to be any real person") == 1
    assert "gpt-4o-mini" not in prompt
    assert "ollama" not in prompt.lower()
    for rule in [
        "compact reply",
        "short user message",
        "one focused question",
        "acknowledge briefly",
        "light humour",
        "topic changes",
        "matter is resolved",
    ]:
        assert rule in prompt.lower()


def test_env_setup_does_not_overwrite_existing(tmp_path):
    from env_setup import ensure_env_file

    (tmp_path / ".env").write_text("OPENAI_API_KEY=keep-me", encoding="utf-8")
    (tmp_path / ".env.example").write_text("OPENAI_API_KEY=template", encoding="utf-8")

    created, path = ensure_env_file(tmp_path)
    assert created is False
    assert path.read_text(encoding="utf-8") == "OPENAI_API_KEY=keep-me"

    (tmp_path / ".env").unlink()
    created, path = ensure_env_file(tmp_path)
    assert created is True
    assert path.read_text(encoding="utf-8") == "OPENAI_API_KEY=template"


def test_health_reports_configured_reachable_state(monkeypatch, tmp_path):
    app = _reload_app(
        monkeypatch,
        tmp_path,
        OPENAI_API_KEY="test-key",
        OPENAI_BASE_URL="http://localhost:1234/v1",
        OPENAI_MODEL="test-model",
    )

    async def unreachable(settings):
        return False

    monkeypatch.setattr(app, "provider_reachable", unreachable)
    with TestClient(app.app) as client:
        d = client.get("/api/health").json()
    assert d["mode"] == "llm"
    assert d["provider_status"] == "configured_unreachable"
    assert d["model"] == "test-model"
    assert d["base_url_configured"] is True

    async def reachable(settings):
        return True

    monkeypatch.setattr(app, "provider_reachable", reachable)
    with TestClient(app.app) as client:
        d = client.get("/api/health").json()
    assert d["provider_status"] == "reachable"


@pytest.mark.asyncio
async def test_generation_settings_and_active_prompt_reach_provider(client, monkeypatch):
    import app

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("JARVIS_TEMPERATURE", "0.77")
    monkeypatch.setenv("JARVIS_MAX_TOKENS", "321")
    monkeypatch.setenv("JARVIS_TOP_P", "0.8")
    monkeypatch.setenv("JARVIS_LLM_TIMEOUT", "4.5")
    monkeypatch.setattr(app, "load_persona", lambda: "test style cue")
    monkeypatch.setattr(
        app.db,
        "search_memories",
        lambda device_id, query, limit: [{"memory_type": "preference", "content": "likes concise answers"}],
    )

    captured = {}
    monkeypatch.setitem(
        sys.modules,
        "openai",
        _fake_openai_module(captured, response=_success_response()),
    )

    reply, calls = await app.chat_with_llm(app.ChatRequest(message="hello"))
    assert reply == "hello back"
    assert calls == []

    assert captured["client"]["timeout"] == 4.5
    request = captured["request"]
    assert request["temperature"] == 0.77
    assert request["max_tokens"] == 321
    assert request["top_p"] == 0.8

    system = request["messages"][0]["content"]
    assert "test style cue" in system
    assert "Interaction mechanics" in system
    assert "likes concise answers" in system
    assert "Never claim to be any real person" in system
    assert "gpt-4o-mini" not in system
    assert "ollama" not in system.lower()


@pytest.mark.asyncio
async def test_provider_error_is_sanitized(client, monkeypatch):
    import app

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    captured = {}
    secret_error = RuntimeError("SECRET http://127.0.0.1:9999/v1 api_key=abc123")
    monkeypatch.setitem(
        sys.modules,
        "openai",
        _fake_openai_module(captured, error=secret_error),
    )

    reply, _ = await app.chat_with_llm(app.ChatRequest(message="hello"))
    assert "SECRET" not in reply
    assert "127.0.0.1" not in reply
    assert "abc123" not in reply
    assert "configured model" in reply.lower()


@pytest.mark.asyncio
async def test_malformed_provider_response_is_sanitized(client, monkeypatch):
    import app

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    captured = {}
    malformed = SimpleNamespace(choices=[])
    monkeypatch.setitem(
        sys.modules,
        "openai",
        _fake_openai_module(captured, response=malformed),
    )

    reply, _ = await app.chat_with_llm(app.ChatRequest(message="hello"))
    assert "unexpected response" in reply.lower()
    assert "traceback" not in reply.lower()
