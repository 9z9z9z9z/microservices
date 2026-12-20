"""Асинхронный producer доменных событий для FastAPI.

Producer создаётся один раз в lifespan приложения и закрывается при остановке.
acks="all" ждёт подтверждения записи leader и всех in-sync replicas,
enable_idempotence защищает от дублей при сетевых retry самого producer.
"""

from __future__ import annotations

import json
import os

from aiokafka import AIOKafkaProducer

from .contract import EventEnvelope


class KafkaEventProducer:
    def __init__(self, bootstrap_servers: str, topic: str) -> None:
        self.topic = topic
        self._producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap_servers,
            acks="all",
            enable_idempotence=True,
            key_serializer=lambda value: value.encode("utf-8"),
            value_serializer=lambda value: json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8"),
        )

    @classmethod
    def from_environment(cls) -> "KafkaEventProducer":
        return cls(
            bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"],
            topic=os.environ["KAFKA_TOPIC"],
        )

    async def start(self) -> None:
        await self._producer.start()

    async def stop(self) -> None:
        await self._producer.stop()

    async def publish(self, event: EventEnvelope) -> None:
        # Ключ aggregate_id сохраняет порядок событий одного бизнес-объекта
        # внутри одной partition.
        await self._producer.send_and_wait(
            self.topic,
            key=event.aggregate_id,
            value=event.model_dump(mode="json"),
            headers=[
                ("event_type", event.event_type.encode("utf-8")),
                ("correlation_id", event.correlation_id.encode("utf-8")),
            ],
        )
