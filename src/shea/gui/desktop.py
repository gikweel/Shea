from __future__ import annotations

import html
import logging
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple, cast

import uvicorn
import webview

from shea.api.server import create_app

SERVER_READY_TIMEOUT_SECONDS = 30.0
SERVER_READY_POLL_SECONDS = 0.25


def _default_data_directory() -> Path:
    configured_directory = os.environ.get("SHEA_DATA_DIR")
    if configured_directory:
        return Path(configured_directory).expanduser()
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "Shea"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Shea"
    data_home = os.environ.get("XDG_DATA_HOME")
    base = Path(data_home).expanduser() if data_home else Path.home() / ".local" / "share"
    return base / "shea"


def _configure_data_paths(db_path: str | None, workspace: str | None) -> None:
    data_directory = _default_data_directory()
    database = Path(db_path).expanduser() if db_path else data_directory / "shea.db"
    workspace_directory = (
        Path(workspace).expanduser() if workspace else data_directory / "workspace"
    )
    os.environ.setdefault("SHEA_DB_PATH", str(database))
    os.environ.setdefault("SHEA_WORKSPACE", str(workspace_directory))
    Path(os.environ["SHEA_DB_PATH"]).expanduser().parent.mkdir(parents=True, exist_ok=True)
    Path(os.environ["SHEA_WORKSPACE"]).expanduser().mkdir(parents=True, exist_ok=True)


def _server_log_path() -> Path:
    """Where the frozen desktop app writes the API server's log output."""
    return Path(_default_data_directory()) / "shea-server.log"


def _configure_server_logging() -> None:
    """Send uvicorn's log stream (including startup tracebacks) to a file.

    Inside a ``.app`` bundle stderr is not attached to anything a user can
    read, and uvicorn swallows lifespan/bind failures into ``sys.exit(3)``.
    Capturing its loggers to a file preserves the *real* error so the error
    page and support conversations are not stuck guessing.

    Must be called **after** ``uvicorn.Config`` is constructed: uvicorn's
    constructor applies ``logging.config.dictConfig``, which removes every
    handler attached to the loggers it configures — handlers added before
    it are silently discarded and the log file stays empty.
    """
    try:
        log_path = _server_log_path()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            logger = logging.getLogger(name)
            logger.addHandler(handler)
            if logger.level == logging.NOTSET or logger.level > logging.INFO:
                logger.setLevel(logging.INFO)
    except OSError:
        # Logging must never be the reason the app fails to start.
        pass


def _port_is_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _pick_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def run_api_server(host: str, port: int) -> None:
    """Run the FastAPI server in the current (or a spawned) process."""
    uvicorn.run(create_app, host=host, port=port, log_level="error")


def _start_server_thread(host: str, port: int) -> _ServerHandle:
    """Serve the API in a daemon thread of the main process.

    A subprocess re-launched through multiprocessing is fragile inside a
    PyInstaller bundle (spawn re-executes the frozen exe); a thread keeps
    the server in-process so a startup failure surfaces to the readiness
    check instead of leaving the window staring at a dead port. Any
    exception raised while starting (e.g. a broken installation) is
    recorded on the handle so the error page can explain itself.
    """
    failure: list[BaseException] = []
    app, eager_failure = _build_app_or_failure()
    if eager_failure:
        failure.extend(eager_failure)
        # A placeholder server the caller can still signal; never started.
        server = uvicorn.Server(
            uvicorn.Config(app=None, host=host, port=port)  # type: ignore[arg-type]
        )
        _configure_server_logging()
        return _ServerHandle(server=server, failure=failure)

    config = uvicorn.Config(cast(Any, app), host=host, port=port, log_level="error")
    server = uvicorn.Server(config)
    # After Config, not before: its dictConfig wipes earlier handlers.
    _configure_server_logging()

    def _run() -> None:
        try:
            server.run()
        except BaseException as exc:  # noqa: BLE001 - surfaced to the user
            failure.append(exc)
            print(
                "shea: the local API server failed to start,",
                file=sys.stderr,
            )
            traceback.print_exception(type(exc), exc, exc.__traceback__)

    thread = threading.Thread(target=_run, name="shea-api-server", daemon=True)
    thread.start()
    return _ServerHandle(server=server, failure=failure)


def _build_app_or_failure() -> tuple[object, list[BaseException]]:
    """Instantiate the FastAPI app eagerly so mount/import errors surface.

    When ``create_app`` is handed to uvicorn as a factory, uvicorn converts
    any exception it raises into ``sys.exit(3)`` and logs the real error to
    stderr — invisible inside a ``.app``. Building it here first means a
    broken installation (missing assets, bad import) fails with the actual
    exception, which the error page can show verbatim.
    """
    try:
        return create_app(), []
    except BaseException as exc:  # noqa: BLE001 - surfaced to the user
        traceback.print_exception(type(exc), exc, exc.__traceback__)
        return None, [exc]


def _server_is_ready(url: str) -> bool:
    """True only when a *Shea* server answers at ``url``.

    A bare TCP/HTTP probe is not enough: another local server (an IDE's
    built-in webserver, a leftover process) may have claimed the port after
    it was picked, and its 404 would otherwise count as "ready". The probe
    therefore requires a 200 from ``/healthz`` carrying Shea's body.
    """
    probe_url = url.rstrip("/") + "/healthz"
    try:
        with urllib.request.urlopen(probe_url, timeout=2) as response:
            if int(response.status) != 200:
                return False
            return b"ok" in response.read(64)
    except (urllib.error.URLError, OSError):
        return False


def _wait_for_server(url: str, timeout: float = SERVER_READY_TIMEOUT_SECONDS) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _server_is_ready(url):
            return True
        time.sleep(SERVER_READY_POLL_SECONDS)
    return False


class _ServerHandle(NamedTuple):
    """The running uvicorn server plus any startup failure it recorded."""

    server: uvicorn.Server
    failure: list[BaseException]


def _error_page_html(
    expected_url: str, detail: str, log_path: str | None = None
) -> str:
    """Build the fallback HTML shown when the local server never came up.

    Returned as a plain string and passed to ``webview.create_window(html=...)``
    rather than as a ``data:`` URL: some webview backends mishandle long data
    URIs and navigate to a corrupted URL instead of rendering the page.
    """
    message = (
        "Shea could not start its local server.<br><br>"
        f"Expected API at <code>{html.escape(expected_url)}</code><br><br>"
        f"Reason: <code>{html.escape(detail)}</code><br><br>"
    )
    if log_path:
        message += (
            "The full server log (with the underlying error) is at "
            f"<code>{html.escape(log_path)}</code><br><br>"
        )
    message += (
        "Close this window and try again. If it keeps failing, launch "
        "<code>python3 -m shea desktop</code> from a terminal to see the error."
    )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Shea</title>"
        "<style>body{font-family:sans-serif;background:#14141a;color:#e8e8ee;"
        "display:flex;align-items:center;justify-content:center;height:100vh;"
        "margin:0}main{max-width:32rem;padding:2rem;text-align:center}</style>"
        "</head><body><main><h1>Shea failed to start</h1><p>"
        + message
        + "</p></main></body></html>"
    )


def start_desktop_app(
    host: str = "127.0.0.1",
    port: int | None = None,
    *,
    db_path: str | None = None,
    workspace: str | None = None,
) -> None:
    """Launch the native desktop window and the backend server."""
    _configure_data_paths(db_path, workspace)

    if port is None or not _port_is_available(host, port):
        port = _pick_free_port(host)

    handle = _start_server_thread(host, port)
    url = f"http://{host}:{port}/"

    if _wait_for_server(url):
        window = webview.create_window(  # pyright: ignore[reportUnknownMemberType]
            title="Shea Agent",
            url=url,
            width=1024,
            height=768,
            min_size=(800, 600),
            text_select=True,
        )
    else:
        # Render the failure as a native HTML string, not a URL: data: URIs
        # are unreliable across webview backends and a broken URL can send
        # the window to whatever else answers on localhost.
        error = handle.failure[0] if handle.failure else None
        detail = (
            f"{type(error).__name__}: {error}" if error else "the API server did not become ready in time."
        )
        if isinstance(error, SystemExit):
            detail += (
                " (uvicorn aborted during startup — usually the port was "
                "taken by another app, or the API crashed while starting. "
                "See the server log below.)"
            )
        window = webview.create_window(  # pyright: ignore[reportUnknownMemberType]
            title="Shea Agent",
            html=_error_page_html(url, detail, str(_server_log_path())),
            width=1024,
            height=768,
            min_size=(800, 600),
            text_select=True,
        )

    if window is None:
        handle.server.should_exit = True
        raise RuntimeError("Failed to create the Shea desktop window.")

    try:
        webview.start(debug=False)
    finally:
        handle.server.should_exit = True


if __name__ == "__main__":
    start_desktop_app()
