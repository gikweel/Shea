"""Guards the wheel packaging of runtime data files.

The server is deployed by building a wheel (containers, ``pip install .``)
and reads the bundled web GUI and the SQL migrations relative to its module
path. If these non-Python files ever drop out of the wheel, the server
cannot start (``RuntimeError: Directory ... does not exist``) even though
running from the source tree works fine.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

REQUIRED_ASSETS = (
    "shea/gui/web/index.html",
    "shea/gui/web/auth.js",
    "shea/gui/web/vendor/chart.umd.js",
    "shea/gui/web/vendor/marked.min.js",
    "shea/persistence/sqlite/migrations/0001_initial.sql",
)


def test_wheel_contains_gui_assets_and_migrations(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            ".",
            "--no-deps",
            "--no-cache-dir",
            "-w",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr[-2000:]

    wheel = next(tmp_path.glob("shea-*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())

    for asset in REQUIRED_ASSETS:
        assert asset in names, f"{asset} is missing from the built wheel"
