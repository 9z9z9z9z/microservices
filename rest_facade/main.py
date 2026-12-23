"""REST facade translating HTTP requests and errors to/from unary gRPC."""

import logging
from uuid import uuid4

import grpc
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import grpc_client

logging.basicConfig(
    level="INFO",
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("rest-facade")

app = FastAPI(
    title="Maintenance Notice REST Facade",
    version="1.0.0",
    description="REST API Gateway facade over alerts.v1.NoticeService.",
)

STATUS_TO_HTTP = {
    grpc.StatusCode.INVALID_ARGUMENT: 400,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
    grpc.StatusCode.DEADLINE_EXCEEDED: 504,
    grpc.StatusCode.UNAVAILABLE: 503,
    grpc.StatusCode.PERMISSION_DENIED: 403,
    grpc.StatusCode.UNAUTHENTICATED: 401,
}


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request_id=%s http_method=%s path=%s http_status=%s",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
    )
    return response


def translate_rpc_error(exc: grpc.RpcError, request_id: str) -> HTTPException:
    code = exc.code() or grpc.StatusCode.UNKNOWN
    status_code = STATUS_TO_HTTP.get(code, 502)
    return HTTPException(
        status_code=status_code,
        detail={
            "grpc_code": code.name,
            "request_id": request_id,
            "message": exc.details() or "gRPC call failed",
        },
    )


@app.get("/health/live", tags=["health"])
def health_live():
    return {"status": "ok", "service": "rest-facade"}


@app.get("/health/ready", tags=["health"])
def health_ready():
    try:
        grpc_client.wait_until_ready(timeout=1.0)
    except grpc.FutureTimeoutError as exc:
        raise HTTPException(status_code=503, detail="gRPC service is not ready") from exc
    return {"status": "ready", "grpc_target": grpc_client.TARGET}


@app.get("/api/v1/notices/{notice_id}", tags=["notices"])
def get_notice(notice_id: str, request: Request):
    request_id = request.state.request_id
    try:
        return grpc_client.get_notice(notice_id, request_id)
    except grpc.RpcError as exc:
        raise translate_rpc_error(exc, request_id) from exc


@app.post("/api/v1/notices/{notice_id}/acknowledge", tags=["notices"])
def acknowledge_notice(notice_id: str, request: Request):
    request_id = request.state.request_id
    try:
        return grpc_client.acknowledge_notice(notice_id, request_id)
    except grpc.RpcError as exc:
        raise translate_rpc_error(exc, request_id) from exc


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = getattr(request.state, "request_id", "missing")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": request_id},
        headers={"X-Request-ID": request_id},
    )
