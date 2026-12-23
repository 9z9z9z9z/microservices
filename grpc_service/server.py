"""Unary gRPC API for maintenance notices (Lab 5, variant 3)."""

from concurrent import futures
import logging
import os
import time
from threading import Lock

import grpc
import psycopg
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from grpc_reflection.v1alpha import reflection

import domain_pb2 as pb2
import domain_pb2_grpc as pb2_grpc
import repository

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("notice-grpc")

SERVICE_NAME = "alerts.v1.NoticeService"
INSTANCE = os.getenv("HOSTNAME", "local")
try:
    _fail_get_attempts_remaining = max(0, int(os.getenv("TEST_FAIL_GET_ATTEMPTS", "0")))
except ValueError:
    _fail_get_attempts_remaining = 0
_fail_get_lock = Lock()


def consume_test_get_failure() -> bool:
    """Inject a bounded UNAVAILABLE response for retry demonstration only."""
    global _fail_get_attempts_remaining
    with _fail_get_lock:
        if _fail_get_attempts_remaining <= 0:
            return False
        _fail_get_attempts_remaining -= 1
        return True


def request_id_from_context(context: grpc.ServicerContext) -> str:
    metadata = {item.key.lower(): item.value for item in context.invocation_metadata()}
    return metadata.get("x-request-id", "missing")


def log_rpc(request_id: str, method: str, code: str, started: float) -> None:
    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "request_id=%s rpc_method=%s grpc_code=%s elapsed_ms=%.2f instance=%s",
        request_id,
        method,
        code,
        elapsed_ms,
        INSTANCE,
    )


def apply_test_delay(context: grpc.ServicerContext) -> bool:
    """Return False when the caller's deadline expires during the test delay."""
    try:
        delay_ms = max(0, min(int(os.getenv("TEST_DELAY_MS", "0")), 30000))
    except ValueError:
        delay_ms = 0

    if delay_ms:
        time.sleep(delay_ms / 1000)
    return context.is_active()


def to_reply(row: dict) -> pb2.NoticeReply:
    return pb2.NoticeReply(
        id=str(row["id"]),
        alert_code=row["alert_code"],
        description=row["description"],
        severity=row["severity"],
        status=row["status"],
        instance=INSTANCE,
    )


class NoticeService(pb2_grpc.NoticeServiceServicer):
    def GetNotice(self, request, context):
        started = time.perf_counter()
        request_id = request_id_from_context(context)
        method = "GetNotice"

        if not request.id.strip():
            log_rpc(request_id, method, "INVALID_ARGUMENT", started)
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "notice id is required")

        if not apply_test_delay(context):
            log_rpc(request_id, method, "DEADLINE_EXCEEDED", started)
            return pb2.NoticeReply()

        if consume_test_get_failure():
            log_rpc(request_id, method, "UNAVAILABLE", started)
            context.abort(
                grpc.StatusCode.UNAVAILABLE,
                "test transient failure; safe GetNotice may be retried",
            )

        try:
            row = repository.get_notice(request.id)
        except (psycopg.Error, RuntimeError) as exc:
            logger.warning("database_error=%s", type(exc).__name__)
            log_rpc(request_id, method, "UNAVAILABLE", started)
            context.abort(grpc.StatusCode.UNAVAILABLE, "database temporarily unavailable")

        if row is None:
            log_rpc(request_id, method, "NOT_FOUND", started)
            context.abort(grpc.StatusCode.NOT_FOUND, "notice not found")

        log_rpc(request_id, method, "OK", started)
        return to_reply(row)

    def AcknowledgeNotice(self, request, context):
        started = time.perf_counter()
        request_id = request_id_from_context(context)
        method = "AcknowledgeNotice"

        if not request.id.strip():
            log_rpc(request_id, method, "INVALID_ARGUMENT", started)
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "notice id is required")

        if not apply_test_delay(context):
            log_rpc(request_id, method, "DEADLINE_EXCEEDED", started)
            return pb2.NoticeReply()

        try:
            row, outcome = repository.acknowledge_notice(request.id)
        except (psycopg.Error, RuntimeError) as exc:
            logger.warning("database_error=%s", type(exc).__name__)
            log_rpc(request_id, method, "UNAVAILABLE", started)
            context.abort(grpc.StatusCode.UNAVAILABLE, "database temporarily unavailable")

        if outcome == "not_found":
            log_rpc(request_id, method, "NOT_FOUND", started)
            context.abort(grpc.StatusCode.NOT_FOUND, "notice not found")

        if outcome == "already_acknowledged":
            log_rpc(request_id, method, "FAILED_PRECONDITION", started)
            context.abort(
                grpc.StatusCode.FAILED_PRECONDITION,
                "notice is already acknowledged",
            )

        log_rpc(request_id, method, "OK", started)
        return to_reply(row)


def serve() -> None:
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    pb2_grpc.add_NoticeServiceServicer_to_server(NoticeService(), server)

    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set(SERVICE_NAME, health_pb2.HealthCheckResponse.SERVING)

    reflection.enable_server_reflection(
        (
            SERVICE_NAME,
            "grpc.health.v1.Health",
            reflection.SERVICE_NAME,
        ),
        server,
    )

    port = os.getenv("GRPC_PORT", "50051")
    server.add_insecure_port(f"[::]:{port}")
    server.start()
    logger.info(
        "grpc_server_started service=%s port=%s instance=%s",
        SERVICE_NAME,
        port,
        INSTANCE,
    )
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
