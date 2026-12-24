# Отчёт по лабораторной работе № 7
## Асинхронное взаимодействие микросервисов с Apache Kafka в k3s

**Выполнил:** Хомыженко · **Группа:** ПИН-21М · **Проверил:** Попов А. В.  
**Дата выполнения:** 24 декабря 2026 г. · **Вариант:** 3 — оповещения об обслуживании оборудования  
**Ветка:** lab7-v2

## Аннотация

Развернут учебный одноузловой Kafka KRaft cluster под управлением Strimzi Operator в k3s и реализован асинхронный сценарий создания оповещения. FastAPI Backend выступает Producer и публикует версионированное событие maintenance.alert.created в maintenance.events. Отдельный Consumer Worker использует manual commit, идемпотентную транзакционную запись в PostgreSQL и DLQ для невалидных сообщений. Проверены распределение трёх partitions между 1, 2 и 4 consumers, повторная доставка одного event_id, накопление 60 событий при остановленном Worker и восстановление Consumer Lag до нуля. Интеграция Prometheus, Alloy, Loki и Grafana подтверждена метриками и сквозной корреляцией одного события в Backend, Kafka, Worker и PostgreSQL.

## 1. Цель и индивидуальный вариант

| Параметр | Значение |
|---|---|
| Предметная область | Оповещения об обслуживании оборудования |
| Topic | maintenance.events |
| Event type | maintenance.alert.created |
| Kafka key | equipment_id; в API поле alert_code |
| Partitions | 3 |
| DLQ | maintenance.events-dlq |
| Consumer group | maintenance-event-workers |
| Namespace приложения | msa-v3-drlivsie |
| Namespace Kafka | kafka |
| Monitoring namespace | monitoring |

Цель работы — перевести межсервисный сценарий создания оповещения из синхронного в асинхронный, сохранив порядок событий одного бизнес-объекта, обеспечив безопасную повторную доставку и наблюдаемость.

## 2. Среда и версии

| Компонент | Фактическая версия / конфигурация |
|---|---|
| ОС VM | Ubuntu Server 24.04.5 LTS |
| Kubernetes / k3s | v1.37.4+k3s1 |
| Helm | v4.3.3 |
| Strimzi Cluster Operator | 1.4.0 |
| Apache Kafka | 4.3.2 |
| Metadata version | 4.3-IV0 |
| KafkaNodePool | dual-role; 1 broker + controller |
| Backend image | maintenance-alert-backend:1.1.2 |
| Worker image | maintenance-alert-worker:1.0.0 |
| Kafka client | aiokafka 0.15.x |
| PostgreSQL client Worker | asyncpg >=0.30,<1 |
| Metrics client | prometheus-client >=0.21,<1 |
| Monitoring charts | kube-prometheus-stack 96.9.5; Loki 21.6.5; Alloy 1.17.0 |

Kafka Pod lab-kafka-dual-role-0 имел READY 1/1 Running; Entity Operator — 2/2 Running; PVC data-0-lab-kafka-dual-role-0 — Bound, 5 GiB; bootstrap Service lab-kafka-kafka-bootstrap доступен на порту 9092. Одна нода совмещает роли broker/controller; replication factor 1 является исключительно учебной конфигурацией и не обеспечивает отказоустойчивость.

## 3. Архитектура решения

Backend сначала сохраняет бизнес-оповещение в PostgreSQL, затем формирует Event Envelope и публикует сообщение с key=aggregate_id в Kafka. Worker читает topic в consumer group, валидирует событие, записывает event_id и учебный side effect в одной PostgreSQL-транзакции и только после её завершения подтверждает offset. Невалидные сообщения публикуются в DLQ; source offset фиксируется после подтверждения DLQ broker. Prometheus собирает Worker metrics, Alloy передаёт JSON logs в Loki, Grafana объединяет метрики и логи.

~~~mermaid
flowchart LR
  C["HTTP client"] --> B["FastAPI Backend<br/>POST /alerts"]
  B --> DB1[("PostgreSQL<br/>alerts")]
  B -->|Event Envelope<br/>key=aggregate_id| K["Kafka topic<br/>maintenance.events<br/>3 partitions"]
  K --> W["Consumer Worker<br/>maintenance-event-workers"]
  W --> DB2[("PostgreSQL<br/>processed_kafka_events<br/>alert_dispatch_log")]
  W -->|invalid envelope| DLQ["maintenance.events-dlq"]
  W -->|/metrics :8001| P["Prometheus"]
  B -. JSON stdout .-> A["Alloy"]
  W -. JSON stdout .-> A
  A --> L["Loki"]
  P --> G["Grafana"]
  L --> G
~~~

### 3.1. Размещение ресурсов

| Namespace | Ресурсы |
|---|---|
| kafka | Strimzi Operator; Kafka lab-kafka; KafkaNodePool dual-role; KafkaTopic maintenance.events и maintenance.events-dlq; bootstrap Service |
| msa-v3-drlivsie | backend Deployment (2 replicas); kafka-event-worker Deployment; Service kafka-event-worker :8001; PostgreSQL StatefulSet db; ConfigMap app-config; Secret db-secret; ServiceMonitor kafka-event-worker |
| monitoring | Prometheus, Grafana, Loki Gateway, Alloy |

## 4. Kafka KRaft и topics

Strimzi Operator установлен Helm release версии chart 1.4.0. Kafka custom resource использует Kafka 4.3.2 и metadataVersion 4.3-IV0. KafkaNodePool dual-role содержит одну реплику с ролями controller и broker, persistent claim 5 GiB и heap 256–512 MiB.

| Параметр | maintenance.events | maintenance.events-dlq |
|---|---:|---:|
| Назначение | Основной поток оповещений | Невалидные сообщения и причина |
| Partitions | 3 | 1 |
| Replication factor | 1 | 1 |
| Retention | 3 600 000 ms (1 час) | 86 400 000 ms (24 часа) |
| Cleanup policy | delete | delete |
| KafkaTopic status | Ready=True | Ready=True |

### 4.1. Console Producer / Consumer

В Console Producer были отправлены три демонстрационных записи:

~~~text
EQ-001:{"test":"hello","id":"msg-1"}
EQ-002:{"test":"hello","id":"msg-2"}
EQ-001:{"test":"same-key","id":"msg-3"}
~~~

Consumer прочитал все три сообщения; в фактическом выводе порядок был EQ-002/msg-2, EQ-001/msg-1, EQ-001/msg-3. Два сообщения с key EQ-001 сохранили относительный порядок, а глобальный порядок между разными keys/partitions не гарантируется.

## 5. Контракт события и Producer

Контракт Event Envelope содержит event_id UUID, event_type, event_version, occurred_at UTC, aggregate_id, correlation_id и payload. Для варианта 3 event_type равен maintenance.alert.created, версия — 1. В REST API alert_code отображается в aggregate_id и payload.equipment_id. Kafka key — UTF-8 bytes от aggregate_id.

~~~json
{
  "event_id": "18e247c4-a37c-4976-87cf-5573f2d0c81f",
  "event_type": "maintenance.alert.created",
  "event_version": 1,
  "occurred_at": "2026-12-24T15:39:17.994594Z",
  "aggregate_id": "lab7-smoke-1798126757",
  "correlation_id": "lab7-producer-smoke-01",
  "payload": {
    "alert_id": "ee411d80-a3ef-4ee2-a8b6-98fb82a2f56e",
    "equipment_id": "lab7-smoke-1798126757",
    "description": "TEMP_HIGH",
    "severity": "critical",
    "status": "open"
  }
}
~~~

Producer создаётся один раз в FastAPI lifespan и закрывается при shutdown. Конфигурация: acks=all, enable_idempotence=True, key=aggregate_id, JSON UTF-8 serialization и Kafka headers event_id/event_type/correlation_id. Публикация ожидает send_and_wait acknowledgement. HTTP API возвращает 201 и X-Event-ID после подтверждения брокера; при обязательной публикации и недоступности Kafka возвращается 503.

Фактический producer smoke test: HTTP 201 Created, X-Request-ID lab7-producer-smoke-01, X-Event-ID 18e247c4-a37c-4976-87cf-5573f2d0c81f; событие прочитано Consumer из maintenance.events, partition 2, offset 2.

## 6. Consumer Worker: manual commit и идемпотентность

Worker — отдельный Deployment kafka-event-worker. Consumer group — maintenance-event-workers; auto commit отключён, auto_offset_reset=earliest. Для каждого события Worker:

1. Валидирует JSON envelope, event_version, payload, Kafka key и совпадение key с aggregate_id.
2. В одной PostgreSQL-транзакции вставляет event_id в processed_kafka_events и выполняет учебный side effect в alert_dispatch_log.
3. После завершения DB-транзакции фиксирует только source offset текущего сообщения (message.offset + 1).
4. Если event_id уже существует, INSERT ... ON CONFLICT DO NOTHING возвращает duplicate; side effect не повторяется.
5. Если envelope невалиден, публикует оригинальное содержимое и диагностику в DLQ, ожидает broker acknowledgement и затем фиксирует source offset.

~~~mermaid
flowchart TD
  A["Получить record из maintenance.events"] --> V["Проверить envelope, version, key, payload"]
  V --> Q{"Валиден?"}
  Q -->|Нет| D["Опубликовать исходное сообщение и причину в DLQ"]
  D --> DA["Дождаться DLQ broker ack"]
  DA --> C["Commit source offset"]
  Q -->|Да| T["PostgreSQL transaction"]
  T --> I["INSERT event_id PRIMARY KEY"]
  I --> U{"event_id новый?"}
  U -->|Да| S["Сохранить side effect"]
  U -->|Нет| DUP["result=duplicate; side effect не повторяется"]
  S --> C
  DUP --> C
  C --> M["Counter / Histogram / JSON log"]
~~~

Таблицы:
- processed_kafka_events: event_id UUID PRIMARY KEY, event_type, aggregate_id, correlation_id, processed_at;
- alert_dispatch_log: alert_id TEXT PRIMARY KEY, event_id UUID UNIQUE, equipment_id, description, severity, status, correlation_id, dispatched_at.

### 6.1. Duplicate test

Было повторно опубликовано событие с уже известным event_id 18e247c4-a37c-4976-87cf-5573f2d0c81f. Worker записал result=duplicate, topic maintenance.events, partition 2, offset 5. Два SQL-запроса подтвердили event_rows=1 и dispatch_rows=1. Повторная доставка распознана, side effect не продублирован.

## 7. Dead Letter Queue

В основной topic ранее отправлялись три невалидных console-сообщения вида {"test":"hello","id":"msg-1"}. Они не соответствовали EventEnvelope: отсутствовали обязательные event_type, aggregate_id, correlation_id и payload, а поля test и id запрещены схемой.

В логах Worker зафиксированы три kafka_event_sent_to_dlq с координатами:

| Source topic partition/offset | DLQ partition/offset | Результат |
|---|---|---|
| maintenance.events / 1 / 0 | 0 / 0 | sent_to_dlq |
| maintenance.events / 2 / 0 | 0 / 1 | sent_to_dlq |
| maintenance.events / 2 / 1 | 0 / 2 | sent_to_dlq |

Это подтверждает broker acknowledgement публикации в DLQ по метаданным Worker. Отдельный вывод Console Consumer, перечитывающего DLQ topic, в предоставленных материалах отсутствует; поэтому не заявляется отдельный readback. DLQ не исправляет сообщение автоматически: для реального replay нужны анализ, исправление и контролируемая повторная публикация.

## 8. Масштабирование consumer group

При трёх partitions фактическое распределение было следующим:

| Replicas | Worker Pod | Assigned partitions |
|---:|---|---|
| 1 | Единственная реплика | 0, 1, 2 |
| 2 | ...-gp6kw | 0, 2 |
| 2 | ...-knfk2 | 1 |
| 4 | ...-dszc2 | 0 |
| 4 | ...-gp6kw | 1 |
| 4 | ...-knfk2 | 2 |
| 4 | ...-t8dh5 | — (0 partitions) |

При четырёх репликах все четыре Pod имели READY 1/1 Running, но четвёртый участник получил #PARTITIONS=0 и простаивал. Это подтверждает ограничение параллелизма числом partitions.

## 9. Эксперимент с остановкой Worker и Consumer Lag

Исходное состояние: Worker был масштабирован до 0, consumer group не имела активных участников. В PostgreSQL было 4 записи в processed_kafka_events и 4 в alert_dispatch_log. До накопления backlog подтверждённый lag был 0 для отображённых partition 1 и 2; для partition 0 ещё не было committed offset.

Аудит log-end offsets показал:
- partition 0: end offset 48; committed offset отсутствовал;
- partition 1: current offset 2, end offset 14, lag 12;
- partition 2: current offset 6, end offset 6, lag 0.

С учётом auto_offset_reset=earliest, для partition 0 группа должна была прочитать 48 записей. Расчётный backlog составил 48 + 12 + 0 = 60 сообщений. Прямое чтение partition 1 с offset 2 по 13 подтвердило 12 валидных envelope.

**Важная оговорка:** повторная HTTP-попытка отправить те же 60 alert_code/description получила 60 ответов HTTP 409, поскольку все 60 открытых оповещений уже существовали (по 12 на каждый из пяти equipment ID). Поэтому эта повторная попытка не создала дополнительных 60 событий. Сам backlog подтверждён аудитом Kafka offsets и чтением сообщений из partition 1; это не выдаётся за 60 новых успешных HTTP POST.

После восстановления двух Worker:
 
| Partition | CURRENT-OFFSET | LOG-END-OFFSET | LAG |
|---:|---:|---:|---:|
| 0 | 48 | 48 | 0 |
| 1 | 14 | 14 | 0 |
| 2 | 6 | 6 | 0 |
| **Всего** | **68** | **68** | **0** |

PostgreSQL после recovery: processed_total=64 и dispatch_total=64. До остановки было 4/4; прирост составил ровно 60/60. Это подтверждает обработку backlog и отсутствие повторных side effect для каждого события.

## 10. Наблюдаемость Prometheus, Alloy, Loki и Grafana

Worker поднимает metrics endpoint на порту 8001. Service kafka-event-worker и ServiceMonitor kafka-event-worker обеспечивают scrape /metrics каждые 15 секунд с timeout 5 секунд.

| Метрика | Тип | Фактическое значение после recovery |
|---|---|---:|
| kafka_events_processed_total{result="processed"} | Counter | 60 |
| kafka_event_processing_seconds_count | Histogram count | 60 |
| up для Worker Pod 10.42.0.13:8001 | Gauge | 1 |
| up для Worker Pod 10.42.0.14:8001 | Gauge | 1 |

Alloy обнаруживает Pod с annotation observability.example/enabled=true. Метки ограничены namespace, service, pod, container и level; event_id, aggregate_id и correlation_id остаются полями логов, не labels метрик.

### 10.1. Сквозная корреляция контрольного события

Контрольный POST с X-Request-ID lab7-backend-log-check-03 вернул HTTP 201 и X-Event-ID 4a60abb7-6b8f-4dee-92fa-4a7e05c8bc4b. В Loki Producer найдено kafka_event_published: topic maintenance.events, partition 2, offset 6. Worker записал kafka_event_processed, result=processed, с теми же event_id и correlation_id. В PostgreSQL по тому же event_id найдены ровно одна запись в каждой таблице:

- processed_kafka_events: event_id 4a60abb7-6b8f-4dee-92fa-4a7e05c8bc4b, aggregate_id lab7-backend-log-check-20261224-03, correlation_id lab7-backend-log-check-03.
- alert_dispatch_log: alert_id 148bfefe-0a73-455e-b608-56dfb3555629, severity warning, status open, тот же event_id и correlation_id.

Это подтверждает сквозную трассировку HTTP → Producer → Kafka → Worker → PostgreSQL.

## 11. Риск двойной записи и Transactional Outbox

Backend выполняет две отдельные операции: commit бизнес-оповещения в PostgreSQL, затем publish события в Kafka. Если commit прошёл, а публикация нет, система может получить сохранённое Alert без соответствующего события. API возвращает 503 с alert_id/event_id, однако бизнес-запись уже существует; повторный POST может получить 409.

Transactional Outbox снижает риск: бизнес-сущность и запись outbox_events сохраняются в одной транзакции PostgreSQL; отдельный relay публикует outbox в Kafka и после broker acknowledgement отмечает запись отправленной. При сбое relay повторяет отправку, поэтому Consumer всё равно должен быть идемпотентным. В этой лабораторной Outbox описан концептуально, но не реализован.

## 12. Итоги

| Требование | Фактический результат |
|---|---|
| Strimzi Operator + Kafka KRaft | Operator 1.4.0; Kafka 4.3.2 Ready; PVC Bound |
| Topics и Console Producer/Consumer | 3 partitions; 3 сообщения прочитаны; порядок EQ-001 сохранён |
| Event envelope / Producer | HTTP 201, X-Event-ID, key=aggregate_id, acks=all, idempotence |
| Manual commit / idempotency | offset+1 после DB transaction; duplicate; SQL count=1 |
| DLQ | 3 сообщения получили DLQ broker ack; отдельный readback не приложен |
| Assignment 1/2/4 | 3 / 2+1 / 1+1+1+0 |
| Consumer Lag | 60 pending; после recovery lag=0; PostgreSQL 4→64 |
| Prometheus / Loki | up=1 обеих реплик; processed=60; Producer/Worker logs в Loki |
| Transactional Outbox | риск двойной записи и роль Outbox объяснены; реализация не требовалась |

## 13. Ответы на контрольные вопросы

1. **Чем event отличается от command?** Command требует выполнить действие, event фиксирует уже состоявшийся факт. Event описывает прошлое и может иметь несколько независимых подписчиков.
2. **Что такое topic, partition и offset?** Topic — логический поток сообщений; partition — отдельный упорядоченный журнал; offset — позиция записи внутри конкретной partition.
3. **Почему порядок гарантируется только внутри partition?** Одна partition имеет последовательный append-only журнал. Разные partitions обрабатываются независимо и параллельно.
4. **Как key влияет на partition и порядок?** Partitioner выбирает partition по key; одинаковый key направляет события одного объекта в одну partition, сохраняя их относительный порядок.
5. **Как распределяются partitions в consumer group?** Каждая partition назначается максимум одному активному consumer одной group; при изменении состава выполняется rebalance.
6. **Что при consumers больше partitions?** Часть consumers простаивает без назначенной partition. В опыте при 4 Worker и 3 partitions один получил 0.
7. **Что такое consumer lag?** Разница между log-end offset и committed offset группы. Lag растёт, если Producer пишет быстрее Consumer или Consumer остановлен.
8. **At most once и at least once?** At most once commit до side effect и допускает потерю; at least once commit после обработки и допускает повторную доставку.
9. **Почему commit после side effect?** Commit до БД может потерять обработку при сбое; commit после БД даёт повторную доставку, которую нейтрализует идемпотентность.
10. **Почему idempotent producer не гарантирует exactly-once?** Он защищает от некоторых дублей при внутренних retry, но не объединяет транзакцию PostgreSQL, публикацию Kafka, side effect Consumer и offset commit.
11. **Зачем хранить event ID в PostgreSQL?** PRIMARY KEY позволяет атомарно определить повтор и не выполнять side effect второй раз.
12. **Для чего DLQ и чего она не делает?** Изолирует poison/invalid messages и сохраняет причину и координаты; не исправляет данные и не гарантирует replay.
13. **В чём проблема двойной записи?** PostgreSQL commit может пройти, а Kafka publish завершиться ошибкой; бизнес-объект остаётся без event.
14. **Как Outbox снижает риск?** Бизнес-запись и outbox event фиксируются одной DB transaction; relay может повторить отправку после сбоя.
15. **Зачем event_version и correlation_id?** Версия поддерживает эволюцию контракта, correlation_id связывает HTTP, Producer и Consumer в одной цепочке логов.
16. **Чем одноузловая Kafka отличается от production?** В учебной схеме один broker/controller и replication factor 1; отказ узла делает Kafka недоступной. Production использует несколько брокеров/контроллеров, репликацию, безопасность и HA.

## Приложение. Фактические данные и доказательства

- Kafka lab-kafka: Ready=True, version 4.3.2, metadataVersion 4.3-IV0.
- KafkaNodePool dual-role: replicas=1, roles controller+broker, node ID 0.
- Broker Pod lab-kafka-dual-role-0: 1/1 Running; Entity Operator 2/2 Running; PVC Bound 5 GiB.
- Topics: maintenance.events (3 partitions) and maintenance.events-dlq (1 partition), both Ready=True.
- Producer smoke: HTTP 201; X-Request-ID lab7-producer-smoke-01; X-Event-ID 18e247c4-a37c-4976-87cf-5573f2d0c81f; partition 2, offset 2.
- Duplicate: result=duplicate; event_rows=1; dispatch_rows=1.
- DLQ acknowledgement: source P1/O0 → DLQ P0/O0; source P2/O0 → DLQ P0/O1; source P2/O1 → DLQ P0/O2.
- Recovery: offsets P0=48, P1=14, P2=6; lag 0 on all partitions; PostgreSQL 64/64.
- Prometheus: Worker up=1 on both endpoints; processed=60; histogram count=60.
- pytest: 28 passed (test_smoke.py 21; test_events.py 1; test_kafka_integration.py 2; test_worker_contract.py 4).

Скриншоты Grafana/Loki встроены в пользовательский Word-отчёт ЛР7. Архитектурная схема и алгоритм обработки описаны выше и присутствуют в Word-файле.
