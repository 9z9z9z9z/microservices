"""Контракт доменного события варианта 3 (оповещения об обслуживании).

Event envelope содержит технические поля, общие для всех событий, и payload
с предметными данными. event_id нужен для идемпотентности consumer,
aggregate_id используется как Kafka key (сохраняет порядок событий одной
единицы оборудования внутри partition), correlation_id связывает HTTP-запрос,
producer и consumer в логах.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

ALERT_CREATED_EVENT = "maintenance.alert.created"


class EventEnvelope(BaseModel):
    """Общий контракт доменного события."""

    event_id: UUID = Field(default_factory=uuid4)
    event_type: str
    event_version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    aggregate_id: str
    correlation_id: str
    payload: dict[str, Any]


def build_alert_created_event(
    *,
    alert_id: str,
    equipment_id: str,
    severity: str,
    status: str,
    correlation_id: str,
) -> EventEnvelope:
    """Событие факта создания оповещения об обслуживании оборудования."""
    return EventEnvelope(
        event_type=ALERT_CREATED_EVENT,
        aggregate_id=equipment_id,
        correlation_id=correlation_id,
        payload={
            "alert_id": alert_id,
            "equipment_id": equipment_id,
            "severity": severity,
            "status": status,
        },
    )
