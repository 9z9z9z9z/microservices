# REST facade

REST facade for Lab 5, variant 3. It exposes:

- GET /api/v1/notices/{notice_id} — safe read mapped to GetNotice.
- POST /api/v1/notices/{notice_id}/acknowledge — state change mapped to AcknowledgeNotice.

The facade passes X-Request-ID as gRPC metadata and applies a 300 ms overall deadline.
Retry is implemented explicitly in grpc_client.py: GetNotice may be attempted at most three
times in total, and only UNAVAILABLE is retried while the shared deadline remains. The
state-changing AcknowledgeNotice call is made once and is never automatically retried.

## Lab 6 observability

The FastAPI application is instrumented by observability.py:

- GET /metrics exports Prometheus Counter, Histogram and Gauge;
- one middleware handles the request ID, response header and request timing;
- each HTTP request produces one JSON log on stdout with request ID, route template,
  status code, elapsed time and Pod name;
- /metrics scrapes are excluded from business request metrics and request logs.

The Kubernetes Pod template is annotated with
observability.example/enabled: "true" so Grafana Alloy can collect only this application Pod.
The Prometheus ServiceMonitor scrapes the Service's named http port at /metrics.
