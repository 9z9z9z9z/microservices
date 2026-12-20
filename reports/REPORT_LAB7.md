# Отчёт по лабораторной работе № 7

## Тема и цель

**Тема:** асинхронное взаимодействие микросервисов с Apache Kafka в k3s.

**Цель:** развернуть учебный Kafka-кластер в k3s оператором Strimzi и перевести один межсервисный сценарий из синхронного в асинхронный.

**Вариант 3 — оповещения об обслуживании** (продолжение проекта ЛР №3–№6):

| Параметр варианта | Значение |
|---|---|
| Topic | `maintenance.events` |
| Event type | `maintenance.alert.created` |
| Key (aggregate ID) | `equipment_id` (= `alert_code` единицы оборудования) |
| Partitions | 3 |
| DLQ | `maintenance.events-dlq` |
| Consumer group | `maintenance-events-worker-v1` |
| Namespace приложения | `msa-v3-9z9z9z9z` |
| Namespace Kafka | `kafka` |

**Сценарий, переведённый в асинхронный:** создание оповещения о неисправности оборудования. Раньше `POST /api/alerts` только писал запись в PostgreSQL (синхронно). Теперь после commit в БД backend публикует событие `maintenance.alert.created` в Kafka, а отдельный consumer (`kafka-event-worker`) асинхронно читает события и фиксирует отправку оповещения ответственному в журнале `alert_dispatch_log` — быстрый HTTP-ответ больше не ждёт предметную обработку «оповещения».

## 0. Теория для тех, кто видит Kafka впервые

Этот раздел — «шпаргалка», достаточная, чтобы уверенно отвечать на вопросы по работе.

**Apache Kafka** — распределённый журнал событий (append-only log) с подпиской. Сервисы не вызывают друг друга напрямую, а обмениваются событиями через посредника: producer пишет, consumer читает когда готов. Это снимает жёсткую связность по времени: если получатель лежит, события копятся и дочитываются после восстановления.

| Термин | Что это | Аналогия |
|---|---|---|
| **Broker** | Один сервер Kafka, хранящий данные | Один экземпляр «почтового отделения» |
| **Topic** | Логический поток событий одного типа | «Канал» / «ящик» для событий определённой темы |
| **Partition** | Упорядоченный журнал внутри topic; topic делится на N partitions | Полки внутри ящика — по ним параллелится чтение |
| **Offset** | Номер записи в partition (0, 1, 2, …), только растёт | Номер строки в журнале |
| **Producer** | Клиент, который пишет события в topic | Отправитель письма |
| **Consumer** | Клиент, который читает события | Получатель |
| **Consumer group** | Группа consumer'ов с общим именем; Kafka делит partitions между ними | Бригада почтальонов: одну полку обслуживает ровно один |
| **Consumer lag** | `log end offset − current offset`: сколько записей ещё не прочитано группой | Число писем, лежащих необработанными |
| **DLQ (Dead Letter Queue)** | Отдельный topic для сообщений, которые не удалось разобрать | «Ящик для брака» |

Ключевые законы, которые надо твёрдо помнить:

1. **Порядок гарантируется только внутри одной partition.** Между partitions глобального порядка нет. Поэтому события, которые обязаны идти подряд (все события одного станка), должны попадать в одну partition — этого добиваются **key**: Kafka считает hash(key) и всегда кладёт один key в одну partition. У нас key = `equipment_id`.
2. **Consumer group делит partitions:** внутри одной group каждую partition читает не более одного consumer. Если consumer'ов больше, чем partitions, лишние простаивают. Две разные group читают один topic независимо, у каждой свои offsets.
3. **Offset фиксирует прогресс чтения.** Commit offset = «всё до этого места обработано». Commit **до** обработки — at most once (при сбое событие потеряно). Commit **после** обработки — at least once (при сбое событие придёт повторно, нужна защита от дублей). Мы используем at least once + идемпотентность через `PRIMARY KEY (event_id)` в PostgreSQL.
4. **Exactly once «из коробки» не бывает.** `enable_idempotence` у producer убирает только дубли от его собственных сетевых retry, но не связывает транзакцию БД и Kafka. Поэтому consumer обязан уметь переваривать дубликаты.
5. **KRaft** — режим Kafka без ZooKeeper: метаданные кластера хранятся в служебном topic самой Kafka. **Strimzi** — Kubernetes-оператор: смотрит на custom resources `Kafka`, `KafkaNodePool`, `KafkaTopic` и поддерживает кластер в желаемом состоянии (Topic Operator синхронизирует `KafkaTopic` с реальными topics в broker).
6. **Проблема двойной записи:** «commit в PostgreSQL» и «publish в Kafka» — две разные системы, одной транзакции на обе нет. Если БД закоммитила, а publish упал, событие потеряно. Production-решение — **Transactional Outbox**: событие пишется в таблицу БД в той же транзакции, а отдельный relay читает её и публикует в Kafka.

## 1. Архитектура producer → topic → consumer → PostgreSQL

![Архитектура ЛР7](../imgs/lab7_architecture.png)

```
Клиент ──HTTP──► Nginx gateway (:80, alerts.lab.local, /api/)
                      │
                      ▼
              backend (FastAPI, 2 replicas)          ns msa-v3-9z9z9z9z
                │ 1. INSERT alert → COMMIT (PostgreSQL db-0)
                │ 2. publish event (key=equipment_id, acks=all, idempotence)
                ▼
   topic maintenance.events  (ns kafka, Strimzi KRaft, broker lab-kafka-dual-role-0)
        partitions: 0, 1, 2
                │  poll, consumer group maintenance-events-worker-v1
                ▼
        kafka-event-worker (Deployment, штатно 2 replicas)
                │ INSERT processed_kafka_events (PK event_id)
                │   + alert_dispatch_log — ОДНА транзакция
                │ невалидный envelope ──► topic maintenance.events-dlq
                ▼
        PostgreSQL db-0 (та же БД alerts)

Метрики worker :8001 ─► Prometheus (ServiceMonitor)   ── ЛР6
JSON-логи backend/worker ─► Alloy ─► Loki (correlation_id) ── ЛР6
```

## 2. Подготовка и проверка кластера

Команды и результат (фактические версии):

```console
$ kubectl cluster-info
Kubernetes control plane is running at https://192.168.1.58:6443
$ kubectl get nodes -o wide
NAME      STATUS   ROLES           AGE   VERSION        INTERNAL-IP   CONTAINER-RUNTIME
nikolay   Ready    control-plane   31d   v1.37.2+k3s1   192.168.1.58  containerd://2.3.7-k3s1
$ kubectl get storageclass
local-path (default)   rancher.io/local-path   Delete   WaitForFirstConsumer
$ kubectl top nodes
nikolay   1721m (21%)   9632Mi (61%)
$ helm version
version.BuildInfo{Version:"v4.3.3", ...}
$ kubectl version
Client Version: v1.37.2+k3s1 / Server Version: v1.37.2+k3s1
```

- Нода одна, `Ready`, резерв есть: ~5–6 ГБ свободной RAM, 128 ГБ диска; для одноузловой Kafka с heap 512Mi достаточно.
- Backend, PostgreSQL и monitoring stack (ЛР 6) уже запущены в k3s: `msa-v3-9z9z9z9z` (backend ×2, db-0, proxy, …) и `monitoring` (Prometheus, Grafana, Loki, Alloy).
- Registry: `docker.io/9z9z9z9z`, логин действует (образ пересобран и опубликован, см. §6).
- Фиксируем точки интеграции: namespace проекта `msa-v3-9z9z9z9z`, Deployment `backend`, подключение к БД — ConfigMap `app-config` (DB_HOST/PORT/NAME/USER) + Secret `db-secret` (ключ `POSTGRES_PASSWORD`); отдельного Secret с `DATABASE_URL` нет, поэтому строка подключения для worker собирается из этих частей в манифесте.

| Компонент | Версия |
|---|---|
| k3s / Kubernetes | v1.37.2+k3s1 |
| Helm | v4.3.3 |
| Strimzi Cluster Operator (chart = app) | 1.4.0 |
| Apache Kafka | 4.3.1 (metadata 4.3-IV0, KRaft) |
| aiokafka / asyncpg / prometheus-client | 0.12 / 0.30 / 0.21+ |
| Образ backend+worker | `docker.io/9z9z9z9z/alert-service-backend:6.0.1` |

## 3. Установка Strimzi Operator

```console
$ helm repo add strimzi https://strimzi.io/charts/
$ helm repo update
$ helm search repo strimzi/strimzi-kafka-operator --versions | head
strimzi/strimzi-kafka-operator   1.4.0   1.4.0   Strimzi: Apache Kafka on Kubernetes
$ helm upgrade --install strimzi strimzi/strimzi-kafka-operator \
    --namespace kafka --create-namespace --wait --timeout 10m
Thank you for installing strimzi-kafka-operator-1.4.0
$ kubectl get crd | grep kafka.strimzi.io
kafkas.kafka.strimzi.io, kafkanodepools..., kafkatopics..., kafkausers..., … (9 CRD)
$ kubectl get pods -n kafka
strimzi-cluster-operator-6f97c554f-pkwvb   1/1   Running
$ kubectl logs -n kafka deployment/strimzi-cluster-operator --tail=5
… INFO Main:220 - Cluster Operator verticle started in namespace kafka …
```

Версия chart сверена с таблицей совместимости: Strimzi 1.4.0 поддерживает Kafka 4.3.1 (default в 1.4.0 — 4.4.0; взята версия из шаблона работы). Оператор работает в режиме «watch namespace kafka» — все custom resources создаём там же.

## 4. Kafka в режиме KRaft

Манифест [k8s/13-kafka-single-node.yaml](../k8s/13-kafka-single-node.yaml): `KafkaNodePool dual-role` (1 replica, роли `controller`+`broker` — одна нода совмещает обе роли KRaft) и `Kafka lab-kafka` (version 4.3.1, listeners plain:9092/tls:9093, replication factor 1). JVM heap ограничен 256–512 МБ, PVC 5Gi через `local-path` — ресурсы скромные, потому что кластер учебный и одноузловой (в production: ≥3 broker, RF=3).

Отличие от шаблона: в CRD API `v1` (Strimzi 1.4.0) поле `spec.kafka.resources` из `Kafka` убрано — ресурсы и `jvmOptions` задаются в `KafkaNodePool`; первая попытка apply вернула `strict decoding error: unknown field "spec.kafka.resources"`, после переноса блоков в `KafkaNodePool` кластер собрался.

```console
$ kubectl apply -f k8s/13-kafka-single-node.yaml
$ kubectl wait kafka/lab-kafka -n kafka --for=condition=Ready --timeout=600s
kafka.kafka.strimzi.io/lab-kafka condition met
$ kubectl get kafka,kafkanodepool -n kafka
kafka/lab-kafka            Ready=True   KAFKA VERSION 4.3.1   METADATA 4.3-IV0
kafkanodepool/dual-role    DESIRED 1    ROLES [controller,broker]   NODEIDS [0]
$ kubectl get pods,pvc,svc -n kafka
lab-kafka-dual-role-0                     1/1 Running
lab-kafka-entity-operator-5f55f5bd6c-…    2/2 Running   (topic-operator + user-operator)
pvc data-0-lab-kafka-dual-role-0          Bound  5Gi  local-path
svc lab-kafka-kafka-bootstrap             ClusterIP 9091/9092/9093
```

**Статусы Strimzi resources (итог):**

| Resource | Имя | Статус |
|---|---|---|
| Kafka | `lab-kafka` | `Ready=True`, Kafka 4.3.1 |
| KafkaNodePool | `dual-role` | 1/1 replica, node id 0 |
| KafkaTopic | `maintenance.events` | `Ready=True`, 3 partitions |
| KafkaTopic | `maintenance.events-dlq` | `Ready=True`, 1 partition |

Bootstrap-адрес для клиентов внутри кластера: `lab-kafka-kafka-bootstrap.kafka.svc.cluster.local:9092`.

## 5. Topics и консольная проверка

Манифест [k8s/14-kafka-topics.yaml](../k8s/14-kafka-topics.yaml). Обоснование:

- `maintenance.events`: **3 partitions по варианту** — даёт параллелизм до 3 consumer'ов в группе и при этом достаточно мало, чтобы эксперимент «4 consumer'а > 3 partitions» показал простаивающий экземпляр. `retention.ms: 3600000` (1 час) — события нужны для оперативной обработки, а не как архив. `cleanup.policy: delete` — компакция не нужна, события не являются «последним состоянием ключа».
- `maintenance.events-dlq`: **1 partition** — поток ошибок редкий, порядок важнее параллелизма; `retention.ms: 86400000` (24 часа) — окно на разбор и контролируемый replay.
- Key = `equipment_id`: все события одной единицы оборудования попадают в одну partition и сохраняют порядок (проверено в §9).

```console
$ kubectl apply -f k8s/14-kafka-topics.yaml
$ kubectl wait kafkatopic/maintenance.events -n kafka --for=condition=Ready --timeout=120s
$ kubectl get kafkatopic -n kafka
maintenance.events        lab-kafka   3   1   True
maintenance.events-dlq    lab-kafka   1   1   True
$ ./scripts/check-kafka.sh        # topics, видимые внутри broker
maintenance.events
maintenance.events-dlq
```

Консольная проверка producer/consumer (key передаётся отдельно от JSON):

```console
$ kubectl exec -n kafka -it lab-kafka-dual-role-0 -- bin/kafka-console-producer.sh \
    --bootstrap-server localhost:9092 --topic maintenance.events \
    --property parse.key=true --property key.separator=:
press-07:{"event_id":"demo-1","event_type":"maintenance.alert.created"}

$ kubectl exec -n kafka -it lab-kafka-dual-role-0 -- bin/kafka-console-consumer.sh \
    --bootstrap-server localhost:9092 --topic maintenance.events --from-beginning \
    --property print.key=true --property print.partition=true --property print.offset=true
Partition:0   Offset:0   press-07   {"event_id":"demo-1","event_type":"maintenance.alert.created"}
```

Запись с key `press-07` попала в partition 0, offset 0 и читается обратно — topic живой, маршрутизация по key работает. (Это же сообщение позже стало «подопытным» невалидным envelope для DLQ, см. §8.)

## 6. Контракт события и producer в FastAPI

Контракт — [alert_service/kafka_events/contract.py](../alert_service/kafka_events/contract.py), класс `EventEnvelope` (pydantic):

| Поле | Назначение |
|---|---|
| `event_id` (uuid) | Идентификатор факта; основа идемпотентности (PK в PostgreSQL) |
| `event_type` | Свершившийся факт в прошедшем времени: `maintenance.alert.created` |
| `event_version` (1) | Версия контракта: позволит менять payload без слома старых consumer'ов |
| `occurred_at` | Когда произошло бизнес-событие |
| `aggregate_id` | = `equipment_id`; используется как Kafka key |
| `correlation_id` | Сквозной ID: HTTP-запрос → producer → consumer в логах |
| `payload` | Предметные данные: `alert_id`, `equipment_id`, `severity`, `status` |

Реальное сообщение из topic (partition 0, offset 1):

```json
{"event_id":"ced8a3d6-30bb-4aa1-bcb3-0db29bd71c1f","event_type":"maintenance.alert.created",
 "event_version":1,"occurred_at":"2026-12-20T15:32:56.905526Z","aggregate_id":"press-07",
 "correlation_id":"lab7-manual-1",
 "payload":{"alert_id":"e79a019d-ff6f-4bb8-b107-55264d9b8267","equipment_id":"press-07",
            "severity":"critical","status":"open"}}
```

Producer — [alert_service/kafka_events/producer.py](../alert_service/kafka_events/producer.py). Обоснование настроек:

```python
AIOKafkaProducer(
    bootstrap_servers=bootstrap_servers,
    acks="all",                  # ждём записи у leader и всех ISR: broker подтвердил, что событие не потеряно
    enable_idempotence=True,     # дедупликация сетевых retry самого producer (PID+sequence на partition)
    key_serializer=...,          # key = aggregate_id → порядок событий одного объекта
)
```

Интеграция в backend ([alert_service/backend/main.py](../alert_service/backend/main.py)):

- producer создаётся **один раз в `lifespan`** (строки 195–212) и закрывается при остановке — на каждый HTTP-запрос соединение не открывается;
- если broker недоступен при старте, backend всё равно поднимается, но публикация отвечает 503 (флаг `app.state.kafka_required` + `event_producer is None`);
- `POST /alerts` (строки 366–408): сначала `INSERT` + commit в PostgreSQL (sync SQLAlchemy выносится в threadpool), затем `await producer.publish(event)`; при ошибке публикации — **HTTP 503** с логом `event_publish_failed`.

Порядок «сначала БД, потом publish» сознательно выбран так, что бизнес-факт не теряется в API, но создаёт **риск двойной записи**: commit прошёл, а publish упал → в Kafka события нет, клиент получил 503 и может повторить запрос, получив 409 (дубликат open-алерта) — состояния БД и Kafka расходятся. Production-решение — **Transactional Outbox**: бизнес-запись и событие пишутся в одну транзакцию БД (таблица outbox), а отдельный relay гарантированно дочитывает outbox в Kafka. В рамках работы проблема объяснена, реализация Outbox — дополнительное задание.

В Deployment backend добавлены `KAFKA_BOOTSTRAP_SERVERS=lab-kafka-kafka-bootstrap.kafka.svc.cluster.local:9092` и `KAFKA_TOPIC=maintenance.events` + аннотация `observability.example/enabled: "true"` для сбора логов Alloy ([k8s/03-backend.yaml](../k8s/03-backend.yaml)). Образ пересобран и опубликован: `alert-service-backend:6.0.0`, затем `6.0.1` (фикс consumer, §8), rollout прошёл штатно. Локальные тесты (`pytest alert_service/tests` — 21 тест) зелёные: без переменных Kafka публикация отключается.

## 7. Consumer: manual commit, идемпотентность, DLQ

Worker — отдельный Deployment `kafka-event-worker` (штатно 2 replicas), тот же образ, команда `python -m alert_service.kafka_events.consumer` ([k8s/15-kafka-worker.yaml](../k8s/15-kafka-worker.yaml), код [alert_service/kafka_events/consumer.py](../alert_service/kafka_events/consumer.py)).

Ключевые свойства:

1. **Manual commit:** `enable_auto_commit=False`, `await consumer.commit()` стоит **после** обработки (consumer.py:155) — at least once. Если worker упадёт между обработкой и commit, событие придёт повторно.
2. **Идемпотентность** ([store.py](../alert_service/kafka_events/store.py)): таблица `processed_kafka_events(event_id UUID PRIMARY KEY, …)`. Вставка `INSERT … ON CONFLICT (event_id) DO NOTHING RETURNING` и предметный side effect (`INSERT INTO alert_dispatch_log …`) выполняются **в одной транзакции**: либо фиксируются обе записи, либо ни одной. Повторный `event_id` → вставка вернула `None` → ответ `duplicate`, offset всё равно коммитим.
3. **DLQ:** невалидный envelope (pydantic `ValidationError`, битый JSON, не-UTF8) публикуется в `maintenance.events-dlq` с `source_topic`, `partition`, `offset`, `error` и `original_value`, после чего offset коммитим — бесконечного retry для заведомо битого сообщения нет. Важно: десериализация выполняется **внутри цикла обработки**, а не в `value_deserializer` consumer'а — иначе исключение вылетает в fetcher aiokafka и роняет worker в crash-loop (эта ошибка была поймана и исправлена в ходе работы, см. §11).
4. **Метрики:** `kafka_events_processed_total{topic,result}` (processed/duplicate/dlq) и `kafka_event_processing_seconds{event_type}` на порту 8001 + JSON-лог каждого события с `event_id`, `correlation_id`, `pod`.

`DATABASE_URL` для asyncpg собирается в манифесте из `app-config` и `db-secret` (`value: "postgresql://alerts:$(DB_PASSWORD)@db:5432/alerts"`), сетевой доступ worker ограничен NetworkPolicy (только DNS, Kafka :9092, PostgreSQL :5432 и ingress на метрики из `monitoring`, [k8s/16-kafka-worker-network-policy.yaml](../k8s/16-kafka-worker-network-policy.yaml)).

Проверка сквозного сценария:

```console
$ curl -X POST http://alerts.lab.local/api/alerts -H 'X-Correlation-ID: lab7-manual-1' \
    -d '{"alert_code":"press-07","description":"KAFKA_CHECK","severity":"critical"}'
HTTP 201  {"id":"e79a019d-…","status":"open",…}

# лог producer (backend):  event_published  correlation_id=lab7-manual-1
# лог consumer (worker):   event_processed  correlation_id=lab7-manual-1   result=processed

$ psql … SELECT event_id, event_type, aggregate_id FROM processed_kafka_events;
ced8a3d6-… | maintenance.alert.created | press-07
$ psql … SELECT * FROM alert_dispatch_log;
e79a019d-… | press-07 | critical | 2026-12-20 15:32:56
```

## 8. Доказательства: идемпотентность и DLQ

**Дубликат.** Одно и то же сообщение (одинаковый `event_id=11111111-…`, key `press-07`) отправлено дважды console-producer'ом:

```json
press-07:{"event_id":"11111111-2222-3333-4444-555555555555","event_type":"maintenance.alert.created",
 "event_version":1,"occurred_at":"2026-12-20T15:00:00Z","aggregate_id":"press-07",
 "correlation_id":"lab7-dup-1","payload":{"alert_id":"dup-test",…}}
```

Лог worker:

```json
{"message":"event_processed", "event_id":"11111111-…", "result":"processed"}
{"message":"event_duplicate", "event_id":"11111111-…", "result":"duplicate"}
```

В БД ровно одна строка (`SELECT count(*) … WHERE event_id='11111111-…'` → **1**), offset второго сообщения закоммичен — повтор не удвоил side effect.

**DLQ.** Первое сообщение `{"event_id":"demo-1",…}` (нет обязательных полей, `event_id` не UUID) и два сообщения с битым JSON ушли в DLQ:

```console
$ kubectl exec -n kafka lab-kafka-dual-role-0 -- bin/kafka-console-consumer.sh \
    --bootstrap-server localhost:9092 --topic maintenance.events-dlq --from-beginning \
    --property print.offset=true
Offset:0 {"source_topic":"maintenance.events","partition":0,"offset":0,
 "error":"4 validation errors for EventEnvelope\nevent_id\n  Input should be a valid UUID…
 aggregate_id\n  Field required…","original_value":"{\"event_id\":\"demo-1\",…}"}
```

DLQ хранит исходное значение и причину — но **не ремонтирует** событие: для повторной обработки нужен анализ, исправление данных и контролируемый replay.

## 9. Partitions и масштабирование

Отправлено 60 событий по пяти key (`equip-0`…`equip-4`): `EVENTS=60 ./scripts/send-events.sh` — все 60 вернули 201 и обработаны.

**Назначение partitions (consumer group `maintenance-events-worker-v1`):**

| Replicas | Partition 0 | Partition 1 | Partition 2 | Простаивающий |
|---|---|---|---|---|
| 1 | knv5d | knv5d | knv5d | — |
| 2 | 6dqns | knv5d | 6dqns | — |
| 4 | 6dqns | jp7rc | knv5d | **ncl25** |

Подтверждение простаивающего consumer'а (`--describe --members`):

```console
GROUP                         CONSUMER-ID                                  HOST         #PARTITIONS
maintenance-events-worker-v1  worker-…-6dqns-…                             /10.42.0.2      1
maintenance-events-worker-v1  worker-…-knv5d-…                             /10.42.0.254    1
maintenance-events-worker-v1  worker-…-jp7rc-…                             /10.42.0.4      1
maintenance-events-worker-v1  worker-…-ncl25-…   ← лишний                 /10.42.0.3      0
```

4 consumer'а > 3 partitions → один член группы не получил ни одной partition. Изменение числа реплик вызывает **rebalance** (видно по перераспределению partitions между членами).

**Порядок внутри key.** Все события `equip-1` лежат в partition 0 со строго возрастающими offset:

```console
Partition:0 Offset:2,4,6,8,10,12,14,16,18,20,22,24,26,28,30,32,34,36,38,40 …  key=equip-1
```

Один key — одна partition — порядок сохранён. Разные key распределены по partitions хэшем (например, `press-07` и `equip-1` оба попали в partition 0, а partition 1 почти пуста — хэш не обещает равномерности, только стабильность).

После эксперимента worker возвращён к 2 репликам.

## 10. Эксперимент с отказом и consumer lag

**Базовая линия** (2 replicas, всё обработано): offsets 50/1/72, lag 0, `processed_kafka_events` = 122 строки.

**Остановка:** `kubectl scale deployment/kafka-event-worker --replicas=0`, дождались фактического удаления Pod'ов (`kubectl get pods` → пусто; важно: `rollout status` при scale-to-0 завершается раньше реальной остановки — первая попытка эксперимента из-за этого «не сломалась», worker'ы успели дочитать поток, и прогон пришлось повторить с ожиданием удаления Pod'ов). Затем `EVENTS=60 ./scripts/send-events.sh` — все 60 HTTP-ответов 201: **producer продолжает публикацию, Kafka копит события**.

```console
$ ./scripts/consumer-group.sh        # consumer group has no active members
TOPIC               PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG
maintenance.events  0          50              74              24
maintenance.events  1          1               1               0
maintenance.events  2          72              108             36
$ psql … SELECT count(*) FROM processed_kafka_events;   → 122   (не меняется)
```

**Восстановление:** `kubectl scale … --replicas=2`, `rollout status`, наблюдение `watch ./scripts/consumer-group.sh`:

| Этап | p0 (cur/end) | p1 | p2 | Суммарный lag | Строк в БД |
|---|---|---|---|---|---|
| До отказа | 50/50 | 1/1 | 72/72 | **0** | 122 |
| Отказ (+60 событий) | 50/74 | 1/1 | 72/108 | **60** | 122 |
| После восстановления | 74/74 | 1/1 | 108/108 | **0** | 182 |

Lag вернулся к нулю за несколько секунд: worker'ы дочитали накопившиеся 60 событий. Контроль дублей:

```sql
SELECT count(*), count(DISTINCT event_id) FROM processed_kafka_events;
-- 182 | 182   → каждый event_id записан не более одного раза
```

Работа завершена со штатными 2 репликами и нулевым lag.

## 11. Наблюдаемость (связка с ЛР 6)

- **Метрики:** Service `kafka-event-worker-metrics` + `ServiceMonitor` ([k8s/15-kafka-worker.yaml](../k8s/15-kafka-worker.yaml)); Prometheus подобрал target автоматически (`serviceMonitorSelector: {}` из ЛР 6). Запросы:
  - `sum by (result)(kafka_events_processed_total)` → `processed=21, duplicate=1, dlq=2` (текущее поколение Pod'ов); на графике виден скачок `processed` до 62 в момент восстановления после отказа;
  - `histogram_quantile(0.95, sum by (le)(rate(kafka_event_processing_seconds_bucket[2m])))` → p95 ≈ 4.9 мс.
- **Логи:** аннотация Pod `observability.example/enabled: "true"` (backend и worker) → Alloy → Loki. Один `correlation_id=lab7-manual-1` найден в обоих сервисах:

![correlation ID в Loki](../imgs/lab7_loki_correlation.png)

![рост счётчика processed](../imgs/lab7_metrics_processed.png)

`event_id`, `aggregate_id`, `correlation_id` остаются полями JSON-лога, а не label'ами метрик — иначе cardinality метрик взорвался бы (каждый event уникален).

## 12. Диагностика: что реально ломалось

| Симптом | Причина | Как нашли и починили |
|---|---|---|
| `Kafka … strict decoding error: unknown field "spec.kafka.resources"` | В CRD API v1 (Strimzi 1.4.0) ресурсы переехали из `Kafka` в `KafkaNodePool` | Текст ошибки при apply; перенос `resources`/`jvmOptions` в пул |
| Worker в crash-loop, lag растёт, «no active members» | Битый JSON падал в `value_deserializer` **внутри fetcher** aiokafka — вне try/except цикла | `kubectl logs` показал traceback `JSONDecodeError` в fetcher.py; десериализация перенесена в тело цикла, битые байты → DLQ (образ 6.0.1) |
| Эксперимент с отказом «не сломался» (lag 0) | `kubectl rollout status` при scale-to-0 возвращается до фактической остановки Pod'ов | Повтор с ожиданием `kubectl get pods` → пусто |

Это практическое подтверждение строки из таблицы диагностики задания: «Lag не уменьшается → consumer crash / poison message → смотреть worker logs, DLQ, Pod restarts».

## 13. Порядок запуска (воспроизведение с нуля)

Предусловия: k3s Ready, `kubectl`/`helm` настроены, стек ЛР 4–6 развёрнут, есть доступ push в registry.

```bash
# 0. Проверка кластера
kubectl get nodes -o wide && kubectl top nodes && helm version

# 1. Strimzi Cluster Operator
helm repo add strimzi https://strimzi.io/charts/ && helm repo update
helm upgrade --install strimzi strimzi/strimzi-kafka-operator \
  --namespace kafka --create-namespace --wait --timeout 10m
kubectl get crd | grep kafka.strimzi.io

# 2. Kafka (KRaft, одна нода) и topics
kubectl apply -f k8s/13-kafka-single-node.yaml
kubectl wait kafka/lab-kafka -n kafka --for=condition=Ready --timeout=600s
kubectl apply -f k8s/14-kafka-topics.yaml
./scripts/check-kafka.sh

# 3. Backend с producer + worker
docker build -f alert_service/backend/Dockerfile -t docker.io/9z9z9z9z/alert-service-backend:6.0.1 .
docker push docker.io/9z9z9z9z/alert-service-backend:6.0.1
kubectl apply -f k8s/03-backend.yaml
kubectl apply -f k8s/15-kafka-worker.yaml -f k8s/16-kafka-worker-network-policy.yaml
kubectl rollout status -n msa-v3-9z9z9z9z deployment/backend
kubectl rollout status -n msa-v3-9z9z9z9z deployment/kafka-event-worker

# 4. Нагрузка и наблюдение
EVENTS=60 BASE_URL=http://alerts.lab.local ./scripts/send-events.sh
./scripts/consumer-group.sh

# 5. Масштабирование
kubectl scale -n msa-v3-9z9z9z9z deployment/kafka-event-worker --replicas=4
./scripts/consumer-group.sh     # один consumer без partitions
kubectl scale -n msa-v3-9z9z9z9z deployment/kafka-event-worker --replicas=2

# 6. Отказ и lag
kubectl scale -n msa-v3-9z9z9z9z deployment/kafka-event-worker --replicas=0
kubectl wait --for=delete pod -n msa-v3-9z9z9z9z -l app.kubernetes.io/name=kafka-event-worker --timeout=120s
EVENTS=60 ./scripts/send-events.sh
./scripts/consumer-group.sh     # lag = 60
kubectl scale -n msa-v3-9z9z9z9z deployment/kafka-event-worker --replicas=2
kubectl rollout status -n msa-v3-9z9z9z9z deployment/kafka-event-worker
./scripts/consumer-group.sh     # lag = 0
kubectl exec -n msa-v3-9z9z9z9z db-0 -- psql -U alerts -d alerts \
  -c "SELECT count(*), count(DISTINCT event_id) FROM processed_kafka_events;"

# 7. Наблюдаемость
kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80
# Grafana → Explore → Loki:  {namespace="msa-v3-9z9z9z9z"} |= "lab7-manual-1"
# Grafana → Explore → Prometheus:  sum by (result)(kafka_events_processed_total)
```

## 14. Выводы

- Kafka развёрнута в k3s через Strimzi в режиме KRaft; topics управляются декларативно (`KafkaTopic`).
- Сценарий «создание оповещения → рассылка» переведён в асинхронный режим: backend-производитель с `acks=all`, `enable_idempotence` и key=`equipment_id`; отдельный consumer с manual commit (at least once), идемпотентностью на `PRIMARY KEY (event_id)` и DLQ для невалидных сообщений.
- Экспериментально показаны: распределение partitions в consumer group (включая простаивающий consumer при 4 > 3), сохранение порядка внутри key, рост lag при остановке consumer и его возврат к нулю без потерь и дублей.
- Наблюдаемость из ЛР 6 переиспользована: метрики worker в Prometheus, сквозной `correlation_id` в Loki.
- Объяснён риск двойной записи PostgreSQL+Kafka и роль Transactional Outbox как production-решения.

Ответы на контрольные вопросы — [answers_control_questions_lab7.md](answers_control_questions_lab7.md).
