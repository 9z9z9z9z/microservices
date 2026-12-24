"""Async Kafka producer with one client per FastAPI process."""

import asyncio
import json
import logging
import os

from aiokafka import AIOKafkaProducer

from .events import EventEnvelope

logger = logging.getLogger("maintenance-alert-backend.kafka")


class KafkaEventProducer:
    """Publishes versioned events and waits for broker acknowledgement."""

    def __init__(self, *, bootstrap_servers: str, topic: str) -> None:
        if not bootstrap_servers.strip():
            raise ValueError("KAFKA_BOOTSTRAP_SERVERS must not be empty")
        if not topic.strip():
            raise ValueError("KAFKA_TOPIC must not be empty")

        self.topic = topic
        self._producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap_servers,
            client_id=f"maintenance-alert-backend-{os.getenv('HOSTNAME', 'local')}",
            acks="all",
            enable_idempotence=True,
            request_timeout_ms=10_000,
        )
        self._started = False
        self._closed = False
        self._start_lock = asyncio.Lock()

    @classmethod
    def from_environment(cls) -> "KafkaEventProducer":
        """Create the producer using Kubernetes Deployment environment."""
        bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()
        topic = os.getenv("KAFKA_TOPIC", "").strip()
        return cls(bootstrap_servers=bootstrap_servers, topic=topic)

    async def start(self) -> None:
        """Start the single underlying client; safe to call more than once."""
        async with self._start_lock:
            if self._closed:
                raise RuntimeError("Kafka producer is already closed")
            if not self._started:
                await asyncio.wait_for(self._producer.start(), timeout=12.0)
                self._started = True

    async def publish(self, event: EventEnvelope) -> None:
        """Publish an event with aggregate_id as key and wait for its ack."""
        await self.start()

        metadata = await asyncio.wait_for(
            self._producer.send_and_wait(
                self.topic,
                key=event.aggregate_id.encode("utf-8"),
                value=event.model_dump_json().encode("utf-8"),
                headers=[
                    ("event_id", str(event.event_id).encode("utf-8")),
                    ("event_type", event.event_type.encode("utf-8")),
                    ("correlation_id", event.correlation_id.encode("utf-8")),
                ],
            ),
            timeout=15.0,
        )

        logger.info(
            json.dumps(
                {
                    "message": "kafka_event_published",
                    "topic": metadata.topic,
                    "partition": metadata.partition,
                    "offset": metadata.offset,
                    "event_id": str(event.event_id),
                    "event_type": event.event_type,
                    "event_version": event.event_version,
                    "aggregate_id": event.aggregate_id,
                    "correlation_id": event.correlation_id,
                },
                separators=(",", ":"),
            )
        )

    async def stop(self) -> None:
        """Flush pending records and close the client during app shutdown."""
        async with self._start_lock:
            if not self._closed:
                try:
                    await self._producer.stop()
                finally:
                    self._started = False
                    self._closed = True
