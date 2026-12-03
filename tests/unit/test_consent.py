from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from shea.api.consent import (
    CONSENT_VERSION,
    TERMS_VERSION,
    acceptance_current,
    current_record,
    read_consent,
    write_consent,
)
from shea.api.server import create_app


def test_read_consent_returns_none_for_missing_file(tmp_path: Path) -> None:
    assert read_consent(tmp_path / "consent.json") is None


def test_read_consent_ignores_corrupt_file(tmp_path: Path) -> None:
    target = tmp_path / "consent.json"
    target.write_text("not json", encoding="utf-8")
    assert read_consent(target) is None


def test_write_and_read_consent_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "consent.json"
    record = current_record()
    write_consent(record, target)
    stored = json.loads(target.read_text(encoding="utf-8"))
    assert stored["terms_version"] == TERMS_VERSION
    assert read_consent(target) == record


def test_acceptance_current_requires_matching_versions() -> None:
    assert not acceptance_current(None)
    assert not acceptance_current({"terms_version": "0.9"})
    record = current_record()
    assert acceptance_current(record)
    stale = dict(record, terms_version="0.0.1")
    assert not acceptance_current(stale)


def test_consent_status_endpoint_defaults_to_not_accepted(
    tmp_path: Path, monkeypatch: __import__("pytest").MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_DB_PATH", str(tmp_path / "shea.db"))
    client = TestClient(create_app())
    response = client.get("/api/consent/status")
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is False
    assert body["consent_version"] == CONSENT_VERSION


def test_consent_accept_endpoint_persists_acceptance(
    tmp_path: Path, monkeypatch: __import__("pytest").MonkeyPatch
) -> None:
    monkeypatch.setenv("SHEA_DB_PATH", str(tmp_path / "shea.db"))
    client = TestClient(create_app())

    accepted = client.post("/api/consent/accept")
    assert accepted.status_code == 200
    assert accepted.json()["accepted"] is True

    status = client.get("/api/consent/status").json()
    assert status["accepted"] is True
    assert status["accepted_at"] is not None

    record = read_consent()
    assert record is not None
    assert acceptance_current(record)
