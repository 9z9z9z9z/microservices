# Лабораторная работа № 4 — k3s / Kubernetes

Эта инструкция относится к ветке `lab4-v2` и приложению варианта 3 — оповещения об обслуживании оборудования.

## 0. Параметры стенда

| Параметр | Значение |
|---|---|
| ОС кластера | Ubuntu Server 24.04.5 LTS, KVM/QEMU |
| Архитектура | x86-64 |
| VM | 2 vCPU, около 4 GiB RAM, виртуальный диск 30 GiB |
| Текущий IP VM | `192.168.122.211` (проверь через `hostname -I`, DHCP может изменить адрес) |
| Namespace | `msa-v3-drlivsie` |
| Учебный host | `alerts.lab.local` |
| Backend image | `docker.io/9z9z9z9z/maintenance-alert-backend:1.0.0` |
| Frontend image | `docker.io/9z9z9z9z/maintenance-alert-frontend:1.0.0` |

Команды Kubernetes выполняются в Ubuntu VM или на рабочей станции с корректно настроенным kubeconfig. Сборка и публикация Docker-образов выполняются на Linux Mint.

Не добавляйте в Git пароль БД, Secret, kubeconfig, Docker access token и приватные ключи.

## 1. Предварительная проверка и получение файлов

В Ubuntu VM:

```bash
hostnamectl
uname -m
nproc
free -h
df -h /
kubectl version
kubectl get nodes -o wide
kubectl get pods -A
kubectl get namespaces
kubectl get ingressclass
kubectl get storageclass
```

Убедитесь, что нода имеет статус `Ready`, IngressClass `traefik` существует, а StorageClass `local-path` доступен.

Склонируйте ветку с Kubernetes-манифестами в VM (если репозиторий ещё не склонирован):

```bash
sudo apt-get update
sudo apt-get install -y git
git clone --branch lab4-v2 https://github.com/9z9z9z9z/microservices.git
cd microservices
```

Если каталог репозитория уже существует, вместо повторного клонирования выполните:

```bash
git fetch origin
git switch lab4-v2
git pull --ff-only origin lab4-v2
```

Снимок VM перед работой рекомендуется сохранить как `k3s-ready`.

## 2. Создание Namespace и Secret

Сначала создайте namespace:

```bash
kubectl apply -f k8s/00-namespace.yaml
kubectl label namespace msa-v3-drlivsie course=msa lab=lab4 --overwrite
kubectl config set-context --current --namespace=msa-v3-drlivsie
kubectl config view --minify | grep namespace
```

Создайте пароль БД интерактивно. Команда запускает Bash, чтобы одинаково работать и из Fish, и из Bash:

```bash
bash -c 'read -rsp "PostgreSQL password: " DB_PASSWORD; echo; kubectl create secret generic db-secret --namespace=msa-v3-drlivsie --from-literal=POSTGRES_PASSWORD="$DB_PASSWORD" --dry-run=client -o yaml | kubectl apply -f -; unset DB_PASSWORD'
```

Используйте собственный пароль. Не используйте демонстрационный пароль из локального Compose. Не отправляйте пароль в переписку и не сохраняйте его в файлах репозитория.

Проверьте только наличие Secret, не выводя его содержимое:

```bash
kubectl get secret db-secret
```

## 3. Развёртывание приложения

Из корня репозитория, где есть каталог `k8s/`, выполните:

```bash
kubectl apply -f k8s/
kubectl get deployments,statefulsets,pods,services,pvc,ingress
kubectl wait --for=condition=Ready pod/db-0 --timeout=240s
kubectl rollout status statefulset/db --timeout=240s
kubectl rollout status deployment/backend --timeout=240s
kubectl rollout status deployment/frontend --timeout=180s
kubectl rollout status deployment/proxy --timeout=180s
```

Сводная проверка:

```bash
kubectl get pods -o wide
kubectl get svc,endpointslices,ingress,pvc
kubectl get configmap
kubectl get all
```

Ожидаемая топология: Traefik принимает трафик на ноде; Ingress отправляет его в Service `proxy`; Nginx направляет `/` во `frontend`, а `/api/` — в `backend`. Backend использует Service `db` и PostgreSQL PVC.

## 4. Проверка Ingress, UI и API

Узнайте текущий IP VM:

```bash
hostname -I
```

На Linux Mint проверьте доступность через Ingress, подставив актуальный IP вместо `192.168.122.211`:

```bash
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/health/live
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/health/ready
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/alerts
```

Для открытия в браузере добавьте на Linux Mint строку в `/etc/hosts` (IP должен быть актуальным):

```text
192.168.122.211 alerts.lab.local
```

Затем откройте `http://alerts.lab.local/`. Для API используйте `http://alerts.lab.local/api/alerts`.

Создайте новую запись через UI. Убедитесь, что она появилась в списке. Получите запись через API:

```bash
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/alerts
```

Не проверяйте приложение через Pod IP: цель опыта — доказать прохождение запроса через Ingress.

## 5. Проверка записи PostgreSQL и сохранности данных

Выведите последние записи в PostgreSQL:

```bash
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c "SELECT id, alert_code, description, severity, status, created_at FROM alerts ORDER BY created_at DESC LIMIT 10;"
```

Сохраните имя одной созданной через UI записи или её `alert_code`.

Удалите Pod БД, но не PVC:

```bash
kubectl delete pod db-0 -n msa-v3-drlivsie
kubectl wait --for=condition=Ready pod/db-0 -n msa-v3-drlivsie --timeout=240s
kubectl get pod db-0 -o wide
kubectl get pvc
```

Повторите SQL-запрос и убедитесь, что ранее созданная запись осталась. PVC `data-db-0` должен иметь статус `Bound`.

## 6. Упражнение: самостоятельный Pod

Этот опыт выполнять после создания namespace, ConfigMap и Secret; база данных должна быть доступна.

```bash
kubectl apply -f startup/lab4-pod.yaml
kubectl get pod backend-pod-exercise -o wide
kubectl describe pod backend-pod-exercise
kubectl logs backend-pod-exercise
```

В отдельном терминале проверьте временный доступ через port-forward:

```bash
kubectl port-forward pod/backend-pod-exercise 18000:8000
```

В другом терминале:

```bash
curl -i http://127.0.0.1:18000/health/live
```

Остановите port-forward сочетанием Ctrl+C. Удалите Pod:

```bash
kubectl delete -f startup/lab4-pod.yaml
kubectl get pods
```

Объясните в отчёте: самостоятельный Pod не имеет контроллера, который создаёт замену после удаления.

## 7. Упражнение: ReplicaSet и self-healing

```bash
kubectl apply -f startup/lab4-replicaset.yaml
kubectl get rs,pods -l app=backend-rs-exercise -o wide
```

Удалите один из Pod, имя возьмите из предыдущего вывода:

```bash
kubectl delete pod <имя-pod> -n msa-v3-drlivsie
kubectl get rs,pods -l app=backend-rs-exercise -w
```

После того как ReplicaSet создаст замену, остановите наблюдение Ctrl+C. Проверьте масштабирование:

```bash
kubectl scale rs backend-rs-exercise --replicas=3
kubectl get rs,pods -l app=backend-rs-exercise
kubectl scale rs backend-rs-exercise --replicas=2
kubectl get rs,pods -l app=backend-rs-exercise
```

Обязательно удалите учебный ReplicaSet до дальнейших экспериментов с Deployment:

```bash
kubectl delete -f startup/lab4-replicaset.yaml
```

## 8. Самовосстановление Deployment, Service и DNS

Зафиксируйте список backend Pod и их IP:

```bash
kubectl get pods -l app.kubernetes.io/name=backend -o wide
kubectl get svc backend -o wide
kubectl get endpointslices -l kubernetes.io/service-name=backend
```

Удалите один backend Pod по имени из вывода:

```bash
kubectl delete pod <имя-backend-pod> -n msa-v3-drlivsie
kubectl get pods -l app.kubernetes.io/name=backend -o wide -w
```

Убедитесь, что Deployment восстановил две реплики. Сравните Pod IP до и после удаления. Service `backend` и его DNS-имя `backend` остаются стабильными.

Проверка DNS из временного Pod:

```bash
kubectl run dns-test --rm -it --restart=Never --image=busybox:1.36 -- nslookup backend
```

## 9. Масштабирование backend

```bash
kubectl scale deployment/backend --replicas=3
kubectl rollout status deployment/backend --timeout=180s
kubectl get deployment,rs,pods -l app.kubernetes.io/name=backend
kubectl scale deployment/backend --replicas=2
kubectl rollout status deployment/backend --timeout=180s
kubectl get deployment,rs,pods -l app.kubernetes.io/name=backend
```

## 10. Rolling update и rollback

В манифесте backend заданы `maxUnavailable: 0` и `maxSurge: 1`.

```bash
kubectl set image deployment/backend backend=docker.io/9z9z9z9z/maintenance-alert-backend:1.0.1
kubectl rollout status deployment/backend --timeout=240s
kubectl rollout history deployment/backend
kubectl get rs -l app.kubernetes.io/name=backend
kubectl rollout undo deployment/backend
kubectl rollout status deployment/backend --timeout=240s
kubectl rollout history deployment/backend
kubectl get rs -l app.kubernetes.io/name=backend
```

Зафиксируйте созданную ревизию, READY-количество ReplicaSet до и после отката. При первоначальной публикации теги `1.0.0` и `1.0.1` могли быть назначены одному и тому же собранному образу: Kubernetes всё равно видит изменение строки image и выполняет обновление Pod template, но функциональное различие между этими двумя образами в таком случае отсутствует. Для настоящего функционального обновления пересоберите и опубликуйте изменённый backend под новым неизменяемым тегом.

## 11. Диагностика одной намеренно созданной ошибки

Создайте временный Pod с заведомо неверным тегом Nginx:

```bash
kubectl run image-pull-error --image=nginx:lab4-tag-that-does-not-exist --restart=Never
kubectl get pod image-pull-error -o wide
kubectl describe pod image-pull-error
kubectl logs image-pull-error --all-containers --tail=100
kubectl get events --sort-by=.lastTimestamp
```

Ожидаемая проблема — `ErrImagePull` / `ImagePullBackOff`. Логи приложения могут отсутствовать, поскольку контейнер не скачан и не запущен.

Исправьте image:

```bash
kubectl set image pod/image-pull-error image-pull-error=nginx:stable-alpine
kubectl get pod image-pull-error -w
```

После перехода в Running проверьте логи и удалите диагностический Pod:

```bash
kubectl logs image-pull-error
kubectl delete pod image-pull-error
```

В отчёте покажите цепочку `get → describe → logs/events → исправление → повторная проверка`.

## 12. Остановка приложения без удаления Namespace и PVC

Для остановки прикладных компонентов, сохранив PVC и Namespace:

```bash
kubectl scale deploy/backend deploy/frontend deploy/proxy --replicas=0
kubectl scale statefulset/db --replicas=0
kubectl get deployments,statefulsets,pods,pvc
```

PVC должен остаться. Для повторного запуска:

```bash
kubectl scale statefulset/db --replicas=1
kubectl wait --for=condition=Ready pod/db-0 --timeout=240s
kubectl scale deploy/backend --replicas=2
kubectl scale deploy/frontend deploy/proxy --replicas=1
kubectl rollout status deployment/backend --timeout=180s
kubectl rollout status deployment/frontend --timeout=180s
kubectl rollout status deployment/proxy --timeout=180s
```

## 13. Команды для отчёта

Соберите фактические данные (не подменяйте их ожидаемыми значениями):

```bash
hostnamectl
uname -m
nproc
free -h
df -h /
kubectl version
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get all -n msa-v3-drlivsie
kubectl get ingress,pvc,configmap -n msa-v3-drlivsie
kubectl get services,endpointslices -n msa-v3-drlivsie
kubectl get rs -n msa-v3-drlivsie
kubectl rollout history deployment/backend -n msa-v3-drlivsie
```

Не включайте в отчёт вывод `kubectl get secret -o yaml`, содержимое kubeconfig или пароли.

## 14. Очистка после защиты

Сначала удалите прикладные манифесты:

```bash
kubectl delete -f k8s/
kubectl get pvc -n msa-v3-drlivsie
```

PVC не удаляется автоматически при удалении StatefulSet. Удаляйте PVC и Namespace только после подтверждения, что данные PostgreSQL больше не нужны. Не удаляйте `kube-system` и сам кластер k3s.

`kubectl delete namespace msa-v3-drlivsie` удалит оставшиеся ресурсы namespace, поэтому выполняйте эту команду только после завершения проверки и сохранения отчёта.
