# Лабораторная работа № 7 — Apache Kafka в k3s

Ветка: `lab7-v2`. Вариант 3 — оповещения об обслуживании оборудования.

## 0. Исходное состояние

ЛР7 продолжает развёртывание ЛР4–ЛР6. Не заменять существующие PostgreSQL,
backend, REST Facade и monitoring stack.

Проверенная конфигурация VM:
- Ubuntu Server 24.04.5 LTS;
- k3s / Kubernetes v1.37.4+k3s1;
- Helm v4.3.3;
- StorageClass `local-path`;
- приложение: namespace `msa-v3-drlivsie`;
- мониторинг: namespace `monitoring`;
- Strimzi Cluster Operator 1.4.0 установлен в namespace `kafka`.

Ветка `lab7-v2` создана от завершённой `lab6-v2`.

### Важно: RAM виртуальной машины

Перед созданием Kafka broker рекомендуется увеличить RAM VM с 4 до 6–8 GiB.
До установки Kafka нода использовала около 3113 MiB (79%), доступно было около 1 GiB.
Kafka broker, Entity Operator и worker потребуют дополнительную память. Heap broker
ограничен 512 MiB, Kubernetes memory limit — 1 GiB, но при исходных 4 GiB возможны
MemoryPressure и OOMKilled.

После изменения RAM перезапустить VM и проверить на VM:

```bash
free -h
kubectl top nodes
kubectl get nodes
```

Команды Kubernetes и Helm выполнять в Ubuntu Server VM. Сборку и push backend image
в Docker Hub выполнять на Linux Mint (хост), если соответствующий шаг не указывает иное.

## 1. Strimzi Cluster Operator

Helm repository:

```bash
helm repo add strimzi https://strimzi.io/charts/
helm repo update
helm upgrade --install strimzi strimzi/strimzi-kafka-operator \
  --version 1.4.0 \
  --namespace kafka --create-namespace \
  --wait --timeout 10m
```

Проверка:

```bash
kubectl get crd | grep kafka.strimzi.io
kubectl get pods -n kafka -o wide
kubectl logs -n kafka deployment/strimzi-cluster-operator --tail=50
```

## 2. Kafka KRaft — один broker/controller

Манифест: `k8s/lab7/kafka-single-node.yaml`.

Используется Strimzi 1.4.0 и Kafka 4.3.2 (metadata version `4.3-IV0`).
Один узел совмещает роли broker/controller, PVC 5 GiB, heap 512 MiB.
Replication factor = 1 допустим только в одноузловой учебной схеме.

После увеличения RAM, на VM:

```bash
kubectl apply -f k8s/lab7/kafka-single-node.yaml
kubectl wait kafka/lab-kafka -n kafka --for=condition=Ready --timeout=600s
kubectl get kafka,kafkanodepool -n kafka
kubectl get pods,pvc,svc -n kafka -o wide
kubectl describe kafka lab-kafka -n kafka
```

Kafka и KafkaNodePool должны быть Ready, broker Pod — Running/Ready, PVC — Bound.
Bootstrap Service доступен внутри кластера по адресу
`lab-kafka-kafka-bootstrap.kafka.svc.cluster.local:9092`.

Фактическая проверка (24.12.2026):
- Kafka `lab-kafka`: `Ready=True`, версия 4.3.2, metadata version `4.3-IV0`;
- KafkaNodePool `dual-role`: 1 replica, роли controller и broker, node ID 0;
- broker Pod `lab-kafka-dual-role-0`: `1/1 Running`;
- Entity Operator: `2/2 Running`;
- PVC `data-0-lab-kafka-dual-role-0`: `Bound`, 5 GiB;
- bootstrap Service: `lab-kafka-kafka-bootstrap`, порт 9092.

## 3. Topics и DLQ

Вариант 3:
- topic: `maintenance.events`;
- event type: `maintenance.alert.created`;
- Kafka key: `equipment_id` (в API проекта — `alert_code`);
- partitions: 3;
- DLQ: `maintenance.events-dlq`.

Создать ресурсы:

```bash
kubectl apply -f k8s/lab7/kafka-topics.yaml
kubectl wait kafkatopic/maintenance.events -n kafka --for=condition=Ready --timeout=120s
kubectl wait kafkatopic/maintenance.events-dlq -n kafka --for=condition=Ready --timeout=120s
kubectl get kafkatopic -n kafka
```

Фактический результат:

| Topic | Partitions | Replication factor | Ready |
|---|---:|---:|---|
| `maintenance.events` | 3 | 1 | True |
| `maintenance.events-dlq` | 1 | 1 | True |

## 4. Проверка Console Producer / Consumer

Для проверки использован образ брокера:

```text
quay.io/strimzi/kafka:1.4.0-kafka-4.3.2
```

Получение имени образа на VM (Fish):

```fish
set KAFKA_IMAGE (kubectl get pod lab-kafka-dual-role-0 -n kafka -o jsonpath='{.spec.containers[?(@.name=="kafka")].image}')
echo $KAFKA_IMAGE
```

Producer запущен как временный Pod:

```bash
kubectl run kafka-producer -n kafka -it --rm=true --restart=Never --image=$KAFKA_IMAGE -- bin/kafka-console-producer.sh --bootstrap-server lab-kafka-kafka-bootstrap:9092 --topic maintenance.events --property parse.key=true --property key.separator=:
```

В Producer переданы следующие записи:

```text
EQ-001:{"test":"hello","id":"msg-1"}
EQ-002:{"test":"hello","id":"msg-2"}
EQ-001:{"test":"same-key","id":"msg-3"}
```

Consumer запущен с чтением с начала топика и ограничением в три сообщения:

```bash
kubectl run kafka-consumer -n kafka -it --rm=true --restart=Never --image=$KAFKA_IMAGE -- bin/kafka-console-consumer.sh --bootstrap-server lab-kafka-kafka-bootstrap:9092 --topic maintenance.events --from-beginning --property print.key=true --property key.separator=: --max-messages 3
```

Полученный фактический вывод:

```text
EQ-002:{"test":"hello","id":"msg-2"}
EQ-001:{"test":"hello","id":"msg-1"}
EQ-001:{"test":"same-key","id":"msg-3"}
Processed a total of 3 messages
```

**Вывод:** Producer успешно записал сообщения в Kafka, Consumer прочитал все три.
Два сообщения с ключом `EQ-001` прочитаны в порядке отправки (`msg-1`, затем
`msg-3`). Сообщение с ключом `EQ-002` выведено раньше них, что допустимо:
Kafka гарантирует порядок внутри одной партиции, но не глобальный порядок между
разными партициями. Одинаковый ключ направляет записи в одну партицию.

CLI предупредил, что параметр `--property` устаревает; это предупреждение не
помешало выполнению проверки. Consumer завершился с результатом
`Processed a total of 3 messages`.

## 5. Контракт события и FastAPI Producer

Producer реализован в `alert_service/backend/kafka_producer.py`, контракт события —
в `alert_service/backend/events.py`. Для отправки используется `aiokafka` 0.15.x.
В FastAPI Producer создаётся один раз в `lifespan`, запускается при старте приложения
и закрывается при завершении. На каждый HTTP-запрос новый Kafka client не создаётся.

### Контракт варианта 3

`maintenance.alert.created`, версия 1:

```json
{
  "event_id": "uuid",
  "event_type": "maintenance.alert.created",
  "event_version": 1,
  "occurred_at": "2026-12-24T15:00:00Z",
  "aggregate_id": "press-07",
  "correlation_id": "lab7-producer-001",
  "payload": {
    "alert_id": "alert-uuid",
    "equipment_id": "press-07",
    "description": "TEMP_HIGH",
    "severity": "critical",
    "status": "open"
  }
}
```

В текущем API идентификатор оборудования хранится в поле `alert_code`; в событии
он публикуется как `equipment_id` и `aggregate_id`. Kafka key — UTF-8 bytes
от `aggregate_id`. Событие формируется только после успешной валидации и commit
транзакции создания оповещения в PostgreSQL.

Producer использует `acks=all`, `enable_idempotence=True`, сериализацию JSON
в UTF-8 и Kafka headers `event_id`, `event_type`, `correlation_id`.
После подтверждённой отправки в лог записываются topic, partition, offset,
event ID и correlation ID. Event ID и correlation ID не используются как labels метрик.

Если Producer не может опубликовать обязательное событие, API возвращает HTTP 503.
В ответе указываются `alert_id` и `event_id`, поскольку бизнес-запись к этому моменту
уже сохранена. Это намеренно демонстрирует риск двойной записи: PostgreSQL commit
может пройти, а Kafka publish — завершиться ошибкой. Повторный POST может получить
409 из-за существующего открытого оповещения. Transactional Outbox, где событие
сохраняется в той же транзакции PostgreSQL, снижает этот риск; для основной части
ЛР достаточно объяснить проблему и механизм Outbox.

При локальном запуске/pytest без `KAFKA_BOOTSTRAP_SERVERS` Producer отключён,
чтобы unit-тесты не требовали работающего брокера. В Kubernetes задан
`KAFKA_REQUIRED=true`: отсутствие Producer или ошибка публикации приводят к HTTP 503.

### Сборка и публикация backend image

На Linux Mint (хост), из корня репозитория:

```bash
docker build \
  -f alert_service/backend/Dockerfile \
  -t 9z9z9z9z/maintenance-alert-backend:1.1.2 \
  .

docker push 9z9z9z9z/maintenance-alert-backend:1.1.2
```

В образ включаются корневой `requirements.txt`, `main.py`, `events.py` и
`kafka_producer.py`.

### Конфигурация и rollout

В `k8s/03-backend.yaml` установлены:
- image `maintenance-alert-backend:1.1.2`;
- `KAFKA_BOOTSTRAP_SERVERS=lab-kafka-kafka-bootstrap.kafka.svc.cluster.local:9092`;
- `KAFKA_TOPIC=maintenance.events`;
- `KAFKA_REQUIRED=true`;
- Pod annotation `observability.example/enabled: "true"` для сбора логов Alloy.

После публикации образа, на Ubuntu Server VM:

```bash
kubectl apply -f k8s/03-backend.yaml
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide
kubectl get deployment backend -n msa-v3-drlivsie \
  -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
```

### Smoke test Producer

На Ubuntu Server VM в первом терминале:

```bash
kubectl port-forward -n msa-v3-drlivsie svc/backend 18080:8000
```

Во втором терминале VM отправить уникальное тестовое оповещение:

```bash
curl -i \
  -H 'X-Request-ID: lab7-producer-001' \
  -H 'Content-Type: application/json' \
  -d '{"alert_code":"lab7-equipment-001","description":"TEMP_HIGH","severity":"critical"}' \
  http://127.0.0.1:18080/alerts
```

При успехе ожидается HTTP 201, ответ с созданным alert и заголовки
`X-Request-ID`, `X-Event-ID`. Следует проверить, что в логах backend есть
`kafka_event_published` с тем же correlation ID и что событие присутствует
в `maintenance.events`. Если запрос вернул 503, сначала проверить backend logs,
не отправлять повторно такой же POST без проверки записи в PostgreSQL и Kafka.

Тестовый `alert_code` должен быть уникальным. Для повторного прогона изменить
`lab7-equipment-001` на новое значение.

**Фактический результат smoke test (24.12.2026):**

- HTTP: `201 Created`;
- `X-Request-ID`: `lab7-producer-smoke-01`;
- `X-Event-ID`: `18e247c4-a37c-4976-87cf-5573f2d0c81f`;
- alert ID: `ee411d80-a3ef-4ee2-a8b6-98fb82a2f56e`;
- alert code / Kafka key: `lab7-smoke-1798126757`;
- Consumer прочитал сообщение из `maintenance.events`, partition 2, offset 2;
- JSON event содержит тот же event ID, aggregate ID и correlation ID, что и HTTP-запрос;
- Consumer: `Processed a total of 1 messages`.

**Вывод:** API создал запись оповещения и опубликовал соответствующее событие;
совпадение `X-Event-ID` с `event_id` в Kafka доказывает, что был прочитан тот же event.
Kafka key равен `aggregate_id`, а `correlation_id` сохраняет HTTP request ID.

После smoke test для Backend был включён уровень INFO. При контрольной проверке
24.12.2026 HTTP 201 и X-Event-ID подтверждали публикацию, а Worker обработал тот же
`event_id` и `correlation_id`. При этом `kafka_event_published` отсутствовал в stdout:
одного уровня INFO недостаточно без StreamHandler для прикладного logger.
В версии backend `1.1.2` для `maintenance-alert-backend` добавлен StreamHandler
с форматированием сообщения и отключено распространение в root logger, чтобы
сообщения дочернего `maintenance-alert-backend.kafka` попадали в `kubectl logs`
без дублирования. Это исправление требуется проверить после rollout.
Предупреждения Kafka CLI о deprecated consumer options не повлияли на результат.

## 6. Consumer Worker: manual commit, PostgreSQL idempotency и DLQ

Worker реализован отдельно от FastAPI:
- код: `alert_service/worker/consumer.py`;
- Dockerfile: `alert_service/worker/Dockerfile`;
- Deployment и metrics Service: `k8s/lab7/kafka-worker.yaml`;
- ServiceMonitor: `k8s/lab7/kafka-worker-monitor.yaml`.

Используется consumer group `maintenance-event-workers`, topic
`maintenance.events`, DLQ `maintenance.events-dlq`. Для каждой записи Worker:
1. проверяет JSON envelope, event version, обязательные поля payload и совпадение
   Kafka key с `aggregate_id`;
2. в одной транзакции PostgreSQL вставляет `event_id` в
   `processed_kafka_events` (PRIMARY KEY) и выполняет учебный side effect в
   `alert_dispatch_log`;
3. после commit транзакции PostgreSQL фиксирует только offset обработанной записи;
4. повторный `event_id` классифицирует как `duplicate` и также фиксирует offset;
5. невалидный envelope отправляет в DLQ с source topic, partition, offset,
   причиной ошибки и исходным значением (текст и base64); offset исходного сообщения
   фиксируется только после подтверждения публикации в DLQ.

Для ручного commit используется явный offset `message.offset + 1` только для
текущей TopicPartition. Не вызывается commit всех fetched offsets: сообщения,
полученные fetch batch, но ещё не обработанные, не должны быть подтверждены.

Ошибка PostgreSQL, DLQ broker или commit offset не приводит к подтверждению
исходного сообщения. Исключение завершает процесс Worker; после перезапуска
сообщение может быть доставлено повторно. Это модель at-least-once, а не end-to-end
exactly-once.

Таблицы создаются Worker через `CREATE TABLE IF NOT EXISTS` в существующей БД
`alerts`:
- `processed_kafka_events`: event ID, event type, aggregate ID, correlation ID, timestamp;
- `alert_dispatch_log`: один учебный dispatch side effect на alert ID.

### Сборка и тестирование

После обновления ветки на Linux Mint (хост):

```bash
git pull --ff-only origin lab7-v2
python -m pip install -r requirements.txt
python -m pytest -q alert_service/tests

docker build \
  -f alert_service/backend/Dockerfile \
  -t 9z9z9z9z/maintenance-alert-backend:1.1.2 \
  .
docker push 9z9z9z9z/maintenance-alert-backend:1.1.2

docker build \
  -f alert_service/worker/Dockerfile \
  -t 9z9z9z9z/maintenance-alert-worker:1.0.0 \
  .
docker push 9z9z9z9z/maintenance-alert-worker:1.0.0
```

В backend `1.1.2` дополнительно включён уровень логирования INFO для сообщений
жизненного цикла Producer и подтверждённой публикации. Worker использует корневой
`requirements.txt`, в котором есть `aiokafka`, `asyncpg` и `prometheus-client`.

### Развертывание Worker и ServiceMonitor

На Ubuntu Server VM:

```bash
git pull --ff-only origin lab7-v2
kubectl apply -f k8s/03-backend.yaml
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s

kubectl apply -f k8s/lab7/kafka-worker.yaml
kubectl rollout status deployment/kafka-event-worker -n msa-v3-drlivsie --timeout=240s

kubectl apply -f k8s/lab7/kafka-worker-monitor.yaml
kubectl get pods,svc -n msa-v3-drlivsie -l app.kubernetes.io/name=kafka-event-worker
kubectl get servicemonitor kafka-event-worker -n msa-v3-drlivsie
```

Ожидается одна реплика Worker `1/1 Running`, Service `kafka-event-worker`
на порту 8001 и ServiceMonitor с именем `kafka-event-worker`.

Проверить логи:

```bash
kubectl logs -n msa-v3-drlivsie deployment/backend --tail=80
kubectl logs -n msa-v3-drlivsie deployment/kafka-event-worker --tail=80
```

Ожидаемые JSON log messages Worker: `worker_started`,
`kafka_event_processed`, `kafka_event_sent_to_dlq`. В полях события находятся
event ID, event type, aggregate ID, correlation ID, topic, partition и offset.
Сами ID не являются labels метрик.

Проверить таблицы в PostgreSQL:

```bash
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c \
  "SELECT event_id, event_type, aggregate_id, correlation_id, processed_at FROM processed_kafka_events ORDER BY processed_at DESC LIMIT 10;"

kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c \
  "SELECT alert_id, event_id, equipment_id, severity, status, correlation_id FROM alert_dispatch_log ORDER BY dispatched_at DESC LIMIT 10;"
```

Ранее отправленные вручную тестовые сообщения вида `{"test":"hello"...}`
не соответствуют event envelope. При новом group ID Worker читает topic с начала
и должен отправить их в `maintenance.events-dlq`, сохранив source coordinates
и исходный payload. Валидное событие `lab7-producer-smoke-01` должно появиться
в `processed_kafka_events` и `alert_dispatch_log`.

Проверить DLQ можно отдельным временным Console Consumer:

```bash
kubectl run kafka-dlq-check -n kafka -it --rm=true --restart=Never \
  --image=quay.io/strimzi/kafka:1.4.0-kafka-4.3.2 -- \
  bin/kafka-console-consumer.sh \
  --bootstrap-server lab-kafka-kafka-bootstrap:9092 \
  --topic maintenance.events-dlq --from-beginning --max-messages 3
```

Количество сообщений в DLQ может быть больше трёх при повторных запусках Worker
или повторной отправке invalid records; фиксируй фактический вывод. Не очищай топик
до сохранения доказательств.

### Метрики Worker

На Ubuntu Server VM открыть временный port-forward:

```bash
kubectl port-forward -n msa-v3-drlivsie svc/kafka-event-worker 18001:8001
```

В другом терминале VM:

```bash
curl -fsS http://127.0.0.1:18001/metrics | grep -E '^kafka_(events_processed_total|event_processing_seconds)'
```

Ожидаются Counter `kafka_events_processed_total` с результатами
`processed`, `duplicate`, `dlq` и Histogram `kafka_event_processing_seconds`.
Prometheus Target для сервиса `kafka-event-worker` должен иметь статус UP.

---

### Контрольная проверка Backend → Kafka → Worker (24.12.2026)

Тестовый POST с `X-Request-ID: lab7-backend-log-check-02` вернул HTTP 201,
`X-Event-ID: d16590a4-7832-4d36-8ae2-6d1c8a30e81f`.
Worker записал событие из `maintenance.events`, partition 0, offset 49, со значениями
`event_id=d16590a4-7832-4d36-8ae2-6d1c8a30e81f` и
`correlation_id=lab7-backend-log-check-02`. В PostgreSQL событие зарегистрировано.
Это подтверждает публикацию и обработку, несмотря на отсутствие producer log в stdout
версии 1.1.1. Для исправления создана версия backend `1.1.2`; после rollout нужно
проверить наличие `kafka_event_published` в `kubectl logs` и Loki.

Фактическая проверка Prometheus после восстановления backlog:
- ServiceMonitor `kafka-event-worker` существует;
- endpoints: `10.42.0.13:8001`, `10.42.0.14:8001`;
- `up{namespace="msa-v3-drlivsie",service="kafka-event-worker"}` = 1 для обеих реплик;
- `sum by (result) (kafka_events_processed_total)` = 60 для `result="processed"`;
- `sum(kafka_event_processing_seconds_count)` = 60.

Фактический backlog recovery:
- до запуска Worker в Kafka ожидали 60 сообщений;
- после запуска 2 реплик offsets достигли конца всех трёх партиций: 48, 14 и 6;
- lag по всем партициям = 0;
- PostgreSQL: `processed_kafka_events` = 64 и `alert_dispatch_log` = 64 (4 исходные + 60 новых).

Далее — проверка исправления producer logging версии `1.1.2` и финальная проверка
метрик/логов в Grafana/Loki. Фактические результаты добавлять после выполнения; не
подменять их заранее подготовленными примерами.
