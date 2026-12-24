# Отчёт по лабораторной работе № 6

**Дисциплина:** Микросервисная архитектура  
**Тема:** Мониторинг микросервисов в k3s с Prometheus, Grafana, Loki и Alloy  
**Вариант:** 3 — оповещения об обслуживании оборудования  
**Namespace приложения:** \`msa-v3-drlivsie\`  
**Monitoring namespace:** \`monitoring\`  
**Ветка:** \`lab6-v2\`

> Заполнять фактическими результатами после запуска \`startup/README_lab6.md\`. Не подменять
> фактические ответы ожидаемыми значениями. Не включать пароли, Kubernetes Secret, kubeconfig,
> registry token или другие секреты.

## 1. Цель и архитектура мониторинга

Цель работы — связать поведение приложения, метрики, структурированные логи и состояние
Kubernetes во время штатной работы, деградации и восстановления.

Для ЛР6 инструментируется REST Facade из ЛР5, потому что она обслуживает HTTP маршрут
\`/api/v1/notices/{notice_id}\` и возвращает HTTP 503/504 при проблеме gRPC-зависимости.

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

Фактические характеристики кластера:

| Параметр | Фактическое значение |
|---|---|
| Kubernetes / k3s version | [вставить] |
| Helm version | [вставить] |
| VM OS / kernel | Ubuntu Server 24.04.5 LTS / [вставить] |
| VM CPU / RAM / disk | [вставить] |
| StorageClass | local-path |
| VM IP на момент опыта | [вставить] |

## 3. Helm releases и версии

| Release | Chart | Chart version | Status |
|---|---|---:|---|
| monitoring | prometheus-community/kube-prometheus-stack | 96.9.5 | [вывод helm list] |
| loki | grafana-community/loki | 21.6.5 | [вывод helm list] |
| alloy | grafana/alloy | 1.17.0 | [вывод helm list] |

В values зафиксированы короткий retention, PVC с StorageClass local-path и ограничения ресурсов
для одноузлового кластера. В Loki используется monolithic/filesystem режим, не обеспечивающий
высокую доступность production-уровня.

Приложить вывод:

~~~bash
helm list -n monitoring
kubectl get pods,svc,pvc -n monitoring -o wide
~~~

## 4. Инструментирование FastAPI

Файл: \`rest_facade/observability.py\`. Образ: \`9z9z9z9z/maintenance-alert-facade:1.0.2\`.

| Метрика | Тип | Labels / назначение |
|---|---|---|
| http_requests_total | Counter | method, route template, status |
| http_request_duration_seconds | Histogram | method, route template; buckets включают 0.30 s |
| http_requests_in_progress | Gauge | число запросов в обработке |

Endpoint \`GET /metrics\` отдаёт метрики Prometheus. Для запроса регистрируются request ID,
метод, route template, HTTP status, время обработки и имя Pod. Сам \`/metrics\` исключён
из бизнес-метрик, чтобы scrape не учитывался как пользовательский запрос.

**Обоснование кардинальности:** request ID и сырой URL с идентификатором уведомления не
используются в labels. В метрике используется стабильный шаблон
\`/api/v1/notices/{notice_id}\`. Request ID и фактический path хранятся как поля JSON-лога.

Вставить фрагмент кода и фактический вывод:

~~~bash
kubectl port-forward -n msa-v3-drlivsie svc/rest-facade 18000:8000
curl -fsS http://127.0.0.1:18000/metrics | grep -E '^http_(requests_total|request_duration_seconds|requests_in_progress)'
~~~

## 5. JSON logs и Alloy

REST Facade пишет в stdout одну структурированную JSON запись на HTTP-запрос. Ключевые
поля: \`timestamp\`, \`level\`, \`service\`, \`request_id\`, \`method\`, \`path\`, \`route\`,
\`status_code\`, \`elapsed_ms\`, \`pod\`.

В Pod template REST Facade добавлена аннотация:

~~~yaml
observability.example/enabled: "true"
~~~

Alloy работает как DaemonSet, обнаруживает Pod через Kubernetes API и отбирает только Pod
с этой аннотацией. В Loki labels ограничены namespace, service, pod, container и level.
Request ID разбирается из JSON, но не становится label.

Вставить фактический JSON лог:

~~~bash
kubectl logs -n msa-v3-drlivsie deployment/rest-facade --tail=10
~~~

Вставить скриншот LogQL Explore с одним запросом и найденным request ID.

## 6. ServiceMonitor и Prometheus Target

ServiceMonitor \`rest-facade\` находится в namespace \`msa-v3-drlivsie\`:
- Service selector: \`app.kubernetes.io/name: rest-facade\`;
- HTTP port name: \`http\`;
- metrics path: \`/metrics\`;
- scrape interval: 15s;
- relabelings добавляют namespace и service.

Приложить YAML ServiceMonitor, вывод:

~~~bash
kubectl get servicemonitor rest-facade -n msa-v3-drlivsie -o yaml
~~~

и скриншот Prometheus **Status → Targets** со статусом UP и именем сервиса.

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

Краткая интерпретация результатов: [заполнить по фактическим графикам/ответам].

Вставить скриншот Grafana dashboard с панелями RPS, p95 (порог 0.30 s), 5xx ratio (порог 0.04)
и логами.

## 8. Dashboard

ConfigMap: \`k8s/lab6/dashboard-configmap.yaml\`. Dashboard: **Maintenance Alerts - Observability**.

Панели:
1. HTTP requests per second (RPS);
2. p95 HTTP latency в секундах с порогом 0.30;
3. доля HTTP 5xx с порогом 0.04;
4. JSON logs из Loki.

Переменные dashboard: namespace, service. Вставить скриншот и проверить временной диапазон.

## 9. PrometheusRule и алерты

Файл: \`k8s/lab6/prometheus-rule.yaml\`.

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

Действие: установить \`TEST_DELAY_MS=1000\`, дождаться rollout, выполнить нагрузку 120/6.
Фактический результат: [HTTP-коды, p95, график, JSON log].

Состояние основного alert:
- Pending: [фактический результат];
- Firing: [фактический результат].

Восстановление: установить \`TEST_DELAY_MS=0\`, дождаться rollout, повторить нагрузку 120/6.
Фактический p95 после восстановления: [значение]. Состояние основного alert: Inactive
[фактический скриншот].

## 12. Эксперимент 3 — Отказ gRPC dependency и восстановление

**Гипотеза:** масштабирование gRPC Deployment до нуля удалит Ready endpoints; REST Facade
вернёт HTTP 503, а 5xx ratio возрастёт. После возврата двух реплик API восстановится.

Действие:

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=domain-grpc
~~~

Нагрузка: [фактический вывод 120 запросов / 6 параллельных].

Доказательства:
- EndpointSlice без Ready endpoints: [вставить];
- HTTP status counts: [вставить];
- Prometheus 5xx ratio: [значение];
- Loki JSON log и request ID: [вставить];
- состояние дополнительного alert: [вставить, если сработал].

Восстановление:

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=domain-grpc
~~~

Повторная нагрузка и ответ API: [фактический результат]. Подтвердить Ready endpoints и HTTP 200.
Итоговые настройки: 2 реплики, \`TEST_DELAY_MS=0\`, \`TEST_FAIL_GET_ATTEMPTS=0\`.

## 13. Ошибка и диагностика

Симптом: [фактический симптом].  
Причина: [подтверждённая причина].  
Проверка:

~~~bash
kubectl get pods,svc,pvc -n monitoring
kubectl get servicemonitor,prometheusrule -n msa-v3-drlivsie
kubectl logs -n monitoring daemonset/alloy --tail=100
kubectl get endpointslices -n msa-v3-drlivsie
~~~

Исправление: [что изменено].  
Повторная проверка: [фактическое подтверждение].

## 14. Итоговое состояние

~~~bash
helm list -n monitoring
kubectl get pods,svc,pvc -n monitoring -o wide
kubectl get pods,svc,endpointslices -n msa-v3-drlivsie -o wide
kubectl get servicemonitor,prometheusrule -n msa-v3-drlivsie
~~~

[Вставить фактический вывод и краткий итог: метрики доступны, target UP, логи поступают в Loki,
дашборд отображает RPS/p95/5xx/logs, основной alert прошёл Pending/Firing/Inactive,
gRPC dependency восстановлена.]

## 15. Контрольные вопросы

1. Чем наблюдаемость отличается от набора готовых проверок мониторинга?
2. Как работает pull-модель Prometheus?
3. Какую задачу решает ServiceMonitor и почему в нём указывается имя порта?
4. Чем Counter отличается от Gauge?
5. Почему для p95 нужна Histogram, а не среднее значение?
6. Почему request ID нельзя использовать как label Prometheus и Loki?
7. Чем шаблон маршрута отличается от полного URL с идентификатором?
8. Почему пустой PromQL результат нельзя автоматически считать нулём?
9. Какова роль поля \`for\` в алерте?
10. Как различаются Pending, Firing и Inactive?
11. Почему сбор логов в шаблоне ограничен аннотацией Pod?
12. Какие данные нужно сопоставить, чтобы объяснить рост 5xx?
13. Чем одноузловая учебная схема Loki отличается от production развертывания?
14. Какие данные будут потеряны при удалении PVC?
15. Как в дальнейшем связать метрику и лог с распределённой трассировкой?

