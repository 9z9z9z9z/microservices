# Отчёт по лабораторной работе № 6
## Мониторинг микросервисов в k3s с Prometheus, Grafana, Loki и Alloy

**Выполнил:** Хомыженко · **Группа:** ПИН-21М · **Проверил:** Попов А. В.  
**Дата:** 24 декабря 2026 г. · **Вариант:** 3 — оповещения оборудования · **Ветка:** lab6-v2

## Аннотация

К микросервисному приложению из ЛР4–ЛР5 добавлен стек наблюдаемости Prometheus, Grafana, Loki и Alloy. Инструментирован REST Facade: введены Counter HTTP-запросов, Histogram длительности и Gauge in-progress, а также JSON-логи с request_id. Prometheus собирает метрики через ServiceMonitor, PrometheusRule содержит алерты по p95 и доле 5xx, Alloy собирает логи отмеченных аннотацией Pod и отправляет их в Loki. Выполнен тест искусственной задержки gRPC: 120 запросов завершились HTTP 504, client p95 составил 0.342677 s при пороге 0.30 s. При полном отказе gRPC быстрые 503 увеличивали 5xx ratio, но не обязательно увеличивали p95 — это показало различие сигналов latency и error rate.

## 1. Цель и вариант

Цель — сделать поведение FastAPI REST Facade наблюдаемым через метрики, структурированные логи и алерты, а затем провести контролируемые эксперименты по деградации и отказу зависимости. Инструментируется именно rest-facade, а не Nginx Gateway: нагрузка направляется напрямую на Facade, чтобы ограничение Gateway из ЛР5 не искажало p95 самого приложения.

| Параметр варианта 3 | Значение |
|---|---|
| Namespace приложения | msa-v3-drlivsie |
| Service | rest-facade |
| Route | /api/v1/notices/{notice_id} |
| Порог p95 | 0.30 s |
| Порог доли HTTP 5xx | 0.04 (4%) |
| Нагрузка | 120 запросов; concurrency 6 |
| Monitoring namespace | monitoring |
| Prometheus retention | 6h |
| Loki retention | 24h |

## 2. Архитектура наблюдаемости

REST Facade публикует /metrics и пишет структурированный JSON в stdout. ServiceMonitor выбирает Service и опрашивает порт http каждые 15 секунд; Prometheus хранит time series, выполняет PromQL и оценивает PrometheusRule. Параллельно Alloy DaemonSet обнаруживает Pod с annotation observability.example/enabled=true, извлекает ограниченный набор labels и JSON-полей, затем отправляет логи в Loki Gateway. Grafana объединяет datasource Prometheus и Loki.

~~~mermaid
flowchart LR
  A["REST Facade<br/>/metrics + JSON stdout"]
  A --> SM["ServiceMonitor<br/>15s scrape"]
  SM --> P["Prometheus<br/>Counter / Histogram / Gauge<br/>PromQL + PrometheusRule"]
  P --> G["Grafana<br/>Dashboard / Explore / Alerts"]
  A --> AL["Alloy DaemonSet<br/>Pod discovery + annotation filter<br/>JSON parsing"]
  AL --> L["Loki / LogQL"]
  L --> G
~~~

| Компонент | Chart / resource | Назначение |
|---|---|---|
| Prometheus + Grafana | kube-prometheus-stack 96.9.5 | Сбор метрик, alert rules, dashboard UI |
| Loki | grafana-community/loki 21.6.5 | Log storage/query |
| Alloy | grafana/alloy 1.17.0; DaemonSet | Kubernetes pod log discovery/shipper |
| ServiceMonitor | rest-facade / 15s /metrics | Scrape target registration |
| PrometheusRule | rest-facade-observability | p95 и 5xx алерты |
| Dashboard | Maintenance Alerts - Observability | RPS, p95, 5xx, JSON logs |

## 3. Метрики REST Facade

| Метрика | Тип | Labels / назначение |
|---|---|---|
| http_requests_total | Counter | method, route template, status; количество завершённых запросов |
| http_request_duration_seconds | Histogram | method, route template; длительность и buckets включают 0.30 s |
| http_requests_in_progress | Gauge | Количество запросов, находящихся в обработке |

Endpoint GET /metrics отдаёт Prometheus exposition format. Метрика /metrics не учитывается как пользовательский запрос. Raw URL с notice_id не используется как label: вместо него применяется template /api/v1/notices/{notice_id}. request_id, фактический path и pod остаются полями JSON-лога, чтобы не создавать высокую cardinality time series.

~~~bash
kubectl port-forward -n msa-v3-drlivsie svc/rest-facade 18000:8000
curl -fsS http://127.0.0.1:18000/metrics | grep -E '^http_(requests_total|request_duration_seconds|requests_in_progress)'
~~~

## 4. Структурированные логи и Alloy

REST Facade пишет в stdout одну JSON-запись на HTTP request. Поля включают timestamp, level, service, request_id, method, path, route, status_code, elapsed_ms и pod. Pod template Facade содержит observability.example/enabled: true. Alloy обнаруживает Pod через Kubernetes API и оставляет только помеченные annotation. В Loki ограниченные labels — namespace, service, pod, container, level; request_id не превращается в label.

**Диагностика установки Alloy.** В ходе первичной установки наблюдался CrashLoopBackOff контейнера config-reloader: reload endpoint на localhost пытался разрешиться через IPv6 ::1 и получал connection refused. Конфигурация была исправлена; далее Alloy работал как DaemonSet и отправлял логи в Loki. Это начальная ошибка установки, а не состояние финального стенда.

## 5. ServiceMonitor и PrometheusRule

| Объект | Фактические настройки |
|---|---|
| ServiceMonitor | rest-facade; namespace msa-v3-drlivsie; path /metrics; port http; interval 15s; scrapeTimeout 5s |
| Prometheus binding | Accepted=True; Prometheus monitoring-kube-prometheus-prometheus в namespace monitoring |
| Rule p95 | p95 latency > 0.30 s; window 2m; for 1m |
| Rule 5xx | HTTP 5xx ratio > 0.04; window 2m; for 1m |

В сохранённом YAML ServiceMonitor зафиксированы creationTimestamp 2026-12-24T12:15:29Z, Prometheus binding Accepted=True и Prometheus namespace monitoring. Это подтверждает принятие CR Prometheus Operator.

## 6. PromQL и LogQL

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

**Target availability и LogQL**

~~~promql
up{namespace="msa-v3-drlivsie",service="rest-facade"}
~~~

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json
{namespace="msa-v3-drlivsie",service="rest-facade"} | json | request_id="lab6-metrics-01"
~~~

Пустой vector в PromQL означает отсутствие подходящих series или совпадений селектора, а не численный ноль.

## 7. Grafana dashboard

Dashboard ConfigMap: k8s/lab6/dashboard-configmap.yaml. Название — Maintenance Alerts - Observability. Четыре панели: HTTP requests per second (RPS), p95 HTTP latency в секундах с линией порога 0.30, доля HTTP 5xx с порогом 0.04 и JSON logs из Loki. Grafana использовалась через port-forward, без публикации Service в Интернет.

## 8. Эксперимент 1 — Базовая нагрузка

Параметры варианта — 120 запросов и параллелизм 6. Нагрузка направлялась непосредственно на REST Facade через port-forward 18000:8000, чтобы rate limit Nginx Gateway из ЛР5 не искажал измерение p95.

В сохранённом отчёте/чате нет точных чисел базового прогона для количества HTTP 200, RPS и p95. Эти значения не подставляются из ожиданий. Доступны графики Grafana и фактический delayed-run. Для полностью количественной baseline таблицы необходимо добавить результат generate-load.sh при TEST_DELAY_MS=0 и соответствующий Prometheus p95/5xx на том же временном интервале.

## 9. Эксперимент 2 — Деградация latency и восстановление

**Гипотеза:** при TEST_DELAY_MS=1000 и deadline RPC 300 ms запросы будут превышать порог p95 0.30 s, а Facade вернёт 504. После сброса задержки и повторного запуска нагрузки latency вернётся ниже порога.

| Параметр | Фактическое значение |
|---|---:|
| TEST_DELAY_MS | 1000 ms |
| Deadline RPC | 300 ms |
| Число запросов | 120 |
| Concurrency | 6 |
| HTTP status | 504 — все 120 запросов |
| Wall time | 6.967 s |
| Approx. RPS | 17.22 |
| Client p95 | 0.342677 s |
| Recovery | TEST_DELAY_MS=0; screenshot Repaired_graphics.png |

Client p95 0.342677 s выше порога 0.30 s. Все 120 запросов получили 504 при искусственной задержке 1000 ms и общем deadline 300 ms. После сброса задержки выполнялась повторная нагрузка; скриншот восстановления сохранён как Repaired_graphics.png.

## 10. Эксперимент 3 — Отказ gRPC dependency

Domain-grpc Deployment был масштабирован до нуля, Ready endpoints исчезли. REST Facade продолжила отвечать 503 UNAVAILABLE; Prometheus 5xx сигнал увеличился. При этом p95 не обязательно увеличивался: быстрый отказ UNAVAILABLE может иметь малую длительность, поэтому метрика error ratio и latency отражают разные аспекты деградации. После восстановления двух gRPC реплик API снова возвращал 200.

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=domain-grpc
# нагрузка 120 / 6 напрямую на rest-facade
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
~~~

Сохранены скриншоты unavailable_dead.png и unavailable_logs.png. Точное распределение HTTP-кодов/число 503 в повторном outage-прогоне не сохранилось в доступном текстовом журнале; вывод фиксируется качественно: 503 наблюдались и доля 5xx выросла, без придумывания точного счётчика.

## 11. Диагностика и ограничения

| Симптом | Проверка | Объяснение / исправление |
|---|---|---|
| ServiceMonitor не появился | get svc -o yaml; describe servicemonitor | Сверить labels, port name, namespace selector |
| Target Down | Endpoints, path /metrics, Prometheus logs | Проверить endpoint Service и доступность metrics port |
| PromQL пустой | Запросить метрику без labels, осмотреть series labels | Пустой vector нельзя трактовать как численный ноль |
| Loki без логов | Pod annotation, Alloy logs, Loki gateway URL | Alloy отбирает только отмеченные Pod |
| JSON не парсится | Сравнить kubectl logs и исходную строку в Loki | Лог должен быть JSON без префикса/несовпадающих полей |
| p95 alert не срабатывает | Выполнить выражение как PromQL query; сверить labels и for | Проверить route label, threshold и окно |

## 12. Выводы

Инструментирование REST Facade и подключение к стеку Prometheus/Grafana/Loki/Alloy обеспечили наблюдение за частотой запросов, latency, error ratio и структурированными логами. При искусственной задержке 1000 ms получили 120 ответов 504 и client p95 0.342677 s, то есть выше порога варианта. При полном отказе gRPC быстрые 503 увеличили 5xx ratio, но не обязательно p95 — этот результат демонстрирует необходимость анализировать несколько сигналов, а не один агрегат. Идентификаторы запросов и конкретные URL остаются полями логов, а не labels метрик.

## 13. Ответы на контрольные вопросы

1. **Чем observability отличается от health checks?** Health check отвечает на заранее заданный вопрос о доступности/готовности. Observability позволяет выводить внутреннее состояние системы из коррелированных metrics, logs и traces.
2. **Как работает pull-модель Prometheus?** Prometheus периодически обращается к HTTP endpoint target (scrape), получает метрики и записывает временные ряды со временем и labels.
3. **Что делает ServiceMonitor и зачем имя порта?** ServiceMonitor — CRD Prometheus Operator, описывает selector Service, namespace scope и scrape. Именованный порт стабильно сопоставляет endpoint с портом Service.
4. **Counter и Gauge?** Counter монотонно растёт (сброс при перезапуске процесса возможен); Gauge может увеличиваться и уменьшаться и описывает текущее состояние.
5. **Почему Histogram для p95, не average?** Среднее скрывает хвост распределения; Histogram собирает buckets и позволяет оценить квантиль p95 в агрегированном наборе Pod.
6. **Почему request ID нельзя использовать как label?** Уникальный ID создаёт почти один временной ряд на событие, увеличивает cardinality и нагрузку TSDB. ID хранится в log field.
7. **Template route и полный URL?** Template /api/v1/notices/{notice_id} ограничивает число label combinations; полный URL содержит уникальный notice_id и даёт высокую кардинальность.
8. **Почему пустой PromQL результат не ноль?** Пустой vector означает отсутствие подходящих series/данных/selector match. Численный ноль — существующая серия со значением 0.
9. **Роль for в alert rule?** Условие должно оставаться истинным непрерывно в течение for duration, прежде чем правило перейдёт из Pending в Firing.
10. **Pending, Firing, Inactive?** Pending — условие истинно, for ещё не выдержан; Firing — условие выдержано в течение for; Inactive — выражение стало ложным или перестало возвращать активную серию.
11. **Почему Alloy фильтрует Pod по annotation?** Annotation opt-in ограничивает сбор логов выбранными сервисами и снижает объём/шум.
12. **Что сопоставить для объяснения роста 5xx?** Время и rate запросов, status labels, request_id в Loki, endpoint/service state, события Kubernetes, логи gRPC dependency и значения PromQL на тот же интервал.
13. **Loki monolithic single-node vs production?** Учебная single-binary/file-system схема проста, но имеет ограниченную доступность и масштабирование. Production может использовать distributed components, object storage, replicated ingestion и HA.
14. **Что теряется при удалении PVC?** Данные связанного PV могут быть удалены или потеряны в зависимости от reclaim policy и provisioner. Удаление Pod само по себе обычно не удаляет PVC.
15. **Как связать метрику и лог с трассировкой?** Добавить OpenTelemetry/Tempo, использовать trace_id/span_id в JSON логах и exemplar в histogram; нужен общий trace context.

## Приложение. Скриншоты

Оригиналы находятся в каталоге imgs ветки lab6-v2:

| Файл | Подтверждение |
|---|---|
| [Prometheus_example.png](../imgs/Prometheus_example.png) | ServiceMonitor и target status |
| [LogQL_example.png](../imgs/LogQL_example.png) | JSON logs in Loki |
| [observability_example.png](../imgs/observability_example.png) | RPS, p95, 5xx и logs |
| [24.12.1652.png](../imgs/24.12.1652.png) | 120 x 504, p95 above threshold |
| [Repaired_graphics.png](../imgs/Repaired_graphics.png) | Dashboard after removing delay |
| [unavailable_dead.png](../imgs/unavailable_dead.png) | Fast UNAVAILABLE / 503 |
| [unavailable_logs.png](../imgs/unavailable_logs.png) | Correlated error logs |

**Что дополнить перед сдачей:** точный вывод generate-load.sh для штатного baseline и Prometheus p95/5xx на том же интервале; временные отметки Pending → Firing → Inactive для основного alert. Числа не следует выдумывать, если их нет в сохранённых материалах.
