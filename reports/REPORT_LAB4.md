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

**Результат:** 
![](../imgs/VM_info.png)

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

**Результат:** 
![](../imgs/images.png)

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


**Результат:**
![](../imgs/kubernetes_content.png)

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

kubectl delete -f startup/lab4-pod.yaml
kubectl get pods
```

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

**Результат:** 
![](../imgs/self_healing.png)

## 7. Сценарии проверки работы (эксперименты по ТЗ)

В этом разделе перечислены все проверки из раздела «Сценарии проверки работы» методических указаний. Для каждого опыта приведены команды и поле для фактического результата.

### Эксперимент 1. Все прикладные Pod имеют READY 1/1; backend имеет не менее двух реплик

Получить список прикладных Pod и контроллеров:

```bash
kubectl get pods -n msa-v3-drlivsie -o wide
kubectl get deployments,statefulsets -n msa-v3-drlivsie
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/part-of=maintenance-alerts
```

![](../imgs/7_1.png)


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

**Результат:** 
![](../imgs/front.png)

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

### Эксперимент 5. Service backend сохраняет DNS-адрес, хотя Pod IP изменяется

До удаления Pod зафиксировать ClusterIP Service и адреса backend Pod:

```bash
kubectl get service backend -n msa-v3-drlivsie -o wide
kubectl get pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend -o wide
kubectl get endpointslices -n msa-v3-drlivsie -l kubernetes.io/service-name=backend -o wide
```
![](../imgs/7_5_before.png)
Удалили `"...ps72p"`
![](../imgs/7_5_after.png)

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

### Эксперимент 7. Rolling update backend на образ 1.0.1 без недоступных реплик

Проверить исходный образ и параметры стратегии Deployment:

```bash
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.template.spec.containers[0].image}{""}'
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.strategy.rollingUpdate.maxUnavailable}{"	"}{.spec.strategy.rollingUpdate.maxSurge}{""}'
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```

В манифесте backend заданы `maxUnavailable: 0` и `maxSurge: 1`. Выполнить обновление на опубликованный образ `1.0.1`:

```bash
kubectl set image deployment/backend -n msa-v3-drlivsie backend=docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s
kubectl get deployment,rs,pods -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```
![](../imgs/rolls.png)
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
kubectl get deployment backend -n msa-v3-drlivsie -o jsonpath='{.spec.template.spec.containers[0].image}{""}'
kubectl get rs -n msa-v3-drlivsie -l app.kubernetes.io/name=backend
```

**Результат:**
![](../imgs/rollout_undo.png)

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

``` bash
NAME       STATUS   ROLES           AGE     VERSION        INTERNAL-IP       EXTERNAL-IP   OS-IMAGE             KERNEL-VERSION              CONTAINER-RUNTIME
9z9z9z9z   Ready    control-plane   4h49m   v1.37.4+k3s1   192.168.122.211   <none>        Ubuntu 24.04.5 LTS   6.8.0-163-generic (amd64)   containerd://2.3.8-k3s1
NAMESPACE         NAME                                     READY   STATUS      RESTARTS        AGE     IP           NODE       NOMINATED NODE   READINESS GATES
kube-system       coredns-b665f9f77-zhbl8                  1/1     Running     1 (4h42m ago)   4h48m   10.42.0.10   9z9z9z9z   <none>           <none>
kube-system       helm-install-gateway-api-crd-75qqb       0/1     Completed   0               4h48m   <none>       9z9z9z9z   <none>           <none>
kube-system       helm-install-traefik-bdl8x               0/1     Completed   0               4h48m   <none>       9z9z9z9z   <none>           <none>
kube-system       helm-install-traefik-crd-cpb92           0/1     Completed   0               4h48m   <none>       9z9z9z9z   <none>           <none>
kube-system       local-path-provisioner-6bdf7ff66-lfznq   1/1     Running     1 (4h42m ago)   4h48m   10.42.0.13   9z9z9z9z   <none>           <none>
kube-system       metrics-server-7ff696777f-4czc6          1/1     Running     1 (4h42m ago)   4h48m   10.42.0.11   9z9z9z9z   <none>           <none>
kube-system       svclb-traefik-6d426562-dv5m7             2/2     Running     2 (4h42m ago)   4h48m   10.42.0.14   9z9z9z9z   <none>           <none>
kube-system       traefik-7496c46d56-8bt6m                 1/1     Running     1 (4h13m ago)   4h48m   10.42.0.12   9z9z9z9z   <none>           <none>
msa-v3-drlivsie   backend-pod-exercise                     1/1     Running     0               3h34m   10.42.0.24   9z9z9z9z   <none>           <none>
msa-v3-drlivsie   backend-rs-exercise-brtng                1/1     Running     0               3h19m   10.42.0.29   9z9z9z9z   <none>           <none>
msa-v3-drlivsie   backend-rs-exercise-gsmxm                1/1     Running     0               3h21m   10.42.0.28   9z9z9z9z   <none>           <none>
NAME                            READY   STATUS    RESTARTS   AGE
pod/backend-pod-exercise        1/1     Running   0          3h34m
pod/backend-rs-exercise-brtng   1/1     Running   0          3h19m
pod/backend-rs-exercise-gsmxm   1/1     Running   0          3h21m

NAME               TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE
service/backend    ClusterIP   10.43.145.32    <none>        8000/TCP   4h7m
service/db         ClusterIP   None            <none>        5432/TCP   4h7m
service/frontend   ClusterIP   10.43.40.232    <none>        80/TCP     4h7m
service/proxy      ClusterIP   10.43.187.195   <none>        80/TCP     4h7m

NAME                       READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/backend    0/0     0            0           4h7m
deployment.apps/frontend   0/0     0            0           4h7m
deployment.apps/proxy      0/0     0            0           4h7m

NAME                                  DESIRED   CURRENT   READY   AGE
replicaset.apps/backend-5d8c67594b    0         0         0       109m
replicaset.apps/backend-d988bf46c     0         0         0       4h7m
replicaset.apps/backend-rs-exercise   2         2         2       3h23m
replicaset.apps/frontend-69958f65cf   0         0         0       4h7m
replicaset.apps/proxy-74fbcf89b       0         0         0       4h7m

NAME                  READY   AGE
statefulset.apps/db   0/0     4h7m
NAME                            CLASS     HOSTS              ADDRESS           PORTS   AGE
ingress.networking.k8s.io/app   traefik   alerts.lab.local   192.168.122.211   80      4h7m

NAME                              STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE
persistentvolumeclaim/data-db-0   Bound    pvc-e37dc041-af09-4565-b404-4f67febd8cec   2Gi        RWO            local-path     <unset>                 4h7m

NAME                         DATA   AGE
configmap/app-config         6      4h7m
configmap/kube-root-ca.crt   1      4h9m
configmap/proxy-config       1      4h7m
NAME               TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE
service/backend    ClusterIP   10.43.145.32    <none>        8000/TCP   4h7m
service/db         ClusterIP   None            <none>        5432/TCP   4h7m
service/frontend   ClusterIP   10.43.40.232    <none>        80/TCP     4h7m
service/proxy      ClusterIP   10.43.187.195   <none>        80/TCP     4h7m

NAME                                            ADDRESSTYPE   PORTS     ENDPOINTS   AGE
endpointslice.discovery.k8s.io/backend-42mkf    IPv4          <unset>   <unset>     4h7m
endpointslice.discovery.k8s.io/db-vgwfc         IPv4          <unset>   <unset>     4h7m
endpointslice.discovery.k8s.io/frontend-9wkcj   IPv4          <unset>   <unset>     4h7m
endpointslice.discovery.k8s.io/proxy-k6bdk      IPv4          <unset>   <unset>     4h7m
NAME                  DESIRED   CURRENT   READY   AGE
backend-5d8c67594b    0         0         0       109m
backend-d988bf46c     0         0         0       4h7m
backend-rs-exercise   2         2         2       3h23m
frontend-69958f65cf   0         0         0       4h7m
proxy-74fbcf89b       0         0         0       4h7m
deployment.apps/backend 
REVISION  CHANGE-CAUSE
5         <none>
6         <none>
```