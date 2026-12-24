"""Versioned event contracts for maintenance-alert domain events."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class EventEnvelope(BaseModel):
    """Stable envelope shared by producers and consumers."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID = Field(default_factory=uuid4)
    event_type: Literal["maintenance.alert.created"]
    event_version: int = Field(default=1, ge=1)
    occurred_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    aggregate_id: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)
    payload: dict[str, Any]


def build_alert_created_event(
    *,
    alert_id: str,
    equipment_id: str,
    description: str,
    severity: str,
    status: str,
    correlation_id: str,
) -> EventEnvelope:
    """Build the variant-3 event; alert_code is the project's equipment_id."""
    return EventEnvelope(
        event_type="maintenance.alert.created",
        event_version=1,
        aggregate_id=equipment_id,
        correlation_id=correlation_id,
        payload={
            "alert_id": alert_id,
            "equipment_id": equipment_id,
            "description": description,
            "severity": severity,
            "status": status,
        },
    )
