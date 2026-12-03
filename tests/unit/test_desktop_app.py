from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
import uvicorn

from shea.gui.desktop import _configure_data_paths


def test_desktop_uses_configured_user_data_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_directory = tmp_path / "shea-data"
    monkeypatch.setenv("SHEA_DATA_DIR", str(data_directory))
    monkeypatch.delenv("SHEA_DB_PATH", raising=False)
    monkeypatch.delenv("SHEA_WORKSPACE", raising=False)

    _configure_data_paths(None, None)

    assert Path(os.environ["SHEA_DB_PATH"]) == data_directory / "shea.db"
    assert Path(os.environ["SHEA_WORKSPACE"]) == data_directory / "workspace"
    assert (data_directory / "workspace").is_dir()


def test_desktop_preserves_explicit_database_and_workspace_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db_path = tmp_path / "custom" / "shea.db"
    workspace = tmp_path / "custom-workspace"
    monkeypatch.delenv("SHEA_DB_PATH", raising=False)
    monkeypatch.delenv("SHEA_WORKSPACE", raising=False)

    _configure_data_paths(str(db_path), str(workspace))

    assert Path(os.environ["SHEA_DB_PATH"]) == db_path
    assert Path(os.environ["SHEA_WORKSPACE"]) == workspace
    assert db_path.parent.is_dir()
    assert workspace.is_dir()


def test_error_page_html_escapes_and_explains_failure() -> None:
    from shea.gui.desktop import _error_page_html

    page = _error_page_html(
        "http://127.0.0.1:8000/", "RuntimeError: Directory does not exist"
    )
    assert "RuntimeError: Directory does not exist" in page
    assert "http://127.0.0.1:8000/" in page
    # Hostile detail must not inject markup.
    malicious = _error_page_html("http://x/", "<script>alert(1)</script>")
    assert "<script>" not in malicious


def test_start_server_thread_surfaces_startup_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A crashing create_app must be recorded, not silently swallowed."""
    from shea.gui import desktop

    def broken_create_app() -> None:
        raise RuntimeError("broken install")

    monkeypatch.setattr(desktop, "create_app", broken_create_app)
    handle = desktop._start_server_thread("127.0.0.1", 0)
    assert isinstance(handle.server, uvicorn.Server)
    deadline = time.time() + 10
    while not handle.failure and time.time() < deadline:
        time.sleep(0.05)
    assert handle.failure, "expected the startup failure to be recorded"
    assert isinstance(handle.failure[0], RuntimeError)
    handle.server.should_exit = True
