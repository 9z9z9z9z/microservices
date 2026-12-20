# Отчёт по лабораторной работе № 6

## Тема и цель

**Тема:** мониторинг микросервисов в k3s с Prometheus, Grafana, Loki и Alloy.

**Цель:** развернуть в k3s учебный стек мониторинга и научиться связывать изменение метрики с конкретным событием в приложении или кластере.

**Вариант 3 — оповещения об обслуживании** (продолжение проекта ЛР №3/№4/№5):

| Параметр варианта | Значение |
|---|---|
| Порог p95 latency | 0.30 с |
| Порог доли 5xx | 0.04 |
| Нагрузка (запросы / параллелизм) | 120 / 6 |
| Основной алерт (доведён до Firing) | **p95 latency** |
| Второй алерт (загружен, тоже сработал) | 5xx ratio |
| Наблюдаемый сервис | `rest-facade` (FastAPI, путь `/api/v1/notices/{notice_id}`) |
| Namespace | `msa-v3-9z9z9z9z` |

Путь нагрузки адаптирован к фактическому API проекта: `GET /api/v1/notices/alert-001` — REST-фасад вызывает gRPC-сервис `notice-grpc` (deadline варианта 0.3 с), поэтому отказ gRPC-зависимости напрямую виден в метриках и логах фасада.

## Схема потоков метрик и логов

![Архитектура ЛР6](../imgs/lab6_architecture.png)

```
HTTP-клиент ──HTTPS──► Nginx gateway (proxy :443, rate limit 10 r/s, X-Request-ID)
                          │ /api/v1/
                          ▼
                rest-facade (FastAPI + observability.py)
                    │  ├─ /metrics ◄──── Prometheus (ServiceMonitor, порт "http", 15 s)
                    │  └─ stdout: JSON-лог запроса ──► Alloy (DaemonSet, аннотация
                    │        observability.example/enabled: "true") ──► Loki (monolithic)
                    │ gRPC (deadline 0.3 s)
                    ▼
              notice-grpc (2 реплики) ──► PostgreSQL

Kubernetes-состояние (Pod, Node, Deployment) ─► kube-state-metrics + node-exporter ─► Prometheus
PrometheusRule ─► Prometheus Alerts ─► Alertmanager / Grafana Alerting
```

Один и тот же HTTP-запрос оставляет два свидетельства: метрику (`http_requests_total`, `http_request_duration_seconds`) и JSON-лог с `request_id`, маршрутом, кодом ответа и именем Pod; оба связаны с состоянием Deployment/EndpointSlice зависимости `notice-grpc`.

## Среда выполнения

| Параметр | Значение |
|---|---|
| ОС / архитектура | Linux Mint 22.3, x86_64 (kernel 7.0.0-43-generic) |
| Нода k3s | `nikolay` (192.168.1.58), Ready, v1.37.2+k3s1, containerd 2.3.7-k3s1 |
| Свободные ресурсы до установки | ~10 ГБ RAM доступно, 134 ГБ диска; `kubectl top nodes`: 1245m CPU (15%), 6233Mi (39%) |
| StorageClass | `local-path` (default), WaitForFirstConsumer |
| Helm | v4.3.3 |
| Реестр образов | `docker.io/9z9z9z9z` |

Предварительная проверка (`kubectl cluster-info`, `get nodes -o wide`, `get storageclass`, `get pods -A`, `top nodes`, `helm version`) показала: нода Ready, резерв памяти и диска достаточен, PVC создаются через `local-path`. В манифестах паролей нет (БД — через Secret `db-secret`, Grafana — через Secret `monitoring-grafana`, TLS — через Secret `gateway-tls`).

## 1. Версии Helm chart и статусы release

```text
$ helm list -n monitoring
NAME        NAMESPACE   REVISION  STATUS    CHART                        APP VERSION
alloy       monitoring  1         deployed  alloy-1.17.0                 v1.23.0
loki        monitoring  1         deployed  loki-22.6.0                  3.7.11
monitoring  monitoring  1         deployed  kube-prometheus-stack-96.9.1 v0.96.0
```

| Release | Chart | Назначение | Режим |
|---|---|---|---|
| `monitoring` | kube-prometheus-stack 96.9.1 | Prometheus Operator, Prometheus, Alertmanager, Grafana, kube-state-metrics, node-exporter | retention 6 ч, PVC local-path; ServiceMonitor/PrometheusRule выбираются по всем namespace; kubeEtcd/kubeControllerManager/kubeScheduler отключены (в k3s нет отдельных доступных endpoint) |

Отдельно разобран target kube-proxy: после первой установки горел алерт `KubeProxyDown`. Причина проверена на ноде (`ss -tln`): в k3s kube-proxy встроен в процесс k3s и публикует метрики только на `127.0.0.1:10249` хоста, из кластерной сети endpoint недостижим — «зелёный статус» здесь был бы фикцией. Поэтому, как и для остальных компонентов control plane, его ServiceMonitor отключён в values (`kubeProxy.enabled: false`) и release обновлён (`helm upgrade`, REVISION 2). Из активных системных алертов остался только штатный `Watchdog` (always-firing тестовый алерт).
| `loki` | loki 22.6.0 | Хранилище логов | Monolithic, 1 реплика, filesystem storage, retention 24 ч — соответствует одноузловому учебному кластеру, но не даёт высокой доступности |
| `alloy` | alloy 1.17.0 | Сбор логов Pod | DaemonSet, фильтр по аннотации `observability.example/enabled: "true"` |

Values-файлы — [helm/](../helm/). Установка выполнена командами `helm upgrade --install` с `--wait --timeout 10m` и зафиксированными версиями (`--version`).

Проверка после установки ([scripts/check-stack.sh](../scripts/check-stack.sh)): все Pod в namespace `monitoring` Running и Ready (Prometheus, Grafana, Alertmanager, Loki, loki-gateway, Alloy, kube-state-metrics, node-exporter), три PVC в состоянии Bound (Grafana 2Gi, Prometheus 5Gi, Loki 5Gi). В логах `daemonset/alloy` циклических ошибок отправки в Loki нет.

## 2. Инструментирование FastAPI

Инструментируется REST-фасад — FastAPI-сервис на пути нагрузки `/api/v1/`, зависящий от gRPC. Каркас [alert_service/rest_facade/observability.py](../alert_service/rest_facade/observability.py) добавляет endpoint `/metrics`, Counter, Histogram, Gauge и JSON-лог каждого запроса:

```python
REQUESTS = Counter(
    "http_requests_total",
    "Количество завершенных HTTP-запросов",
    ("method", "route", "status"),
)
LATENCY = Histogram(
    "http_request_duration_seconds",
    "Длительность HTTP-запроса в секундах",
    ("method", "route"),
    buckets=(0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 2.0, 5.0),
)
IN_PROGRESS = Gauge(
    "http_requests_in_progress",
    "Количество HTTP-запросов в обработке",
)

@app.middleware("http")
async def observe_request(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    started = time.perf_counter()
    ...
    route_object = request.scope.get("route")
    route = getattr(route_object, "path", "unmatched")
    REQUESTS.labels(request.method, route, str(status_code)).inc()
    LATENCY.labels(request.method, route).observe(elapsed)
    ...
    log_event(level=..., service=service_name, request_id=request_id,
              method=request.method, path=request.url.path, route=route,
              status_code=status_code, elapsed_ms=..., pod=os.getenv("HOSTNAME"))
```

**Обоснование labels.** В labels метрик используются только `method`, `route` (шаблон маршрута `/api/v1/notices/{notice_id}`, а не сырой URL с идентификатором) и `status` — их кардинальность ограничена. `request_id`, точный путь, timestamp и имя Pod не выносятся в labels: каждая уникальная комбинация labels создаёт отдельный временной ряд (Prometheus) или поток (Loki). `request_id` остаётся полем JSON-лога для точечного поиска; `pod` и `namespace` Alloy добавляет как labels потока, потому что их число мало.

**Слияние с middleware ЛР №5.** Прежний middleware `add_request_id_header` (выставлявший `X-Request-ID`) удалён из `main.py` — его функция поглощена `observe_request`, поэтому один запрос не измеряется дважды. Прикладные логи `call_rpc`/`grpc_client` переведены на тот же JSON-формат (события `http_rpc`, `grpc_call`), весь stdout контейнера — JSON. Access log Uvicorn отключён (`--no-access-log`), так как каждый запрос уже пишется middleware. В каждый Pod запускается один worker Uvicorn, масштабирование — числом Pod (2 реплики), поэтому multiprocess mode prometheus-client не требуется.

**Сборка и публикация.** Образ пересобран с неизменяемым тегом и опубликован:

```text
docker build -t docker.io/9z9z9z9z/alert-service-facade:1.1.0 .
docker push    docker.io/9z9z9z9z/alert-service-facade:1.1.0
# digest: sha256:aeb60bc797f8...
```

Проверка endpoint и лога:

```text
$ curl -s http://rest-facade:8000/metrics | grep -E '^http_(requests|request_duration)'
http_requests_total{method="GET",route="/health/live",status="200"} 96.0
http_request_duration_seconds_bucket{le="0.05",method="GET",route="/health/live"} ...
$ kubectl logs -n msa-v3-9z9z9z9z deployment/rest-facade --tail=1
{"timestamp": ..., "level": "info", "service": "rest-facade",
 "request_id": "lab6-7", "method": "GET", "path": "/api/v1/notices/alert-001",
 "route": "/api/v1/notices/{notice_id}", "status_code": 200, "elapsed_ms": 9.43,
 "pod": "rest-facade-5f8755db85-phttw"}
```

## 3. ServiceMonitor, PrometheusRule и изменения Deployment для Alloy

**Service** фасада уже имеет устойчивую метку `app.kubernetes.io/name: rest-facade` и именованный порт `http` — ServiceMonitor ссылается на порт по имени, а не по числу ([k8s/10-service-monitor.yaml](../k8s/10-service-monitor.yaml)):

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: rest-facade
  namespace: msa-v3-9z9z9z9z
spec:
  namespaceSelector:
    matchNames: [msa-v3-9z9z9z9z]
  selector:
    matchLabels:
      app.kubernetes.io/name: rest-facade
  endpoints:
    - port: http
      path: /metrics
      interval: 15s
      scrapeTimeout: 5s
```

**PrometheusRule** ([k8s/11-prometheus-rule.yaml](../k8s/11-prometheus-rule.yaml)) — два алерта с порогами варианта, окном 2 минуты и `for: 1m` (учебные значения, не production-рекомендация):

```yaml
- alert: ApplicationHighErrorRatio           # второй алерт: доля 5xx > 0.04
  expr: |
    sum(rate(http_requests_total{namespace="msa-v3-9z9z9z9z",service="rest-facade",status=~"5.."}[2m]))
    /
    clamp_min(sum(rate(http_requests_total{namespace="msa-v3-9z9z9z9z",service="rest-facade"}[2m])), 0.001)
    > 0.04
  for: 1m
- alert: ApplicationHighP95Latency           # основной алерт варианта 3: p95 > 0.30 s
  expr: |
    histogram_quantile(0.95,
      sum by (le) (rate(http_request_duration_seconds_bucket{
        namespace="msa-v3-9z9z9z9z",service="rest-facade"}[2m]))) > 0.30
  for: 1m
```

**Изменения Deployment для Alloy** ([k8s/09-rest-facade.yaml](../k8s/09-rest-facade.yaml)): в шаблон Pod добавлены аннотация сбора и новый образ; метки были:

```yaml
template:
  metadata:
    labels:
      app.kubernetes.io/name: rest-facade
      app.kubernetes.io/part-of: alert-service
    annotations:
      observability.example/enabled: "true"   # Alloy читает логи только таких Pod
spec:
  containers:
    - name: facade
      image: docker.io/9z9z9z9z/alert-service-facade:1.1.0
```

После изменения дождаться rollout: `kubectl rollout status -n msa-v3-9z9z9z9z deployment/rest-facade`. Проверка аннотации: `kubectl get pod <pod> -o jsonpath='{.metadata.annotations}'`.

## 4. Target Up в Prometheus

![Targets](../imgs/lab6_targets_up.png)

Scrape pool `serviceMonitor/msa-v3-9z9z9z9z/rest-facade/0`: оба Pod (10.42.0.230, 10.42.0.233) в состоянии **UP** (2/2 up), видны labels `service="rest-facade"`, `namespace="msa-v3-9z9z9z9z"`, `pod=...`.

## 5. Дашборд

Дашборд **Microservice Observability** ([k8s/12-dashboard-configmap.yaml](../k8s/12-dashboard-configmap.yaml), provisioning через sidecar Grafana по label `grafana_dashboard: "1"`): график RPS (unit `reqps`), график p95 (unit `s`) с видимым порогом варианта 0.30 с (красная линия/зона), панель доли 5xx (unit `percentunit`, 0–1), панель логов Loki с фильтрами `namespace`/`service`; переменные dashboard `namespace` и `service`.

Состояние во время отказа зависимости (подробности — в разделе «Эксперименты»):

![Дашборд во время отказа](../imgs/lab6_dashboard_outage.png)

## 6. PromQL и LogQL запросы

Проверены в Grafana Explore и через HTTP API Prometheus.

| Цель | Запрос | Результат (база → отказ) |
|---|---|---|
| RPS | `sum(rate(http_requests_total{namespace="msa-v3-9z9z9z9z",service="rest-facade"}[5m]))` | ~4.6 req/s (после rate limiter gateway 10 r/s) |
| p95 latency | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{namespace="msa-v3-9z9z9z9z",service="rest-facade"}[5m])))` | 0.048 с → 4.7 с при отказе |
| Доля 5xx | `sum(rate(http_requests_total{namespace="msa-v3-9z9z9z9z",service="rest-facade",status=~"5.."}[5m])) / clamp_min(sum(rate(http_requests_total{namespace="msa-v3-9z9z9z9z",service="rest-facade"}[5m])), 0.001)` | 0 → 0.57 при отказе |
| Доступность target | `up{namespace="msa-v3-9z9z9z9z",service="rest-facade"}` | 1 для обоих Pod (2/2) |
| Память Pod | `sum(container_memory_working_set_bytes{namespace="msa-v3-9z9z9z9z",pod=~"rest-facade-.*",container!=""})` | ~60 МиБ суммарно |

Пустая выборка не равна нулю: при отсутствии рядов сначала проверялось имя метрики и доступные labels автодополнением, `or vector(0)` не добавлялся.

LogQL (Explore → Loki), снимок экрана — ниже:

```logql
{namespace="msa-v3-9z9z9z9z"}                                              # все потоки namespace
{namespace="msa-v3-9z9z9z9z",service="rest-facade"} | json                 # парсинг JSON-полей
{namespace="msa-v3-9z9z9z9z",service="rest-facade"} | json | status_code >= 500
{namespace="msa-v3-9z9z9z9z",service="rest-facade"} | json | request_id="lab6-116"
```

Запрос по `request_id` возвращает все три JSON-события одного запроса (`grpc_call`, `http_rpc`, access-лог middleware) с одинаковым `request_id`, `status_code`, `route` и именем Pod — то есть метрику и лог одного запроса можно сопоставить точечно.

![Loki Explore](../imgs/lab6_loki_explore.png)

## 7. Доказательства перехода алертов Pending → Firing → Inactive

Хронология зафиксирована опросом `GET /api/v1/alerts` каждые 30 с (время MSK):

```text
12:10:03  kubectl scale deployment/notice-grpc --replicas=0
12:11:45  ApplicationHighErrorRatio  pending   (activeAt 12:11:16)
12:12:15  ApplicationHighP95Latency  pending   (activeAt 12:11:46)
12:12:45  ApplicationHighErrorRatio  firing
12:13:15  ApplicationHighP95Latency  firing
...
12:22:37  kubectl scale deployment/notice-grpc --replicas=2 (rollout завершён)
12:26:21  активных алертов нет — оба Inactive
```

Условие сначала переходит в **Pending**, потому что `for: 1m` требует удержания истинности выражения; через минуту — **Firing**; после восстановления значения ниже порога — **Inactive**.

![Оба алерта Firing](../imgs/lab6_alerts_firing.png)

![Оба алерта Inactive](../imgs/lab6_alerts_inactive.png)

Правила корректно загружены в Prometheus (Status → Rules, health `ok`, интервал вычисления 30 s):

![Rules](../imgs/lab6_rules.png)

## 8. Эксперименты

### 8.1 Базовая нагрузка

**Действие:**

```bash
BASE_URL=https://127.0.0.1:18443 \          # port-forward svc/proxy 18443:443 (gateway)
REQUEST_PATH=/api/v1/notices/alert-001 \
REQUESTS=120 PARALLELISM=6 \
./scripts/generate-load.sh                  # параметры варианта 3: 120 запросов, 6 параллельных
```

**Метрика:** RPS ≈ 4.6, p95 ≈ 0.048 с, доля 5xx = 0. Сводка кодов одной итерации: `26×200 + 94×429` — предметный rate limit gateway (10 r/s, вариант 3, `limit_req`) отсекает избыток кодом 429; это не 5xx и в алерты не входит, а до фасада доходят только пропущенные запросы.

**Лог (образец с request ID):**

```json
{"timestamp": 1797757468.357, "level": "info", "service": "rest-facade",
 "request_id": "lab6-7", "method": "GET", "path": "/api/v1/notices/alert-001",
 "route": "/api/v1/notices/{notice_id}", "status_code": 200, "elapsed_ms": 9.43,
 "pod": "rest-facade-5f8755db85-phttw"}
```

### 8.2 Отказ зависимости (gRPC → 0 реплик)

**Гипотеза:** при масштабировании `notice-grpc` до нуля фасад потеряет единственную зависимость: вырастут доля 5xx и p95, EndpointSlice покажет отсутствие Ready endpoints, алерты перейдут Pending → Firing.

**Действие:**

```bash
kubectl scale -n msa-v3-9z9z9z9z deployment/notice-grpc --replicas=0
kubectl get endpointslices -n msa-v3-9z9z9z9z -l kubernetes.io/service-name=notice-grpc
# endpoints: []  (READY endpoints нет; Deployment и Service не удалялись)
# далее — непрерывная нагрузка тем же скриптом в цикле
```

**Метрика:**
- доля 5xx выросла 0 → 0.57 (порог 0.04 превышен, `ApplicationHighErrorRatio` → Firing в 12:12:45);
- p95 сервиса вырос 0.048 с → **4.7 с** (порог 0.30 с, `ApplicationHighP95Latency` → Firing в 12:13:15). Механика роста важна: сами API-ответы 503 приходят быстро (~0.13–0.17 с — ограниченный retry GetNotice с backoff 0.05→0.1 с из ЛР №5), но readiness-проба `/health/ready` фасада ждёт gRPC-канал до `timeout=2` с, и эти 2-секундные наблюдения каждые 5 с доминируют в гистограмме всего сервиса (бакет 2–5 с), поднимая агрегированный p95. Вывод для production: алерт на latency стоит ограничивать API-маршрутами, исключая служебные probe-эндпоинты;
- `up{service="rest-facade"}` остаётся 1 — сам фасад жив, деградировала именно зависимость.

**Лог:** в Loki за тем же интервалом — JSON-ошибки с `status_code: 503`, `grpc_code: "UNAVAILABLE"`, тем же `request_id`, что у входящего запроса, и именем Pod; позже часть ответов 504 (`DEADLINE_EXCEEDED`), когда gRPC-клиент ждёт соединение до истечения deadline 0.3 с:

```json
{"timestamp": 1797757860.489, "level": "error", "service": "rest-facade",
 "request_id": "lab6-116", "method": "GET", "path": "/api/v1/notices/alert-001",
 "route": "/api/v1/notices/{notice_id}", "status_code": 503, "elapsed_ms": 169.74,
 "pod": "rest-facade-5f8755db85-4tz8l"}
```

**Вывод:** гипотеза подтвердилась — оба сигнала (метрика и лог) указывают на одно событие, а состояние EndpointSlice (0 Ready endpoints) объясняет его причину; оба алерта дошли до Firing.

### 8.3 Восстановление

**Действие:**

```bash
kubectl scale -n msa-v3-9z9z9z9z deployment/notice-grpc --replicas=2
kubectl rollout status -n msa-v3-9z9z9z9z deployment/notice-grpc --timeout=180s
kubectl get endpointslices -n msa-v3-9z9z9z9z -l kubernetes.io/service-name=notice-grpc
# EndpointSlice notice-grpc-6g8db -> ready endpoints:
#   [notice-grpc-68cd946cff-zf8gn, notice-grpc-68cd946cff-vgfck]
```

**Метрика:** после возврата нагрузки p95 вернулся к 0.0477 с (< 0.30), доля 5xx — к 0.0018 (< 0.04); в 12:26:21 оба алерта перешли в Inactive.

**Лог:** снова только `status_code: 200` с `grpc_code: "OK"` и милисекундным `elapsed_ms`.

**Вывод:** сервис восстановлен полностью — Ready endpoints на месте, метрики ниже порогов, алерты Inactive; работа не завершена с нулём реплик (в кластере 2 реплики gRPC).

Дашборд за весь час эксперимента (деградация и возврат ниже порога):

![Дашборд после восстановления](../imgs/lab6_dashboard_recovered.png)

## 9. Диагностированная ошибка (симптом → причина → проверка → исправление)

**Симптом.** После `kubectl rollout restart deployment/proxy` новый Pod ушёл в `CrashLoopBackOff`; запросы через gateway возвращали 502.

**Причина (двойная).** В кластере отсутствовал Secret `gateway-tls` с сертификатом, а сам Deployment `proxy` в кластере был версии до ЛР №5 — без volume `gateway-tls` и без сервера `:443` (в git манифесты были правильные, но не были применены: после ЛР №5 кластер пересоздавали).

**Проверка.**

```text
$ kubectl logs proxy-5966665968-2xnnn
nginx: [emerg] cannot load certificate "/etc/nginx/tls/tls.crt": BIO_new_file() failed
$ kubectl get secret gateway-tls -n msa-v3-9z9z9z9z
Error from server (NotFound)
$ kubectl get deploy proxy -o jsonpath='{.spec.template.spec.volumes}'
[{"configMap":{"name":"proxy-config"},"name":"config"}]      # volume gateway-tls отсутствует
```

**Исправление.** Создан Secret из dev-сертификата (`kubectl create secret tls gateway-tls --cert=certs/dev-cert.pem --key=certs/dev-key.pem`), применён актуальный манифест (`kubectl apply -f k8s/06-proxy.yaml`), rollout завершился, `curl -k https://127.0.0.1:18443/api/v1/notices/alert-001` → 200.

Дополнительно зафиксированы две типичные ошибки из таблицы диагностики:
- `ErrImagePull` для `docker.io/9z9z9z9z/alert-service-grpc:1.0.0` — образ отсутствовал в registry (проверка: `describe pod` → «not found»; исправление: пересборка из `alert_service/grpc_service/` и push);
- 404 на `/api/v1/...` при обращении через Traefik Ingress — маршрут `/api/v1/` существует только в HTTPS-сервере gateway (`:443`), а Ingress публикует `:80` для frontend; доступ к предметному API выполняется через `kubectl port-forward svc/proxy 8443:443`, как и в ЛР №5 (Grafana, Prometheus и Loki в Интернет также не публикуются — только port-forward).

## 10. Как запустить и проверить корректность

### Запуск стека мониторинга

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana-community https://grafana-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
  --namespace monitoring --version 96.9.1 \
  --values helm/kube-prometheus-stack-values.yaml --wait --timeout 10m
helm upgrade --install loki grafana-community/loki \
  --namespace monitoring --version 22.6.0 \
  --values helm/loki-values.yaml --wait --timeout 10m
helm upgrade --install alloy grafana/alloy \
  --namespace monitoring --version 1.17.0 \
  --values helm/alloy-values.yaml --wait --timeout 10m

./scripts/check-stack.sh        # Pod Ready, PVC Bound, ServiceMonitor/PrometheusRule на месте
```

### Запуск/обновление приложения

```bash
kubectl apply -f k8s/08-grpc-service.yaml -f k8s/09-rest-facade.yaml
kubectl apply -f k8s/10-service-monitor.yaml -f k8s/11-prometheus-rule.yaml \
              -f k8s/12-dashboard-configmap.yaml
kubectl rollout status -n msa-v3-9z9z9z9z deployment/rest-facade
```

### Доступ к UI (только port-forward, без публикации в Интернет)

```bash
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 19090:9090
kubectl -n monitoring port-forward svc/monitoring-grafana 13000:80
kubectl -n msa-v3-9z9z9z9z port-forward svc/proxy 18443:443
# Grafana: логин admin, пароль из Secret (в отчёт и Git не включать):
kubectl get secret -n monitoring monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d
```

### Проверка корректности

1. **Targets:** Prometheus → Status → Target health — pool `serviceMonitor/msa-v3-9z9z9z9z/rest-facade/0`, 2/2 UP.
2. **Метрики:** `curl -s http://rest-facade:8000/metrics` из debug-Pod; в Prometheus — запросы из таблицы раздела 6 (RPS, p95, доля 5xx, `up`, память).
3. **Логи:** Grafana → Explore → Loki: `{namespace="msa-v3-9z9z9z9z",service="rest-facade"} | json`; точечно по `request_id` из заголовка `X-Request-ID` ответа gateway.
4. **Rules/Alerts:** Prometheus → Status → Rules (оба правила, health ok) и Alerts (Inactive в норме).
5. **Дашборд:** Grafana → Dashboards → Microservice Observability, переменные `namespace=msa-v3-9z9z9z9z`, `service=rest-facade`.
6. **Нагрузка и отказ/восстановление:** команды раздела 8 (`generate-load.sh` с параметрами варианта; `kubectl scale deployment/notice-grpc --replicas=0/2`; контроль EndpointSlice).

### Очистка

```bash
kubectl delete -f k8s/11-prometheus-rule.yaml --ignore-not-found
kubectl delete -f k8s/10-service-monitor.yaml --ignore-not-found
kubectl delete -f k8s/12-dashboard-configmap.yaml --ignore-not-found
# Полное удаление стека — только по указанию преподавателя:
# helm uninstall alloy loki monitoring -n monitoring
# Удаление PVC приводит к потере собранных метрик, логов и дашбордов.
```

## Выводы

Развёрнут учебный стек мониторинга (kube-prometheus-stack, Loki, Alloy) в одноузловом k3s. FastAPI-фасад инструментирован Counter/Histogram/Gauge и структурированными JSON-логами с request ID; метрики собираются через ServiceMonitor, логи — через Alloy по аннотации Pod. Настроены дашборд с порогом варианта и PrometheusRule (p95 > 0.30 с — основной, доля 5xx > 0.04 — второй; окно 2 мин, `for: 1m`). Эксперимент с отказом gRPC-зависимости показал согласованную картину: EndpointSlice без Ready endpoints → рост 5xx (503/504) и p95 → алерты Pending → Firing → после восстановления двух реплик метрики вернулись ниже порогов, алерты — в Inactive. Отдельно показано, как служебный probe-трафик влияет на агрегированный p95 и почему в production алерты на задержку стоит ограничивать API-маршрутами.

Ответы на контрольные вопросы — [answers_control_questions_lab6.md](answers_control_questions_lab6.md).
