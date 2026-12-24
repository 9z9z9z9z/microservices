from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

from alert_service.backend.main import app


client = TestClient(app)


class RecordingProducer:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def publish(self, event: Any) -> None:
        self.events.append(event)


class FailingProducer:
    async def publish(self, event: Any) -> None:
        raise RuntimeError("Kafka broker is unavailable")


def _new_alert_payload() -> dict[str, str]:
    return {
        "alert_code": f"lab7-{uuid4()}",
        "description": "TEMP_HIGH",
        "severity": "critical",
    }


def test_create_alert_publishes_event_with_request_correlation(monkeypatch) -> None:
    producer = RecordingProducer()
    monkeypatch.setattr(app.state, "kafka_producer", producer, raising=False)
    monkeypatch.setattr(app.state, "kafka_required", True, raising=False)

    response = client.post(
        "/alerts",
        json=_new_alert_payload(),
        headers={"X-Request-ID": "lab7-correlation-test-01"},
    )

    assert response.status_code == 201
    assert response.headers["x-request-id"] == "lab7-correlation-test-01"
    assert response.headers["x-event-id"]
    assert len(producer.events) == 1

    event = producer.events[0]
    assert event.event_type == "maintenance.alert.created"
    assert event.event_version == 1
    assert event.aggregate_id == response.json()["alert_code"]
    assert event.correlation_id == "lab7-correlation-test-01"
    assert event.payload["alert_id"] == response.json()["id"]


def test_kafka_failure_returns_503_after_database_commit(monkeypatch) -> None:
    monkeypatch.setattr(app.state, "kafka_producer", FailingProducer(), raising=False)
    monkeypatch.setattr(app.state, "kafka_required", True, raising=False)
    payload = _new_alert_payload()

    response = client.post(
        "/alerts",
        json=payload,
        headers={"X-Request-ID": "lab7-kafka-failure-test"},
    )

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["alert_id"]
    assert detail["event_id"]

    persisted = client.get("/alerts", params={"alert_code": payload["alert_code"]})
    assert persisted.status_code == 200
    assert len(persisted.json()) == 1
