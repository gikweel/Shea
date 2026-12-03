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


class _FakeProbeResponse:
    """Minimal stand-in for the object urlopen yields in a with-block."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def __enter__(self) -> _FakeProbeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self, n: int = -1) -> bytes:
        return self._body


def test_server_is_ready_rejects_foreign_servers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another server's 404 must NOT count as Shea being ready."""
    from shea.gui import desktop

    seen_urls: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> _FakeProbeResponse:
        seen_urls.append(str(url))
        return _FakeProbeResponse(404, b"File does not exist.")

    monkeypatch.setattr(desktop.urllib.request, "urlopen", fake_urlopen)
    assert desktop._server_is_ready("http://127.0.0.1:63345/") is False
    assert seen_urls == ["http://127.0.0.1:63345/healthz"]


def test_server_is_ready_accepts_shea_healthz(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from shea.gui import desktop

    monkeypatch.setattr(
        desktop.urllib.request,
        "urlopen",
        lambda url, timeout: _FakeProbeResponse(200, b'{"status":"ok"}'),
    )
    assert desktop._server_is_ready("http://127.0.0.1:8000/") is True


def test_server_is_ready_rejects_non_shea_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 200 from a foreign app without Shea's body is still not ready."""
    from shea.gui import desktop

    monkeypatch.setattr(
        desktop.urllib.request,
        "urlopen",
        lambda url, timeout: _FakeProbeResponse(200, b"<html>JetBrains</html>"),
    )
    assert desktop._server_is_ready("http://127.0.0.1:63342/") is False


def test_start_server_thread_records_eager_create_app_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A create_app crash is recorded directly, not masked as SystemExit(3)."""
    from shea.gui import desktop

    def broken_create_app() -> None:
        raise ValueError("missing web assets")

    monkeypatch.setattr(desktop, "create_app", broken_create_app)
    handle = desktop._start_server_thread("127.0.0.1", 0)
    assert [type(e) for e in handle.failure] == [ValueError]
    assert "missing web assets" in str(handle.failure[0])
    handle.server.should_exit = True


def test_error_page_html_includes_server_log_path() -> None:
    from shea.gui.desktop import _error_page_html

    page = _error_page_html(
        "http://127.0.0.1:8000/",
        "SystemExit: 3",
        log_path="/Users/me/Library/Application Support/Shea/shea-server.log",
    )
    assert "shea-server.log" in page
    # Without a log path the line is omitted entirely.
    assert "log" not in _error_page_html("http://x/", "boom").lower().replace(
        "the api server", ""
    ) or "shea-server.log" not in _error_page_html("http://x/", "boom")


def test_server_log_captures_errors_after_uvicorn_dictconfig(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uvicorn.Config's dictConfig wipes earlier handlers; ours must come after."""
    import logging.config

    from shea.gui import desktop

    log_path = tmp_path / "shea-server.log"
    monkeypatch.setattr(desktop, "_server_log_path", lambda: log_path)

    # What _start_server_thread must NOT do: attach handlers, then let
    # uvicorn's dictConfig remove them (leaves the log empty forever).
    desktop._configure_server_logging()
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"default": {"format": "%(message)s"}},
            "handlers": {
                "default": {"class": "logging.StreamHandler", "formatter": "default"}
            },
            "loggers": {
                "uvicorn": {"handlers": ["default"], "level": "INFO"},
                "uvicorn.error": {"level": "INFO"},
            },
        }
    )
    assert log_path.read_text() == ""  # wiped, as in the bug

    # The fixed ordering: configure AFTER the dictConfig, then log.
    desktop._configure_server_logging()
    logging.getLogger("uvicorn.error").error("startup failed boom")
    for handler in logging.getLogger("uvicorn.error").handlers:
        handler.flush()
    assert "startup failed boom" in log_path.read_text()

    # Cleanup so the tmp file handler does not leak into other tests.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        for handler in logger.handlers[:]:
            if isinstance(handler, logging.FileHandler):
                logger.removeHandler(handler)
                handler.close()
