# Отчёт по лабораторной работе № 4
## Развёртывание односерверного кластера Kubernetes на k3s и публикация микросервисного приложения

**Выполнил:** Хомыженко · **Группа:** ПИН-21М · **Проверил:** Попов А. В.  
**Дата выполнения:** 24 декабря 2026 г. · **Вариант:** 3 — оповещения об обслуживании оборудования  
**Ветка:** lab4-v2 · **Namespace:** msa-v3-drlivsie

## Аннотация

В работе развернут односерверный кластер k3s в виртуальной машине Ubuntu Server и опубликовано микросервисное приложение оповещений оборудования. Внешний вход организован через Traefik Ingress и Nginx reverse proxy; frontend и FastAPI backend размещены в отдельных Deployment, PostgreSQL — в StatefulSet с PVC local-path. Рассмотрены Pod, ReplicaSet, Deployment, Service, Ingress, ConfigMap, Secret и постоянное хранение данных.

По сохранённым материалам подтверждены готовность узла Kubernetes, наличие прикладных Service, Ingress host alerts.lab.local, StatefulSet PostgreSQL и Bound PVC. Отдельно разобрана ошибка первоначального старта Backend при временной недоступности DNS/Service базы данных. Там, где в архиве остались только инструкции, а не фактические terminal output, это явно отмечено: ожидаемые результаты не подменяются вымышленными.

## 1. Цель и индивидуальный вариант

Цель — развернуть учебный Kubernetes на k3s, описать приложение декларативными манифестами и показать, как контроллеры, сервисная сеть, Ingress и постоянное хранилище обеспечивают публикацию и восстановление микросервисного приложения.

| Параметр | Значение |
|---|---|
| Вариант | 3 — оповещения об обслуживании оборудования |
| Namespace | msa-v3-drlivsie |
| Внешний host | alerts.lab.local |
| Ingress | app, class traefik |
| UI | http://alerts.lab.local/ |
| API | http://alerts.lab.local/api/alerts |
| Backend | FastAPI, 2 реплики |
| Frontend | React/Nginx, 1 реплика |
| Proxy | Nginx reverse proxy, 1 реплика |
| Database | PostgreSQL StatefulSet db, Pod db-0 |
| PVC | data-db-0, StorageClass local-path |

## 2. Среда выполнения и версии

| Параметр | Фактическое значение |
|---|---|
| Гипервизор | KVM/QEMU |
| ОС VM | Ubuntu Server 24.04.5 LTS |
| Исходная конфигурация VM | 2 vCPU, около 4 GiB RAM, 30 GiB disk |
| Hostname | 9z9z9z9z |
| IP VM, зафиксированный в журнале | 192.168.122.211 |
| Kubernetes/k3s | v1.37.4+k3s1 |
| Container runtime | containerd://2.3.8-k3s1 |
| StorageClass | local-path |
| Docker Engine (Linux Mint) | 29.9.3 |
| Docker Buildx | 0.39.0 |

IP VM мог изменяться при перезапуске DHCP; перед повторным выполнением нужно проверить hostname -I и обновить запись alerts.lab.local в /etc/hosts Linux Mint.

## 3. Архитектура приложения

Внешний HTTP-запрос попадает на IP единственной ноды и обслуживается ingress controller Traefik. Ingress app выбирает host alerts.lab.local и передаёт запрос в Service proxy. Nginx разделяет трафик: путь / направляется на frontend, а /api/* — на Backend. FastAPI обращается к PostgreSQL по Service DNS db; PVC подключён к StatefulSet db-0.

~~~mermaid
flowchart TD
  C["Браузер / curl<br/>alerts.lab.local"] --> T["Traefik Ingress Controller"]
  T --> I["Ingress app<br/>host alerts.lab.local"]
  I --> P["Service proxy → Nginx Pod"]
  P -->|"/"| F["Service frontend<br/>React/Nginx"]
  P -->|"/api/*"| B["Service backend<br/>FastAPI Pods ×2"]
  B --> D["Headless Service db<br/>DNS: db"]
  D --> DB["StatefulSet db-0<br/>PostgreSQL"]
  DB --> V[("PVC data-db-0<br/>local-path")]
  CM["ConfigMap app-config / proxy-config"] -.-> P
  CM -.-> B
  S["Secret db-secret"] -.-> B
~~~

| Уровень | Kubernetes-ресурс | Назначение |
|---|---|---|
| Вход | Traefik + Ingress app | Маршрутизация по host alerts.lab.local |
| Gateway | Deployment proxy + Service + ConfigMap | Nginx reverse proxy: / и /api/* |
| UI | Deployment frontend + Service | React/Nginx, статические ресурсы |
| API | Deployment backend (2 replicas) + Service | FastAPI, stateless application tier |
| БД | StatefulSet db + headless Service db | PostgreSQL, стабильная идентичность db-0 |
| Хранение | PVC data-db-0 / local-path | Persistent volume для PostgreSQL |
| Конфигурация | ConfigMap | Нечувствительные параметры приложения |
| Секреты | Secret db-secret | Пароль PostgreSQL; содержимое не хранится в Git |

## 4. Манифесты и конфигурация

| Файл | Содержимое |
|---|---|
| k8s/00-namespace.yaml | Namespace msa-v3-drlivsie |
| k8s/01-app-config.yaml | ConfigMap app-config |
| k8s/02-database.yaml | Headless Service db, StatefulSet db, PVC |
| k8s/03-backend.yaml | Backend Deployment и Service |
| k8s/04-frontend.yaml | Frontend Deployment и Service |
| k8s/05-proxy-config.yaml | Nginx ConfigMap |
| k8s/06-proxy.yaml | Proxy Deployment и Service |
| k8s/07-ingress.yaml | Ingress app |

Secret db-secret создавался отдельно в namespace, а не коммитился в репозиторий. Base64-представление Kubernetes Secret само по себе не является шифрованием; защита зависит от RBAC, encryption at rest и контроля доступа.

## 5. Развёртывание и доступ через Ingress

Основные проверки, выполнявшиеся в Ubuntu Server VM:

~~~bash
kubectl apply -f k8s/
kubectl get deployments,statefulsets,pods,services,pvc,ingress -n msa-v3-drlivsie
kubectl wait --for=condition=Ready pod/db-0 -n msa-v3-drlivsie --timeout=240s
kubectl rollout status statefulset/db -n msa-v3-drlivsie --timeout=240s
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=240s
kubectl rollout status deployment/frontend -n msa-v3-drlivsie --timeout=180s
kubectl rollout status deployment/proxy -n msa-v3-drlivsie --timeout=180s
~~~

Проверка внешнего доступа выполнялась через Ingress host, а не через Pod IP:

~~~bash
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/health/live
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/health/ready
curl -i -H 'Host: alerts.lab.local' http://192.168.122.211/api/alerts
~~~

**Фактически подтверждено:** Ingress app имел CLASS=traefik, HOSTS=alerts.lab.local и address 192.168.122.211. В прикладном namespace присутствовали Service backend, frontend, proxy и db. PVC data-db-0 имел STATUS=Bound, StorageClass local-path, capacity 2 GiB. Полные исходные HTTP-коды каждого curl не сохранились в доступных материалах и поэтому не реконструируются.

## 6. Самовосстановление, масштабирование и rollout

В учебных упражнениях использовались самостоятельный Pod backend-pod-exercise и ReplicaSet backend-rs-exercise. Самостоятельный Pod не имеет контроллера и после удаления не восстанавливается. ReplicaSet поддерживает заданное число Pod: при удалении одной реплики создаёт замену. В штатном приложении используется Deployment, который управляет ReplicaSet и поддерживает rollout history.

~~~mermaid
flowchart TD
  D["Deployment backend<br/>desired replicas = 2"] --> RS["ReplicaSet"]
  RS --> P1["Backend Pod A"]
  RS --> P2["Backend Pod B"]
  X["Удаление Pod A"] --> RS
  RS --> P3["Новый Pod C"]
  P2 --> READY["Желаемое число Pod снова достигнуто"]
  P3 --> READY
~~~

~~~bash
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=3
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl scale deployment/backend -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/backend -n msa-v3-drlivsie --timeout=180s
kubectl rollout history deployment/backend -n msa-v3-drlivsie
kubectl rollout undo deployment/backend -n msa-v3-drlivsie
~~~

| Эксперимент | Вывод по архиву |
|---|---|
| Самостоятельный Pod / health endpoint | Команды есть в startup/README_lab4.md; отдельный сырой вывод в сохранённой переписке не приложен |
| ReplicaSet self-healing | Процедура описана; отдельного скриншота именно в lab4-v2/imgs не найдено |
| Изменение числа реплик | Команды scale задокументированы; полного набора выводов по scale в чате нет |
| Rolling update backend 1.0.0 → 1.0.1 | Процедура описана; точные digest образов в текущем чате не сохранены |
| Rollback | kubectl rollout undo описан; номер активной ревизии в доступных логах не сохранён |

## 7. PostgreSQL и постоянное хранение

PostgreSQL развёрнут через StatefulSet db. Для Pod db-0 PVC data-db-0 запрашивает постоянное хранилище через local-path provisioner. StatefulSet сохраняет устойчивую идентичность Pod, а PVC отделяет срок жизни данных от срока жизни конкретного контейнера.

~~~mermaid
flowchart LR
  STS["StatefulSet db"] --> POD["Pod db-0"]
  POD --> M["Volume mount"]
  M --> PVC["PVC data-db-0"]
  PVC --> PV["PV local-path"]
  PV --> DISK["Локальный диск узла k3s"]
~~~

~~~bash
kubectl get pod db-0 -n msa-v3-drlivsie -o wide
kubectl get pvc data-db-0 -n msa-v3-drlivsie -o wide
kubectl exec -n msa-v3-drlivsie db-0 -- psql -U alerts -d alerts -c "SELECT id, alert_code, description, severity, status FROM alerts ORDER BY created_at DESC LIMIT 10;"
kubectl delete pod db-0 -n msa-v3-drlivsie
kubectl wait --for=condition=Ready pod/db-0 -n msa-v3-drlivsie --timeout=240s
~~~

**Подтверждено:** data-db-0 имел статус Bound, capacity 2 GiB, access mode RWO и StorageClass local-path. Контрольный before/after SQL-вывод для одной и той же записи после удаления db-0 в доступном архиве не найден. Поэтому наличие и привязка PVC подтверждены, но доказательство сохранности конкретной строки следует дополнить отдельным выводом SQL до и после пересоздания Pod.

## 8. Диагностика ошибки старта Backend

При первоначальном запуске Backend один из контейнеров не смог разрешить hostname db и завершился. В логах предыдущего экземпляра была зафиксирована ошибка:

~~~text
psycopg.OperationalError:
failed to resolve host 'db': Temporary failure in name resolution
Application startup failed. Exiting.
~~~

После перехода PostgreSQL в Ready новые логи Backend содержали Application startup complete, а health endpoints возвращали HTTP 200.

Первопричина была связана не с Ingress и не с HTTP endpoint, а с ранним стартом Backend до готовности DNS/Service базы данных. Readiness Backend должна отражать возможность выполнять запросы к БД; liveness при кратком отказе БД не должна вызывать бесконечные перезапуски.

## 9. Итоговая матрица доказательств

| Требование | Итог |
|---|---|
| Один узел k3s Ready | Подтверждено: node 9z9z9z9z, v1.37.4+k3s1 |
| Ingress app / host alerts.lab.local | Подтверждено: class traefik, address 192.168.122.211 |
| Services frontend/backend/proxy/db | Подтверждено наличие Service |
| PostgreSQL StatefulSet и PVC | Подтверждено: db StatefulSet, data-db-0 Bound 2Gi |
| Pod/ReplicaSet/Deployment exercises | Процедуры задокументированы; не все сырые выводы доступны |
| UI/API create + SQL | Описано в README; точная SQL-строка создания не сохранена в чате |
| Scale/rolling update/rollback | Процедуры задокументированы; точные ревизии и digest не сохранены |
| Пересоздание db-0 и сохранность записи | PVC Bound подтверждён; контрольный before/after SQL нужен |
| Диагностика Backend DNS db | Подтверждены ошибка и последующий Application startup complete / health 200 |

## 10. Выводы

Выполнена базовая публикация микросервисного приложения на односерверной ноде k3s. Ingress и ClusterIP Services отделяют внешнюю маршрутизацию от адресов Pod; Deployment управляет stateless frontend/backend/proxy, StatefulSet обеспечивает стабильную идентичность PostgreSQL, а PVC предоставляет постоянный том local-path. Первоначальная ошибка Backend была связана с порядком готовности Service/БД и разрешением hostname db; после готовности PostgreSQL приложение запускалось штатно. Одноузловая архитектура удобна для лабораторной, но не предоставляет высокой доступности: потеря единственной VM означает потерю доступности control plane и приложения, а local-path данные привязаны к узлу.

## 11. Ответы на контрольные вопросы

1. **Какие компоненты размещены на единственной server-node k3s?** k3s server совмещает control-plane и worker функции: API server, scheduler, controller manager, datastore в конфигурации k3s, kubelet, containerd и системные Pod. На этой же ноде размещены прикладные Pods и local-path storage.
2. **Чем spec отличается от status?** spec описывает желаемое состояние; status отражает наблюдаемое состояние ресурса, обновляемое контроллерами Kubernetes.
3. **Почему Pod временный?** Pod может быть пересоздан при отказе ноды, eviction, rollout или ручном удалении. Его IP/UID не являются стабильным API; стабильную точку доступа предоставляет Service.
4. **Как ReplicaSet обнаруживает принадлежащие ему Pod?** Через selector по labels и ownerReferences. Контроллер сравнивает фактическое число подходящих Pod с replicas.
5. **Почему используется Deployment?** Deployment добавляет декларативные rollout/rollback и управление ReplicaSet.
6. **Что означают maxUnavailable и maxSurge?** maxUnavailable — максимум недоступных реплик во время rollout; maxSurge — максимум дополнительных Pod сверх desired replicas.
7. **Чем readiness, liveness и startup probes различаются?** Readiness управляет включением Pod в Service endpoints; liveness определяет, требуется ли перезапустить контейнер; startup probe предоставляет время медленному старту.
8. **Почему liveness Backend не должна падать при краткой недоступности БД?** Иначе краткий сбой вызывает циклические перезапуски. Readiness должна отражать зависимость от БД, liveness — жизнеспособность процесса.
9. **Как Service выбирает Pod и что показывает EndpointSlice?** Service selector выбирает Pod по labels; EndpointSlice содержит адреса/порты endpoints и их readiness/serving conditions.
10. **Как формируется DNS Service?** Обычно service.namespace.svc.cluster.local; headless Service возвращает адреса Pod, обычный Service — ClusterIP.
11. **ConfigMap и Secret; почему Base64 не шифрование?** ConfigMap — обычная конфигурация, Secret — чувствительные значения. Base64 обратим; защита зависит от RBAC, encryption at rest и доступа.
12. **Что запрашивает PVC и кто создаёт PV?** PVC заявляет capacity, access mode и StorageClass. Provisioner local-path создаёт PV и связывает его с claim.
13. **Почему local-path не даёт HA при потере ноды?** Данные находятся на локальном диске конкретного узла, это не реплицированное хранилище.
14. **Почему PostgreSQL StatefulSet, Backend Deployment?** БД нуждается в стабильной идентичности и persistent volume; Backend stateless и взаимозаменяем.
15. **Что делает Ingress и зачем ingress controller?** Ingress описывает host/path правила HTTP(S); контроллер Traefik реализует маршрутизацию.
16. **Как Traefik и Nginx участвуют в одном маршруте?** Traefik принимает внешний запрос и отправляет его в Service proxy; Nginx выбирает frontend или Backend по URI.
17. **Причины ImagePullBackOff и CrashLoopBackOff?** Неверный image/tag, registry/auth; либо завершающийся процесс, ошибка конфигурации, зависимость, права или неправильная команда.
18. **Как доказать self-healing, update и rollback?** Показать Pod до/после удаления, новый UID, rollout status/history и image tag; затем результат rollout undo.
19. **Почему версионированные image tags?** Они облегчают воспроизводимость и rollback; для production лучше фиксировать digest.
20. **Ограничения single-node по сравнению с HA?** Отказ VM останавливает control plane и workloads; нет резервной ноды, реплицированных данных и распределённого scheduling.

## Приложение. Скриншоты

Оригиналы находятся в [каталоге imgs ветки lab4-v2](../imgs/):

| Файл | Назначение |
|---|---|
| [https.png](../imgs/https.png) | Проверка внешнего host / HTTPS |
| [paths.png](../imgs/paths.png) | Публичные пути и маршрутизация |
| [components_schemas.png](../imgs/components_schemas.png) | Структура API |
| [alerts_patch_example.png](../imgs/alerts_patch_example.png) | Пример обновления оповещения |

**Что дополнить перед защитой:** сохранить точные выводы scale 3→2, rollout history и rollback, а также SQL до/после пересоздания db-0 для одной тестовой alert. В доступных материалах эти точные результаты отсутствуют; не заменять их ожидаемыми значениями.
