"""Test fixtures use an isolated in-memory SQLite database, never production PostgreSQL."""
import os

# Must be set before importing main.py, which creates the SQLAlchemy engine.
os.environ["DATABASE_URL"] = "sqlite+pysqlite://"

import pytest
from sqlalchemy import delete

from alert_service.backend.main import AlertRecord, Base, SessionLocal, engine


def seed_alerts() -> list[AlertRecord]:
    return [
        AlertRecord(
            id="alert-001",
            alert_code="press-07",
            description="TEMP_HIGH",
            severity="critical",
            status="open",
        ),
        AlertRecord(
            id="alert-002",
            alert_code="flow-02",
            description="FLOW_LOW",
            severity="warning",
            status="acknowledged",
        ),
    ]


@pytest.fixture(autouse=True)
def reset_database():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        with db.begin():
            db.execute(delete(AlertRecord))
            db.add_all(seed_alerts())
    yield
