"""Доступ к данным оповещений для gRPC-сервиса.

Таблица alerts общая с REST backend ЛР №3/№4: бизнес-данные остаются в той же
PostgreSQL, отдельная база для gRPC не создаётся. Строка подключения собирается
из переменных окружения (DATABASE_URL либо пара DB_HOST/DB_PORT/DB_NAME/DB_USER/
DB_PASSWORD); SQLite поддерживается для локальных проверок.
"""

import os
from datetime import datetime

from sqlalchemy import DateTime, String, create_engine, func, select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


def database_url_from_environment() -> str | URL:
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url:
        return explicit_url

    names = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            "Database configuration is missing from environment: " + ", ".join(missing)
        )

    return URL.create(
        drivername="postgresql+psycopg",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        database=os.environ["DB_NAME"],
    )


DATABASE_URL = database_url_from_environment()
_db_url = make_url(DATABASE_URL) if isinstance(DATABASE_URL, str) else DATABASE_URL
_engine_options: dict = {"pool_pre_ping": True}
if _db_url.get_backend_name() == "sqlite":
    _engine_options["connect_args"] = {"check_same_thread": False}
    if _db_url.database in (None, "", ":memory:"):
        _engine_options["poolclass"] = StaticPool

engine = create_engine(DATABASE_URL, **_engine_options)
SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class NoticeRecord(Base):
    """Отражение таблицы alerts REST backend'а (схема не меняется)."""

    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alert_code: Mapped[str] = mapped_column(String, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NoticeNotFoundError(Exception):
    pass


class NoticeAlreadyAcknowledgedError(Exception):
    pass


def initialize_database() -> None:
    """Создать схему, если её нет, и посеять примеры только в пустую таблицу."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        with db.begin():
            exists = db.scalar(select(NoticeRecord.id).limit(1))
            if exists is None:
                db.add_all(
                    [
                        NoticeRecord(
                            id="demo-1",
                            alert_code="press-07",
                            description="TEMP_HIGH",
                            severity="critical",
                            status="open",
                        ),
                        NoticeRecord(
                            id="demo-2",
                            alert_code="flow-02",
                            description="FLOW_LOW",
                            severity="warning",
                            status="acknowledged",
                        ),
                    ]
                )


def get_notice(notice_id: str) -> NoticeRecord | None:
    with SessionLocal() as db:
        return db.get(NoticeRecord, notice_id)


def acknowledge_notice(notice_id: str) -> NoticeRecord:
    """Перевести оповещение в acknowledged одной транзакцией."""
    with SessionLocal() as db:
        with db.begin():
            record = db.get(NoticeRecord, notice_id)
            if record is None:
                raise NoticeNotFoundError(notice_id)
            if record.status == "acknowledged":
                raise NoticeAlreadyAcknowledgedError(notice_id)
            record.status = "acknowledged"
            db.flush()
        db.refresh(record)
        return record
