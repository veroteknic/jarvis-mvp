import json
import os
from pathlib import Path

import pytest


@pytest.fixture()
def desktop_env(tmp_path, monkeypatch):
    root = tmp_path / "allowed"
    root.mkdir()
    monkeypatch.setenv("JARVIS_ALLOWED_ROOTS", str(root))
    monkeypatch.setenv("JARVIS_DESKTOP_AGENT", "off")
    # reload modules that read env at call time? desktop reads env per call mostly.
    import desktop
    return desktop, root


def test_desktop_tool_specs_cover_expected_ops(desktop_env):
    desktop, _ = desktop_env
    names = {s["function"]["name"] for s in desktop.desktop_tool_specs()}
    expected = {
        "launch_app", "open_url", "open_path", "search_files", "list_directory", "read_text_file",
        "write_text_file", "clipboard_get", "clipboard_set", "send_notification",
        "get_system_info", "get_volume", "set_volume",
        "list_windows", "focus_window", "close_window", "list_processes", "kill_process",
        "create_directory", "move_path", "copy_path", "delete_path",
    }
    assert expected.issubset(names)


def test_file_ops_within_allowed_root(desktop_env):
    desktop, root = desktop_env
    d = root / "sub"
    res = desktop.run_desktop_tool("create_directory", {"path": str(d)})
    assert res["ok"] is True
    assert d.exists()

    f = d / "note.txt"
    res = desktop.run_desktop_tool("write_text_file", {"path": str(f), "content": "hello", "overwrite": False})
    assert res["ok"] is True
    assert f.read_text(encoding="utf-8") == "hello"

    res = desktop.run_desktop_tool("read_text_file", {"path": str(f)})
    assert res["ok"] is True
    assert res["content"] == "hello"

    listing = desktop.run_desktop_tool("list_directory", {"path": str(d)})
    assert listing["ok"] is True
    assert any(i["name"] == "note.txt" for i in listing["items"])

    search = desktop.run_desktop_tool("search_files", {"query": "note", "root": str(root), "limit": 10})
    assert search["ok"] is True
    assert any("note.txt" in i["path"] for i in search["results"])

    dst = root / "moved.txt"
    res = desktop.run_desktop_tool("move_path", {"src": str(f), "dst": str(dst), "confirmed": True})
    assert res["ok"] is True
    assert dst.exists() and not f.exists()

    copy_dst = root / "copy.txt"
    res = desktop.run_desktop_tool("copy_path", {"src": str(dst), "dst": str(copy_dst)})
    assert res["ok"] is True
    assert copy_dst.exists() and dst.exists()


def test_file_ops_block_outside_root(desktop_env):
    desktop, root = desktop_env
    # DEFAULT_ALLOWED_ROOTS includes home and project dir; pick path outside those.
    outside = Path("C:/Windows/System32/carla-test-outside.txt")
    res = desktop.run_desktop_tool("write_text_file", {"path": str(outside), "content": "x"})
    assert res["ok"] is False
    assert "outside allowed roots" in res["error"].lower()


def test_write_overwrite_requires_confirmation(desktop_env):
    desktop, root = desktop_env
    f = root / "x.txt"
    f.write_text("old", encoding="utf-8")
    res = desktop.run_desktop_tool("write_text_file", {"path": str(f), "content": "new", "overwrite": True})
    assert res["ok"] is False
    assert "confirmation required" in res["error"].lower()
    res = desktop.run_desktop_tool("write_text_file", {"path": str(f), "content": "new", "overwrite": True, "confirmed": True})
    assert res["ok"] is True
    assert f.read_text(encoding="utf-8") == "new"


def test_open_url_rejects_non_http(desktop_env):
    desktop, _ = desktop_env
    res = desktop.run_desktop_tool("open_url", {"url": "file:///C:/Windows/system.ini"})
    assert res["ok"] is False


def test_launch_app_rejects_unknown(desktop_env):
    desktop, _ = desktop_env
    res = desktop.run_desktop_tool("launch_app", {"app_name": "definitely_not_an_allowlisted_app_12345"})
    assert res["ok"] is False
