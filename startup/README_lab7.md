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

Далее — консольная проверка, контракт event, интеграция FastAPI producer,
consumer idempotency/DLQ, масштабирование partitions/consumers, consumer lag
и подключение метрик/логов к стеку ЛР6. Фактические результаты добавлять в отчёт
после выполнения экспериментов; не подменять их заранее подготовленными примерами.
