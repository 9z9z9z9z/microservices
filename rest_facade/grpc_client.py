"""gRPC client with a shared deadline and bounded retry for safe reads only."""

import logging
import os
import time

import grpc

import domain_pb2 as pb2
import domain_pb2_grpc as pb2_grpc

logger = logging.getLogger("rest-facade.grpc")


class LocalDeadlineExceeded(grpc.RpcError):
    """gRPC-compatible deadline error when the shared budget expires between attempts."""

    def code(self):
        return grpc.StatusCode.DEADLINE_EXCEEDED

    def details(self):
        return "Deadline Exceeded"

TARGET = os.getenv("GRPC_TARGET", "domain-grpc:50051")
DEADLINE = float(os.getenv("GRPC_DEADLINE", "0.3"))
MAX_ATTEMPTS = 3
INITIAL_BACKOFF_SECONDS = 0.05
MAX_BACKOFF_SECONDS = 0.10

# Enforce one end-to-end deadline explicitly. Do not install a channel-level
# Service Config that can override the per-call timeout.
channel = grpc.insecure_channel(TARGET)
stub = pb2_grpc.NoticeServiceStub(channel)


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
    started = time.monotonic()
    deadline_at = started + DEADLINE
    max_attempts = MAX_ATTEMPTS if method_name == "GetNotice" else 1
    backoff = INITIAL_BACKOFF_SECONDS

    for attempt in range(1, max_attempts + 1):
        remaining = deadline_at - time.monotonic()
        if remaining <= 0:
            logger.warning(
                "request_id=%s rpc_method=%s grpc_code=DEADLINE_EXCEEDED "
                "elapsed_ms=%.2f target=%s attempts=%s",
                request_id,
                method_name,
                (time.monotonic() - started) * 1000,
                TARGET,
                attempt - 1,
            )
            raise LocalDeadlineExceeded()

        try:
            reply = call(
                request,
                timeout=remaining,
                metadata=(("x-request-id", request_id),),
            )
        except grpc.RpcError as exc:
            code = exc.code()
            can_retry = (
                method_name == "GetNotice"
                and code == grpc.StatusCode.UNAVAILABLE
                and attempt < max_attempts
            )
            remaining = deadline_at - time.monotonic()
            if can_retry and remaining > backoff:
                logger.warning(
                    "request_id=%s rpc_method=%s grpc_code=%s attempt=%s/%s "
                    "retry_in_ms=%.0f elapsed_ms=%.2f",
                    request_id,
                    method_name,
                    code.name,
                    attempt,
                    max_attempts,
                    backoff * 1000,
                    (time.monotonic() - started) * 1000,
                )
                time.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
                continue

            logger.warning(
                "request_id=%s rpc_method=%s grpc_code=%s elapsed_ms=%.2f "
                "target=%s attempts=%s",
                request_id,
                method_name,
                code.name if code else "UNKNOWN",
                (time.monotonic() - started) * 1000,
                TARGET,
                attempt,
            )
            raise

        logger.info(
            "request_id=%s rpc_method=%s grpc_code=OK elapsed_ms=%.2f "
            "instance=%s target=%s attempts=%s",
            request_id,
            method_name,
            (time.monotonic() - started) * 1000,
            reply.instance,
            TARGET,
            attempt,
        )
        return _reply_to_dict(reply)

    raise RuntimeError("gRPC invocation exited without a result")


def get_notice(notice_id: str, request_id: str) -> dict[str, str]:
    return _invoke(
        "GetNotice",
        stub.GetNotice,
        pb2.GetNoticeRequest(id=notice_id),
        request_id,
    )


def acknowledge_notice(notice_id: str, request_id: str) -> dict[str, str]:
    # State-changing RPC: exactly one attempt, never retried automatically.
    return _invoke(
        "AcknowledgeNotice",
        stub.AcknowledgeNotice,
        pb2.AcknowledgeNoticeRequest(id=notice_id),
        request_id,
    )
