"""Идемпотентная фиксация обработанных событий в PostgreSQL.

PRIMARY KEY по event_id нейтрализует повторную доставку at least once:
повторный INSERT не выполняется, а side effect не повторяется.
Запись event_id и предметный side effect выполняются в одной транзакции.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from uuid import UUID

import asyncpg


class ProcessedEventStore:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._pool: asyncpg.Pool | None = None

    async def start(self) -> None:
        self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=4)
        async with self._pool.acquire() as connection:
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS processed_kafka_events (
                    event_id UUID PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    aggregate_id TEXT NOT NULL,
                    payload JSONB NOT NULL,
                    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_dispatch_log (
                    alert_id TEXT PRIMARY KEY,
                    equipment_id TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    dispatched_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )

    async def stop(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    async def apply_once(
        self,
        event_id: UUID,
        event_type: str,
        aggregate_id: str,
        payload: dict,
        side_effect: Callable[[asyncpg.Connection], Awaitable[None]],
    ) -> bool:
        """Атомарно фиксирует event ID и предметный side effect."""
        if self._pool is None:
            raise RuntimeError("Хранилище не запущено")
        async with self._pool.acquire() as connection:
            async with connection.transaction():
                result = await connection.fetchval(
                    """
                    INSERT INTO processed_kafka_events(event_id, event_type, aggregate_id, payload)
                    VALUES($1, $2, $3, $4::jsonb)
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING event_id
                    """,
                    event_id,
                    event_type,
                    aggregate_id,
                    json.dumps(payload, ensure_ascii=False),
                )
                if result is None:
                    return False
                await side_effect(connection)
                return True
