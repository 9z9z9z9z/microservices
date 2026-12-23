# REST facade

REST facade for Lab 5, variant 3. It exposes:

- GET /api/v1/notices/{notice_id} — safe read mapped to GetNotice.
- POST /api/v1/notices/{notice_id}/acknowledge — state change mapped to AcknowledgeNotice.

The facade passes X-Request-ID as gRPC metadata, applies a 300 ms call deadline,
and maps gRPC status codes to HTTP. The gRPC Service Config retry policy includes
only alerts.v1.NoticeService/GetNotice. AcknowledgeNotice is deliberately excluded.
