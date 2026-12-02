# Отчёт по лабораторной работе № 4

## Тема и цель

**Тема:** развёртывание односерверного кластера Kubernetes на k3s и публикация микросервисного приложения.

**Цель:** перенести приложение ЛР № 3 (сервис оповещений об обслуживании оборудования, **вариант 3**) в кластер k3s, освоить базовые средства Kubernetes и продемонстрировать самовосстановление, масштабирование, обновление/откат и сохранность данных.

**Параметры варианта:**

| Параметр | Значение |
|---|---|
| Предметная область | Оповещения об обслуживании |
| Учебный host | `alerts.lab.local` |
| Проверяемый путь | `/api/alerts` |
| Namespace | `msa-v3-9z9z9z9z` |
| Общий label | `app.kubernetes.io/part-of: alert-service` |

## Параметры среды

Заполняется по факту на ноде (`hostnamectl`, `uname -m`, `cat /etc/os-release`, `nproc`, `free -h`, `df -h /`, `ip -br address`):

| Параметр | Значение |
|---|---|
| ОС / архитектура | _Ubuntu Server 24.04 LTS, x86_64 (уточнить)_ |
| vCPU / RAM / диск | _уточнить_ |
| IP ноды | _уточнить_ |
| Версия k3s | _вывод `k3s --version`_ |
| Версия Kubernetes | _вывод `kubectl version`_ |
| Версия kubectl | _вывод `kubectl version --client`_ |

## Целевая архитектура и таблица Kubernetes-объектов

Маршрут пользовательского запроса:

```
браузер → IP ноды:80 → Traefik Ingress (alerts.lab.local) → Service proxy →
Pod Nginx → Service frontend (статика) или Service backend (/api/*) →
backend Pod → Service db → PostgreSQL Pod → PVC (local-path)
```

| Компонент | Kubernetes-ресурс | Реплики | Доступ | Манифест |
|---|---|---|---|---|
| Traefik | встроенный ingress controller k3s | системный | 80/443 ноды | — |
| proxy | Deployment + Service + ConfigMap `proxy-config` | 1 | ClusterIP :80 | `k8s/05-proxy-config.yaml`, `k8s/06-proxy.yaml` |
| frontend | Deployment + Service | 1 | ClusterIP :80 | `k8s/04-frontend.yaml` |
| backend | Deployment + Service | 2 | ClusterIP :8000 | `k8s/03-backend.yaml` |
| db | StatefulSet + headless Service + PVC 2Gi | 1 | только внутри кластера | `k8s/02-database.yaml` |
| конфигурация | ConfigMap `app-config` | — | — | `k8s/01-app-config.yaml` |
| пароль БД | Secret `db-secret` | — | — | создаётся интерактивно, в Git не хранится |
| вход | Ingress `app` (class `traefik`, host `alerts.lab.local`) | — | :80 | `k8s/07-ingress.yaml` |
| namespace | Namespace `msa-v3-9z9z9z9z` | — | — | `k8s/00-namespace.yaml` |

Ключевые решения:

- внешний доступ — только через Ingress; proxy, frontend, backend, db общаются по DNS-именам Service;
- конфигурация Nginx gateway отличается от Compose-версии: resolver `kube-dns.kube-system` вместо Docker DNS `127.0.0.11`; логика rewrite `/api/* → /*` и заголовок `X-Forwarded-Prefix` сохранены;
- backend реплицирован (2 реплики), состояние — только в PostgreSQL;
- probes backend: readiness `/health/ready` (зависит от БД), liveness `/health/live` (БД не проверяет — кратковременная недоступность PostgreSQL не должна перезапускать backend);
- PostgreSQL — StatefulSet с `volumeClaimTemplates` на StorageClass `local-path` (ReadWriteOnce, 2Gi).

## Образы Docker Hub

| Образ | Теги |
|---|---|
| `docker.io/9z9z9z9z/alert-service-backend` | `1.0.0`, `1.0.1` |
| `docker.io/9z9z9z9z/alert-service-frontend` | `1.0.0` |
| `postgres:16-alpine`, `nginx:stable-alpine` | официальные |

Публикация (backend собирается из корня репозитория, frontend — из `alert_service/frontend`):

```bash
docker login
docker build -f alert_service/backend/Dockerfile -t 9z9z9z9z/alert-service-backend:1.0.0 .
docker build -t 9z9z9z9z/alert-service-frontend:1.0.0 ./alert_service/frontend
docker push 9z9z9z9z/alert-service-backend:1.0.0
docker push 9z9z9z9z/alert-service-frontend:1.0.0
# исправленная версия для rolling update:
docker build -f alert_service/backend/Dockerfile -t 9z9z9z9z/alert-service-backend:1.0.1 .
docker push 9z9z9z9z/alert-service-backend:1.0.1
```

_Скриншот страницы Tags в Docker Hub: вставить._

## Развёртывание

kubectl настроен на k3s без `sudo`: kubeconfig скопирован в `~/.kube/config` (`sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && sudo chown $USER:$USER ~/.kube/config`), в `~/.bashrc` добавлен `export KUBECONFIG="$HOME/.kube/config"`.

```bash
# 1. Namespace создаётся из манифеста; Secret — интерактивно, в Git не сохраняется:
kubectl apply -f k8s/00-namespace.yaml
read -s DB_PASSWORD
kubectl -n msa-v3-9z9z9z9z create secret generic db-secret \
  --from-literal=POSTGRES_PASSWORD="$DB_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f -
unset DB_PASSWORD

# 2. Применение манифестов:
kubectl apply -f k8s/
kubectl -n msa-v3-9z9z9z9z wait --for=condition=Available deployment/backend --timeout=180s
kubectl -n msa-v3-9z9z9z9z wait --for=condition=Available deployment/frontend --timeout=180s
kubectl -n msa-v3-9z9z9z9z wait --for=condition=Available deployment/proxy --timeout=180s
kubectl -n msa-v3-9z9z9z9z rollout status statefulset/db --timeout=180s
```

Вывод `get nodes`, `get pods -A`, `get all -n msa-v3-9z9z9z9z`, `get ingress,pvc,configmap -n msa-v3-9z9z9z9z`: _вставить._

## Сценарии проверки

Все сценарии автоматизированы скриптом [`k8s/verify.sh`](../k8s/verify.sh) (запуск: `NODE_IP=<ip-ноды> ./k8s/verify.sh`). Ниже — сценарии и ожидаемые результаты; фактический вывод вставляется после прогона.

1. **Готовность.** Все прикладные Pod `READY 1/1`, backend имеет 2 реплики.
2. **Доступ через Ingress.** `curl -H "Host: alerts.lab.local" http://<node-ip>/` возвращает главную страницу; `.../api/alerts` — JSON со списком алертов. Прямой доступ к Pod IP не используется.
3. **Сквозной сценарий.** `POST /api/alerts` (`{"alert_code":"pump-99","description":"VIBRATION","severity":"warning"}`) → 201; запись видна через `kubectl exec db-0 -- psql -U alerts -d alerts -c "SELECT ..."`.
4. **Self-healing Deployment.** После `kubectl delete pod <backend-pod>` Deployment восстанавливает число реплик до 2.
5. **Стабильность DNS.** `nslookup backend` из временного Pod возвращает один и тот же ClusterIP при смене Pod IP; EndpointSlice обновляет адреса.
6. **Масштабирование.** `kubectl scale deployment backend --replicas=3` → 3 Pod, затем обратно до 2; изменения видны в Deployment и ReplicaSet.
7. **Rolling update.** `kubectl set image deployment/backend backend=docker.io/9z9z9z9z/alert-service-backend:1.0.1` проходит без простоя (`maxUnavailable: 0`, `maxSurge: 1`); `rollout history` показывает две ревизии.
8. **Откат.** `kubectl rollout undo deployment/backend` возвращает ревизию с тегом `1.0.0`.
9. **Сохранность данных.** После `kubectl delete pod db-0` StatefulSet пересоздаёт `db-0`, PVC `data-db-0` остаётся `Bound`, ранее созданный алерт читается из БД.
10. **Остановка приложения** не требует удаления namespace или PVC (`kubectl delete -f k8s/` оставляет PVC до явного удаления).

Фактический вывод по каждому пункту: _вставить._

## Учебные упражнения (Pod и ReplicaSet)

Перед развёртыванием проекта выполнены упражнения из методички:

- одиночный Pod `backend-pod`: после `kubectl delete pod` **не восстанавливается** — у Pod нет контроллера, поддерживающего желаемое число реплик;
- ReplicaSet `backend-rs` (2 реплики): после удаления одного Pod контроллер создаёт замену; `kubectl scale rs` меняет число реплик. В итоговом проекте ReplicaSet напрямую не создаётся — им управляет Deployment, иначе контроллеры могут конфликтовать за Pod с одинаковыми labels.

## Разбор одной ошибки

_Вставить: симптом → `kubectl get pods` → `describe pod` → `logs`/`events` → причина → исправление → подтверждение._
(Типичный пример для отчёта: `ImagePullBackOff` из-за отсутствующего тега, либо Service без endpoints из-за несовпадения selector/labels.)

## Выводы

_Заполняется после защиты: подтверждены самовосстановление Deployment/StatefulSet, декларативное обновление и откат, DNS-стабильность Service, сохранность данных на PVC, доступ только через Ingress._

## Очистка

```bash
kubectl delete -f k8s/
kubectl get pvc -n msa-v3-9z9z9z9z
# PVC удалять только после подтверждения, что данные не нужны:
kubectl delete namespace msa-v3-9z9z9z9z
```
