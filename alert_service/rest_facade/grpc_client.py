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
import os
import sys
import time
from pathlib import Path

import grpc

from observability import log_event

sys.path.insert(0, str(Path(__file__).resolve().parent / "generated"))

import notice_pb2 as pb2
import notice_pb2_grpc as pb2_grpc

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
        log_event(
            level="error",
            service="rest-facade",
            event="grpc_call",
            rpc_method=rpc_name,
            request_id=request_id,
            grpc_code=exc.code().name,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
            target=GRPC_TARGET,
        )
        raise
    log_event(
        level="info",
        service="rest-facade",
        event="grpc_call",
        rpc_method=rpc_name,
        request_id=request_id,
        grpc_code="OK",
        elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        target=GRPC_TARGET,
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
