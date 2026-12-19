"""gRPC-сервис оповещений об обслуживании (вариант 3).

Реализует unary RPC NoticeService: GetNotice (безопасное чтение) и
AcknowledgeNotice (предметная операция изменения состояния, одна транзакция,
без автоматического retry). Дополнительно включены gRPC Health Checking и
Server Reflection (для grpcurl list/describe).

Переменные окружения:
  GRPC_PORT      — порт сервера (по умолчанию 50051);
  TEST_DELAY_MS  — искусственная задержка обработки для эксперимента
                   с deadline; применять только в учебном окружении;
  DATABASE_URL либо DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD — подключение
                   к общей PostgreSQL с таблицей alerts.
"""

import logging
import os
import sys
import time
from concurrent import futures
from pathlib import Path

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from grpc_reflection.v1alpha import reflection

# Сгенерированный код использует плоский импорт (import notice_pb2),
# поэтому каталог generated добавляется в sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent / "generated"))

import notice_pb2 as pb2
import notice_pb2_grpc as pb2_grpc

import repository

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("notice-grpc")

GRPC_PORT = int(os.getenv("GRPC_PORT", "50051"))
TEST_DELAY_MS = int(os.getenv("TEST_DELAY_MS", "0"))
INSTANCE = os.getenv("HOSTNAME", "local")


def request_id_from(context: grpc.ServicerContext) -> str:
    for key, value in context.invocation_metadata():
        if key.lower() == "x-request-id":
            return value
    return "-"


def to_reply(record: repository.NoticeRecord) -> pb2.NoticeReply:
    return pb2.NoticeReply(
        id=record.id,
        alert_code=record.alert_code,
        description=record.description,
        severity=record.severity,
        status=record.status,
        instance=INSTANCE,
    )


class NoticeService(pb2_grpc.NoticeServiceServicer):
    def _apply_test_delay(self) -> None:
        if TEST_DELAY_MS:
            time.sleep(TEST_DELAY_MS / 1000)

    def GetNotice(self, request, context):
        started = time.perf_counter()
        request_id = request_id_from(context)
        self._apply_test_delay()

        record = repository.get_notice(request.id)
        if record is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"notice {request.id} not found")

        log.info(
            "rpc=GetNotice request_id=%s grpc_code=OK elapsed_ms=%.2f instance=%s",
            request_id,
            (time.perf_counter() - started) * 1000,
            INSTANCE,
        )
        return to_reply(record)

    def AcknowledgeNotice(self, request, context):
        started = time.perf_counter()
        request_id = request_id_from(context)
        self._apply_test_delay()

        if request.command != "acknowledge":
            context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                'command must be "acknowledge"',
            )
        try:
            record = repository.acknowledge_notice(request.id)
        except repository.NoticeNotFoundError:
            context.abort(grpc.StatusCode.NOT_FOUND, f"notice {request.id} not found")
        except repository.NoticeAlreadyAcknowledgedError:
            context.abort(
                grpc.StatusCode.FAILED_PRECONDITION,
                f"notice {request.id} is already acknowledged",
            )

        log.info(
            "rpc=AcknowledgeNotice request_id=%s grpc_code=OK elapsed_ms=%.2f instance=%s",
            request_id,
            (time.perf_counter() - started) * 1000,
            INSTANCE,
        )
        return to_reply(record)


def serve() -> None:
    repository.initialize_database()

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    pb2_grpc.add_NoticeServiceServicer_to_server(NoticeService(), server)

    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    for name in ("", pb2.DESCRIPTOR.services_by_name["NoticeService"].full_name):
        health_servicer.set(name, health_pb2.HealthCheckResponse.SERVING)

    service_names = (
        pb2.DESCRIPTOR.services_by_name["NoticeService"].full_name,
        health.SERVICE_NAME,
        reflection.SERVICE_NAME,
    )
    reflection.enable_server_reflection(service_names, server)

    server.add_insecure_port(f"[::]:{GRPC_PORT}")
    server.start()
    log.info("NoticeService listening on :%s (TEST_DELAY_MS=%s)", GRPC_PORT, TEST_DELAY_MS)
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
