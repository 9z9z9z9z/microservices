# Отчёт по лабораторной работе № 4

**Тема:** Развёртывание односерверного кластера Kubernetes на k3s и публикация микросервисного приложения.  
**Вариант:** 3 — оповещения об обслуживании оборудования.  
**Namespace:** `msa-v3-drlivsie`.

> Это рабочий шаблон отчёта. Поля в квадратных скобках и доказательства выполнения нужно заполнить фактическими результатами после запуска сценариев из `startup/README_lab4.md`. Не вставляйте секреты или kubeconfig.

## 1. Параметры Linux VM и версии ПО

| Параметр | Фактическое значение |
|---|---|
| Гипервизор | KVM/QEMU |
| ОС | Ubuntu Server 24.04.5 LTS |
| Kernel | Linux 6.8.0-163-generic (зафиксировано при подготовке VM) |
| Архитектура | x86-64 |
| CPU | 2 vCPU |
| RAM | около 4 GiB |
| Виртуальный диск | 30 GiB |
| Hostname VM | 9z9z9z9z |
| IP VM на момент подготовки | 192.168.122.211; перепроверить перед демонстрацией |
| k3s | [вывести `k3s --version`] |
| Kubernetes server | [вывести `kubectl version`] |
| kubectl client | [вывести `kubectl version`] |
| Docker Engine на Linux Mint | 29.9.3 |
| Docker Buildx | 0.39.0 |

Вставить фактический вывод `kubectl get nodes -o wide` и сведения об установленной ноде.

## 2. Архитектура запроса и Kubernetes-объекты

Маршрут запроса:

```text
Браузер
  -> IP VM:80
  -> Traefik Ingress Controller
  -> Ingress alerts.lab.local
  -> Service proxy
  -> Pod Nginx
       -> Service frontend -> Pod React/Nginx
       -> Service backend  -> 2 FastAPI Pod
                                 -> Service db
                                 -> PostgreSQL StatefulSet db-0
                                 -> PVC data-db-0 (local-path)
```

| Компонент | Kubernetes-объекты | Реплики | Назначение |
|---|---|---:|---|
| Входящий HTTP | Traefik (системный), Ingress `app` | системный | Вход по host `alerts.lab.local` |
| Proxy | Deployment, ClusterIP Service, ConfigMap | 1 | Nginx gateway |
| Frontend | Deployment, ClusterIP Service | 1 | React UI |
| Backend | Deployment, ClusterIP Service | 2 | FastAPI API |
| Database | StatefulSet, headless Service, PVC | 1 | PostgreSQL с постоянным хранилищем |
| Конфигурация | ConfigMap `app-config`, Secret `db-secret` | — | Параметры БД и пароль |

## 3. Docker Hub repositories и теги

- Backend: https://hub.docker.com/r/9z9z9z9z/maintenance-alert-backend/tags
- Frontend: https://hub.docker.com/r/9z9z9z9z/maintenance-alert-frontend/tags

Использованные образы:
- `docker.io/9z9z9z9z/maintenance-alert-backend:1.0.0`
- `docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1`
- `docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.0`
- `docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.1`

Приложить снимок страницы Tags для двух репозиториев и фактические digest образов. Указать, различаются ли digest для тегов backend 1.0.0/1.0.1.

## 4. Kubernetes manifests

В репозитории в каталоге `k8s/` находятся:

- `00-namespace.yaml`
- `01-app-config.yaml`
- `02-database.yaml`
- `03-backend.yaml`
- `04-frontend.yaml`
- `05-proxy-config.yaml`
- `06-proxy.yaml`
- `07-ingress.yaml`

Secret `db-secret` создан командой в namespace и в Git не хранится. Kubeconfig в Git не хранится.

## 5. Состояние кластера и ресурсов

Вставить фактический вывод:

```bash
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get all -n msa-v3-drlivsie
kubectl get ingress,pvc,configmap -n msa-v3-drlivsie
kubectl get services,endpointslices -n msa-v3-drlivsie
```

Приложить снимки терминала, подтверждающие Ready/Running и Bound.

## 6. Упражнения Pod и ReplicaSet

**Самостоятельный Pod:** [описать результат создания, проверки и удаления `backend-pod-exercise`; пояснить, что самостоятельный Pod не восстанавливается контроллером.]

**ReplicaSet:** [приложить вывод до удаления Pod, после самовосстановления, при масштабировании до 3 и обратно до 2.]

## 7. Deployment: самовосстановление, масштабирование, rolling update и rollback

**Self-healing:** [указать удалённый Pod, новый Pod и изменившийся Pod IP.]

**Scaling:** [зафиксировать результаты scale 2 → 3 → 2.]

**Rolling update:** [указать image 1.0.0 → 1.0.1, вывод rollout status/history и состояние ReplicaSet.]

**Rollback:** [зафиксировать результат `kubectl rollout undo` и активную ревизию.]

Приложить снимки вывода команд из `startup/README_lab4.md`.

## 8. Ingress и сквозной UI/API сценарий

Host: `alerts.lab.local`  
UI: `http://alerts.lab.local/`  
API: `http://alerts.lab.local/api/alerts`

[Вставить скриншот UI и фактический вывод curl с Host header для /, /api/health/live, /api/health/ready и /api/alerts.]

Описать создание новой записи через интерфейс и её получение через API.

## 9. PostgreSQL PVC и сохранность данных

PVC: `data-db-0`, StorageClass: `local-path`, запрос: 2Gi, режим: ReadWriteOnce.

[Указать тестовую запись, созданную через UI. Приложить SQL-вывод до удаления Pod db-0 и после его пересоздания. Подтвердить, что PVC остался Bound и запись сохранилась.]

## 10. Диагностика ошибки

Сценарий: намеренно неверный тег образа Nginx, состояние ErrImagePull/ImagePullBackOff.

- get: [фактический вывод]
- describe: [события и причина]
- logs/events: [фактический вывод; при невозможности запуска контейнера логи приложения могут отсутствовать]
- исправление: переход на `nginx:stable-alpine`
- повторная проверка: [Running и успешные логи]

## 11. Остановка приложения и сохранение данных

[Зафиксировать scale всех Deployment и StatefulSet до нуля, наличие PVC после остановки и повторный запуск. Namespace и PVC при остановке не удалялись.]

## 12. Вывод

[Сформулировать вывод по фактически выполненным опытам: установка k3s, работа Deployment/ReplicaSet, Service/DNS, ConfigMap/Secret, StatefulSet/PVC и Ingress; отметить ограничения односерверного кластера.]
