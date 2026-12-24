"""API службы оповещений оборудования.

Параметры БД берутся исключительно из окружения. В учебном развёртывании
схема создаётся через Base.metadata.create_all; для эксплуатации нужна Alembic.
"""

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import (
    DateTime,
    Index,
    String,
    create_engine,
    func,
    select,
    text,
)
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.concurrency import run_in_threadpool

from .events import build_alert_created_event
from .kafka_producer import KafkaEventProducer

logger = logging.getLogger("maintenance-alert-backend")
logger.setLevel(logging.INFO)

# Send Backend and child Kafka producer logs to the container's stderr/stdout.
# Uvicorn configures its own loggers; it does not guarantee a handler for this
# application logger. Child loggers (maintenance-alert-backend.kafka) propagate
# to this handler.
if not logger.handlers:
    _stream_handler = logging.StreamHandler()
    _stream_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_stream_handler)

# Avoid duplicate application log lines via the root logger.
logger.propagate = False

SERVICE_NAME = os.getenv("SERVICE_NAME", "maintenance-alert-service")
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "0.1.0")


def database_url_from_environment() -> str | URL:
    """Build a connection URL from environment variables, supporting URL-escaped passwords."""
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


class AlertRecord(Base):
    """SQLAlchemy representation of a domain alert."""

    __tablename__ = "alerts"
    __table_args__ = (
        # A database-level guard against duplicate open alerts, including races.
        Index(
            "uq_open_alert_code_description",
            "alert_code",
            "description",
            unique=True,
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alert_code: Mapped[str] = mapped_column(String, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AlertCreate(BaseModel):
    alert_code: str = Field(min_length=1)
    description: str = Field(min_length=2, max_length=40)
    severity: Literal["warning", "critical"]


class AlertPatch(BaseModel):
    description: str | None = Field(default=None, min_length=2, max_length=40)
    severity: Literal["warning", "critical"] | None = None
    status: Literal["open", "acknowledged"] | None = None


class Alert(AlertCreate):
    id: str
    status: Literal["open", "acknowledged"] = "open"


def get_db():
    """Yield one request-scoped session; roll back any failed request transaction."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


DbSession = Annotated[Session, Depends(get_db)]


def as_dto(record: AlertRecord) -> Alert:
    return Alert(
        id=record.id,
        alert_code=record.alert_code,
        description=record.description,
        severity=record.severity,
        status=record.status,
    )


def initialize_database() -> None:
    """Create the lab schema and insert examples only when the table is empty."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        with db.begin():
            exists = db.scalar(select(AlertRecord.id).limit(1))
            if exists is None:
                db.add_all(
                    [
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
                )


@asynccontextmanager
async def lifespan(application: FastAPI):
    initialize_database()

    application.state.kafka_required = (
        os.getenv("KAFKA_REQUIRED", "false").strip().lower() in {"1", "true", "yes"}
    )
    application.state.kafka_producer = None

    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()
    topic = os.getenv("KAFKA_TOPIC", "").strip()
    producer = None

    if bootstrap_servers and topic:
        producer = KafkaEventProducer.from_environment()
        application.state.kafka_producer = producer
        try:
            await producer.start()
            logger.info("Kafka producer started; topic=%s", topic)
        except Exception:
            # Keep HTTP API online. publish() retries startup and the request
            # receives HTTP 503 if Kafka is still unavailable.
            logger.exception(
                "Kafka producer could not connect during startup; will retry on publish"
            )
    elif application.state.kafka_required:
        logger.error(
            "Kafka is required but KAFKA_BOOTSTRAP_SERVERS or KAFKA_TOPIC is missing"
        )
    else:
        logger.warning(
            "Kafka publishing is disabled because KAFKA_BOOTSTRAP_SERVERS/KAFKA_TOPIC "
            "are not configured (expected for isolated local tests)"
        )

    try:
        yield
    finally:
        if producer is not None:
            await producer.stop()


app = FastAPI(
    title=SERVICE_NAME,
    version=SERVICE_VERSION,
    lifespan=lifespan,
)


@app.get("/health/live", tags=["health"])
def health_live() -> dict[str, str]:
    """Liveness probe: deliberately does not connect to PostgreSQL."""
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@app.get("/health/ready", tags=["health"])
def health_ready(db: DbSession) -> dict[str, str]:
    """Readiness probe: succeeds only when the configured database responds."""
    try:
        db.execute(select(1))
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="Database is not ready") from exc
    return {"status": "ready", "database": "ok"}


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    # Kept for compatibility with the ЛР № 2 API.
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@app.get("/alerts", response_model=list[Alert], tags=["alerts"])
def list_alerts(
    db: DbSession,
    alert_code: str | None = Query(None, min_length=1),
    description: str | None = Query(None, min_length=2, max_length=40),
    status_filter: Literal["open", "acknowledged"] | None = Query(None, alias="status"),
) -> list[Alert]:
    # Apply all supplied filters in SQL, preserving the Lab 2 error semantics.
    predicates = []
    if alert_code is not None:
        predicates.append(AlertRecord.alert_code == alert_code)
    if description is not None:
        predicates.append(AlertRecord.description == description)
    if status_filter is not None:
        predicates.append(AlertRecord.status == status_filter)

    stmt = select(AlertRecord).order_by(AlertRecord.created_at, AlertRecord.id)
    if predicates:
        stmt = stmt.where(*predicates)
    records = list(db.scalars(stmt).all())

    # An unfiltered empty collection remains 200 with [] as in Lab 2.
    if not predicates:
        return [as_dto(record) for record in records]
    if records:
        return [as_dto(record) for record in records]

    individual_matches = [
        db.scalar(select(AlertRecord.id).where(predicate).limit(1)) is not None
        for predicate in predicates
    ]
    if len(predicates) > 1 and all(individual_matches):
        raise HTTPException(status_code=400, detail="Filters are contradictory")
    raise HTTPException(status_code=404, detail="Alerts not found")


@app.get("/alerts/{alert_id}", response_model=Alert, tags=["alerts"])
def get_alert(alert_id: str, db: DbSession) -> Alert:
    record = db.get(AlertRecord, alert_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return as_dto(record)


@app.post("/alerts/delete_alert/{alert_id}", status_code=status.HTTP_200_OK, tags=["alerts"])
def delete_alert(alert_id: str, db: DbSession) -> None:
    with db.begin():
        record = db.get(AlertRecord, alert_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
        db.delete(record)


@app.patch("/alerts/{alert_id}", response_model=Alert, tags=["alerts"])
def patch_alert(alert_id: str, payload: AlertPatch, db: DbSession) -> Alert:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="At least one field is required")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Fields cannot be null")

    with db.begin():
        record = db.get(AlertRecord, alert_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")

        if record.status == "acknowledged" and changes.get("status") == "open":
            raise HTTPException(status_code=409, detail="Cannot reopen an acknowledged alert")

        if all(getattr(record, field) == value for field, value in changes.items()):
            raise HTTPException(status_code=409, detail="Current alert and updated are equal")

        for field, value in changes.items():
            setattr(record, field, value)
        db.flush()
        updated = as_dto(record)
    return updated


def persist_alert(payload: AlertCreate) -> Alert:
    """Persist the business record in a worker thread before publishing its event."""
    with SessionLocal() as db:
        try:
            with db.begin():
                duplicate_id = db.scalar(
                    select(AlertRecord.id).where(
                        AlertRecord.alert_code == payload.alert_code,
                        AlertRecord.description == payload.description,
                        AlertRecord.status == "open",
                    ).limit(1)
                )
                if duplicate_id is not None:
                    raise HTTPException(
                        status_code=409,
                        detail="Open alert with this code already exists",
                    )

                record = AlertRecord(
                    id=str(uuid4()),
                    alert_code=payload.alert_code,
                    description=payload.description,
                    severity=payload.severity,
                    status="open",
                )
                db.add(record)
                db.flush()
                created = as_dto(record)
        except IntegrityError as exc:
            # Covers two concurrent requests that both passed the pre-check.
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Open alert with this code already exists",
            ) from exc

    return created


@app.post("/alerts", response_model=Alert, status_code=status.HTTP_201_CREATED, tags=["alerts"])
async def create_alert(
    payload: AlertCreate,
    response: Response,
    request: Request,
) -> Alert:
    # SQLAlchemy is synchronous in this project, so create and use its session
    # in a worker thread while awaiting the asynchronous Kafka producer.
    created = await run_in_threadpool(persist_alert, payload)

    request_id = getattr(request.state, "request_id", str(uuid4()))
    event = build_alert_created_event(
        alert_id=created.id,
        equipment_id=created.alert_code,
        description=created.description,
        severity=created.severity,
        status=created.status,
        correlation_id=request_id,
    )

    producer = getattr(request.app.state, "kafka_producer", None)
    kafka_required = getattr(request.app.state, "kafka_required", False)

    if producer is not None:
        try:
            await producer.publish(event)
            response.headers["X-Event-ID"] = str(event.event_id)
        except Exception as exc:
            logger.exception(
                "Kafka publication failed: alert_id=%s event_id=%s correlation_id=%s",
                created.id,
                event.event_id,
                request_id,
            )
            raise HTTPException(
                status_code=503,
                detail={
                    "message": (
                        "Alert was saved in PostgreSQL, but Kafka event publication failed"
                    ),
                    "alert_id": created.id,
                    "event_id": str(event.event_id),
                },
            ) from exc
    elif kafka_required:
        logger.error(
            "Kafka is required but producer is unavailable: alert_id=%s event_id=%s "
            "correlation_id=%s",
            created.id,
            event.event_id,
            request_id,
        )
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Alert was saved in PostgreSQL, but Kafka producer is unavailable",
                "alert_id": created.id,
                "event_id": str(event.event_id),
            },
        )
    else:
        # Isolated unit tests/local runs without Kafka keep the original HTTP
        # behavior. The Kubernetes Deployment sets KAFKA_REQUIRED=true.
        logger.warning(
            "Kafka publishing skipped: alert_id=%s event_id=%s correlation_id=%s",
            created.id,
            event.event_id,
            request_id,
        )

    # When called through the /api reverse-proxy prefix, return a usable public URI.
    public_prefix = request.headers.get("X-Forwarded-Prefix", "").rstrip("/")
    response.headers["Location"] = f"{public_prefix}/alerts/{created.id}"
    return created


@app.post("/alerts/{alert_id}/acknowledge", response_model=Alert, tags=["alerts"])
def acknowledge_alert(alert_id: str, db: DbSession) -> Alert:
    with db.begin():
        record = db.get(AlertRecord, alert_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail=f"Alert with {alert_id} code not found",
            )
        if record.status == "acknowledged":
            raise HTTPException(
                status_code=409,
                detail=f"Alert {alert_id} is already acknowledged",
            )
        record.status = "acknowledged"
        db.flush()
        updated = as_dto(record)
    return updated


@app.middleware("http")
async def add_diagnostic_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid4()))
    request.state.request_id = request_id
    started = perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-ms"] = f"{(perf_counter() - started) * 1000:.2f}"
    return response
