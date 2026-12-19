"""gRPC-клиент REST-фасада: канал, deadline, metadata и retry чтения.

Ограниченный retry настраивается через service config и применяется только к
безопасному методу GetNotice. Повтор разрешён лишь при UNAVAILABLE (временная
недоступность); DEADLINE_EXCEEDED не повторяется, чтобы не нагружать медленный
сервис. AcknowledgeNotice вызывается без service config с retry, то есть всегда
одной попыткой.

Переменные окружения:
  GRPC_TARGET   — адрес gRPC-сервиса (по умолчанию notice-grpc:50051);
  GRPC_DEADLINE — бюджет времени одного вызова в секундах (вариант 3: 0.3).
"""

import json
import logging
import os
import sys
import time
from pathlib import Path

import grpc

sys.path.insert(0, str(Path(__file__).resolve().parent / "generated"))

import notice_pb2 as pb2
import notice_pb2_grpc as pb2_grpc

log = logging.getLogger("rest-facade.grpc")

GRPC_TARGET = os.getenv("GRPC_TARGET", "notice-grpc:50051")
GRPC_DEADLINE = float(os.getenv("GRPC_DEADLINE", "0.3"))

SERVICE = "notices.v1.NoticeService"

# Retry только для GetNotice: не более 3 попыток суммарно с экспоненциальной
# задержкой 0.05s -> 0.1s (cap 0.2s) и только при UNAVAILABLE. Задержки
# подобраны так, чтобы все попытки укладывались в общий deadline 0.3s:
# тогда при полной недоступности сервиса вызов завершается UNAVAILABLE,
# а не истечением deadline во время backoff.
GRPC_CONFIG = {
    "methodConfig": [
        {
            "name": [{"service": SERVICE, "method": "GetNotice"}],
            "retryPolicy": {
                "maxAttempts": 3,
                "initialBackoff": "0.05s",
                "maxBackoff": "0.2s",
                "backoffMultiplier": 2,
                "retryableStatusCodes": ["UNAVAILABLE"],
            },
        }
    ]
}

channel = grpc.insecure_channel(
    GRPC_TARGET,
    options=(("grpc.service_config", json.dumps(GRPC_CONFIG)),),
)
stub = pb2_grpc.NoticeServiceStub(channel)


def _call(rpc_name: str, request_id: str, invoke):
    """Выполнить unary RPC с deadline и логом исхода."""
    started = time.perf_counter()
    try:
        reply = invoke()
    except grpc.RpcError as exc:
        log.warning(
            "rpc_method=%s request_id=%s grpc_code=%s elapsed_ms=%.2f target=%s",
            rpc_name,
            request_id,
            exc.code().name,
            (time.perf_counter() - started) * 1000,
            GRPC_TARGET,
        )
        raise
    log.info(
        "rpc_method=%s request_id=%s grpc_code=OK elapsed_ms=%.2f target=%s",
        rpc_name,
        request_id,
        (time.perf_counter() - started) * 1000,
        GRPC_TARGET,
    )
    return reply


def get_notice(notice_id: str, request_id: str) -> pb2.NoticeReply:
    return _call(
        "GetNotice",
        request_id,
        lambda: stub.GetNotice(
            pb2.GetNoticeRequest(id=notice_id),
            timeout=GRPC_DEADLINE,
            metadata=(("x-request-id", request_id),),
        ),
    )


def acknowledge_notice(notice_id: str, request_id: str) -> pb2.NoticeReply:
    # Предметная команда изменения состояния — без автоматического retry.
    return _call(
        "AcknowledgeNotice",
        request_id,
        lambda: stub.AcknowledgeNotice(
            pb2.AcknowledgeNoticeRequest(id=notice_id, command="acknowledge"),
            timeout=GRPC_DEADLINE,
            metadata=(("x-request-id", request_id),),
        ),
    )
