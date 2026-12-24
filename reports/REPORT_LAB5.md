# Отчёт по лабораторной работе № 5
## Разработка gRPC-взаимодействия, REST Facade и API Gateway

**Выполнил:** Хомыженко · **Группа:** ПИН-21М · **Проверил:** Попов А. В.  
**Дата:** 24 декабря 2026 г. · **Вариант:** 3 — оповещения оборудования · **Ветка:** lab5-v2

## Аннотация

Существующее приложение оповещений расширено gRPC-сервисом NoticeService, REST Facade и Nginx API Gateway. REST Facade преобразует HTTP/JSON запросы в protobuf/gRPC вызовы, использует общий deadline 300 ms и ограниченный retry только для безопасного метода чтения GetNotice. Изменяющий метод AcknowledgeNotice не повторяется автоматически. Gateway ограничивает поток до 10 запросов в секунду и передаёт correlation ID. Фактические проверки подтвердили успешный HTTPS-вызов, HTTP 504 при искусственной задержке, HTTP 503 при полном отказе gRPC и 429 при rate limiting.

## 1. Цель и индивидуальный вариант

Цель — перевести один межсервисный вызов из прямого HTTP в gRPC и показать преобразование протокола, deadline, безопасные retry, корреляцию запросов и rate limiting на API Gateway. ЛР5 расширяет инфраструктуру ЛР4 и использует существующую PostgreSQL и таблицу alerts; новая БД не создавалась.

| Параметр | Значение |
|---|---|
| Namespace | msa-v3-drlivsie |
| gRPC service | alerts.v1.NoticeService |
| RPC чтения | GetNotice |
| RPC изменения | AcknowledgeNotice |
| Общий deadline | 300 ms |
| Gateway limit | 10 запросов/с на IP, burst=4, nodelay |
| REST Facade image | maintenance-alert-facade:1.0.1 |
| gRPC image | maintenance-alert-grpc:1.0.0 |
| База данных | existing PostgreSQL / DB alerts |

## 2. Архитектура решения

Внешний клиент обращается к HTTPS host alerts.lab.local. Traefik завершает TLS и передаёт запрос в Nginx API Gateway. Gateway реализует version routing, correlation/request ID, rate limiting и upstream timeout. REST Facade принимает JSON, формирует protobuf request и вызывает NoticeService по gRPC. Доменный сервис обращается к существующей PostgreSQL.

~~~mermaid
flowchart TD
  C["HTTP client<br/>alerts.lab.local"] --> T["Traefik Ingress<br/>TLS termination"]
  T --> G["Nginx API Gateway<br/>version routing • X-Request-ID<br/>rate limit 10 r/s"]
  G --> F["REST Facade (FastAPI)<br/>HTTP/JSON → protobuf RPC<br/>deadline 300 ms"]
  F --> S["domain-grpc Service :50051<br/>NoticeService"]
  S --> DB[("PostgreSQL<br/>existing DB alerts")]
  M["HTTP ↔ gRPC status mapping"] -.-> F
  R["GetNotice: bounded retry<br/>AcknowledgeNotice: no retry"] -.-> F
~~~

| Компонент | Развёртывание / порт | Роль |
|---|---|---|
| Traefik Ingress | kube-system / :80,:443 | TLS termination и маршрутизация по alerts.lab.local |
| lab5-gateway | Deployment + Service / :80 | Nginx rate limit, version routing, request ID |
| rest-facade | Deployment + Service / :8000 | HTTP/JSON API и gRPC client |
| domain-grpc | Deployment 2 replicas + Service / :50051 | gRPC NoticeService |
| PostgreSQL db | StatefulSet db-0 / :5432 | Существующая база alerts и таблица alerts |

## 3. Protobuf контракт

Файл контракта: proto/domain.proto. Сервис содержит два unary RPC: GetNotice для чтения и AcknowledgeNotice для изменения состояния уведомления.

~~~protobuf
syntax = "proto3";
package alerts.v1;

service NoticeService {
  rpc GetNotice(GetNoticeRequest) returns (NoticeReply);
  rpc AcknowledgeNotice(AcknowledgeNoticeRequest) returns (NoticeReply);
}

message GetNoticeRequest { string id = 1; }
message AcknowledgeNoticeRequest { string id = 1; }

message NoticeReply {
  string id = 1;
  string alert_code = 2;
  string description = 3;
  string severity = 4;
  string status = 5;
  string instance = 6;
}
~~~

Генерация Python stubs выполняется из корня репозитория:

~~~bash
python -m grpc_tools.protoc -I ./proto --python_out=./grpc_service/generated --grpc_python_out=./grpc_service/generated ./proto/domain.proto
~~~

## 4. REST → gRPC и коды ошибок

| HTTP маршрут | gRPC метод | Семантика | Retry |
|---|---|---|---|
| GET /api/v1/notices/{notice_id} | GetNotice | Чтение уведомления | Да, только UNAVAILABLE |
| POST /api/v1/notices/{notice_id}/acknowledge | AcknowledgeNotice | Изменение статуса | Нет |

| gRPC status | HTTP status | Интерпретация |
|---|---:|---|
| INVALID_ARGUMENT | 400 | Невалидный запрос |
| NOT_FOUND | 404 | Уведомление не найдено |
| FAILED_PRECONDITION | 409 | Недопустимый переход / уже подтверждено |
| UNAVAILABLE | 503 | gRPC dependency временно недоступна |
| DEADLINE_EXCEEDED | 504 | Вызов превысил общий бюджет времени |
| Другие upstream errors | 502 | Ошибка upstream/gRPC |

## 5. Deadline и retry policy

| Параметр | Реализация | Обоснование |
|---|---|---|
| Общий deadline | 300 ms | Один общий бюджет, включая ожидание retry |
| Максимум попыток | 3 (первый вызов + до 2 retry) | Ограничивает повторную нагрузку |
| Retryable status | UNAVAILABLE | Только временная недоступность |
| Backoff | 50 ms, затем 100 ms | Короткие ограниченные паузы |
| GetNotice | Retry разрешён | Чтение безопасно повторить |
| AcknowledgeNotice | Retry выключен | Мутация не должна случайно выполниться повторно |

Первая реализация использовала дополнительную gRPC service config, из-за которой вызовы немедленно завершались DEADLINE_EXCEEDED. Исправление состояло в удалении этой конфигурации и переносе retry в явную логику клиента с общим deadline. После исправления успешный прямой gRPC и HTTP вызов вернул 200.

## 6. Kubernetes и Docker образы

| Ресурс | Конфигурация |
|---|---|
| gRPC Deployment / Service | domain-grpc; 2 replicas; port 50051 |
| REST Facade | rest-facade; 1 replica; HTTP port 8000 |
| Nginx Gateway | lab5-gateway; 1 replica; port 80 |
| Ingress | alerts.lab.local; /api/v1; TLS secret alerts-lab-local-tls |
| Images | maintenance-alert-grpc:1.0.0; maintenance-alert-facade:1.0.1 |
| Database | reuse db StatefulSet and Secret db-secret from Lab4 |

TLS Secret с самоподписанным сертификатом создавался внутри namespace. Приватный ключ не хранился в Git. TLS завершается на Traefik; внутренний трафик между gateway, facade и gRPC в учебном namespace остаётся plaintext.

## 7. Сквозной вызов и Correlation ID

Прямой gRPC проверялся через временный Pod с grpcurl; сквозной вызов проверялся по HTTPS host:

~~~bash
kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never --image=fullstorydev/grpcurl:v1.9.3 -- -plaintext domain-grpc:50051 list
kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never --image=fullstorydev/grpcurl:v1.9.3 -- -plaintext -H 'x-request-id: lab5-direct-01' -d '{"id":"alert-001"}' domain-grpc:50051 alerts.v1.NoticeService/GetNotice
curl -k -i -H 'X-Request-ID: lab5-http-01' https://alerts.lab.local/api/v1/notices/alert-001
~~~

Для корреляции один X-Request-ID переносится через Nginx Gateway в REST Facade и metadata gRPC. В ответе доменного сервиса присутствует поле instance, позволяющее определить Pod, обработавший RPC. В README зафиксирован тестовый маркер lab5-correlation-01 и команды поиска ID в логах трёх компонентов. Полный необработанный тройной excerpt с одинаковым ID не сохранён в доступной переписке; поэтому он здесь не реконструируется.

## 8. Эксперимент 1 — Deadline

**Гипотеза:** искусственная задержка сервера 1000 ms при deadline 300 ms приводит к DEADLINE_EXCEEDED и HTTP 504. После сброса задержки API возвращается к HTTP 200.

~~~bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=1000
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
~~~

| Фаза | Действие | Фактический результат |
|---|---|---|
| Деградация | TEST_DELAY_MS=1000 | HTTP 504; gRPC DEADLINE_EXCEEDED |
| Восстановление | TEST_DELAY_MS=0 | HTTP 200 |

Увеличение timeout не исправляет причину медленной зависимости и может увеличить время удержания ресурсов, число одновременных запросов и очередь. Deadline ограничивает время ожидания и возвращает ошибку выше по цепочке в предсказуемом бюджете.

## 9. Эксперимент 2 — Недоступность и retry

Контролируемый retry для чтения выполнялся с одной gRPC репликой и TEST_FAIL_GET_ATTEMPTS=1. Первая попытка GetNotice получила UNAVAILABLE, затем клиент выполнил разрешённый повтор. Для AcknowledgeNotice retry не применяется.

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=1
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_FAIL_GET_ATTEMPTS=1
curl -k -i -H 'X-Request-ID: lab5-retry-01' https://alerts.lab.local/api/v1/notices/alert-001
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie --prefix=true --tail=100
~~~

При полном отказе domain-grpc масштабировался до 0, endpoints отсутствовали, REST Facade вернула HTTP 503. После восстановления двух реплик запрос снова стал успешным (HTTP 200).

| Сценарий | Фактический результат |
|---|---|
| Контролируемая ошибка GetNotice | TEST_FAIL_GET_ATTEMPTS=1; bounded retry чтения; логи попыток |
| Полный отказ | domain-grpc replicas=0; REST Facade вернула HTTP 503 |
| Восстановление | domain-grpc replicas=2; запрос снова успешен (HTTP 200) |

## 10. Эксперимент 3 — Rate limiting

Вариант 3: 10 запросов в секунду, burst=4, nodelay. Выполнен параллельный тест из 40 запросов с concurrency через xargs -P20.

~~~bash
seq 1 40 | xargs -P20 -I{} sh -c 'curl -k -s -o /dev/null -w "%{http_code}\\n" -H "X-Request-ID: lab5-rate-{}" https://alerts.lab.local/api/v1/notices/alert-001' | sort | uniq -c
~~~

| HTTP status | Количество | Интерпретация |
|---:|---:|---|
| 200 | 7 | Запросы прошли через rate limiter |
| 429 | 33 | Превышен допустимый темп / burst |
| **Всего** | **40** | **40 параллельных запросов** |

Фактическое измерение — 7 ответов 200 и 33 ответа 429. Пропорция зависит от темпа, burst и параллелизма, это не фиксированная математическая гарантия.

## 11. Диагностика и корректировки

| Симптом | Вероятная причина | Проверка / решение |
|---|---|---|
| Immediate DEADLINE_EXCEEDED | Конфликт client/service config с общим deadline | Удалена лишняя gRPC service config; retry задан явно и ограничен |
| HTTP 503 | gRPC Service без Ready endpoints / UNAVAILABLE | Проверить Deployment, Service, EndpointSlice, логи фасада и сервера |
| HTTP 504 | Deadline или proxy upstream timeout | Сопоставить время RPC и логи Facade/Gateway |
| Нет HTTP 429 | limit_req не применён к нужному location или нагрузка низкая | Проверить nginx -T и тестировать параллельно |
| Дубликат mutation | Retry для RPC, меняющего состояние | Не повторять AcknowledgeNotice автоматически |

## 12. Выводы

Сквозной запрос проходит через Ingress/TLS, Nginx API Gateway, REST Facade и gRPC NoticeService к существующей PostgreSQL. Read/write RPC разделены по семантике: GetNotice допускает ограниченный retry при UNAVAILABLE, AcknowledgeNotice не повторяется. Deadline 300 ms ограничивает время ожидания; эксперимент показал HTTP 504 при искусственной задержке, а при полной недоступности gRPC — HTTP 503. После восстановления сервиса запросы снова проходят. Nginx limit_req продемонстрировал 7 успешных ответов и 33 HTTP 429 на 40 параллельных запросов.

## 13. Ответы на контрольные вопросы

1. **Чем RPC отличается от REST?** RPC описывает вызов удалённой операции/метода, часто с protobuf контрактом. REST ориентирован на ресурсы и HTTP semantics, URI и стандартные методы/коды.
2. **Почему нельзя менять или повторно использовать protobuf field number?** Номер поля является идентификатором в wire format; изменение/повторное использование приводит к несовместимой интерпретации сообщений. Удалённые номера следует резервировать.
3. **Какие четыре режима вызовов поддерживает gRPC?** Unary, server streaming, client streaming и bidirectional streaming.
4. **Чем deadline отличается от timeout этапа?** Deadline задаёт конечную точку времени для всей операции и распространяется на вложенные вызовы; timeout этапа ограничивает лишь одну операцию.
5. **Когда UNAVAILABLE, а когда FAILED_PRECONDITION?** UNAVAILABLE — временная недоступность транспорта/сервиса; FAILED_PRECONDITION — запрос нельзя выполнить при текущем состоянии объекта.
6. **Почему retry опасен для mutation?** Повтор может выполнить побочный эффект дважды, если первая попытка прошла, но ответ потерялся; нужны идемпотентность или idempotency key.
7. **Зачем ограничивать retry общим deadline и количеством попыток?** Чтобы ограничить latency и дополнительную нагрузку на деградирующую зависимость.
8. **Какие функции Gateway не надо переносить в предметный сервис?** TLS termination, version routing, rate limiting, заголовки запроса и общая инфраструктурная маршрутизация; предметные проверки остаются в сервисе.
9. **Почему object authorization остается внутри бизнес-сервиса?** Только бизнес-сервис знает предметные правила доступа к конкретному объекту и его состоянию.
10. **Как Kubernetes Service обнаруживает gRPC?** Service selector выбирает Ready Pod и публикует DNS/ClusterIP; EndpointSlice содержит актуальные IP/ports endpoints. Клиент обращается к domain-grpc:50051.
11. **Почему HTTP 504 может появиться в Gateway и Facade?** Gateway может превысить upstream read timeout, либо Facade преобразует gRPC DEADLINE_EXCEEDED. Нужна корреляция логов и сравнение таймстампов.
12. **Как correlation ID передается из HTTP в gRPC?** Gateway сохраняет/создаёт X-Request-ID, REST Facade читает его и добавляет в gRPC metadata; сервер пишет то же значение в logs.
13. **Что будет при retry в клиенте, gateway и service mesh одновременно?** Возможны мультипликативные попытки, задержки и нагрузка; общий deadline исчерпывается раньше. Retry policy должна быть согласована и обычно иметь одного владельца.

## Приложение. Скриншоты

Оригиналы находятся в [каталоге imgs ветки lab5-v2](../imgs/):

| Файл | Подтверждение |
|---|---|
| [grpc_https.png](../imgs/grpc_https.png) | gRPC method и внешний REST/HTTPS вызов |
| [grpc_gateway.png](../imgs/grpc_gateway.png) | HTTP через Nginx/Ingress |
| [deadline_504.png](../imgs/deadline_504.png) | Искусственная задержка и HTTP 504 |
| [deadline_504_logs.png](../imgs/deadline_504_logs.png) | DEADLINE_EXCEEDED в логах |
| [deadline_200.png](../imgs/deadline_200.png) | После сброса задержки HTTP 200 |
| [unavailable_dead.png](../imgs/unavailable_dead.png) | Полная недоступность gRPC |
| [unavailable_logs.png](../imgs/unavailable_logs.png) | Controlled retry / gRPC error logs |
| [10_undo.png](../imgs/10_undo.png) | Восстановление после отказа |
| [429.png](../imgs/429.png) | Статистика HTTP 200 / 429 |
