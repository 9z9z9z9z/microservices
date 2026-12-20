"""Consumer worker: manual commit, идемпотентная обработка, DLQ.

Работает как отдельный Deployment. Offset фиксируется только после успешной
обработки (at least once) или после записи невалидного сообщения в DLQ —
бесконечный retry для заведомо невалидного сообщения не выполняется.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from prometheus_client import Counter, Histogram, start_http_server
from pydantic import ValidationError

from .contract import EventEnvelope
from .store import ProcessedEventStore

logger = logging.getLogger("kafka-consumer")
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))
logger.propagate = False
stream_handler = logging.StreamHandler()
stream_handler.setFormatter(logging.Formatter("%(message)s"))
logger.handlers = [stream_handler]

PROCESSED = Counter(
    "kafka_events_processed_total",
    "Число событий, обработанных consumer",
    ["topic", "result"],
)
PROCESSING_SECONDS = Histogram(
    "kafka_event_processing_seconds",
    "Время обработки события",
    ["event_type"],
)


def log_event(**fields) -> None:
    logger.info(json.dumps({"timestamp": time.time(), **fields}, ensure_ascii=False))


async def handle_event(event: EventEnvelope, store: ProcessedEventStore) -> str:
    started = time.perf_counter()
    try:
        async def subject_side_effect(connection) -> None:
            # Предметная реакция варианта 3: фиксация отправки оповещения
            # ответственному за оборудование в журнале dispatch.
            await connection.execute(
                """
                INSERT INTO alert_dispatch_log(alert_id, equipment_id, severity)
                VALUES($1, $2, $3)
                ON CONFLICT (alert_id) DO NOTHING
                """,
                str(event.payload.get("alert_id")),
                event.aggregate_id,
                str(event.payload.get("severity", "unknown")),
            )

        inserted = await store.apply_once(
            event.event_id,
            event.event_type,
            event.aggregate_id,
            event.payload,
            subject_side_effect,
        )
        if not inserted:
            log_event(
                message="event_duplicate",
                event_id=str(event.event_id),
                event_type=event.event_type,
                aggregate_id=event.aggregate_id,
                correlation_id=event.correlation_id,
                result="duplicate",
                pod=socket.gethostname(),
            )
            return "duplicate"
        log_event(
            message="event_processed",
            event_id=str(event.event_id),
            event_type=event.event_type,
            aggregate_id=event.aggregate_id,
            correlation_id=event.correlation_id,
            result="processed",
            pod=socket.gethostname(),
        )
        return "processed"
    finally:
        PROCESSING_SECONDS.labels(event_type=event.event_type).observe(
            time.perf_counter() - started
        )


async def run() -> None:
    bootstrap_servers = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
    topic = os.environ["KAFKA_TOPIC"]
    dlq_topic = os.getenv("KAFKA_DLQ_TOPIC", f"{topic}-dlq")
    group_id = os.environ["KAFKA_GROUP_ID"]
    store = ProcessedEventStore(os.environ["DATABASE_URL"])

    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap_servers,
        group_id=group_id,
        client_id=f"worker-{socket.gethostname()}",
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        # Десериализация внутри цикла: битые байты и невалидный JSON
        # уходят в DLQ, а не роняют consumer в fetcher.
    )
    dlq_producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap_servers,
        acks="all",
        enable_idempotence=True,
        value_serializer=lambda value: json.dumps(value, ensure_ascii=False).encode("utf-8"),
    )

    start_http_server(int(os.getenv("METRICS_PORT", "8001")))
    await store.start()
    await consumer.start()
    await dlq_producer.start()
    log_event(message="worker_started", topic=topic, group_id=group_id, pod=socket.gethostname())
    try:
        async for message in consumer:
            try:
                raw_value = json.loads(message.value.decode("utf-8"))
                event = EventEnvelope.model_validate(raw_value)
                result = await handle_event(event, store)
                PROCESSED.labels(topic=topic, result=result).inc()
            except (ValidationError, json.JSONDecodeError, UnicodeDecodeError) as error:
                await dlq_producer.send_and_wait(
                    dlq_topic,
                    value={
                        "source_topic": topic,
                        "partition": message.partition,
                        "offset": message.offset,
                        "error": str(error),
                        "original_value": message.value.decode("utf-8", errors="replace"),
                    },
                )
                PROCESSED.labels(topic=topic, result="dlq").inc()
                log_event(
                    message="event_dlq",
                    source_topic=topic,
                    partition=message.partition,
                    offset=message.offset,
                    error=str(error).split("\n")[0],
                    pod=socket.gethostname(),
                )
            # Offset фиксируется только после успешной обработки или записи в DLQ.
            await consumer.commit()
    finally:
        await consumer.stop()
        await dlq_producer.stop()
        await store.stop()


if __name__ == "__main__":
    asyncio.run(run())
