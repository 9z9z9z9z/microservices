# Отчёт по лабораторной работе № 4

**Тема:** Развёртывание односерверного кластера Kubernetes на k3s и публикация микросервисного приложения.  
**Вариант:** 3 — оповещения об обслуживании оборудования.  
**Namespace:** `msa-v3-drlivsie`.  
**Ветка проекта:** `lab4-v2`.

> Это отчёт с описанием экспериментов и командами для их воспроизведения. Фактические результаты, выводы команд, скриншоты и значения IP/UID заполняются после выполнения экспериментов. Не подменяйте результаты ожидаемыми значениями. Не вставляйте пароль БД, содержимое Secret, kubeconfig, Docker access token или приватные ключи.

## 1. Параметры Linux VM и версии ПО

| Параметр | Значение стенда |
|---|---|
| Гипервизор | KVM/QEMU |
| ОС | Ubuntu Server 24.04.5 LTS |
| Kernel | Linux 6.8.0-163-generic (на момент подготовки VM) |
| Архитектура | x86-64 |
| CPU | 2 vCPU |
| RAM | около 4 GiB |
| Виртуальный диск | 30 GiB |
| Hostname VM | 9z9z9z9z |
| IP VM при первоначальной настройке | 192.168.122.211; проверить перед испытаниями |
| k3s | [вставить вывод `k3s --version`] |
| Kubernetes server | [вставить вывод `kubectl version`] |
| kubectl client | [вставить вывод `kubectl version`] |
| Docker Engine на Linux Mint | 29.9.3 |
| Docker Buildx | 0.39.0 |

Фактические сведения о VM и ноде:

```bash
hostnamectl
uname -m
nproc
free -h
df -h /
kubectl version
kubectl get nodes -o wide
```

**Результат:** [вставить вывод команд или снимок терминала; указать фактические версии и IP ноды.]

## 2. Архитектура запроса и Kubernetes-объекты проекта

Маршрут пользовательского запроса:

```text
Браузер
  -> IP ноды VM:80
  -> Traefik Ingress Controller (k3s)
  -> Ingress app, host alerts.lab.local
  -> Service proxy (ClusterIP)
  -> Pod Nginx
       -> /       -> Service frontend -> Pod React/Nginx
       -> /api/*  -> Service backend  -> 2 FastAPI Pod
                                           -> Service db
                                           -> PostgreSQL StatefulSet db-0
                                           -> PVC data-db-0 (local-path)
```

| Компонент | Kubernetes-объекты | Реплики | Назначение |
|---|---|---:|---|
| Входящий HTTP | Traefik (системный), Ingress `app` | системный | Приём HTTP-запросов по host `alerts.lab.local` |
| Proxy | Deployment, ClusterIP Service, ConfigMap | 1 | Nginx gateway; маршрутизация UI и API |
| Frontend | Deployment, ClusterIP Service | 1 | React-интерфейс |
| Backend | Deployment, ClusterIP Service | 2 | FastAPI и API оповещений |
| Database | StatefulSet, headless Service, PVC | 1 | PostgreSQL с постоянным хранилищем |
| Конфигурация | ConfigMap `app-config`, Secret `db-secret` | — | Параметры подключения к БД и пароль |

**Результат:** [вставить схему/скриншот фактических ресурсов; при необходимости скорректировать таблицу по выводу kubectl.]

## 3. Docker Hub repositories и версии образов

Репозитории Docker Hub:

- Backend: https://hub.docker.com/r/9z9z9z9z/maintenance-alert-backend/tags
- Frontend: https://hub.docker.com/r/9z9z9z9z/maintenance-alert-frontend/tags

Используемые образы проекта:

- `docker.io/9z9z9z9z/maintenance-alert-backend:1.0.0`
- `docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1`
- `docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.0`
- `docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.1`

Проверка опубликованных тегов выполняется на Linux Mint:

```bash
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-backend:1.0.0
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.0
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.1
```

Проверка образов, указанных в Pod template Kubernetes:

```bash
kubectl get deployment backend frontend -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image
grep -R "image:" k8s/
```

**Результат:** [вставить digest/tag из Docker Hub и вывод команд. Указать, совпадают ли digest тегов 1.0.0 и 1.0.1. Если digest одинаковый, отметить, что теги указывают на один и тот же образ и функциональное изменение между версиями не подтверждено.]

## 4. Состав Kubernetes manifests и безопасность

В каталоге `k8s/` находятся следующие манифесты:

- `00-namespace.yaml` — Namespace;
- `01-app-config.yaml` — ConfigMap приложения;
- `02-database.yaml` — headless Service, PostgreSQL StatefulSet и шаблон PVC;
- `03-backend.yaml` — backend Deployment и Service;
- `04-frontend.yaml` — frontend Deployment и Service;
- `05-proxy-config.yaml` — конфигурация Nginx в ConfigMap;
- `06-proxy.yaml` — proxy Deployment и Service;
- `07-ingress.yaml` — Ingress.

Secret `db-secret` создаётся отдельно в кластере и в Git не хранится. Kubeconfig, пароли и токены в репозиторий не добавляются.

Проверка основных объектов:

```bash
kubectl get namespace msa-v3-drlivsie
kubectl get configmap -n msa-v3-drlivsie
kubectl get secret db-secret -n msa-v3-drlivsie
kubectl get deployments,statefulsets,services,ingress,pvc -n msa-v3-drlivsie
```

Для отчёта не выполнять команду, которая раскрывает содержимое Secret.

**Результат:** [вставить вывод проверок без содержимого Secret.]

## 5. Исходное состояние кластера и приложения

Сбор фактического состояния после применения манифестов:

```bash
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get all -n msa-v3-drlivsie
kubectl get ingress,pvc,configmap -n msa-v3-drlivsie
kubectl get services,endpointslices -n msa-v3-drlivsie
kubectl get events -n msa-v3-drlivsie --sort-by=.lastTimestamp
```

**Результат:** [вставить вывод. Указать количество прикладных Pod, их READY/STATUS, число backend-реплик, статус StatefulSet и PVC.]

## 6. Учебные упражнения с Pod и ReplicaSet

Эти упражнения относятся к отдельному учебному разделу методички. Они дополняют сценарии проверки из раздела 7 отчёта.

### 6.1. Самостоятельный Pod

Перед запуском должны существовать namespace, ConfigMap `app-config` и Secret `db-secret`; PostgreSQL должен быть доступен. Манифест `startup/lab4-pod.yaml` использует опубликованный backend-образ.

```bash
kubectl apply -f startup/lab4-pod.yaml
kubectl get pod backend-pod-exercise -o wide
kubectl describe pod backend-pod-exercise
kubectl logs backend-pod-exercise --tail=100
kubectl port-forward pod/backend-pod-exercise 18000:8000
```

В другом терминале проверить liveness:

```bash
curl -i http://127.0.0.1:18000/health/live
```

Остановить port-forward сочетанием Ctrl+C, затем удалить Pod:

```bash
kubectl delete -f startup/lab4-pod.yaml
kubectl get pods
```

**Результат:** [вставить состояние Pod до удаления и вывод после удаления. Объяснить, почему самостоятельный Pod не создаётся повторно: у него нет контроллера, поддерживающего желаемое число реплик.]

### 6.2. ReplicaSet: self-healing и масштабирование

```bash
kubectl apply -f startup/lab4-replicaset.yaml
kubectl get rs,pods -l app=backend-rs-exercise -o wide
```

Удалить один Pod, подставив его фактическое имя:

```bash
kubectl delete pod <имя-pod> -n msa-v3-drlivsie
kubectl get rs,pods -l app=backend-rs-exercise -o wide -w
```

После создания замещающего Pod остановить наблюдение сочетанием Ctrl+C. Масштабировать ReplicaSet:

```bash
kubectl scale rs backend-rs-exercise --replicas=3
kubectl get rs,pods -l app=backend-rs-exercise
kubectl scale rs backend-rs-exercise --replicas=2
kubectl get rs,pods -l app=backend-rs-exercise
```

Удалить учебный ReplicaSet до экспериментов с Deployment:

```bash
kubectl delete -f startup/lab4-replicaset.yaml
kubectl get rs,pods -l app=backend-rs-exercise
```

**Результат:** [вставить вывод до удаления Pod, после восстановления, при масштабировании до 3 и обратно до 2. Отметить, что ReplicaSet восстановил требуемое число Pod.]

## 7. Сценарии проверки работы (эксперименты по ТЗ)

В этом разделе перечислены все проверки из раздела «Сценарии проверки работы» методических указаний. Для каждого опыта приведены команды и поле для фактического результата.

### Эксперимент 1. Все прикладные Pod имеют READY 1/1; backend имеет не менее двух реплик

Получить список прикладных Pod и контроллеров:

```bash
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl get deployments,statefulsets -n msa-v3-drlivsie
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/part-of=maintenance-alerts
```

Проверить доступность Deployment:

```bash
kubectl wait --for=condition=Available deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl wait --for=condition=Available deployment/frontend -n msa-v3-drlivsie --timeout=180s
kubectl wait --for=condition=Available deployment/proxy -n msa-v3-drlivsie --timeout=180s
kubectl rollout status statefulset/db -n msa-v3-drlivsie --timeout=180s
```

**Результат:** [вставить вывод. Подтвердить READY 1/1 у каждого прикладного Pod и не менее двух READY-реплик backend.]

### Эксперимент 2. Главная страница и API доступны через host Ingress, а не через Pod IP

Узнать IP ноды в Ubuntu VM:

```bash
hostname -I
kubectl get ingress app -n msa-v3-drlivsie -o wide
```

На рабочей станции Linux Mint задать фактический IP VM и выполнить запросы через host Ingress (не использовать IP Pod):

```bash
NODE_IP=192.168.122.211
curl -i -H 'Host: alerts.lab.local' "http://$NODE_IP/"
curl -i -H 'Host: alerts.lab.local' "http://$NODE_IP/api/health/live"
curl -i -H 'Host: alerts.lab.local' "http://$NODE_IP/api/health/ready"
curl -i -H 'Host: alerts.lab.local' "http://$NODE_IP/api/alerts"
```

Для доступа по имени в браузере добавить на Linux Mint в `/etc/hosts` строку с актуальным IP VM:

```text
192.168.122.211 alerts.lab.local
```

Открыть `http://alerts.lab.local/` и `http://alerts.lab.local/api/alerts`.

**Результат:** [вставить статусы HTTP и краткие ответы curl; приложить снимок интерфейса. Указать, что проверка выполнена через Ingress host alerts.lab.local.]

### Эксперимент 3. Создание ресурса через frontend приводит к записи в PostgreSQL

Через веб-интерфейс создать новое оповещение с уникальным кодом, например `k8s-test-001`. Заполнить обязательные поля и сохранить запись.

Проверить, что запись возвращается через внешний API:

```bash
curl -i -H 'Host: alerts.lab.local' "http://$NODE_IP/api/alerts"
```

Проверить наличие созданной записи непосредственно в PostgreSQL. Вместо `k8s-test-001` подставить фактический уникальный код:

```bash
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c "SELECT id, alert_code, description, severity, status, created_at FROM alerts WHERE alert_code = 'k8s-test-001';"
```

**Результат:** [указать код созданного оповещения; приложить ответ API и SQL-строку, подтверждающие запись в PostgreSQL.]

### Эксперимент 4. Deployment восстанавливает число реплик после удаления backend Pod

Зафиксировать исходное состояние backend Pod:

```bash
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide
kubectl get deployment backend -n msa-v3-drlivsie
```

Удалить один из двух backend Pod, подставив его имя из предыдущего вывода:

```bash
kubectl delete pod <имя-backend-pod> -n msa-v3-drlivsie
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide -w
```

После появления нового Pod остановить наблюдение сочетанием Ctrl+C и проверить Deployment:

```bash
kubectl get deployment backend -n msa-v3-drlivsie
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
```

**Результат:** [указать удалённый Pod, созданный взамен Pod и итоговое число READY-реплик.]

### Эксперимент 5. Service backend сохраняет DNS-адрес, хотя Pod IP изменяется

До удаления Pod зафиксировать ClusterIP Service и адреса backend Pod:

```bash
kubectl get service backend -n msa-v3-drlivsie -o wide
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=backend -o wide
```

После выполнения эксперимента 4 повторить те же команды и сравнить ClusterIP Service и IP Pod.

Проверить разрешение DNS-имени Service из временного Pod:

```bash
kubectl run dns-test -n msa-v3-drlivsie --rm -it --restart=Never --image=busybox:1.36 -- nslookup backend
```

**Результат:** [сравнить ClusterIP и DNS-имя backend до/после; указать изменившиеся Pod IP и адреса EndpointSlice. Подтвердить, что DNS-имя Service осталось прежним.]

### Эксперимент 6. Масштабирование backend до трёх и обратно до двух реплик

Исходное состояние:

```bash
kubectl get deployment,rs,pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

Масштабирование до трёх реплик:

```bash
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=3
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl get deployment,rs,pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

Возврат к двум репликам:

```bash
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl get deployment,rs,pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

**Результат:** [вставить вывод после каждого изменения; сравнить DESIRED/CURRENT/READY у Deployment и ReplicaSet.]

### Эксперимент 7. Rolling update backend на образ 1.0.1 без недоступных реплик

Проверить исходный образ и параметры стратегии Deployment:

```bash
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.template.spec.containers[0].image}{"
"}'
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.strategy.rollingUpdate.maxUnavailable}{"	"}{.spec.strategy.rollingUpdate.maxSurge}{"
"}'
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```

В манифесте backend заданы `maxUnavailable: 0` и `maxSurge: 1`. Выполнить обновление на опубликованный образ `1.0.1`:

```bash
kubectl set image deployment/backend -n msa-v3-drlivsie backend=docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s
kubectl get deployment,rs,pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```

**Результат:** [вставить вывод rollout status/history и список ReplicaSet; подтвердить применение image 1.0.1. Указать, сохранялось ли требуемое число доступных реплик.]

Примечание: если теги 1.0.0 и 1.0.1 имеют одинаковый digest, Kubernetes всё равно увидит изменение строки image в Pod template и выполнит rollout, но это не доказывает функциональное изменение содержимого образа.

### Эксперимент 8. Rollback возвращает предыдущую ревизию Deployment

Посмотреть историю после обновления:

```bash
kubectl rollout history deployment/backend -n msa-v3-drlivsie
kubectl get rs -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

Выполнить откат:

```bash
kubectl rollout undo deployment/backend -n msa-v3-drlivsie
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s
kubectl rollout history deployment/backend -n msa-v3-drlivsie
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.template.spec.containers[0].image}{"
"}'
kubectl get rs -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

**Результат:** [указать номер активной ревизии и фактический образ после rollback; подтвердить возврат к предыдущему Pod template.]

### Эксперимент 9. После удаления db-0 StatefulSet пересоздаёт Pod, PVC остаётся Bound и данные сохраняются

До удаления Pod определить тестовую запись, ранее созданную через frontend. Сохранить результат SQL-запроса и состояние PVC:

```bash
kubectl get pod db-0 -n msa-v3-drlivsie -o wide
kubectl get pvc data-db-0 -n msa-v3-drlivsie -o wide
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c "SELECT id, alert_code, description, severity, status FROM alerts WHERE alert_code = 'k8s-test-001';"
```

Удалить только Pod базы данных:

```bash
kubectl delete pod db-0 -n msa-v3-drlivsie
kubectl wait --for=condition=Ready pod/db-0 -n msa-v3-drlivsie --timeout=240s
```

Проверить пересозданный Pod и PVC:

```bash
kubectl get pod db-0 -n msa-v3-drlivsie -o wide
kubectl get pvc data-db-0 -n msa-v3-drlivsie -o wide
kubectl get statefulset db -n msa-v3-drlivsie
```

Повторить SQL-запрос для той же записи:

```bash
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c "SELECT id, alert_code, description, severity, status FROM alerts WHERE alert_code = 'k8s-test-001';"
```

**Результат:** [сравнить UID/имя Pod до и после; зафиксировать статус PVC и SQL-результат до/после. Подтвердить наличие прежней записи после пересоздания Pod.]

### Эксперимент 10. Остановка приложения без удаления Namespace или PVC

Остановить прикладные Deployment и StatefulSet масштабированием в ноль. Namespace, Service, Ingress и PVC не удалять:

```bash
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=0
kubectl scale deployment/frontend -n msa-v3-drlivsie --replicas=0
kubectl scale deployment/proxy -n msa-v3-drlivsie --replicas=0
kubectl scale statefulset/db -n msa-v3-drlivsie --replicas=0
```

Проверить остановку и сохранение объектов:

```bash
kubectl get deployments,statefulsets,pods -n msa-v3-drlivsie
kubectl get namespace msa-v3-drlivsie
kubectl get pvc -n msa-v3-drlivsie
```

Повторно запустить базу данных, затем backend, frontend и proxy:

```bash
kubectl scale statefulset/db -n msa-v3-drlivsie --replicas=1
kubectl wait --for=condition=Ready pod/db-0 -n msa-v3-drlivsie --timeout=240s
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=2
kubectl scale deployment/frontend -n msa-v3-drlivsie --replicas=1
kubectl scale deployment/proxy -n msa-v3-drlivsie --replicas=1
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/frontend -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/proxy -n msa-v3-drlivsie --timeout=180s
kubectl get pods,pvc -n msa-v3-drlivsie
```

**Результат:** [вставить вывод остановленного состояния и повторного запуска. Подтвердить, что Namespace и PVC не удалялись.]

### Эксперимент 11. В Docker Hub и манифестах используются версионированные теги, а не локальные имена образов

Проверить ссылки на образы в Deployment:

```bash
kubectl get deployment backend frontend -n msa-v3-drlivsie -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image
grep -R "image:" k8s/
```

На Linux Mint проверить наличие тегов в Docker Hub:

```bash
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-backend:1.0.0
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.0
docker buildx imagetools inspect docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.1
```

**Результат:** [перечислить фактические полные имена image и теги; приложить подтверждение наличия тегов в Docker Hub. Указать, что backend/frontend используют опубликованные образы, а не локальные имена.]

## 8. Диагностика ошибки

При первоначальном запуске backend были зарегистрированы перезапуски контейнеров. В логах предыдущих экземпляров зафиксирована ошибка разрешения имени БД `db`:

```text
psycopg.OperationalError:
failed to resolve host 'db': Temporary failure in name resolution
Application startup failed. Exiting.
```

Минимальная последовательность диагностики по методичке:

```bash
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl describe pod <имя-backend-pod> -n msa-v3-drlivsie
kubectl logs <имя-backend-pod> -n msa-v3-drlivsie --all-containers --tail=100
kubectl logs <имя-backend-pod> -n msa-v3-drlivsie --all-containers --previous
kubectl get events -n msa-v3-drlivsie --sort-by=.lastTimestamp
kubectl get service,endpointslices,pvc -n msa-v3-drlivsie
kubectl logs db-0 -n msa-v3-drlivsie --tail=100
```

После перехода PostgreSQL в Ready backend-контейнеры запустились; текущие логи показали `Application startup complete`, а health endpoints вернули HTTP 200.

**Результат:** [вставить фактический describe, фрагмент logs --previous, события и текущие логи после восстановления. Объяснить связь между ранним запуском backend и временной недоступностью DNS/Service БД.]

## 9. Итоговое состояние кластера и доказательства для отчёта

Собрать итоговый вывод после выполнения всех экспериментов:

```bash
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get all -n msa-v3-drlivsie
kubectl get ingress,pvc,configmap -n msa-v3-drlivsie
kubectl get services,endpointslices -n msa-v3-drlivsie
kubectl get rs -n msa-v3-drlivsie
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```

Приложить к отчёту следующие доказательства:

1. Параметры Linux VM, версии k3s, Kubernetes и kubectl.
2. Схему прохождения запроса и таблицу Kubernetes-объектов.
3. Ссылки на Docker Hub repositories и используемые tags.
4. Каталог `k8s/` без Secret и kubeconfig.
5. Выводы `get nodes`, `get pods -A`, `get all` и явный список Ingress, PVC и ConfigMap.
6. Результаты упражнений Pod/ReplicaSet и сценариев self-healing, scaling, rolling update, rollback.
7. Проверку доступа через Ingress и сквозной UI/API-сценарий.
8. SQL-доказательство сохранности PostgreSQL после пересоздания Pod.
9. Разбор ошибки по цепочке get, describe, logs/events и восстановление.

## 10. Вывод по лабораторной работе

[Заполнить после выполнения всех экспериментов. Отразить, какие сценарии подтверждены фактическими результатами, как работают Deployment, ReplicaSet, Service/DNS, Ingress, ConfigMap, Secret, StatefulSet и PVC. Отдельно указать ограничение односерверного кластера: отказ единственной VM останавливает control plane и приложение, а local-path volume привязан к этой ноде.]

## Приложение. Контрольные вопросы

Ответы на контрольные вопросы оформляются отдельно либо в следующем подразделе отчёта:

1. Какие компоненты размещены на единственной server-node k3s?
2. Чем spec Kubernetes-объекта отличается от status?
3. Почему Pod считается временным и не должен быть стабильной точкой доступа?
4. Как ReplicaSet обнаруживает принадлежащие ему Pod?
5. Почему итоговый проект использует Deployment, а не созданный вручную ReplicaSet?
6. Как Deployment выполняет rolling update и что означают maxUnavailable и maxSurge?
7. Чем readinessProbe отличается от livenessProbe и startupProbe?
8. Почему liveness backend не должна падать при кратковременной недоступности БД?
9. Как Service выбирает Pod и что показывает EndpointSlice?
10. Как формируется DNS-имя Service внутри Namespace?
11. Чем ConfigMap отличается от Secret и почему base64 не является шифрованием?
12. Что запрашивает PVC и кто создаёт PV в k3s?
13. Почему local-path storage не обеспечивает отказоустойчивость при потере ноды?
14. Почему PostgreSQL оформлен как StatefulSet, а backend — как Deployment?
15. Что делает Ingress и почему ему нужен ingress controller?
16. Как k3s Traefik и Nginx gateway участвуют в одном HTTP-маршруте?
17. Какие причины приводят к ImagePullBackOff и CrashLoopBackOff?
18. Как доказать самовосстановление, обновление и откат приложения?
19. Почему следует использовать версионированные image tags?
20. Какие ограничения имеет односерверный кластер по сравнению с HA-кластером?
