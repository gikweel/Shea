from __future__ import annotations

from fastapi import APIRouter

from shea.api.consent import (
    CONSENT_VERSION,
    acceptance_current,
    current_record,
    read_consent,
    write_consent,
)

router = APIRouter(prefix="/consent", tags=["Consent"])


@router.get("/status")
async def consent_status() -> dict[str, object]:
    """Whether the current legal text has been accepted on this install."""
    record = read_consent()
    return {
        "accepted": acceptance_current(record),
        "consent_version": CONSENT_VERSION,
        "terms_version": record.get("terms_version") if record else None,
        "privacy_version": record.get("privacy_version") if record else None,
        "accepted_at": record.get("accepted_at") if record else None,
    }


@router.post("/accept")
async def accept_consent() -> dict[str, object]:
    """Record the user's acknowledgement of the terms and privacy policy."""
    record = current_record()
    write_consent(record)
    return {"accepted": True, **record}
