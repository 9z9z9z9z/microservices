from types import SimpleNamespace
import pytest

from alert_service.backend.events import build_alert_created_event
from alert_service.worker.consumer import decode_and_validate


def _message(value: bytes, key: bytes | None = b"press-07"):
    return SimpleNamespace(value=value, key=key)


def test_decode_event_checks_key_and_contract() -> None:
    event = build_alert_created_event(
        alert_id="alert-123",
        equipment_id="press-07",
        description="TEMP_HIGH",
        severity="critical",
        status="open",
        correlation_id="request-123",
    )
    message = _message(event.model_dump_json().encode("utf-8"))

    decoded = decode_and_validate(message)

    assert decoded.event_id == event.event_id
    assert decoded.aggregate_id == "press-07"
    assert decoded.correlation_id == "request-123"


def test_decode_event_rejects_key_that_differs_from_aggregate() -> None:
    event = build_alert_created_event(
        alert_id="alert-123",
        equipment_id="press-07",
        description="TEMP_HIGH",
        severity="critical",
        status="open",
        correlation_id="request-123",
    )
    message = _message(event.model_dump_json().encode("utf-8"), key=b"flow-02")

    with pytest.raises(ValueError, match="does not match"):
        decode_and_validate(message)


def test_decode_event_rejects_invalid_json() -> None:
    with pytest.raises(ValueError):
        decode_and_validate(_message(b"{invalid-json"))

def test_decode_event_rejects_missing_payload_fields() -> None:
    event = build_alert_created_event(
        alert_id="alert-123",
        equipment_id="press-07",
        description="TEMP_HIGH",
        severity="critical",
        status="open",
        correlation_id="request-123",
    )
    payload = event.model_dump(mode="json")
    payload["payload"].pop("severity")
    import json

    message = _message(json.dumps(payload).encode("utf-8"))

    with pytest.raises(ValueError, match="missing non-empty fields"):
        decode_and_validate(message)
