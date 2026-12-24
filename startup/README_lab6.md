# Лабораторная работа № 6 — мониторинг FastAPI в k3s

Ветка: `lab6-v2`. Вариант: 3 — оповещения об обслуживании оборудования.

Мониторинг добавляется к работающему проекту ЛР5. Инструментируется только REST Facade
(`rest-facade`), который принимает `/api/v1/notices/{notice_id}` и вызывает gRPC.
Ресурсы ЛР4, PostgreSQL, `domain-grpc`, Nginx Gateway и существующий API не заменяются.

## 0. Получить актуальную ветку

На Linux Mint и в Ubuntu Server VM, из каталога репозитория:

~~~bash
git fetch origin
git switch lab6-v2 || git switch --track -c lab6-v2 origin/lab6-v2
git pull --ff-only origin lab6-v2
git branch --show-current
~~~

Последняя команда должна вывести `lab6-v2`.

## 1. Параметры варианта и стенда

| Параметр | Значение |
|---|---|
| Вариант | 3 — оповещения об обслуживании |
| Namespace приложения | `msa-v3-drlivsie` |
| Сервис для метрик | `rest-facade` |
| HTTP route | `/api/v1/notices/{notice_id}` |
| p95 latency | 0.30 секунды |
| Доля HTTP 5xx | 0.04 (4%) |
| Нагрузка | 120 запросов, параллелизм 6 |
| Monitoring namespace | `monitoring` |
| Сбор метрик | Prometheus + ServiceMonitor |
| Сбор логов | Alloy DaemonSet → Loki |
| UI | Grafana через port-forward |
| Retention Prometheus / Loki | 6 часов / 24 часа |

Проверить ноду, storage class и свободные ресурсы в Ubuntu VM:

~~~bash
kubectl cluster-info
kubectl get nodes -o wide
kubectl get storageclass
kubectl top nodes || true
free -h
df -h /
helm version
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl get svc rest-facade domain-grpc -n msa-v3-drlivsie -o wide
~~~

Перед мониторингом вернуть gRPC Deployment в штатное состояние после экспериментов ЛР5:

~~~bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0 TEST_FAIL_GET_ATTEMPTS=0
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
~~~

Проверить исходный HTTPS маршрут с Linux Mint:

~~~bash
curl -k -i -H 'X-Request-ID: lab6-baseline-01' \\
  https://alerts.lab.local/api/v1/notices/alert-001
~~~

Ожидается HTTP 200 и JSON с `id=alert-001`. Не выводить содержимое Secret и не добавлять
пароли, kubeconfig или registry token в Git.

## 2. Собрать и опубликовать инструментированный REST Facade

На Linux Mint, из корня репозитория:

~~~bash
docker login -u 9z9z9z9z

docker build \\
  -f rest_facade/Dockerfile \\
  -t 9z9z9z9z/maintenance-alert-facade:1.0.2 \\
  .

docker push 9z9z9z9z/maintenance-alert-facade:1.0.2
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-facade:1.0.2
~~~

Образ содержит `prometheus-client`, endpoint `/metrics`, Counter, Histogram, Gauge
и JSON request log. Запускается один Uvicorn worker в каждом Pod.

В Ubuntu VM, из корня актуального репозитория:

~~~bash
kubectl apply -f k8s/lab5/rest-facade.yaml
kubectl rollout status deployment/rest-facade -n msa-v3-drlivsie --timeout=180s
kubectl get pod -n msa-v3-drlivsie -l app=rest-facade --show-labels
~~~

У Pod REST Facade должна быть аннотация:

~~~yaml
observability.example/enabled: "true"
~~~

Ветка ЛР6 обновляет только REST Facade: image tag становится `1.0.2`, а Service сохраняет
имя порта `http` и метку `app.kubernetes.io/name: rest-facade`. Это нужно для ServiceMonitor
и фильтра Alloy.

## 3. Добавить Helm repositories

Выполнить в Ubuntu VM:

~~~bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
helm repo add grafana-community https://grafana-community.github.io/helm-charts --force-update
helm repo add grafana https://grafana.github.io/helm-charts --force-update
helm repo update
~~~

В этой ветке зафиксированы следующие версии chart:

| Release | Chart | Chart version |
|---|---|---:|
| monitoring | prometheus-community/kube-prometheus-stack | 96.9.5 |
| loki | grafana-community/loki | 21.6.5 |
| alloy | grafana/alloy | 1.17.0 |

Если Helm сообщает, что указанная версия отсутствует в подключенном репозитории, остановиться
и прислать точный текст ошибки. Не устанавливать произвольную версию без фиксации её в отчёте.

## 4. Установить Prometheus и Grafana

~~~bash
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install monitoring prometheus-community/kube-prometheus-stack \
  --version 96.9.5 \
  --namespace monitoring \
  --values helm/kube-prometheus-stack-values.yaml \
  --wait --timeout 10m
~~~

В values заданы:
- Prometheus с retention 6h и PVC через `local-path`;
- Grafana с PVC и Loki datasource;
- kube-state-metrics и node-exporter;
- отключены отдельные ServiceMonitor etcd, kube-controller-manager и kube-scheduler,
  для которых в k3s могут отсутствовать доступные endpoints;
- ServiceMonitor и PrometheusRule разрешены во всех namespaces.

## 5. Установить Loki и Alloy

~~~bash
helm upgrade --install loki grafana-community/loki \
  --version 21.6.5 \
  --namespace monitoring \
  --values helm/loki-values.yaml \
  --wait --timeout 10m

helm upgrade --install alloy grafana/alloy \
  --version 1.17.0 \
  --namespace monitoring \
  --values helm/alloy-values.yaml \
  --wait --timeout 10m
~~~

Loki работает в monolithic режиме с одной репликой и filesystem PVC. Alloy разворачивается
как DaemonSet и собирает только Pod с аннотацией
`observability.example/enabled: "true"`. Для production такая одноузловая схема не является
высокодоступной; в лабораторной используется для ограниченного набора учебных данных.

Проверить releases, Pod и PVC:

~~~bash
helm list -n monitoring
kubectl get pods -n monitoring -o wide
kubectl get svc,pvc -n monitoring
kubectl logs -n monitoring daemonset/alloy --tail=60
~~~

Ожидается Ready для Prometheus, Grafana, Loki gateway, Loki и Alloy. PVC должны иметь
состояние Bound. В логах Alloy не должно быть циклических ошибок отправки в Loki.

## 6. Применить ServiceMonitor, PrometheusRule и Grafana dashboard

Из корня репозитория в Ubuntu VM:

~~~bash
kubectl apply -f k8s/lab6/
kubectl get servicemonitor,prometheusrule -n msa-v3-drlivsie
kubectl get configmap rest-facade-observability-dashboard -n monitoring
~~~

ServiceMonitor выбирает Service `rest-facade` по метке `app.kubernetes.io/name`,
опрашивает именованный порт `http` по пути `/metrics` каждые 15 секунд и добавляет
labels `namespace` и `service` к временным рядам.

PrometheusRule содержит два правила:
- основной алерт p95 latency > 0.30 s;
- дополнительный алерт доли HTTP 5xx > 0.04.

Оба используют окно 2 минуты и `for: 1m`. Основной алерт необходимо показать в состояниях
Pending → Firing → Inactive. Дополнительный алерт должен быть загружен; его срабатывание
не обязательно.

## 7. Проверить /metrics и Prometheus Target

В первом терминале Ubuntu VM запустить port-forward:

~~~bash
kubectl port-forward -n msa-v3-drlivsie svc/rest-facade 18000:8000
~~~

Во втором терминале Ubuntu VM выполнить:

~~~bash
kubectl get deployment rest-facade -n msa-v3-drlivsie \
                          -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'

curl -i http://127.0.0.1:18000/metrics

curl -fsS http://127.0.0.1:18000/metrics | grep -E '^http_(requests_total|request_duration_seconds|requests_in_progress)'
~~~

В выводе должны присутствовать:
- `http_requests_total` — Counter завершенных запросов;
- `http_request_duration_seconds_bucket`, `_count`, `_sum` — Histogram;
- `http_requests_in_progress` — Gauge.

Для проверки Prometheus Target открыть Grafana или Prometheus и убедиться, что target
`rest-facade` имеет статус **UP**. После применения ServiceMonitor подождать не менее
двух интервалов scrape.

## 8. Открыть Grafana и Prometheus без публикации Service

Для доступа с Linux Mint выполнить port-forward в Ubuntu VM. Узнать актуальный IP VM:

~~~bash
hostname -I
~~~

В первом терминале Ubuntu VM:

~~~bash
kubectl port-forward --address 0.0.0.0 -n monitoring svc/monitoring-grafana 3000:80
~~~

На Linux Mint открыть в браузере:

~~~text
http://<IP-адрес-VM>:3000
~~~

Логин Grafana: `admin`. Получить пароль из Secret в Ubuntu VM:

~~~bash
kubectl get secret -n monitoring monitoring-grafana \
  -o jsonpath='{.data.admin-password}' | base64 --decode
printf '\\n'
~~~

Пароль не включать в скриншоты, отчет или Git. Не создавать Ingress или NodePort для Grafana,
Prometheus либо Loki.

Для отдельного интерфейса Prometheus, если он нужен, во втором терминале VM:

~~~bash
kubectl port-forward --address 0.0.0.0 -n monitoring \
  svc/monitoring-kube-prometheus-prometheus 9090:9090
~~~

Открыть на Linux Mint `http://<IP-адрес-VM>:9090`. Использовать только в приватной сети
виртуальной машины; не настраивать публикацию портов в Интернет. Остановить port-forward
сочетанием Ctrl+C.

В Grafana открыть:
- **Dashboards → Maintenance Alerts - Observability**;
- **Explore → Prometheus** для PromQL;
- **Explore → Loki** для LogQL.

В дашборде выбрать namespace `msa-v3-drlivsie` и service `rest-facade`.

## 9. PromQL и LogQL

RPS:

~~~promql
sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade"}[5m]))
~~~

p95 задержка только для GET уведомления:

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

Доля HTTP 5xx:

~~~promql
sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade",status=~"5.."}[5m]))
/
clamp_min(sum(rate(http_requests_total{namespace="msa-v3-drlivsie",service="rest-facade"}[5m])), 0.001)
~~~

Доступность target:

~~~promql
up{namespace="msa-v3-drlivsie",service="rest-facade"}
~~~

Логи сервиса:

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json
~~~

Логи конкретного HTTP запроса:

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json | request_id="lab6-metrics-01"
~~~

Все логи с HTTP 5xx:

~~~logql
{namespace="msa-v3-drlivsie",service="rest-facade"} | json | status_code >= 500
~~~

`request_id` и полный URL не являются labels ни Prometheus, ни Loki. Они остаются полями JSON
лога. В метриках применяется шаблон маршрута `/api/v1/notices/{notice_id}`, чтобы не создавать
ряд для каждого ID уведомления.

## 10. Базовая нагрузка — 120 запросов, параллелизм 6

Нагрузку направляем на Service REST Facade через port-forward, а не через Nginx Gateway:
Gateway ЛР5 имеет собственный лимит 10 запросов/с, который исказил бы замер p95 приложения.

Оставить port-forward из пункта 7 активным. Выполнять скрипт в Ubuntu VM, потому что адрес 127.0.0.1 относится к VM, где запущен kubectl port-forward. Команды можно запускать из Fish через `env`. В корне репозитория:

~~~bash
env BASE_URL=http://127.0.0.1:18000 \
  REQUEST_PATH=/api/v1/notices/alert-001 \
  REQUESTS=120 PARALLELISM=6 \
  ./scripts/generate-load.sh
~~~

Скрипт выводит количество HTTP-кодов, wall time, приблизительный RPS и клиентский p95.
Для отчета сохранять также RPS, p95 и 5xx ratio из Grafana/Prometheus. На дашборде видны
четыре панели: RPS, p95, доля 5xx и JSON logs.

## 11. Эксперимент: p95 alert Pending → Firing → Inactive

**Гипотеза:** при искусственной задержке gRPC 1000 ms вызов REST Facade будет завершаться
по deadline 300 ms, и p95 маршрута станет выше порога 0.30 секунды.

Задать задержку в обоих gRPC Pod:

~~~bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=1000 TEST_FAIL_GET_ATTEMPTS=0
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
~~~

Оставить port-forward REST Facade активным и повторить 120 запросов / 6 параллельных:

~~~bash
env BASE_URL=http://127.0.0.1:18000 \
  REQUEST_PATH=/api/v1/notices/alert-001 \
  REQUESTS=120 PARALLELISM=6 \
  ./scripts/generate-load.sh
~~~

В Prometheus открыть запрос p95 из раздела 9. В Prometheus **Alerts** или Grafana Alerting
наблюдать переход основного правила:
1. **Pending** — условие выше 0.30 секунды стало истинным;
2. **Firing** — условие сохранялось непрерывно не менее 1 минуты.

Окно выражения — 2 минуты. После появления Firing сохранить скриншот с именем алерта,
состоянием и временным диапазоном. Если p95 не выше порога, проверить именно ряд с route
`/api/v1/notices/{notice_id}`, а не снижать порог.

Сбросить задержку:

~~~bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0 TEST_FAIL_GET_ATTEMPTS=0
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
~~~

Повторить нагрузку с теми же параметрами. Дождаться, пока измерительное окно перестанет
содержать задержанные запросы и основной алерт станет **Inactive**. Сохранить скриншот
восстановления.

## 12. Эксперимент: отказ зависимости и восстановление

**Гипотеза:** после остановки реплик gRPC исчезнут Ready endpoints; REST Facade вернет 503,
а метрика доли 5xx и JSON-логи покажут отказ.

Оставить Deployment и Service на месте, изменить только число реплик:

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get endpointslices -n msa-v3-drlivsie \
  -l kubernetes.io/service-name=domain-grpc
~~~

В EndpointSlice не должно остаться Ready endpoints. Повторить нагрузку через port-forward:

~~~bash
env BASE_URL=http://127.0.0.1:18000 \
  REQUEST_PATH=/api/v1/notices/alert-001 \
  REQUESTS=120 PARALLELISM=6 \
  ./scripts/generate-load.sh
~~~

Ожидаются HTTP 503; в Prometheus должна возрасти доля 5xx, в Loki — JSON события
с теми же `request_id`, временем и `status_code=503`. Дополнительный 5xx alert
может перейти Pending/Firing, но это не обязательная часть варианта. Сопоставить
график с EndpointSlice и логами.

Восстановить gRPC:

~~~bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl get endpointslices -n msa-v3-drlivsie \
  -l kubernetes.io/service-name=domain-grpc
~~~

Повторить нагрузку. Должны появиться Ready endpoints и успешные HTTP 200. Восстановить
штатные настройки перед завершением:

~~~bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0 TEST_FAIL_GET_ATTEMPTS=0
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie --timeout=180s
kubectl get pods,svc,endpointslices -n msa-v3-drlivsie
~~~

Не заканчивать работу с нулем реплик.

## 13. Финальная проверка

~~~bash
helm list -n monitoring
kubectl get pods,svc,pvc -n monitoring -o wide
kubectl get servicemonitor,prometheusrule -n msa-v3-drlivsie
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl get endpointslices -n msa-v3-drlivsie
kubectl logs -n monitoring daemonset/alloy --tail=60
~~~

Проверить, что `rest-facade` и обе реплики `domain-grpc` Ready, а Alloy, Loki, Prometheus
и Grafana работают. Сохранить скриншоты Target Up, dashboard, PromQL/LogQL и трех состояний
основного alert. Не удалять PVC или namespace `monitoring`.

