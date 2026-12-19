# Отчёт по лабораторной работе № 5

## Тема и цель

**Тема:** разработка gRPC-взаимодействия, API Gateway и механизмы надёжности.

**Цель:** реализовать типизированное межсервисное взаимодействие и экспериментально проверить, как deadline, ограниченный retry и правила API Gateway влияют на поведение распределённой системы.

**Вариант 3 — оповещения об обслуживании** (продолжение проекта ЛР №3/№4):

| Параметр | Значение |
|---|---|
| Безопасный RPC (чтение, допускает retry) | `GetNotice` |
| RPC изменения состояния (без retry) | `AcknowledgeNotice` |
| Deadline | 300 мс |
| Gateway rate limit | 10 r/s |
| Namespace | `msa-v3-9z9z9z9z` |
| Общий label | `app.kubernetes.io/part-of: alert-service` |

## Среда выполнения

| Параметр | Значение |
|---|---|
| ОС / архитектура | Linux Mint 22.3, x86_64 (kernel 7.0.0-43-generic) |
| vCPU / RAM | 12 / 15 Gi |
| Нода | `firejet-firebat-computer` (192.168.95.101) |
| k3s / Kubernetes | v1.37.2+k3s1 (containerd 2.3.7-k3s1) |
| grpcio / protobuf | 1.86.1 / 7.37.1 |
| Реестр образов | `docker.io/9z9z9z9z` (локальная сборка + импорт в containerd) |

## Итоговая архитектура

```
Клиент ──HTTPS/JSON──► Nginx proxy (API Gateway: TLS, /api/v1, rate limit 10 r/s,
                        X-Request-ID, proxy timeouts 1s/2s)
                          │ HTTP/JSON
                          ▼
                    rest-facade (FastAPI: deadline 300 мс, retry чтения,
                        metadata x-request-id, маппинг gRPC→HTTP)
                          │ gRPC/HTTP2
                          ▼
                    notice-grpc (NoticeService: GetNotice, AcknowledgeNotice,
                        health checking, reflection, TEST_DELAY_MS)
                          │ SQL/TCP
                          ▼
                    PostgreSQL (общая таблица alerts, StatefulSet + PVC)
```

Граница ответственности:

| Участок | Протокол | Ответственность |
|---|---|---|
| Клиент → Nginx | HTTPS/JSON | TLS, публичный маршрут, rate limit |
| Nginx → REST-фасад | HTTP/JSON | версионирование маршрута, request ID, тайм-ауты upstream |
| REST-фасад → gRPC-сервис | gRPC/HTTP2 | deadline, metadata, статус-коды, retry чтения |
| gRPC-сервис → PostgreSQL | SQL/TCP | предметная операция и транзакция |

## Структура проекта (новые компоненты)

```
proto/notice.proto                    # контракт Protocol Buffers
alert_service/
├── grpc_service/
│   ├── server.py                     # gRPC-сервер: unary RPC, health, reflection, TEST_DELAY_MS
│   ├── repository.py                 # SQLAlchemy-доступ к общей таблице alerts
│   ├── generated/                    # сгенерированный код (не редактируется вручную)
│   ├── requirements.txt
│   └── Dockerfile
├── rest_facade/
│   ├── main.py                       # FastAPI: /api/v1/notices, маппинг кодов, correlation ID
│   ├── grpc_client.py                # канал, deadline 0.3s, service config с retry GetNotice
│   ├── generated/                    # копия сгенерированного кода
│   ├── requirements.txt
│   └── Dockerfile
└── proxy/nginx.conf                  # compose-вариант gateway (dev, HTTP)
k8s/
├── 05-proxy-config.yaml              # gateway: HTTPS 443, limit_req 10 r/s, X-Request-ID
├── 06-proxy.yaml                     # + порт 443, монтирование Secret gateway-tls
├── 08-grpc-service.yaml              # Deployment + ClusterIP Service notice-grpc (2 реплики)
└── 09-rest-facade.yaml               # Deployment + ClusterIP Service rest-facade (2 реплики)
```

## Как запустить и развернуть сервис

### Docker Compose (локальная разработка)

```bash
cp .env.example .env            # заполнить POSTGRES_* значениями
docker compose up -d --build
# gateway слушает http://localhost:8080 (переменная APP_PORT)
curl http://localhost:8080/api/v1/notices/demo-1
```

В Compose gateway работает по HTTP (dev-режим); HTTPS-контур с rate limiting поднимается в k3s.

### k3s

Предусловие: доступ к кластеру (`kubectl`), Docker для сборки.

```bash
# 1. Сборка образов (контексты — каталоги сервисов)
docker build -t 9z9z9z9z/alert-service-grpc:1.0.0 ./alert_service/grpc_service
docker build -t 9z9z9z9z/alert-service-facade:1.0.0 ./alert_service/rest_facade
# либо публикация в реестр:
# docker push 9z9z9z9z/alert-service-grpc:1.0.0 && docker push 9z9z9z9z/alert-service-facade:1.0.0
# на односерверном k3s достаточно импорта в containerd:
docker save 9z9z9z9z/alert-service-grpc:1.0.0 | sudo k3s ctr images import -
docker save 9z9z9z9z/alert-service-facade:1.0.0 | sudo k3s ctr images import -

# 2. Namespace и секреты (db-secret — пароль PostgreSQL, в Git не хранится)
kubectl apply -f k8s/00-namespace.yaml
kubectl -n msa-v3-9z9z9z9z create secret generic db-secret \
  --from-literal=POSTGRES_PASSWORD='<пароль>'
# самоподписанный сертификат HTTPS-контура gateway:
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -subj "/CN=alerts.lab.local" -addext "subjectAltName=DNS:alerts.lab.local" \
  -keyout tls.key -out tls.crt
kubectl -n msa-v3-9z9z9z9z create secret tls gateway-tls --cert=tls.crt --key=tls.key
rm tls.key tls.crt

# 3. Деплой всех компонентов
kubectl apply -f k8s/
kubectl rollout status deployment/notice-grpc -n msa-v3-9z9z9z9z --timeout=180s
kubectl rollout status deployment/rest-facade -n msa-v3-9z9z9z9z --timeout=180s
kubectl get pods,svc,endpointslices -n msa-v3-9z9z9z9z

# 4. Доступ к HTTPS API gateway (через port-forward)
kubectl -n msa-v3-9z9z9z9z port-forward svc/proxy 8443:443 &
curl -k https://localhost:8443/api/v1/notices/demo-1
```

Фронтенд и старый REST API (`/api/alerts`) доступны через Ingress Traefik
(порт 80 ноды): достаточно записи в `/etc/hosts`
`192.168.95.101 alerts.lab.local`, после чего открыть
`http://alerts.lab.local/` в браузере.

Перегенерация кода после изменения контракта:

```bash
python -m grpc_tools.protoc -I ./proto \
  --python_out=./alert_service/grpc_service/generated \
  --grpc_python_out=./alert_service/grpc_service/generated \
  ./proto/notice.proto
cp alert_service/grpc_service/generated/*.py alert_service/rest_facade/generated/
```

## gRPC-контракт

`proto/notice.proto` (вариант 3; номера полей после публикации не меняются):

```proto
syntax = "proto3";

package notices.v1;

service NoticeService {
  rpc GetNotice(GetNoticeRequest) returns (NoticeReply);
  rpc AcknowledgeNotice(AcknowledgeNoticeRequest) returns (NoticeReply);
}

message GetNoticeRequest {
  string id = 1;
}

message AcknowledgeNoticeRequest {
  string id = 1;
  string command = 2;   // единственное допустимое значение — "acknowledge"
}

message NoticeReply {
  string id = 1;
  string alert_code = 2;
  string description = 3;
  string severity = 4;
  string status = 5;
  string instance = 6;  // имя Pod, обработавшего запрос
}
```

Код сгенерирован командой из раздела выше; сгенерированные файлы вручную не редактируются.

## gRPC-сервер

`alert_service/grpc_service/server.py`:

- unary RPC `GetNotice` — безопасное чтение; отсутствующая запись → `NOT_FOUND`;
- unary RPC `AcknowledgeNotice` — предметная команда, одна транзакция
  (`repository.acknowledge_notice`); `command != "acknowledge"` → `INVALID_ARGUMENT`,
  запись отсутствует → `NOT_FOUND`, уже подтверждена → `FAILED_PRECONDITION`;
- стандартный gRPC Health Checking (`grpc_health.v1`, статус SERVING для сервиса
  и для `""`) — используется gRPC-пробами Kubernetes;
- Server Reflection (`grpcio-reflection`) — для `grpcurl list`/`describe`;
- `TEST_DELAY_MS` — учебная искусственная задержка для эксперимента с deadline;
- в ответе возвращается `instance` = `HOSTNAME` (имя Pod);
- в лог пишутся `rpc`, `request_id` (из gRPC metadata), `grpc_code`, `elapsed_ms`, `instance`.
  Секреты и содержимое запросов в лог не пишутся.

Данные — в общей PostgreSQL (таблица `alerts`, созданная backend'ом ЛР №3);
отдельная база для gRPC не создаётся. Канал внутри учебного namespace — plaintext.

## REST-фасад и gRPC-клиент

`alert_service/rest_facade/`:

- канал: `grpc.insecure_channel(GRPC_TARGET)` с `grpc.service_config`;
- deadline каждого RPC: `timeout=GRPC_DEADLINE` (0.3 с — вариант 3);
- correlation ID: HTTP-заголовок `X-Request-ID` → gRPC metadata `x-request-id`;
- `GET /api/v1/notices/{id}` → `GetNotice`; `POST /api/v1/notices/{id}/acknowledge` → `AcknowledgeNotice`;
- health endpoints: `/health/live` и `/health/ready` (готовность gRPC-канала).

Преобразование gRPC status code → HTTP:

| gRPC status code | HTTP | Смысл |
|---|---|---|
| `OK` | 200 | успех |
| `INVALID_ARGUMENT` | 400 | ошибка входных данных (неверная `command`) |
| `NOT_FOUND` | 404 | оповещение отсутствует |
| `FAILED_PRECONDITION` | 409 | оповещение уже подтверждено |
| `DEADLINE_EXCEEDED` | 504 | исчерпан бюджет времени RPC |
| `UNAVAILABLE` | 503 | временная недоступность сервиса |
| прочие | 502 | непредвиденная ошибка upstream |

Ограниченный retry только для `GetNotice` (`grpc_client.py`):

```python
GRPC_CONFIG = {
    "methodConfig": [{
        "name": [{"service": "notices.v1.NoticeService", "method": "GetNotice"}],
        "retryPolicy": {
            "maxAttempts": 3,
            "initialBackoff": "0.05s",
            "maxBackoff": "0.2s",
            "backoffMultiplier": 2,
            "retryableStatusCodes": ["UNAVAILABLE"],
        },
    }]
}
```

`maxAttempts` включает первую попытку (итого 1 + 2 повтора). `DEADLINE_EXCEEDED`
не входит в retryableStatusCodes: медленный сервис не нагружается повторами.
Backoff (0.05→0.1 с) подобран так, чтобы все попытки укладывались в общий
deadline 0.3 с: тогда полный отказ завершается `UNAVAILABLE`, а не истечением
deadline во время backoff. `AcknowledgeNotice` в retryPolicy не включён и
выполняется ровно одной попыткой.

## Nginx как API Gateway

`k8s/05-proxy-config.yaml` (ConfigMap `proxy-config`):

- `listen 443 ssl` — сертификат из Secret `gateway-tls` (монтируется в `/etc/nginx/tls`);
- версионированный маршрут `location /api/v1/` → `rest-facade:8000` (путь обслуживает сам фасад, rewrite не нужен);
- rate limiting варианта 3: `limit_req_zone ... rate=10r/s;` + `limit_req zone=api_per_ip burst=5 nodelay; limit_req_status 429;` — только для `/api/v1/`; пути frontend и `/api/alerts` под предметный лимит не попадают;
- тайм-ауты upstream: `proxy_connect_timeout 1s; proxy_read_timeout 2s;`;
- correlation ID: `map $http_x_request_id $req_id { default $http_x_request_id; "" $request_id; }` — клиентский `X-Request-ID` принимается, иначе генерируется `$request_id`;
- `log_format gateway` включает `$req_id` для сквозной трассировки.

Конфигурация проверяется `nginx -t` (выполняется внутри контейнера образа `nginx:stable-alpine`).

## Манифесты Kubernetes

| Компонент | Ресурсы | Реплики | Манифест |
|---|---|---|---|
| notice-grpc | Deployment + Service ClusterIP :50051 | 2 | `k8s/08-grpc-service.yaml` |
| rest-facade | Deployment + Service ClusterIP :8000 | 2 | `k8s/09-rest-facade.yaml` |
| proxy (gateway) | Deployment + Service ClusterIP :80/:443 + ConfigMap | 1 | `k8s/05-proxy-config.yaml`, `k8s/06-proxy.yaml` |
| gateway TLS | Secret `gateway-tls` (самоподписанный) | — | создаётся командой (см. выше) |

Особенности:

- `notice-grpc`: env из `app-config` + `DB_PASSWORD` из `db-secret`, `TEST_DELAY_MS=0`, gRPC-пробы (`grpc: {port: 50051}` — gRPC-проба принимает только числовой порт);
- `rest-facade`: `GRPC_TARGET=notice-grpc:50051`, `GRPC_DEADLINE=0.3`, HTTP-пробы `/health/ready`, `/health/live`;
- образы с неизменяемыми тегами `1.0.0`, `imagePullPolicy: IfNotPresent` (образы импортированы в containerd ноды).

Итоговое состояние после деплоя:

```
NAME                               READY   STATUS    RESTARTS   AGE
pod/backend-6cfcdb667b-6pnns       1/1     Running   2          27m
pod/backend-6cfcdb667b-hwhls       1/1     Running   2          27m
pod/db-0                           1/1     Running   0          27m
pod/frontend-75cc7d97dd-zhrx5      1/1     Running   0          27m
pod/notice-grpc-68cd946cff-ctsld   1/1     Running   0          5m15s
pod/notice-grpc-68cd946cff-hfvrb   1/1     Running   0          5m15s
pod/proxy-58cb8dc9f-dz97f          1/1     Running   0          12m
pod/rest-facade-95df5cdc-57pm9     1/1     Running   0          4m36s
pod/rest-facade-95df5cdc-pwm9n     1/1     Running   0          4m42s

service/notice-grpc   ClusterIP   10.43.158.250   <none>   50051/TCP
service/rest-facade   ClusterIP   10.43.187.237   <none>   8000/TCP
service/proxy         ClusterIP   10.43.2.134     <none>   80/TCP,443/TCP
```

## Проверка работоспособности

### Прямой gRPC-вызов (reflection работает)

```
$ kubectl run grpcurl -n msa-v3-9z9z9z9z --rm -i --restart=Never \
    --image=fullstorydev/grpcurl -- -plaintext notice-grpc:50051 list
grpc.health.v1.Health
grpc.reflection.v1alpha.ServerReflection
notices.v1.NoticeService

$ kubectl run grpcurl -n msa-v3-9z9z9z9z --rm -i --restart=Never \
    --image=fullstorydev/grpcurl -- -plaintext notice-grpc:50051 \
    describe notices.v1.NoticeService
service NoticeService {
  rpc AcknowledgeNotice ( .notices.v1.AcknowledgeNoticeRequest ) returns ( .notices.v1.NoticeReply );
  rpc GetNotice ( .notices.v1.GetNoticeRequest ) returns ( .notices.v1.NoticeReply );
}

$ kubectl run grpcurl ... -plaintext -d '{"id":"demo-1"}' \
    notice-grpc:50051 notices.v1.NoticeService/GetNotice
{
  "id": "demo-1",
  "alert_code": "press-07",
  "description": "TEMP_HIGH",
  "severity": "critical",
  "status": "open",
  "instance": "notice-grpc-68cd946cff-qxnf9"
}
```

### Сквозной HTTPS-вызов через gateway

```
$ kubectl -n msa-v3-9z9z9z9z port-forward svc/proxy 8443:443 &
$ curl -k -i -H 'X-Request-ID: lab5-test-01' https://127.0.0.1:8443/api/v1/notices/demo-1
HTTP/1.1 200 OK
Server: nginx/1.30.9
x-request-id: lab5-test-01

{"id":"demo-1","alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","status":"open","instance":"notice-grpc-68cd946cff-5cg64"}
```

Ответ содержит идентификатор Pod gRPC-сервиса (`instance`). Маппинг ошибок через gateway: несуществующий id → `404 NOT_FOUND`, повторное подтверждение → `409 FAILED_PRECONDITION`:

```
$ curl -k -o /dev/null -w '%{http_code}\n' https://127.0.0.1:8443/api/v1/notices/unknown-1
404
$ curl -k -X POST https://127.0.0.1:8443/api/v1/notices/demo-2/acknowledge   # demo-2 уже acknowledged
{"detail":{"grpc_code":"FAILED_PRECONDITION", ...}}   # HTTP 409
```

### Correlation ID на всех уровнях

Один запрос с `X-Request-ID: lab5-test-01` наблюдается в логах всех трёх компонентов:

```
gateway (nginx access log):
127.0.0.1 - request_id=lab5-test-01 "GET /api/v1/notices/demo-1 HTTP/1.1" 200 0.009 upstream=10.43.187.237:8000

rest-facade:
INFO rest-facade.grpc rpc_method=GetNotice request_id=lab5-test-01 grpc_code=OK elapsed_ms=5.84 target=notice-grpc:50051
INFO rest-facade http_rpc=GetNotice request_id=lab5-test-01 grpc_code=OK http_code=200 elapsed_ms=6.20

notice-grpc (pod notice-grpc-68cd946cff-5cg64 — совпадает с instance в ответе):
INFO notice-grpc rpc=GetNotice request_id=lab5-test-01 grpc_code=OK elapsed_ms=2.94 instance=notice-grpc-68cd946cff-5cg64
```

## Эксперимент 1. Deadline

```
$ kubectl set env deployment/notice-grpc -n msa-v3-9z9z9z9z TEST_DELAY_MS=1000
$ kubectl rollout status deployment/notice-grpc -n msa-v3-9z9z9z9z
deployment "notice-grpc" successfully rolled out

$ curl -k -o /dev/null -w 'HTTP %{http_code} in %{time_total}s\n' \
    https://127.0.0.1:8443/api/v1/notices/demo-1
HTTP 504 in 0.308854s
$ curl -k https://127.0.0.1:8443/api/v1/notices/demo-1
{"detail":{"grpc_code":"DEADLINE_EXCEEDED","request_id":"5a97281ed91368a8749cfa7ff3c8ba9c","message":"Deadline Exceeded"}}

$ kubectl set env deployment/notice-grpc -n msa-v3-9z9z9z9z TEST_DELAY_MS=0
$ kubectl rollout status deployment/notice-grpc -n msa-v3-9z9z9z9z
$ curl -k -o /dev/null -w 'HTTP %{http_code} in %{time_total}s\n' ...
HTTP 200 in 0.014633s
```

Задержка 1000 мс больше deadline варианта (300 мс): вызов прерван клиентом
ровно через ~0.309 с с `DEADLINE_EXCEEDED` → HTTP 504. После возврата задержки
к нулю сервис восстановился (200 за ~15 мс).

Почему простое увеличение timeout — не исправление: deadline — это бюджет
времени, согласованный с ожиданиями вызывающей стороны (SLO). Увеличение
timeout маскирует деградацию: запросы просто дольше занимают соединения и
потоки фасада, при повторяющейся задержке это приводит к исчерпанию ресурсов
и каскадному отказу. Правильное исправление — устранить причину задержки
(медленный запрос к БД, нехватка ресурсов), а бюджет времени оставить
ограниченным.

## Эксперимент 2. Временная недоступность и retry

### Масштабирование до нуля реплик

```
$ kubectl scale deployment/notice-grpc -n msa-v3-9z9z9z9z --replicas=0
$ kubectl wait --for=delete pod -l app.kubernetes.io/name=notice-grpc -n msa-v3-9z9z9z9z --timeout=90s
$ kubectl get endpointslices -n msa-v3-9z9z9z9z -l kubernetes.io/service-name=notice-grpc \
    -o jsonpath='{.items[0].endpoints}'
endpoints: null

$ curl -k -w 'HTTP %{http_code} in %{time_total}s\n' https://127.0.0.1:8443/api/v1/notices/demo-1
{"detail":{"grpc_code":"DEADLINE_EXCEEDED", ...}}
HTTP 504 in 0.310040s

$ curl -k -X POST https://127.0.0.1:8443/api/v1/notices/demo-1/acknowledge
{"detail":{"grpc_code":"DEADLINE_EXCEEDED", ...}}
HTTP 504 in 0.311030s
```

Важная находка: в k3s Service без endpoint'ов **молча отбрасывает пакеты**,
а не отвечает RST. TCP-соединение не устанавливается и не разрывается, gRPC
держит вызов в состоянии CONNECTING до истечения deadline. Попытки retry не
выполняются: retry срабатывает только на завершившуюся попытку со статусом
`UNAVAILABLE`, а здесь ни одна попытка не завершилась. Поэтому оба метода
вернули `DEADLINE_EXCEEDED` → 504, ограниченные общим deadline.

### Наблюдение попыток retry (активный отказ соединения)

Чтобы показать retry, соединение должно **активно отвергаться** (connection
refused → быстрый `UNAVAILABLE`). Вызов выполнен клиентом фасада внутри Pod
фасада на порт, где никто не слушает (`<pod-ip>:59999`), с трассировкой
`GRPC_TRACE=retry`:

```
GetNotice:
call finished, status=UNAVAILABLE
retrying failed call in 58 ms          <- попытка 2 (backoff ~0.05s)
call finished, status=UNAVAILABLE
retrying failed call in 84 ms          <- попытка 3 (backoff ~0.1s)
call finished, status=UNAVAILABLE
FINAL CODE: UNAVAILABLE                <- исчерпаны 3 попытки

AcknowledgeNotice:
call finished, status=UNAVAILABLE
FINAL CODE: UNAVAILABLE                <- ровно одна попытка, retry нет
```

`GetNotice` выполнил ровно 3 попытки (1 + 2 повтора с экспоненциальным
backoff 0.05→0.1 с, джиттер виден в 58/84 мс), затем вернул `UNAVAILABLE`
(по маппингу — HTTP 503; тот же путь локально подтверждён сквозным HTTP-вызовом:
`{"detail":{"grpc_code":"UNAVAILABLE", ...}}` → 503). `AcknowledgeNotice`
выполнен одной попыткой — автоматический повтор отсутствует, повторная
операция не создаёт дубликатов.

### Восстановление

```
$ kubectl scale deployment/notice-grpc -n msa-v3-9z9z9z9z --replicas=2
$ kubectl rollout status deployment/notice-grpc -n msa-v3-9z9z9z9z
deployment "notice-grpc" successfully rolled out
$ curl -k -o /dev/null -w '%{http_code}\n' https://127.0.0.1:8443/api/v1/notices/demo-1
200
```

## Эксперимент 3. Rate limiting

```
$ seq 1 30 | xargs -n1 -P10 -I{} curl -k -s -o /dev/null -w '%{http_code}\n' \
    https://127.0.0.1:8443/api/v1/notices/demo-1 | sort | uniq -c
      7 200
     23 429

# последовательная нагрузка (без параллелизма):
$ for i in 1 2 3 4 5; do curl -k -s -o /dev/null -w '%{http_code}\n' ...; done | sort | uniq -c
      5 200
```

При параллельной нагрузке наблюдаются успешные ответы и HTTP 429. Соотношение
зависит от rate (10 r/s), burst (5, `nodelay`) и параллелизма, поэтому точное
число 429 не фиксируется. При последовательных запросах лимит не срабатывает.
Лимит применён только к `/api/v1/`; frontend и `/api/alerts` обслуживаются
без ограничения (они — на отдельном `server { listen 80 }`).

## Типичная ошибка (симптом → причина → проверка → исправление)

**Симптом.** После деплоя Pod'ы rest-facade в `CrashLoopBackOff`:
`ModuleNotFoundError: No module named 'google'` при импорте `notice_pb2`.

**Причина.** В `requirements.txt` фасада был только `grpcio`. Версия grpcio
1.86 перестала тянуть пакет `protobuf` как обязательную зависимость, а
сгенерированный `notice_pb2.py` импортирует `google.protobuf`. В gRPC-сервисе
ошибка не проявилась, т.к. `protobuf` пришёл транзитивно с `grpcio-reflection`.

**Проверка.** `kubectl logs -l app.kubernetes.io/name=rest-facade` показал
traceback до `generated/notice_pb2.py`; сравнение `pip list` в двух образах
(`docker run --rm <image> pip list`) подтвердило отсутствие `protobuf` в
образе фасада.

**Исправление.** Добавлен явный `protobuf>=5.0` в
`alert_service/rest_facade/requirements.txt`, образ пересобран и
переимпортирован в containerd, `kubectl rollout restart deployment/rest-facade` —
rollout успешен.

Дополнительно выявлено и исправлено: первоначально gateway всегда перезаписывал
клиентский `X-Request-ID` значением `$request_id`, из-за чего сквозной
correlation ID терялся на первом же hop. Исправлено `map`-директивой
(принять клиентский заголовок, иначе сгенерировать).

## Контрольные вопросы

Ответы даны простым языком, с пояснением терминов.

**1. Чем модель RPC отличается от ресурсной модели REST?**

REST — это стиль «работаем с объектами»: у каждой сущности есть адрес
(`/alerts/5`), а действия ограничены стандартным набором — «прочитать»
(GET), «создать» (POST), «изменить» (PATCH), «удалить» (DELETE). Как именно
выглядят данные и что делать, если что-то пошло не так, договариваются
устно или в текстовой документации.

RPC (Remote Procedure Call — «вызов удалённой процедуры») — стиль «вызываем
функцию на другом компьютере, как будто она локальная». В gRPC (это самый
популярный RPC-фреймворк от Google) заранее пишут строгий контракт: какие
есть методы, какие поля в запросе и ответе, какого они типа. Из контракта
генерируется код, поэтому ошибка «не то поле отправил» ловится ещё на этапе
сборки, а не в проде. Плюс данные передаются в компактном бинарном виде по
HTTP/2, а не в текстовом JSON. В этой работе REST-фасад как раз «переводит»
привычный HTTP-запрос `GET /api/v1/notices/demo-1` в вызов процедуры
`GetNotice("demo-1")` на gRPC-сервисе.

**2. Почему нельзя изменять или повторно использовать номер protobuf-поля?**

В .proto-файле у каждого поля есть номер (`string id = 1;`). Когда данные
превращаются в бинарный вид для отправки по сети, название поля туда **не
попадает** — передаётся только номер: «поле №1 = demo-1». Принимающая сторона
понимает сообщение исключительно по номерам.

Если взять номер 1 и отдать его другому полю (например, было `id`, стало
`name`), то старый клиент, который не обновлял контракт, пришлёт «поле №1»,
думая, что это id, а новый сервер прочитает его как name — и никто не
заметит ошибки, данные просто молча перепутаются. Поэтому номера — навсегда.
Удалённое поле не освобождает номер, а «резервирует» его (ключевое слово
`reserved`), чтобы никто случайно не занял.

**3. Какие четыре режима вызовов поддерживает gRPC?**

- **Unary** — один запрос, один ответ. Как обычный HTTP-запрос. Именно он
  используется в этой работе (`GetNotice`, `AcknowledgeNotice`).
- **Server streaming** — один запрос, а сервер отвечает потоком сообщений
  (например, «присылай мне все новые оповещения по мере появления»).
- **Client streaming** — клиент шлёт поток сообщений, сервер в конце отвечает
  один раз (например, загрузка большого файла кусками).
- **Bidirectional streaming** — оба шлют потоки одновременно, как телефонный
  разговор.

**4. Чем deadline отличается от timeout отдельного сетевого этапа?**

Deadline («крайний срок») — это общий бюджет времени на **весь** вызов
целиком: сколько клиент максимум готов ждать результат, включая все повторы,
очереди и ожидание соединения. В gRPC он ещё и передаётся дальше по цепочке:
если сервис сам кого-то вызывает, он видит остаток бюджета.

Timeout этапа — локальное ограничение на один конкретный шаг: «соединение
устанавливаем не дольше 1 секунды» (`proxy_connect_timeout`), «ответ от
соседнего сервиса ждём не дольше 2 секунд» (`proxy_read_timeout`). Таких
тайм-аутов по пути запроса много, и в сумме они могут дать 10+ секунд
ожидания, хотя пользователь готов ждать 0.3 секунды. Deadline защищает именно
интерес вызывающего: «мне ответ нужен не позднее чем через 300 мс, дальше он
уже бесполезен».

**5. Когда возвращать UNAVAILABLE, а когда FAILED_PRECONDITION?**

`UNAVAILABLE` («недоступно») — это про **временную** проблему в
инфраструктуре: сервис упал, сети нет, соединение не установилось. Смысл для
клиента: «сейчас не могу, но через мгновение, возможно, смогу — попробуй
ещё». Поэтому именно этот код разрешено повторять (retry).

`FAILED_PRECONDITION` («не выполнено предусловие») — это про **бизнес-состояние**:
сервис живой и всё понял, но операцию делать нельзя, потому что данные не
подходят. В работе это повторное подтверждение уже подтверждённого оповещения.
Сколько ни повторяй — результат тот же. Повторять такой вызов бессмысленно,
нужно менять сами данные или логику.

Простая аналогия: UNAVAILABLE — «до магазина не доехал, дорогу перекрыли»,
FAILED_PRECONDITION — «магазин открыт, но товар тебе не продадут, потому что
ты его уже купил».

**6. Почему автоматический retry опасен для операции изменения состояния?**

Представь: клиент отправил «подтвердить оповещение», сервер это **выполнил**,
но ответ по дороге потерялся (обрыв, тайм-аут). Клиент думает «не сработало»
и автоматически повторяет. В лучшем случае сервер вернёт ошибку «уже
подтверждено», в худшем — операция применится второй раз: двойное списание
денег, двойная отправка уведомления, гонка с другим клиентом, который успел
между попытками что-то изменить.

Поэтому автоматический повтор разрешён только для операций, которые ничего не
меняют (чтение) либо которые специально спроектированы «идемпотентными» —
такими, что повторное применение даёт тот же результат. В работе
`GetNotice` — безопасное чтение (retry включён), а `AcknowledgeNotice`
меняет состояние и выполняется строго один раз.

**7. Зачем retry ограничивают общим deadline и числом попыток?**

Без потолка попыток клиент может долбить умирающий сервис бесконечно. Если
таких клиентов тысячи, они добьют сервис шквалом повторов — это называется
«retry storm» (шторм повторов). Поэтому попыток максимум 3, а между ними —
нарастающая пауза (0.05 с, потом 0.1 с), чтобы дать сервису передышку.

Общий deadline нужен, чтобы повторы не съели весь бюджет клиента: если
клиент готов ждать 300 мс, бессмысленно тратить на повторы 5 секунд — ответ
уже никому не нужен, пользователь ушёл, а ресурсы потрачены. В работе backoff
специально подобран так, чтобы все 3 попытки укладывались в 300 мс.

**8. Какие функции API Gateway нельзя переносить в предметный сервис?**

API Gateway (в работе это Nginx) — «входная дверь» системы, через которую
проходят все запросы. Его функции — общие для всех сервисов:

- **TLS/HTTPS** — шифрование канала. Если каждый сервис будет настраивать
  сертификаты сам, они разъедутся.
- **Rate limiting** — ограничение числа запросов с одного адреса. Это защита
  периметра; внутри каждого сервиса дублировать её бессмысленно и сложно
  согласовать.
- **Маршрутизация и версионирование** (`/api/v1/...`) — gateway решает,
  какой сервис обслуживает путь. Сервис не должен знать, под каким внешним
  адресом его публикуют.
- **Request ID** — единая точка, где идентификатор запроса гарантированно
  появляется, даже если клиент его не прислал.
- **Тайм-ауты upstream** — внешняя страховка от зависших сервисов.

А вот бизнес-логику («можно ли подтвердить это оповещение») на gateway
выносить нельзя — см. следующий вопрос.

**9. Почему объектная авторизация остаётся внутри бизнес-сервиса?**

Есть два уровня проверок. «Этот пользователь вообще вошёл в систему и может
обращаться к API» — поверхностная проверка, её можно делать на входе. А
«этот пользователь может подтвердить **именно это** оповещение, потому что
он отвечает за это оборудование» — требует знания предметной области: что за
оповещение, кто его владелец, какие правила. Этой информацией владеет только
бизнес-сервис, у которого есть доступ к данным. Если вытащить такие правила
на gateway, тот превратится в свалку бизнес-логики, придётся менять при
каждом изменении домена, и правила разъедутся между уровнями.

**10. Как Kubernetes Service участвует в обнаружении gRPC-сервиса?**

Pod'ы в Kubernetes — эфемерные: при каждом перезапуске получают новый
IP-адрес. Service — это постоянное имя (`notice-grpc`) и постоянный
виртуальный адрес, за которым Kubernetes сам следит за списком живых Pod'ов
(через EndpointSlice) и перенаправляет соединение на любой из них. Фасад
просто обращается к `notice-grpc:50051` и не знает (и не должен знать),
сколько там Pod'ов и какие у них адреса.

Нюанс, который проявился в эксперименте: gRPC держит одно долгоживущее
HTTP/2-соединение, а не открывает новое на каждый запрос. Поэтому Service
выбирает Pod один раз — при установке соединения, — и все запросы идут в него.
Когда Pod'ы пересоздавались, старое соединение фасада продолжало работать с
умирающим Pod'ом, пока тот окончательно не завершился.

**11. Почему HTTP 504 может появиться и в gateway, и в REST-фасаде?**

Потому что на пути запроса **два независимых ограничителя времени**, и
сработать может любой:

1. У фасада есть deadline на gRPC-вызов (300 мс). Если gRPC-сервис не
   успел — фасад сам переводит `DEADLINE_EXCEEDED` в HTTP 504.
2. У gateway есть свой `proxy_read_timeout` (2 с) на ожидание ответа фасада.
   Если завис именно фасад — gateway вернёт клиенту свой 504, не дожидаясь,
   чем закончится эпопея внутри.

По коду 504 и по времени в логах можно понять, какой уровень сработал:
в нашем эксперименте ответ приходил через ~0.31 с — это deadline фасада,
а не 2-секундный тайм-аут gateway.

**12. Как correlation ID передаётся из HTTP в gRPC?**

Correlation ID — это «номер обращения», который сопровождает один запрос
через все сервисы, чтобы по логам собрать его полный путь. Цепочка в работе:

1. Клиент шлёт HTTP-заголовок `X-Request-ID: lab5-test-01` (если не шлёт —
   gateway генерирует свой).
2. Gateway пересылает этот заголовок фасаду как есть.
3. Фасад читает заголовок и при gRPC-вызове кладёт то же значение в
   **metadata** — это аналог HTTP-заголовков у gRPC: служебные пары
   «ключ-значение», которые идут вместе с вызовом.
4. gRPC-сервер достаёт значение из metadata входящего вызова и пишет в лог.

В эксперименте один и тот же `lab5-test-01` виден в логах всех трёх
компонентов: gateway, фасада и конкретного Pod'а gRPC-сервиса.

**13. Что произойдёт, если retry одновременно настроен в клиенте, gateway и service mesh?**

Повторы **перемножатся**. Допустим, на каждом уровне настроено 3 попытки.
Клиент сделал попытку — она провалилась на gRPC-уровне, тот повторил 2 раза
(3 вызова к сервису). Но gateway не знает о внутренних повторах: для него
«не ответили» — и он повторяет весь запрос ещё 2 раза (уже 3×3=9 обращений
к фасаду). А service mesh поверх этого ещё свои 3 (27 вызовов). Один запрос
пользователя превратился в 27 ударов по и так захлёбывающемуся сервису.

При сбое это усугубляет перегрузку экспоненциально и может положить систему
целиком. Поэтому retry делают **на одном выбранном уровне** — в этой работе
это gRPC-клиент фасада, причём только для безопасного чтения, — а на остальных
уровнях повторы выключены.
