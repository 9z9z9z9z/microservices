"""Kafka consumer with at-least-once delivery, PostgreSQL deduplication and DLQ."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import socket
import time
from typing import Any

import asyncpg
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.structs import TopicPartition
from prometheus_client import Counter, Histogram, start_http_server
from pydantic import ValidationError

from alert_service.backend.events import EventEnvelope

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
logger = logging.getLogger("maintenance-alert-worker")
logger.setLevel(logging.INFO)

EVENTS_PROCESSED = Counter(
    "kafka_events_processed_total",
    "Kafka events completed by the maintenance event worker",
    ["result"],
)
EVENT_PROCESSING_SECONDS = Histogram(
    "kafka_event_processing_seconds",
    "Time spent validating, applying and committing a Kafka event",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)


def log_event(level: str, message: str, **fields: Any) -> None:
    record = {
        "message": message,
        "service": "kafka-event-worker",
        "pod": socket.gethostname(),
        **fields,
    }
    getattr(logger, level)(json.dumps(record, separators=(",", ":"), default=str))


def database_config() -> dict[str, Any]:
    required = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError("Missing database environment: " + ", ".join(missing))

    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.getenv("DB_PORT", "5432")),
        "database": os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "min_size": 1,
        "max_size": int(os.getenv("DB_POOL_MAX_SIZE", "4")),
        "command_timeout": 10,
    }


async def initialize_tables(pool: asyncpg.Pool) -> None:
    """Create the idempotency and demonstration side-effect tables."""
    async with pool.acquire() as connection:
        await connection.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_kafka_events (
                event_id UUID PRIMARY KEY,
                event_type TEXT NOT NULL,
                aggregate_id TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        await connection.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_dispatch_log (
                alert_id TEXT PRIMARY KEY,
                event_id UUID NOT NULL UNIQUE,
                equipment_id TEXT NOT NULL,
                description TEXT NOT NULL,
                severity TEXT NOT NULL,
                status TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                dispatched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )


async def apply_event_once(pool: asyncpg.Pool, event: EventEnvelope) -> str:
    """Atomically register event_id and apply the worker's PostgreSQL side effect."""
    async with pool.acquire() as connection:
        async with connection.transaction():
            inserted = await connection.fetchval(
                """
                INSERT INTO processed_kafka_events
                    (event_id, event_type, aggregate_id, correlation_id)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """,
                event.event_id,
                event.event_type,
                event.aggregate_id,
                event.correlation_id,
            )

            if inserted is None:
                return "duplicate"

            payload = event.payload
            await connection.execute(
                """
                INSERT INTO alert_dispatch_log
                    (alert_id, event_id, equipment_id, description,
                     severity, status, correlation_id)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                ON CONFLICT (alert_id) DO NOTHING
                """,
                str(payload["alert_id"]),
                event.event_id,
                str(payload["equipment_id"]),
                str(payload["description"]),
                str(payload["severity"]),
                str(payload["status"]),
                event.correlation_id,
            )

    return "processed"


def decode_and_validate(message: Any) -> EventEnvelope:
    """Decode JSON contract and verify the Kafka key matches aggregate_id."""
    if message.value is None:
        raise ValueError("Kafka message value is empty")

    event = EventEnvelope.model_validate_json(message.value)

    # This worker deliberately supports only version 1 of this event contract.
    if event.event_version != 1:
        raise ValueError(f"Unsupported maintenance.alert.created version: {event.event_version}")

    message_key = message.key.decode("utf-8") if message.key is not None else None
    if message_key != event.aggregate_id:
        raise ValueError(
            f"Kafka key {message_key!r} does not match aggregate_id {event.aggregate_id!r}"
        )

    required_text_fields = (
        "alert_id",
        "equipment_id",
        "description",
        "severity",
        "status",
    )
    missing = [
        field
        for field in required_text_fields
        if not isinstance(event.payload.get(field), str) or not event.payload[field].strip()
    ]
    if missing:
        raise ValueError("Event payload is missing non-empty fields: " + ", ".join(missing))

    if event.payload["equipment_id"] != event.aggregate_id:
        raise ValueError("payload.equipment_id does not match aggregate_id")
    if event.payload["severity"] not in {"warning", "critical"}:
        raise ValueError("Unsupported alert severity in event payload")
    if event.payload["status"] not in {"open", "acknowledged"}:
        raise ValueError("Unsupported alert status in event payload")

    return event


async def send_to_dlq(
    producer: AIOKafkaProducer,
    *,
    dlq_topic: str,
    message: Any,
    error: Exception,
) -> dict[str, Any]:
    """Publish invalid source data with exact origin coordinates and raw bytes."""
    original_value = message.value or b""
    envelope = {
        "source_topic": message.topic,
        "source_partition": message.partition,
        "source_offset": message.offset,
        "source_timestamp": message.timestamp,
        "error": str(error),
        "original_key": (
            message.key.decode("utf-8", errors="replace")
            if message.key is not None
            else None
        ),
        "original_value": original_value.decode("utf-8", errors="replace"),
        "original_value_base64": base64.b64encode(original_value).decode("ascii"),
    }

    metadata = await producer.send_and_wait(
        dlq_topic,
        key=message.key,
        value=json.dumps(envelope, separators=(",", ":")).encode("utf-8"),
        headers=[
            ("source_topic", message.topic.encode("utf-8")),
            ("source_partition", str(message.partition).encode("ascii")),
            ("source_offset", str(message.offset).encode("ascii")),
        ],
    )
    return {
        "topic": metadata.topic,
        "partition": metadata.partition,
        "offset": metadata.offset,
    }


async def commit_message(consumer: AIOKafkaConsumer, message: Any) -> None:
    """Commit only this record's next offset, never fetched-but-unprocessed records."""
    partition = TopicPartition(message.topic, message.partition)
    await consumer.commit({partition: message.offset + 1})


async def run_worker() -> None:
    bootstrap = os.getenv(
        "KAFKA_BOOTSTRAP_SERVERS",
        "lab-kafka-kafka-bootstrap.kafka.svc.cluster.local:9092",
    )
    topic = os.getenv("KAFKA_TOPIC", "maintenance.events")
    dlq_topic = os.getenv("KAFKA_DLQ_TOPIC", "maintenance.events-dlq")
    group_id = os.getenv("KAFKA_GROUP_ID", "maintenance-event-workers")
    metrics_port = int(os.getenv("WORKER_METRICS_PORT", "8001"))

    pool = await asyncpg.create_pool(**database_config())
    await initialize_tables(pool)

    producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap,
        client_id=f"maintenance-event-worker-dlq-{socket.gethostname()}",
        acks="all",
        enable_idempotence=True,
        request_timeout_ms=10_000,
    )
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap,
        client_id=f"maintenance-event-worker-{socket.gethostname()}",
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        request_timeout_ms=30_000,
        session_timeout_ms=10_000,
        heartbeat_interval_ms=3_000,
    )

    start_http_server(metrics_port, addr="0.0.0.0")
    log_event(
        "info",
        "worker_starting",
        bootstrap_servers=bootstrap,
        topic=topic,
        dlq_topic=dlq_topic,
        group_id=group_id,
        metrics_port=metrics_port,
    )

    try:
        await producer.start()
        await consumer.start()
        log_event("info", "worker_started", topic=topic, group_id=group_id)

        async for message in consumer:
            started = time.perf_counter()
            event: EventEnvelope | None = None

            try:
                try:
                    event = decode_and_validate(message)
                except (UnicodeDecodeError, ValueError, ValidationError) as exc:
                    dlq_metadata = await send_to_dlq(
                        producer,
                        dlq_topic=dlq_topic,
                        message=message,
                        error=exc,
                    )
                    # Source offset is committed only after DLQ broker acknowledgement.
                    await commit_message(consumer, message)
                    EVENTS_PROCESSED.labels(result="dlq").inc()
                    log_event(
                        "warning",
                        "kafka_event_sent_to_dlq",
                        source_topic=message.topic,
                        source_partition=message.partition,
                        source_offset=message.offset,
                        dlq=dlq_metadata,
                        error=str(exc),
                    )
                    continue

                result = await apply_event_once(pool, event)
                # PostgreSQL transaction completes before the source offset commit.
                await commit_message(consumer, message)
                EVENTS_PROCESSED.labels(result=result).inc()

                log_event(
                    "info",
                    "kafka_event_processed",
                    result=result,
                    topic=message.topic,
                    partition=message.partition,
                    offset=message.offset,
                    event_id=str(event.event_id),
                    event_type=event.event_type,
                    event_version=event.event_version,
                    aggregate_id=event.aggregate_id,
                    correlation_id=event.correlation_id,
                )
            except Exception:
                # Do not commit on DB, DLQ or offset-commit failures. The message
                # will be delivered again after this consumer restarts/rejoins.
                log_event(
                    "exception",
                    "kafka_event_processing_failed",
                    topic=message.topic,
                    partition=message.partition,
                    offset=message.offset,
                    event_id=str(event.event_id) if event else None,
                    correlation_id=event.correlation_id if event else None,
                )
                raise
            finally:
                EVENT_PROCESSING_SECONDS.observe(time.perf_counter() - started)
    finally:
        await consumer.stop()
        await producer.stop()
        await pool.close()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        pass
