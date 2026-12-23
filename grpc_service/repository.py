"""PostgreSQL repository for the Lab 5 notice RPC service."""

import os

import psycopg
from psycopg.rows import dict_row


def _connect():
    required = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError("Missing database settings: " + ", ".join(missing))

    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=3,
    )


def get_notice(notice_id: str) -> dict | None:
    with _connect() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, alert_code, description, severity, status
                FROM alerts
                WHERE id = %s
                """,
                (notice_id,),
            )
            row = cursor.fetchone()
            return dict(row) if row is not None else None


def acknowledge_notice(notice_id: str) -> tuple[dict | None, str | None]:
    """Acknowledge an open notice in one transaction.

    Returns (notice, None) on success, (None, "not_found") when absent,
    or (current_notice, "already_acknowledged") for a repeated command.
    """
    with _connect() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, alert_code, description, severity, status
                FROM alerts
                WHERE id = %s
                FOR UPDATE
                """,
                (notice_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None, "not_found"

            if row["status"] == "acknowledged":
                return dict(row), "already_acknowledged"

            cursor.execute(
                """
                UPDATE alerts
                SET status = 'acknowledged'
                WHERE id = %s
                RETURNING id, alert_code, description, severity, status
                """,
                (notice_id,),
            )
            updated = cursor.fetchone()
            return dict(updated), None
