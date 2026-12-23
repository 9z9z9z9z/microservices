# gRPC service

Unary service alerts.v1.NoticeService over PostgreSQL table alerts:

- GetNotice — read-only lookup by primary key id.
- AcknowledgeNotice — transactionally changes status from open to acknowledged.

The server registers the standard gRPC Health service and Server Reflection.
TEST_DELAY_MS and TEST_FAIL_GET_ATTEMPTS are lab-only fault-injection controls;
leave both at zero outside the reliability experiments.
