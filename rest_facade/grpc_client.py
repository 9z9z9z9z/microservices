"""gRPC client. Retry is configured only for the safe GetNotice RPC."""

import json
import logging
import os
import time

import grpc

import domain_pb2 as pb2
import domain_pb2_grpc as pb2_grpc

logger = logging.getLogger("rest-facade.grpc")

TARGET = os.getenv("GRPC_TARGET", "domain-grpc:50051")
DEADLINE = float(os.getenv("GRPC_DEADLINE", "0.3"))
MAX_ATTEMPTS = 3

SERVICE_CONFIG = {
    "methodConfig": [
        {
            "name": [
                {
                    "service": "alerts.v1.NoticeService",
                    "method": "GetNotice",
                }
            ],
            "timeout": f"{DEADLINE:.3f}s",
            "retryPolicy": {
                "maxAttempts": MAX_ATTEMPTS,
                "initialBackoff": "0.05s",
                "maxBackoff": "0.10s",
                "backoffMultiplier": 2.0,
                "retryableStatusCodes": ["UNAVAILABLE"],
            },
        }
    ]
}

channel = grpc.insecure_channel(
    TARGET,
    options=(("grpc.service_config", json.dumps(SERVICE_CONFIG)),),
)
stub = pb2_grpc.NoticeServiceStub(channel)


def wait_until_ready(timeout: float = 1.0) -> None:
    grpc.channel_ready_future(channel).result(timeout=timeout)


def _reply_to_dict(reply) -> dict[str, str]:
    return {
        "id": reply.id,
        "alert_code": reply.alert_code,
        "description": reply.description,
        "severity": reply.severity,
        "status": reply.status,
        "instance": reply.instance,
    }


def _invoke(method_name: str, call, request, request_id: str) -> dict[str, str]:
    started = time.perf_counter()
    try:
        reply = call(
            request,
            timeout=DEADLINE,
            metadata=(("x-request-id", request_id),),
        )
    except grpc.RpcError as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        code = exc.code().name if exc.code() else "UNKNOWN"
        logger.warning(
            "request_id=%s rpc_method=%s grpc_code=%s elapsed_ms=%.2f "
            "target=%s retry_max_attempts=%s",
            request_id,
            method_name,
            code,
            elapsed_ms,
            TARGET,
            MAX_ATTEMPTS if method_name == "GetNotice" else 1,
        )
        raise

    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "request_id=%s rpc_method=%s grpc_code=OK elapsed_ms=%.2f "
        "instance=%s target=%s retry_max_attempts=%s",
        request_id,
        method_name,
        elapsed_ms,
        reply.instance,
        TARGET,
        MAX_ATTEMPTS if method_name == "GetNotice" else 1,
    )
    return _reply_to_dict(reply)


def get_notice(notice_id: str, request_id: str) -> dict[str, str]:
    return _invoke(
        "GetNotice",
        stub.GetNotice,
        pb2.GetNoticeRequest(id=notice_id),
        request_id,
    )


def acknowledge_notice(notice_id: str, request_id: str) -> dict[str, str]:
    # Deliberately absent from SERVICE_CONFIG: state-changing RPC is never retried.
    return _invoke(
        "AcknowledgeNotice",
        stub.AcknowledgeNotice,
        pb2.AcknowledgeNoticeRequest(id=notice_id),
        request_id,
    )
