from uuid import UUID

from alert_service.backend.events import build_alert_created_event


def test_alert_created_event_has_versioned_envelope() -> None:
    event = build_alert_created_event(
        alert_id="alert-123",
        equipment_id="press-07",
        description="TEMP_HIGH",
        severity="critical",
        status="open",
        correlation_id="request-456",
    )

    payload = event.model_dump(mode="json")

    assert UUID(payload["event_id"])
    assert payload["event_type"] == "maintenance.alert.created"
    assert payload["event_version"] == 1
    assert payload["aggregate_id"] == "press-07"
    assert payload["correlation_id"] == "request-456"
    assert payload["payload"] == {
        "alert_id": "alert-123",
        "equipment_id": "press-07",
        "description": "TEMP_HIGH",
        "severity": "critical",
        "status": "open",
    }
    assert event.occurred_at.tzinfo is not None
