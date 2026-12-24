"""Prometheus metrics and structured request logs for the Lab 6 REST facade."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest


REQUESTS = Counter(
    "http_requests_total",
    "Completed HTTP requests",
    ("method", "route", "status"),
)

DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ("method", "route"),
    buckets=(0.05, 0.10, 0.20, 0.30, 0.35, 0.50, 0.75, 1.0, 2.0, 5.0),
)

IN_PROGRESS = Gauge(
    "http_requests_in_progress",
    "HTTP requests currently being processed",
)


def _request_logger() -> logging.Logger:
    logger = logging.getLogger("rest-facade.observability")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


REQUEST_LOG = _request_logger()


def configure_observability(app: FastAPI, service_name: str) -> None:
    """Register /metrics and exactly one request instrumentation middleware."""

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.middleware("http")
    async def observe_request(request: Request, call_next):
        # Scrapes must not count themselves or generate a recursive log stream.
        if request.url.path == "/metrics":
            return await call_next(request)

        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        started = time.perf_counter()
        status_code = 500
        IN_PROGRESS.inc()

        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception:
            status_code = 500
            raise
        finally:
            elapsed = time.perf_counter() - started
            route_object = request.scope.get("route")
            route_template = getattr(route_object, "path", "unmatched")

            # Labels use the route template, never the ID-bearing raw URL or request ID.
            REQUESTS.labels(request.method, route_template, str(status_code)).inc()
            DURATION.labels(request.method, route_template).observe(elapsed)
            IN_PROGRESS.dec()

            REQUEST_LOG.info(
                json.dumps(
                    {
                        "timestamp": time.time(),
                        "level": "error" if status_code >= 500 else "info",
                        "service": service_name,
                        "request_id": request_id,
                        "method": request.method,
                        "path": request.url.path,
                        "route": route_template,
                        "status_code": status_code,
                        "elapsed_ms": round(elapsed * 1000, 2),
                        "pod": os.getenv("HOSTNAME", "local"),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
