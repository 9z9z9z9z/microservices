# Отчёт по лабораторной работе № 6

**Дисциплина:** Микросервисная архитектура  
**Тема:** Мониторинг микросервисов в k3s с Prometheus, Grafana, Loki и Alloy  
**Вариант:** 3 — оповещения об обслуживании оборудования  
**Namespace приложения:** `msa-v3-drlivsie`  
**Monitoring namespace:** `monitoring`  
**Ветка:** `lab6-v2`

> Заполнять фактическими результатами после запуска `startup/README_lab6.md`. Не подменять
> фактические ответы ожидаемыми значениями. Не включать пароли, Kubernetes Secret, kubeconfig,
> registry token или другие секреты.

## 1. Цель и архитектура мониторинга

Цель работы — связать поведение приложения, метрики, структурированные логи и состояние
Kubernetes во время штатной работы, деградации и восстановления.

Для ЛР6 инструментируется REST Facade из ЛР5, потому что она обслуживает HTTP маршрут
`/api/v1/notices/{notice_id}` и возвращает HTTP 503/504 при проблеме gRPC-зависимости.

~~~text
HTTP client
  -> Traefik Ingress / Nginx API Gateway
  -> Service rest-facade (FastAPI)
       -> /metrics: Counter, Histogram, Gauge
       -> stdout: JSON request log с request_id
       -> Service domain-grpc -> PostgreSQL
  -> ServiceMonitor -> Prometheus -> PromQL / PrometheusRule
  -> Alloy DaemonSet -> Loki -> LogQL / Grafana Explore
  -> Grafana dashboard (RPS, p95, 5xx, logs)
  -> kube-state-metrics + node-exporter -> Kubernetes state/metrics
~~~

## 2. Вариант и параметры

| Параметр | Значение варианта |
|---|---:|
| Namespace | msa-v3-drlivsie |
| FastAPI Service | rest-facade |
| HTTP route | /api/v1/notices/{notice_id} |
| Порог p95 | 0.30 s |
| Порог доли HTTP 5xx | 0.04 (4%) |
| Количество запросов | 120 |
| Параллелизм | 6 |
| Основной алерт | p95 latency |
| Дополнительный алерт | 5xx ratio |
| Prometheus retention | 6h |
| Loki retention | 24h |

## 4. Инструментирование FastAPI

Файл: `rest_facade/observability.py`.

Образ: `9z9z9z9z/maintenance-alert-facade:1.0.2`.

| Метрика | Тип | Labels / назначение |
|---|---|---|
| http_requests_total | Counter | method, route template, status |
| http_request_duration_seconds | Histogram | method, route template; buckets включают 0.30 s |
| http_requests_in_progress | Gauge | число запросов в обработке |

Endpoint `GET /metrics` отдаёт метрики Prometheus. Для запроса регистрируются request ID,
метод, route template, HTTP status, время обработки и имя Pod. Сам `/metrics` исключён
из бизнес-метрик, чтобы scrape не учитывался как пользовательский запрос.

**Обоснование кардинальности:** request ID и сырой URL с идентификатором уведомления не
используются в labels. В метрике используется стабильный шаблон
`/api/v1/notices/{notice_id}`. Request ID и фактический path хранятся как поля JSON-лога.

``` bash
kubectl port-forward -n msa-v3-drlivsie svc/rest-facade 18000:8000

curl -fsS http://127.0.0.1:18000/metrics | grep -E '^http_(requests_total|request_duration_seconds|requests_in_progress)'
```
![](../imgs/18000_200.png)

## 5. JSON logs и Alloy

REST Facade пишет в stdout одну структурированную JSON запись на HTTP-запрос. Ключевые
поля: `timestamp`, `level`, `service`, `request_id`, `method`, `path`, `route`,
`status_code`, `elapsed_ms`, `pod`.

В Pod template REST Facade добавлена аннотация:

~~~yaml
observability.example/enabled: "true"
~~~

Alloy работает как DaemonSet, обнаруживает Pod через Kubernetes API и отбирает только Pod
с этой аннотацией. В Loki labels ограничены namespace, service, pod, container и level.
Request ID разбирается из JSON, но не становится label-ом.

![](../imgs/LogQL_example.png)

## 6. ServiceMonitor и Prometheus Target

ServiceMonitor `rest-facade` находится в namespace `msa-v3-drlivsie`:
- Service selector: `app.kubernetes.io/name: rest-facade`;
- HTTP port name: `http`;
- metrics path: `/metrics`;
- scrape interval: 15s;
- relabelings добавляют namespace и service.

Приложить YAML ServiceMonitor, вывод:
``` yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  annotations:
    kubectl.kubernetes.io/last-applied-configuration: |
      {"apiVersion":"monitoring.coreos.com/v1","kind":"ServiceMonitor","metadata":{"annotations":{},"labels":{"app.kubernetes.io/name":"rest-facade","app.kubernetes.io/part-of":"maintenance-alerts"},"name":"rest-facade","namespace":"msa-v3-drlivsie"},"spec":{"endpoints":[{"interval":"15s","path":"/metrics","port":"http","relabelings":[{"sourceLabels":["__meta_kubernetes_namespace"],"targetLabel":"namespace"},{"sourceLabels":["__meta_kubernetes_service_label_app_kubernetes_io_name"],"targetLabel":"service"}],"scrapeTimeout":"5s"}],"namespaceSelector":{"matchNames":["msa-v3-drlivsie"]},"selector":{"matchLabels":{"app.kubernetes.io/name":"rest-facade"}}}}
  creationTimestamp: "2026-12-24T12:15:29Z"
  generation: 1
  labels:
    app.kubernetes.io/name: rest-facade
    app.kubernetes.io/part-of: maintenance-alerts
  name: rest-facade
  namespace: msa-v3-drlivsie
  resourceVersion: "16432"
  uid: 12a67761-e0da-4ae5-a974-adf0706eaa64
spec:
  endpoints:
  - interval: 15s
    path: /metrics
    port: http
    relabelings:
    - action: replace
      sourceLabels:
      - __meta_kubernetes_namespace
      targetLabel: namespace
    - action: replace
      sourceLabels:
      - __meta_kubernetes_service_label_app_kubernetes_io_name
      targetLabel: service
    scrapeTimeout: 5s
  namespaceSelector:
    matchNames:
    - msa-v3-drlivsie
  selector:
    matchLabels:
      app.kubernetes.io/name: rest-facade
status:
  bindings:
  - conditions:
    - lastTransitionTime: "2026-12-24T12:15:30Z"
      observedGeneration: 1
      status: "True"
      type: Accepted
    group: monitoring.coreos.com
    name: monitoring-kube-prometheus-prometheus
    namespace: monitoring
    resource: prometheuses

```
![](../imgs/Prometheus_example.png)

## 7. PromQL и LogQL

**RPS**

~~~promql
sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade"}[5m]))
~~~

**p95 latency**

~~~promql
histogram_quantile(
  0.95,
  sum by (le) (
    rate(http_request_duration_seconds_bucket{
      namespace="msa-v3-drlivsie",
      service="rest-facade",
      route="/api/v1/notices/{notice_id}"
    }[5m])
  )
)
~~~

**Доля HTTP 5xx**

~~~promql
sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade",status=~"5.."}[5m]))
/
clamp_min(sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade"}[5m])), 0.001)
~~~

**Target availability**

~~~promql
up{namespace="msa-v3-drlivsie",service="rest-facade"}
~~~

**Loki logs**

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json
~~~

**Поиск конкретного HTTP запроса**

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json | request_id="lab6-metrics-01"
~~~

![](../imgs/observability_example.png)

## 8. Dashboard

ConfigMap: `k8s/lab6/dashboard-configmap.yaml`. Dashboard: **Maintenance Alerts - Observability**.

Панели:
1. HTTP requests per second (RPS);
2. p95 HTTP latency в секундах с порогом 0.30;
3. доля HTTP 5xx с порогом 0.04;
4. JSON logs из Loki.


## 9. PrometheusRule и алерты

Файл: `k8s/lab6/prometheus-rule.yaml`.

| Alert | Условие | Window | for | Роль |
|---|---|---:|---:|---|
| MaintenanceNoticeHighP95Latency | p95 > 0.30 s | 2m | 1m | основной |
| MaintenanceNoticeHigh5xxRatio | доля 5xx > 0.04 | 2m | 1m | дополнительный |

Вставить вывод:

~~~bash
kubectl get prometheusrule rest-facade-observability -n msa-v3-drlivsie -o yaml
~~~

Для основного алерта приложить три фактических доказательства:
- Pending: [скриншот + timestamp];
- Firing: [скриншот + timestamp];
- Inactive после восстановления: [скриншот + timestamp].

## 10. Эксперимент 1 — Базовая нагрузка

**Гипотеза:** 120 запросов при concurrency 6 сформируют метрики запросов, задержки и соответствующие
JSON-логи, при исправной зависимости большинство ответов будут успешными.

Действие: [вставить команду и фактический вывод generate-load.sh].

Измерения:
- HTTP status counts: [вставить];
- approximate RPS: [вставить];
- client p95: [вставить];
- Prometheus p95: [вставить];
- 5xx ratio: [вставить];
- request ID примера лога: [вставить].

Нагрузка направлялась непосредственно на REST Facade через port-forward, чтобы лимит 10 req/s
в Nginx Gateway из ЛР5 не искажал измерение p95 самого FastAPI. Внешний HTTPS Gateway проверен
отдельным smoke test.

## 11. Эксперимент 2 — Деградация p95 и восстановление

**Гипотеза:** задержка gRPC 1000 ms приведёт к превышению deadline REST Facade 300 ms и p95 > 0.30 s.

Действие: установить `TEST_DELAY_MS=1000`, дождаться rollout, выполнить нагрузку 120/6.
Фактический результат: 
``` bash
HTTP status counts:
  504 120
Requests: 120
Concurrency: 6
Wall time: 6.967 s
Approx. RPS: 17.22
Client p95: 0.342677 s
```
Поймал в k3s процессе перезапуска подов:

![](../imgs/24.12.1652.png)

Восстановление: установить `TEST_DELAY_MS=0`, дождаться rollout, повторить нагрузку 120/6.

![](../imgs/Repaired_graphics.png)


## 12. Эксперимент 3 — Отказ gRPC dependency и восстановление

**Гипотеза:** масштабирование gRPC Deployment до нуля удалит Ready endpoints; REST Facade
вернёт HTTP 503, а 5xx ratio возрастёт. После возврата двух реплик API восстановится.

Действие:

~~~ bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=domain-grpc
~~~

Восстановление:

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=domain-grpc
~~~
