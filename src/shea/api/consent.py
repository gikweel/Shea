"""First-run legal acknowledgement state for the desktop and web GUI.

The consent record lives next to the runtime database as a small JSON
file: acceptance is a user-level fact about this installation, not
agent-plane state, so it stays out of the SQLite schema and migrations.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CONSENT_VERSION = "1.0"
TERMS_VERSION = "1.0"
PRIVACY_VERSION = "1.0"


def _consent_file() -> Path:
    db_path = os.environ.get("SHEA_DB_PATH", "shea.db")
    return Path(db_path).expanduser().parent / "consent.json"


def read_consent(path: Path | None = None) -> dict[str, Any] | None:
    """Return the stored consent record, or None when never accepted."""
    target = path if path is not None else _consent_file()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_consent(record: dict[str, Any], path: Path | None = None) -> None:
    target = path if path is not None else _consent_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def acceptance_current(record: dict[str, Any] | None) -> bool:
    """Acceptance only counts when it covers the current legal text."""
    if not record:
        return False
    return (
        record.get("consent_version") == CONSENT_VERSION
        and record.get("terms_version") == TERMS_VERSION
        and record.get("privacy_version") == PRIVACY_VERSION
    )


def current_record() -> dict[str, Any]:
    """Build a fresh acceptance record for the current legal versions."""
    return {
        "consent_version": CONSENT_VERSION,
        "terms_version": TERMS_VERSION,
        "privacy_version": PRIVACY_VERSION,
        "accepted_at": datetime.now(UTC).isoformat(),
    }
