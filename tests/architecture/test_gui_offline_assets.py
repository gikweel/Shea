"""GUI offline-asset guard: the bundled GUI must not depend on CDN scripts.

Script tags must point at local (vendored) assets so the desktop app
renders fully offline; external requests would also contradict the
privacy policy's local-first claim.
"""

from __future__ import annotations

import re
from pathlib import Path

GUI_WEB_DIR = Path(__file__).resolve().parents[2] / "src" / "shea" / "gui" / "web"

SCRIPT_SRC_PATTERN = re.compile(r"<script[^>]+src=[\"']([^\"']+)[\"']", re.IGNORECASE)


def _html_files() -> list[Path]:
    return sorted(GUI_WEB_DIR.glob("*.html"))


def test_no_remote_script_tags() -> None:
    offenders: dict[str, list[str]] = {}
    for html_path in _html_files():
        remote = [
            src
            for src in SCRIPT_SRC_PATTERN.findall(html_path.read_text(encoding="utf-8"))
            if src.startswith(("http://", "https://", "//"))
        ]
        if remote:
            offenders[html_path.name] = remote
    assert not offenders, f"Remote script tags found: {offenders}"


def test_vendored_assets_exist() -> None:
    vendor_dir = GUI_WEB_DIR / "vendor"
    for name, minimum_bytes in (("chart.umd.js", 100_000), ("marked.min.js", 20_000)):
        asset = vendor_dir / name
        assert asset.is_file(), f"Missing vendored asset: {asset}"
        assert asset.stat().st_size >= minimum_bytes, f"Vendored asset looks truncated: {asset}"


def test_every_script_reference_resolves_locally() -> None:
    for html_path in _html_files():
        for src in SCRIPT_SRC_PATTERN.findall(html_path.read_text(encoding="utf-8")):
            local = src.split("?")[0]
            if local.startswith("/"):
                local = local.lstrip("/")
            assert (GUI_WEB_DIR / local).is_file(), (
                f"{html_path.name} references missing script: {src}"
            )
