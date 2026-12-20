"""REST-фасад поверх gRPC NoticeService (вариант 3).

Публикует версионированный HTTP API /api/v1/notices, вызывает gRPC-сервис
через Kubernetes Service (GRPC_TARGET), передаёт correlation ID из заголовка
X-Request-ID в gRPC metadata, задаёт deadline каждому RPC и преобразует
gRPC status codes в согласованные HTTP-ответы.
"""

import time
from uuid import uuid4

import grpc
from fastapi import FastAPI, HTTPException, Request

import grpc_client
from observability import configure_observability, log_event

# Согласованное преобразование gRPC status code -> HTTP code.
STATUS_TO_HTTP = {
    grpc.StatusCode.INVALID_ARGUMENT: 400,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
    grpc.StatusCode.DEADLINE_EXCEEDED: 504,
    grpc.StatusCode.UNAVAILABLE: 503,
}

app = FastAPI(title="notice-rest-facade", version="1.1.0")

# ЛР №6: /metrics, счётчик/гистограмма/gauge и JSON-лог каждого запроса.
# Заменяет прежний middleware add_request_id_header, чтобы один запрос
# не измерялся дважды.
configure_observability(app, service_name="rest-facade")


def notice_to_dict(reply) -> dict:
    return {
        "id": reply.id,
        "alert_code": reply.alert_code,
        "description": reply.description,
        "severity": reply.severity,
        "status": reply.status,
        "instance": reply.instance,
    }


def call_rpc(request: Request, rpc_method: str, invoke):
    """Общий путь вызова: correlation ID, лог исхода, маппинг ошибок."""
    request_id = request.headers.get("x-request-id", str(uuid4()))
    started = time.perf_counter()
    try:
        reply = invoke(request_id)
    except grpc.RpcError as exc:
        code = exc.code()
        log_event(
            level="error",
            service="rest-facade",
            event="http_rpc",
            rpc_method=rpc_method,
            request_id=request_id,
            grpc_code=code.name,
            http_code=STATUS_TO_HTTP.get(code, 502),
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        raise HTTPException(
            status_code=STATUS_TO_HTTP.get(code, 502),
            detail={
                "grpc_code": code.name,
                "request_id": request_id,
                "message": exc.details(),
            },
        ) from exc
    log_event(
        level="info",
        service="rest-facade",
        event="http_rpc",
        rpc_method=rpc_method,
        request_id=request_id,
        grpc_code="OK",
        http_code=200,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return notice_to_dict(reply)


@app.get("/health/live", tags=["health"])
def health_live() -> dict:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def health_ready() -> dict:
    """Готовность = gRPC-канал способен установить соединение."""
    try:
        grpc.channel_ready_future(grpc_client.channel).result(timeout=2)
    except grpc.FutureTimeoutError as exc:
        raise HTTPException(status_code=503, detail="gRPC backend is not ready") from exc
    return {"status": "ready", "grpc_target": grpc_client.GRPC_TARGET}


@app.get("/api/v1/notices/{notice_id}", tags=["notices"])
def read_notice(notice_id: str, request: Request) -> dict:
    """Безопасное чтение: единственный метод с ограниченным retry."""
    return call_rpc(
        request,
        "GetNotice",
        lambda request_id: grpc_client.get_notice(notice_id, request_id),
    )


@app.post("/api/v1/notices/{notice_id}/acknowledge", tags=["notices"])
def acknowledge_notice(notice_id: str, request: Request) -> dict:
    """Предметная команда изменения состояния. Автоматический retry не выполняется."""
    return call_rpc(
        request,
        "AcknowledgeNotice",
        lambda request_id: grpc_client.acknowledge_notice(notice_id, request_id),
    )
