# Лабораторная работа № 5 — gRPC, REST facade и API Gateway

Ветка lab5-v2 создаётся от lab4-v2. Предыдущие манифесты, frontend/backend и PostgreSQL
остаются в репозитории и не заменяются.

## 0. Получение ветки lab5-v2

На Linux Mint и отдельно внутри Ubuntu VM перейти в корень соответствующей локальной копии
репозитория и выполнить:

~~~bash
git fetch origin
git switch lab5-v2 || git switch --track -c lab5-v2 origin/lab5-v2
git pull --ff-only origin lab5-v2
git branch --show-current
git status --short
~~~

Последняя команда выбора ветки должна показать lab5-v2. Не удалять и не добавлять в Git
локальные сертификаты, .env, kubeconfig или другие секреты.

Ветка: lab5-v2.  
Вариант: 3 — оповещения об обслуживании оборудования.  
Сущность: Notice (существующая таблица PostgreSQL alerts).  
RPC чтения: GetNotice. RPC изменения состояния: AcknowledgeNotice.  
Deadline каждого RPC: 300 ms. Rate limit API Gateway: 10 запросов/с на IP.

ЛР № 5 расширяет развёртывание из ЛР № 4. Существующие PostgreSQL, frontend,
backend, proxy, namespace msa-v3-drlivsie и API /api/alerts сохраняются.
Новая схема использует ту же PostgreSQL и не создаёт отдельную БД.

## 1. Архитектура и адреса

```text
Клиент
  -> HTTPS https://alerts.lab.local/api/v1/...
  -> Traefik Ingress (TLS termination)
  -> Service lab5-gateway
  -> Nginx API Gateway
       -> Service rest-facade:8000 (HTTP/JSON)
            -> gRPC client, deadline=300 ms
            -> Service domain-grpc:50051 (gRPC/HTTP2)
                 -> PostgreSQL Service db:5432
                 -> существующая БД alerts / таблица alerts
```

Traefik завершает внешний TLS на Ingress с TLS Secret. Внутренний трафик namespace
между Traefik, Nginx, REST facade и gRPC service остаётся HTTP/gRPC plaintext
в учебном кластере. Nginx выполняет version routing, correlation ID, rate limiting
и upstream timeout. Предыдущий Ingress для UI и /api/alerts остаётся доступен.
Readiness REST facade проверяет локальный HTTP-процесс, а не доступность gRPC:
так facade остаётся routable во время отказа domain-grpc и может вернуть HTTP 503
после получения gRPC UNAVAILABLE.

REST routes:
- GET /api/v1/notices/{notice_id}
- POST /api/v1/notices/{notice_id}/acknowledge

Пример чтения: GET /api/v1/notices/alert-001.  
Пример изменения: POST /api/v1/notices/alert-001/acknowledge.

## 2. Предварительные проверки VM и Lab 4

Запустить сохранённую VM. Команды выполнять в Ubuntu Server VM:

```bash
hostnamectl
kubectl get nodes -o wide
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl get svc db backend proxy frontend -n msa-v3-drlivsie
kubectl get pvc -n msa-v3-drlivsie
kubectl get secret db-secret -n msa-v3-drlivsie
```

Убедиться, что namespace существует, PostgreSQL Pod db-0 Ready, PVC data-db-0 Bound,
а Secret db-secret существует. Пароль не выводить. Если после восстановления snapshot
VM IP изменился, узнать текущий адрес:

```bash
hostname -I
```

На Linux Mint проверить/обновить запись /etc/hosts:

```text
<актуальный-IP-VM> alerts.lab.local
```

Не переустанавливать k3s и не удалять namespace/PVC.

## 3. Генерация protobuf Python-кода

Работать из корня репозитория в ветке lab5-v2. Код контракта находится в proto/domain.proto.

Для локальной проверки генерации (Linux Mint):

```bash
python3 -m venv /tmp/lab5-proto-venv
source /tmp/lab5-proto-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install "grpcio>=1.70,<2" "grpcio-tools>=1.70,<2"
mkdir -p /tmp/lab5-generated
python -m grpc_tools.protoc \
  -I ./proto \
  --python_out=/tmp/lab5-generated \
  --grpc_python_out=/tmp/lab5-generated \
  ./proto/domain.proto
PYTHONPATH=/tmp/lab5-generated python -c "import domain_pb2, domain_pb2_grpc; print(domain_pb2.DESCRIPTOR.services_by_name.keys())"
```

В результате должен отображаться сервис NoticeService. Сгенерированные файлы не редактировать вручную.
Dockerfiles также генерируют Python modules во время сборки.

## 4. Создание Docker Hub repositories, сборка и публикация

В Docker Hub создать два публичных repository:
- 9z9z9z9z/maintenance-alert-grpc
- 9z9z9z9z/maintenance-alert-facade

На Linux Mint из корня репозитория выполнить:

```bash
docker login -u 9z9z9z9z

docker build \
  -f grpc_service/Dockerfile \
  -t 9z9z9z9z/maintenance-alert-grpc:1.0.0 \
  .

docker build \
  -f rest_facade/Dockerfile \
  -t 9z9z9z9z/maintenance-alert-facade:1.0.1 \
  .

docker push 9z9z9z9z/maintenance-alert-grpc:1.0.0
docker push 9z9z9z9z/maintenance-alert-facade:1.0.1
```

Контекст сборки намеренно является корнем репозитория: оба Dockerfile копируют proto/domain.proto
и генерируют stubs внутри image. Убедиться, что repositories публичные и tags опубликованы:

```bash
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-grpc:1.0.0
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-facade:1.0.1
```

Пароль и access token Docker Hub не помещать в Git или отчёт.

## 5. TLS Secret для Ingress

Сертификат нужен для HTTPS host alerts.lab.local. Команда выполняется в Ubuntu VM
(или на рабочей станции с kubectl, имеющей доступ к этому кластеру):

```bash
umask 077
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout /tmp/alerts-lab-local.key \
  -out /tmp/alerts-lab-local.crt \
  -subj "/CN=alerts.lab.local" \
  -addext "subjectAltName=DNS:alerts.lab.local"

kubectl create secret tls alerts-lab-local-tls \
  --namespace=msa-v3-drlivsie \
  --cert=/tmp/alerts-lab-local.crt \
  --key=/tmp/alerts-lab-local.key \
  --dry-run=client -o yaml | kubectl apply -f -

rm -f /tmp/alerts-lab-local.key /tmp/alerts-lab-local.crt
kubectl get secret alerts-lab-local-tls -n msa-v3-drlivsie
```

Это self-signed учебный сертификат, поэтому для проверки curl используется ключ -k.
Приватный ключ не добавлять в Git. TLS Secret хранится только в Kubernetes namespace.

## 6. Применение Kubernetes ресурсов

Из корня репозитория (в VM либо на рабочей станции с настроенным kubeconfig):

```bash
kubectl apply -f k8s/lab5/

kubectl rollout status deployment/domain-grpc \
  -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/rest-facade \
  -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/lab5-gateway \
  -n msa-v3-drlivsie --timeout=180s

kubectl get pods,services,endpointslices,ingress \
  -n msa-v3-drlivsie -o wide
```

Проверить адреса Service:

```bash
kubectl get svc domain-grpc rest-facade lab5-gateway \
  -n msa-v3-drlivsie -o wide
kubectl get endpointslices -n msa-v3-drlivsie
```

Ожидаются 2 Ready Pod domain-grpc, 1 Ready Pod rest-facade и 1 Ready Pod lab5-gateway.
В gRPC Deployment используются существующие ConfigMap app-config и Secret db-secret:
новая БД не создаётся.

**Проверка DNS-адреса CoreDNS для Nginx Gateway.** В текущей конфигурации задан resolver
10.43.0.10 (стандартный Service IP kube-dns в k3s с service CIDR по умолчанию).
Перед применением проверь фактический адрес:

~~~bash
kubectl get service kube-dns -n kube-system -o wide
~~~

Если ClusterIP отличается от 10.43.0.10, замени директиву resolver в
`k8s/lab5/gateway-config.yaml` на фактический ClusterIP до применения манифестов.
Nginx использует отложенное DNS-разрешение upstream, поэтому запуск Gateway не зависит
от того, успел ли REST facade уже зарегистрироваться в DNS.

## 7. Прямой gRPC вызов и reflection

Reflection позволяет grpcurl получить список сервисов и описание контракта:

```bash
kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never \
  --image=fullstorydev/grpcurl:v1.9.3 -- \
  -plaintext domain-grpc:50051 list

kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never \
  --image=fullstorydev/grpcurl:v1.9.3 -- \
  -plaintext domain-grpc:50051 describe alerts.v1.NoticeService
```

Выполнить unary RPC чтения:

```bash
kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never \
  --image=fullstorydev/grpcurl:v1.9.3 -- \
  -plaintext -H 'x-request-id: lab5-direct-01' \
  -d '{"id":"alert-001"}' \
  domain-grpc:50051 alerts.v1.NoticeService/GetNotice
```

В ответе ожидаются поля id, alert_code, description, severity, status и instance.
Поле instance содержит имя Pod gRPC-сервиса.

## 8. Сквозной HTTPS/REST вызов

Проверить текущий IP VM и наличие записи hosts. На Linux Mint:

```bash
curl -k -i -H 'X-Request-ID: lab5-http-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

Ожидается HTTP 200 и JSON с полем instance. Также можно обратиться без заданного X-Request-ID:
Gateway создаст его самостоятельно и вернёт в response header X-Request-ID.

Для операции изменения состояния получить ID существующей открытой записи из PostgreSQL:

```bash
kubectl exec -n msa-v3-drlivsie db-0 -- \
  psql -U alerts -d alerts -Atc \
  "SELECT id FROM alerts WHERE status = 'open' ORDER BY created_at DESC LIMIT 1;"
```

Подставить выведенный ID вместо <notice-id> и выполнить POST один раз:

```bash
curl -k -i -X POST \
  -H 'X-Request-ID: lab5-ack-01' \
  https://alerts.lab.local/api/v1/notices/<notice-id>/acknowledge
```

Операция должна изменить status в существующей таблице alerts на acknowledged.
Повторный POST для уже acknowledged записи возвращает HTTP 409 (FAILED_PRECONDITION).
Автоматический retry для AcknowledgeNotice не настроен.

## 9. Проверка correlation ID в трёх компонентах

Отправить запрос с заданным ID:

```bash
curl -k -i \
  -H 'X-Request-ID: lab5-correlation-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

В Ubuntu VM найти этот же ID в логах Gateway, REST facade и gRPC:

```bash
kubectl logs deployment/lab5-gateway -n msa-v3-drlivsie --tail=100
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie \
  --all-containers=true --prefix=true --tail=100
```

Во всех трёх компонентах должен присутствовать lab5-correlation-01.
В логах фасада и gRPC сервера также фиксируются rpc_method, grpc_code и elapsed_ms;
gRPC сервер указывает instance (имя своего Pod).

## 10. Эксперимент 1 — Deadline

Вариант 3 задаёт deadline 300 ms. Временно включить задержку на gRPC сервере 1000 ms:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=1000
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
```

Выполнить запрос:

```bash
curl -k -i -H 'X-Request-ID: lab5-deadline-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

Ожидается HTTP 504, в теле gRPC code DEADLINE_EXCEEDED. В логах фасада и gRPC
проверить request ID, rpc_method и elapsed_ms.

Сбросить задержку и дождаться rollout:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
```

Ожидается восстановление HTTP 200.

## 11. Эксперимент 2 — Временная недоступность и ограниченный retry

### 11.1. Доказательство retry только для безопасного GetNotice

Сначала оставить одну gRPC реплику для однозначного подсчёта запросов:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=1
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_FAIL_GET_ATTEMPTS=1
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
```

TEST_FAIL_GET_ATTEMPTS=1 заставляет единственный Pod один раз вернуть UNAVAILABLE только
для GetNotice. REST facade явно выполняет не более 3 попыток всего (первоначальная + не более
двух повторов), повторяет только UNAVAILABLE и соблюдает единый deadline 300 ms.
AcknowledgeNotice не повторяется. Канальная Service Config для retry не используется.

Отправить один HTTP GET:

```bash
curl -k -i -H 'X-Request-ID: lab5-retry-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

При успешном retry ответ должен быть HTTP 200. В логах одного gRPC Pod найти записи
с одним request_id=lab5-retry-01: сначала grpc_code=UNAVAILABLE, затем grpc_code=OK.
Это показывает первоначальную попытку и повтор безопасного чтения.

Сбросить fault injection и вернуть 2 реплики:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_FAIL_GET_ATTEMPTS=0
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
```

### 11.2. Полная временная недоступность gRPC Deployment

Уменьшить число gRPC Pod до нуля:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get deployment,pods,services,endpointslices -n msa-v3-drlivsie
kubectl get endpointslices -n msa-v3-drlivsie \
  -l kubernetes.io/service-name=domain-grpc
```

Повторить безопасный GET; ожидать HTTP 503 / gRPC UNAVAILABLE после исчерпания
ограниченного retry и общего deadline:

```bash
curl -k -i -H 'X-Request-ID: lab5-unavailable-get-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

Вызвать state-changing RPC при недоступном сервисе:

```bash
curl -k -i -X POST \
  -H 'X-Request-ID: lab5-unavailable-ack-01' \
  https://alerts.lab.local/api/v1/notices/<notice-id>/acknowledge
```

Ожидается HTTP 503. В коде и Service Config нет retry policy для AcknowledgeNotice:
он вызывается один раз, поскольку изменяющая состояние операция не должна автоматически повторяться.

Восстановить gRPC Deployment:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl get pods,services,endpointslices -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
```

Ожидается HTTP 200 после восстановления.

## 12. Эксперимент 3 — Rate limiting

Вариант 3 задаёт лимит 10 запросов/с на IP, burst=4, nodelay. Выполнить параллельную
нагрузку с Linux Mint:

```bash
seq 1 40 | xargs -P20 -I{} sh -c \
  'curl -k -s -o /dev/null -w "%{http_code}\n" \
  -H "X-Request-ID: lab5-rate-{}" \
  https://alerts.lab.local/api/v1/notices/alert-001' \
  | sort | uniq -c
```

Ожидается смесь успешных HTTP-кодов (обычно 200) и HTTP 429 Too Many Requests.
Точное число 429 не фиксировано: оно зависит от скорости, burst, планировщика и времени ответов.
Сохранить статистику кодов. Запросы к существующим Lab4 UI и /api/alerts не должны
попадать под rate limit Lab5 /api/v1/.

## 13. Диагностика типичных ошибок

Минимальная диагностика:

```bash
kubectl get pods,svc,endpointslices -n msa-v3-drlivsie
kubectl describe pod -n msa-v3-drlivsie <pod-name>
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie \
  --all-containers=true --prefix=true --tail=100
kubectl exec -n msa-v3-drlivsie deployment/rest-facade -- \
  getent hosts domain-grpc
kubectl logs deployment/lab5-gateway -n msa-v3-drlivsie --tail=100
kubectl get events -n msa-v3-drlivsie --sort-by=.lastTimestamp
```

| Симптом | Проверка |
|---|---|
| UNIMPLEMENTED | grpcurl list/describe; проверить полное имя alerts.v1.NoticeService и generated stubs |
| UNAVAILABLE | get pods/services/EndpointSlices; проверить Ready endpoints и порт 50051 |
| DEADLINE_EXCEEDED | сопоставить GRPC_DEADLINE, TEST_DELAY_MS и elapsed_ms |
| HTTP 502 | логи REST facade и Nginx; проверить upstream rest-facade |
| HTTP 504 | проверить deadline 300 ms и proxy_read_timeout |
| Нет HTTP 429 | nginx -T; проверить location /api/v1/ и параллельный тест |
| Изменение повторилось | проверить, что retry policy есть только для GetNotice |

Пример ошибки для отчёта: [симптом → причина → команды проверки → исправление → повторная проверка.]

## 14. Выводы и команды для отчёта

Собрать фактическое состояние:

```bash
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get all -n msa-v3-drlivsie
kubectl get deployments,services,endpointslices,ingress -n msa-v3-drlivsie
kubectl get configmap,secret -n msa-v3-drlivsie
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie \
  --all-containers=true --prefix=true --tail=100
```

Не выводить и не прикладывать содержимое Secret, kubeconfig, пароли, access tokens или TLS private key.

## 15. Остановка и очистка

Для временной остановки Lab5 компонентов, сохранив Lab4 и PostgreSQL:

```bash
kubectl scale deployment/lab5-gateway deployment/rest-facade deployment/domain-grpc \
  -n msa-v3-drlivsie --replicas=0
kubectl get pods,services,endpointslices,pvc -n msa-v3-drlivsie
```

Для повторного запуска:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl scale deployment/rest-facade deployment/lab5-gateway \
  -n msa-v3-drlivsie --replicas=1
kubectl rollout status deployment/rest-facade -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/lab5-gateway -n msa-v3-drlivsie --timeout=180s
```

Удалять только Lab5 ресурсы (после сохранения результатов):

```bash
kubectl delete -f k8s/lab5/
kubectl delete secret alerts-lab-local-tls -n msa-v3-drlivsie
```

Не удалять namespace msa-v3-drlivsie, Secret db-secret, PVC data-db-0, PostgreSQL,
Deployment/Service ЛР № 4 или сам кластер k3s. Удаление TLS Secret выполняйте только
если Ingress Lab5 уже удалён и сертификат больше не нужен.
