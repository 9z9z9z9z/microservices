# Контрольные вопросы — лабораторная работа № 4

Ниже приведены ответы на вопросы из методических указаний к лабораторной работе «Развёртывание микросервисного приложения в Kubernetes (k3s)», а также объяснения базовых понятий Kubernetes, необходимые для защиты работы.

> **Привязка к итоговой конфигурации проекта.** Приложение развёрнуто в кластере k3s с единственной server-нодой в Namespace `msa-v3-9z9z9z9z`. Состав: StatefulSet `db` (PostgreSQL 16, 1 реплика, PVC `data-db-0` на 2Gi, StorageClass `local-path`), Deployment `backend` (FastAPI, 2 реплики, образ `docker.io/9z9z9z9z/alert-service-backend:1.0.0`), Deployment `frontend` (1 реплика), Deployment `proxy` (Nginx gateway, 1 реплика, конфигурация из ConfigMap `proxy-config`). Общая несекретная конфигурация — ConfigMap `app-config`, пароль БД — Secret `db-secret` (создаётся интерактивно и в Git не хранится). Внешний вход — Ingress `app` класса `traefik` с host `alerts.lab.local`, маршрутизирующий на Service `proxy`. Манифесты лежат в каталоге `k8s/`, сценарии проверки — в `k8s/verify.sh`.

---

## Часть 0. Базовые понятия (на случай вопросов «а что такое Pod?»)

Эти объяснения покрывают типовые вопросы защиты: что такое Pod, Node, Deployment, Service и зачем они нужны.

### Что такое кластер и Node?

**Кластер Kubernetes** — это множество машин (физических или виртуальных), объединённых в единую систему запуска контейнеров, плюс управляющий слой (control plane), который принимает декларативные описания желаемого состояния (манифесты) и постоянно приводит фактическое состояние к желаемому.

**Node (нода)** — одна машина в кластере. Нода бывает двух типов:

- **server (control plane) node** — на ней работают управляющие компоненты: API-сервер (принимает команды `kubectl` и манифесты), scheduler (выбирает, на какую ноду посадить Pod), controller-manager (следит, чтобы количество реплик соответствовало описанию), etcd (база, хранящая всё состояние кластера);
- **worker (agent) node** — на ней работают kubelet (агент, который запускает и следит за контейнерами на этой ноде), container runtime (containerd) и kube-proxy (настраивает сетевые правила для Service).

В k3s в этой работе одна server-нода совмещает обе роли: на ней работает и control plane, и пользовательские Pod. k3s — облегчённый дистрибутив Kubernetes: все компоненты control plane запускаются в одном процессе, вместо полноценного etcd по умолчанию может использоваться встроенное хранилище, а из коробки включены CoreDNS, ingress controller Traefik и provisioner хранилища local-path.

### Что такое Pod и зачем он нужен?

**Pod** — минимальная единица развёртывания в Kubernetes. Это группа из одного или нескольких контейнеров, которые:

- размещаются на одной ноде и запускаются/удаляются вместе;
- разделяют сетевое пространство имён: у Pod один IP-адрес, контейнеры внутри общаются через `localhost`;
- могут разделять volumes (смонтированные каталоги с данными и конфигурацией).

Pod нужен как обёртка над контейнером: Kubernetes не управляет контейнерами напрямую, он управляет Pod'ами. Именно Pod описывает, какой образ запускать, с какими переменными окружения, пробами, ресурсами и томами.

Ключевое свойство: **Pod временный (эфемерный)**. Кластер может пересоздать его в любой момент — при падении ноды, переполнении ресурсов, обновлении конфигурации. Новый Pod получит новое имя и новый IP-адрес. Поэтому нельзя кодировать в приложении адрес конкретного Pod — стабильной точкой доступа служит Service (см. ниже).

### Что такое контроллеры: Deployment, ReplicaSet, StatefulSet?

Pod'ы напрямую почти никогда не создают — их создают контроллеры, которые поддерживают желаемое состояние:

- **ReplicaSet** — гарантирует, что в кластере всегда работает заданное число идентичных Pod'ов. Если Pod удалён, ReplicaSet создаёт замену. Сам по себе ReplicaSet не умеет обновления версий.
- **Deployment** — управляет ReplicaSet'ами и добавляет сценарии обновления: rolling update (постепенная замена старых Pod'ов новыми), rollback (откат на предыдущую ревизию), история ревизий, масштабирование. Стандартный способ запуска stateless-приложений.
- **StatefulSet** — как Deployment, но для приложений с состоянием (базы данных): даёт Pod'ам стабильные имена (`db-0`, `db-1`, …), стабильные тома (PVC привязан к имени Pod и сохраняется при пересоздании) и упорядоченный запуск/остановку.

### Что такое Service и зачем он нужен?

**Service** — стабильная сетевая точка доступа к группе Pod'ов. Так как Pod'ы временны и их IP меняются, Service предоставляет:

- постоянный виртуальный IP (ClusterIP) и постоянное DNS-имя (например, `backend`);
- балансировку: запрос к Service распределяется на один из готовых Pod'ов, подходящих под label-selector Service;
- автоматическое исключение неготовых Pod'ов из ротации через readinessProbe.

В проекте четыре Service: `db` (headless, для StatefulSet), `backend`, `frontend`, `proxy`.

### Что такое Ingress?

**Ingress** — декларативное описание того, как внешний HTTP(S)-трафик попадает в кластер: по какому доменному имени и пути в какой Service. Сам Ingress — только «бумажка с правилами»; реально принимает трафик **ingress controller** (в k3s это Traefik), который читает все Ingress и настраивает себя соответственно.

### Что такое ConfigMap и Secret?

**ConfigMap** — хранилище несекретной конфигурации (пары ключ-значение или целые файлы), которое подключается к Pod'у через переменные окружения или volumes. **Secret** — то же для чувствительных данных (пароли, токены). В проекте: ConfigMap `app-config` (параметры подключения к БД без пароля) и Secret `db-secret` (пароль PostgreSQL).

### Что такое PV, PVC и StorageClass?

**PersistentVolume (PV)** — кусок дискового хранилища в кластере. **PersistentVolumeClaim (PVC)** — «заявка» Pod'а на хранилище: сколько гигабайт, с каким режимом доступа и какого класса. **StorageClass** определяет, кто и как создаёт PV под заявку; в k3s встроен класс `local-path`, который создаёт PV как каталог на диске ноды. В проекте StatefulSet `db` через `volumeClaimTemplates` создаёт PVC `data-db-0`, и данные PostgreSQL переживают пересоздание Pod'а.

### Что такое Namespace?

**Namespace** — виртуальное разделение одного кластера на изолированные области: имена ресурсов уникальны внутри namespace, DNS-имена Service содержат namespace, права доступа (RBAC) и квоты выдаются на namespace. Все ресурсы проекта живут в Namespace `msa-v3-9z9z9z9z`.

### Что такое probes (пробы)?

**Пробы** — периодические проверки контейнера, которые kubelet выполняет автоматически:

- **readinessProbe** — готов ли Pod принимать трафик? Если нет, Pod временно исключается из endpoints Service (без перезапуска);
- **livenessProbe** — жив ли процесс? Если нет, kubelet перезапускает контейнер;
- **startupProbe** — закончил ли контейнер долгий старт? Пока не успешна, liveness/readiness отключены.

### Кто отвечает за DNS внутри кластера?

**CoreDNS** — DNS-сервер, работающий как Pod в кластере. Он резолвит имена Service (например, `backend` → ClusterIP) для всех контейнеров. В k3s Service DNS называется `kube-dns.kube-system` — именно его использует resolver в конфигурации Nginx gateway.

---

## Часть 1. Контрольные вопросы

## 1. Какие компоненты размещены на единственной server-node k3s?

На единственной server-ноде совмещены компоненты control plane и worker-ноды:

**Control plane (в k3s работают в одном процессе `k3s`):**

- **kube-apiserver** — принимает запросы `kubectl` и хранит объекты; единственная точка входа в кластер;
- **kube-scheduler** — решает, на какую ноду назначить каждый новый Pod (в этой работе выбор тривиален — нода одна);
- **kube-controller-manager** — набор контроллеров (ReplicaSet-, Deployment-, StatefulSet-, Endpoint-контроллеры и др.), которые приводят фактическое состояние к желаемому;
- **etcd** (или встроенное хранилище k3s) — база состояния кластера.

**Компоненты ноды:**

- **kubelet** — агент, который получает спецификации Pod'ов и запускает их контейнеры, выполняет пробы и сообщает статус;
- **containerd** — container runtime, непосредственно запускающий контейнеры;
- **kube-proxy** — программирует правила iptables/ipvs, направляющие трафик ClusterIP Service на Pod'ы.

**Дополнения k3s (установлены из коробки):**

- **CoreDNS** — DNS для Service;
- **Traefik** — ingress controller;
- **local-path provisioner** — создаёт PV для PVC класса `local-path`.

**Пользовательские workload:** Pod'ы `db-0`, `backend` (2), `frontend`, `proxy` Namespace `msa-v3-9z9z9z9z`.

Проверить можно так:

```bash
kubectl get pods -n kube-system     # coredns, traefik, local-path-provisioner, metrics-server
kubectl get nodes -o wide           # одна нода с ролями control-plane,master
```

## 2. Чем spec Kubernetes-объекта отличается от status?

`spec` — **желаемое состояние**, которое декларативно задаёт пользователь в манифесте (например, «2 реплики backend из образа 1.0.0 с такими-то пробами»). `status` — **наблюдаемое состояние**, которое заполняют контроллеры кластера (например, «сейчас 2 Pod'а запущены, 2 готовы, ревизия обновления завершена»).

Принципиальные следствия:

- Пользователь не должен редактировать `status` — его пишут контроллеры; API-сервер хранит оба раздела, и при поступлении нового `spec` контроллеры начинают работу по сближению `status` с `spec`.
- Kubernetes работает циклом согласования (reconciliation loop): контроллер непрерывно сравнивает `spec` и `status` и предпринимает действия, если они расходятся. Поэтому удаление Pod'а не «ломает» приложение — контроллер видит расхождение и создаёт новый Pod.

Пример из проекта: у Deployment `backend` в `spec` указано `replicas: 2`, а в `status` видно `replicas: 2, readyReplicas: 2, updatedReplicas: 2` — желаемое и наблюдаемое совпадают. Увидеть оба раздела:

```bash
kubectl -n msa-v3-9z9z9z9z get deployment backend -o yaml
```

## 3. Почему Pod считается временным и не должен быть стабильной точкой доступа?

Pod — не долговечная сущность, а одноразовый инстанс:

- при падении ноды, вытеснении по ресурсам, обновлении шаблона, срабатывании liveness-пробы Pod удаляется, а контроллер создаёт **новый** Pod с новым именем (`backend-6cfcdb667b-csztv` → `backend-6cfcdb667b-x7abc`) и **новым IP-адресом**;
- Pod нельзя «отремонтировать» или переместить на другую ноду с сохранением идентичности — Kubernetes его только заменяет;
- у Pod нет гарантии, что его IP останется прежним даже без пересоздания (restart контейнера IP не меняет, но любое пересоздание — меняет).

Поэтому нельзя вшивать в код адрес Pod'а. Стабильной точкой доступа выступает **Service**: у него постоянный ClusterIP и постоянное DNS-имя, а kube-proxy в реальном времени направляет трафик на актуальный набор готовых Pod'ов через EndpointSlice. В проекте backend обращается к БД по имени Service `db`, а Nginx gateway — к Service `backend` и `frontend`.

## 4. Как ReplicaSet обнаруживает принадлежащие ему Pod?

ReplicaSet связывается с Pod'ами не по имени, а по **меткам (labels) и селектору (selector)**:

- в `spec.selector.matchLabels` ReplicaSet указан набор меток (в проекте: `app.kubernetes.io/name: backend`);
- в `spec.template.metadata.labels` Pod'ы-шаблоны получают тот же набор меток;
- контроллер периодически перечисляет все Pod'ы в namespace, чьи метки совпадают с селектором, и считает их своими.

Следствия:

- принадлежность определяется только совпадением меток — Pod, созданный «с улицы» с теми же метками, будет учтён ReplicaSet как свой (а лишние Pod'ы будут удалены до `replicas`);
- поэтому метки шаблона обязаны совпадать с селектором — API-сервер отклоняет манифест, где это не так;
- имя Pod'а в связке не участвует: ReplicaSet не «помнит» своих Pod'ов, он их каждый раз заново находит по селектору.

Проверить:

```bash
kubectl -n msa-v3-9z9z9z9z get pods -l app.kubernetes.io/name=backend --show-labels
```

## 5. Почему итоговый проект использует Deployment, а не созданный вручную ReplicaSet?

Deployment — это надстройка над ReplicaSet, дающая жизненный цикл приложения:

- **Обновление версий.** При изменении образа в шаблоне Deployment создаёт новый ReplicaSet и постепенно масштабирует его вверх, а старый — вниз (rolling update). Ручной ReplicaSet при правке шаблона **ничего не делает с уже существующими Pod'ами** — обновлять их пришлось бы вручную удалением.
- **Откат.** Deployment хранит историю ревизий (`kubectl rollout history`) и умеет `kubectl rollout undo`. ReplicaSet истории не ведёт.
- **Управляемая остановка/старт** через `minReadySeconds`, `progressDeadlineSeconds`, стратегия обновления.
- **Масштабирование** (`kubectl scale`) и пауза/возобновление rollout.

ReplicaSet вручную создают только в учебных целях, чтобы увидеть его ограничения. В проекте все три stateless-сервиса (`backend`, `frontend`, `proxy`) описаны как Deployment с `RollingUpdate` и параметрами `maxUnavailable: 0`, `maxSurge: 1`, а PostgreSQL — как StatefulSet.

## 6. Как Deployment выполняет rolling update и что означают maxUnavailable и maxSurge?

При изменении `spec.template` (например, образа `1.0.0` → `1.0.1`) Deployment со стратегией `RollingUpdate` действует так:

1. Создаёт **новый ReplicaSet** с новым шаблоном, изначально с нулём реплик.
2. Постепенно **увеличивает** реплики нового ReplicaSet'а и **уменьшает** реплики старого, соблюдая два предела, пока старый не опустится до нуля.
3. Новый Pod учитывается только когда он становится Ready (проходит readinessProbe) — трафик на неготовый Pod не идёт.

Параметры стратегии (значения могут быть числом или процентом от `replicas`):

- **maxUnavailable** — на сколько Pod'ов суммарное число **доступных** реплик может опуститься **ниже** желаемого в ходе обновления. `maxUnavailable: 0` означает «доступных Pod'ов ни в какой момент не должно быть меньше желаемых».
- **maxSurge** — на сколько суммарное число Pod'ов может **превысить** желаемое. `maxSurge: 1` означает «можно временно создать на один Pod больше».

В проекте backend: `replicas: 2`, `maxUnavailable: 0`, `maxSurge: 1`. Обновление идёт так: создаётся один новый Pod (итого 3 — surge допустим), ждёт его readiness, затем удаляется один старый (остаётся 2 доступных — недоступных ноль), и так далее. В итоге сервис не прерывается ни на секунду, но одновременно требуется запас ресурсов на лишний Pod. Обратная пара (`maxUnavailable: 1, maxSurge: 0`) экономит ресурсы, но даёт просадку доступных реплик.

Проверить:

```bash
kubectl -n msa-v3-9z9z9z9z set image deployment/backend backend=docker.io/9z9z9z9z/alert-service-backend:1.0.1
kubectl -n msa-v3-9z9z9z9z rollout status deployment/backend
kubectl -n msa-v3-9z9z9z9z get rs -l app.kubernetes.io/name=backend   # видно два ReplicaSet'а
```

## 7. Чем readinessProbe отличается от livenessProbe и startupProbe?

Все три — периодические проверки, выполняемые kubelet, но с разными последствиями:

| Проба | Вопрос | Действие при провале | Когда работает |
|---|---|---|---|
| **startupProbe** | Закончился ли долгий старт приложения? | Перезапуск контейнера (после исчерпания попыток) | Пока не успешна, liveness и readiness **отключены** |
| **livenessProbe** | Жив ли процесс приложения? | **Перезапуск контейнера** | После старта (после startupProbe) |
| **readinessProbe** | Готов ли Pod принимать трафик? | Pod исключается из endpoints Service (без перезапуска) | После старта (после startupProbe) |

Ключевые отличия:

- **Readiness — про трафик, liveness — про перезапуск.** Провал readiness — мягкий сигнал «временно не слать запросы, Pod жив и, возможно, скоро восстановится». Провал liveness — жёсткий сигнал «процесс завис/умер, нужен restart».
- **startupProbe** нужен для медленно стартующих приложений: без него liveness-проба с коротким таймаутом убила бы контейнер, ещё не закончивший инициализацию. В проекте startupProbe не задан — вместо него у liveness backend указан `initialDelaySeconds: 15`, что даёт похожий эффект для быстрого приложения.

В проекте у backend: readiness — HTTP GET `/health/ready` каждые 5 с (терпит 6 провалов), liveness — HTTP GET `/health/live` каждые 10 с после начальной задержки 15 с. У frontend и proxy — только readiness, у db — readiness через `pg_isready`.

## 8. Почему liveness backend не должна падать при кратковременной недоступности БД?

Liveness-проба отвечает на вопрос «жив ли сам процесс backend?». Если сделать её зависящей от PostgreSQL (например, выполнять `SELECT 1`), то кратковременный отказ БД приведёт к цепочке ошибочных последствий:

1. Liveness начнёт фейлиться у **обеих** реплик backend одновременно — хотя процессы живы и способны отвечать.
2. kubelet начнёт **перезапускать** контейнеры backend. Перезапуск не чинит БД, но создаёт лавину restarts и увеличивает время восстановления.
3. При повторных провалах контейнеры уходят в CrashLoopBackOff, и весь сервис оказывается недоступен дольше самой аварии БД.

Правильное разделение (реализовано в проекте):

- `/health/live` (liveness) — **не обращается к БД**, только проверяет, что процесс FastAPI отвечает;
- `/health/ready` (readiness) — выполняет `SELECT 1`; при недоступной БД возвращает 503, и Service временно исключает Pod из endpoints без перезапуска. Когда БД поднимется, прода снова станет Ready и вернётся в ротацию сама.

Тем самым временная авария зависимости деградирует сервис, но не убивает его процессы.

## 9. Как Service выбирает Pod и что показывает EndpointSlice?

Service выбирает Pod'ы по **label-selector** (`spec.selector`), так же как ReplicaSet: все Pod'ы в namespace с совпадающими метками являются кандидатами. Но в трафик идут не все кандидаты, а только те, которые **готовы** (проходят readinessProbe и находятся в состоянии Ready) и не терминируются.

**EndpointSlice** — объект, который Kubernetes автоматически создаёт на каждый Service и который содержит фактический список конечных точек: пары `IP:port` готовых Pod'ов (плюс их состояние `ready/serving/terminating`). Именно EndpointSlice читает kube-proxy, чтобы запрограммировать правила перенаправления ClusterIP → Pod IP. EndpointSlice — это «снимок текущего здоровья» Service: по нему видно, какие реплики реально принимают трафик.

В проекте Service `backend` имеет selector `app.kubernetes.io/name: backend` и должен показывать два endpoint'а (две реплики). Проверить:

```bash
kubectl -n msa-v3-9z9z9z9z get endpointslices -l kubernetes.io/service-name=backend
kubectl -n msa-v3-9z9z9z9z get endpoints backend
```

Если readinessProbe backend начнёт фейлить, соответствующий endpoint пропадёт из списка без удаления Pod'а.

## 10. Как формируется DNS-имя Service внутри Namespace?

CoreDNS автоматически создаёт для каждого Service DNS-запись вида:

```text
<service>.<namespace>.svc.cluster.local
```

например, `backend.msa-v3-9z9z9z9z.svc.cluster.local`. Существуют сокращённые формы:

- из Pod'а в **том же** namespace достаточно короткого имени `backend` (search-домены в `/etc/resolv.conf` дописывают остальное);
- из другого namespace нужно указывать хотя бы `backend.msa-v3-9z9z9z9z`.

Особый случай — **headless Service** (`clusterIP: None`): у него нет виртуального IP, DNS возвращает напрямую IP-адреса Pod'ов, а каждый Pod StatefulSet'а получает собственное имя `db-0.db.msa-v3-9z9z9z9z.svc.cluster.local`. В проекте такой Service — `db`.

Нюанс в проекте: Nginx gateway использует собственный `resolver kube-dns.kube-system`, который **не применяет** search-домены из `/etc/resolv.conf`, поэтому в `proxy-config` upstream-имена указаны полным FQDN (`backend.msa-v3-9z9z9z9z.svc.cluster.local`). Резолв по переменной (`set $backend_upstream ...; proxy_pass http://$backend_upstream`) откладывается до прихода запроса, поэтому пересоздание Pod'ов с новыми IP не ломает проксирование.

Проверить DNS:

```bash
kubectl -n msa-v3-9z9z9z9z run dns-test --rm -i --restart=Never --image=busybox:1.36 -- nslookup backend
```

## 11. Чем ConfigMap отличается от Secret и почему base64 не является шифрованием?

По механике объекты почти одинаковы (ключ-значение, подключение через env/volumes), но назначение и обращение разные:

- **ConfigMap** — несекретная конфигурация: адреса, порты, имена баз, конфигурационные файлы. Хранится в открытом виде, не требует особых мер защиты. В проекте: `app-config` (DB_HOST, DB_PORT, DB_NAME, DB_USER, SERVICE_NAME, SERVICE_VERSION) и `proxy-config` (весь `default.conf` для Nginx).
- **Secret** — чувствительные данные: пароли, токены, ключи. В проекте: `db-secret` с `POSTGRES_PASSWORD`.

**Почему base64 — не шифрование:** base64 — обратимое кодирование без ключа. Любой, кто может прочитать Secret (`kubectl get secret db-secret -o yaml`), декодирует значение одной командой `base64 -d`. Защита Secret строится на другом:

- разграничение доступа через **RBAC** (Secret'ы можно закрыть отдельно от ConfigMap);
- **encryption at rest** — шифрование Secret'ов в etcd на стороне API-сервера (в k3s включается конфигурацией; без него Secret в etcd хранится как обычный текст);
- дисциплина эксплуатации: Secret не коммитится в Git (в проекте `db-secret` создаётся интерактивной командой из `k8s/01-app-config.yaml`), не выводится в логи, права на файлы ограничены.

Дополнительные практические отличия: Secret можно монтировать в tmpfs-Volume, есть типизация (`kubernetes.io/basic-auth`, `tls` и др.), внешние секрет-хранилища подключаются именно к модели Secret.

## 12. Что запрашивает PVC и кто создает PV в k3s?

**PersistentVolumeClaim** — заявка на хранилище с тремя главными параметрами:

- **объём** — в проекте `resources.requests.storage: 2Gi`;
- **режим доступа (accessModes)** — `ReadWriteOnce`: том может быть смонтирован для записи только одной нодой;
- **StorageClass** — `local-path`: кто и как предоставит хранилище.

В k3s нет статически созданных PV под этот PVC. Вместо этого работает **dynamic provisioning**: контроллер **local-path-provisioner** (Pod в `kube-system`) наблюдает за PVC с классом `local-path` и автоматически создаёт PV — каталог на диске ноды (`/var/lib/rancher/k3s/storage/...`) — и связывает (bind) его с PVC.

Особенность StatefulSet в проекте: PVC не создан вручную, а порождён из `volumeClaimTemplates` — контроллер StatefulSet'а создаёт PVC с именем `data-db-0` (имя тома + имя Pod'а). Проверить:

```bash
kubectl -n msa-v3-9z9z9z9z get pvc          # data-db-0   Bound
kubectl get pv                              # pv с именем pvc-..., local-path
```

Связка PVC↔PV однозначна и постоянна: при пересоздании Pod'а `db-0` тот же PVC (и те же данные) монтируется заново.

## 13. Почему local-path storage не обеспечивает отказоустойчивость при потере ноды?

local-path provisioner создаёт том как **обычный каталог на диске конкретной ноды**. Из этого следует:

- данные физически существуют только на одной ноде — нет репликации;
- при выходе ноды из строя данные недоступны вместе с ней, даже если кластер «жив» в другом месте;
- Kubernetes не может перенести Pod с этим PVC на другую ноду — том не подключаем удалённо, Pod так и останется в ожидании (Pending) или упадёт при монтировании;
- восстановление возможно только после возвращения ноды либо из резервной копии.

В однонодовом кластере этой работы локальный том приемлем (других нод всё равно нет). Для отказоустойчивости нужен сетевой/реплицированный storage: Longhorn, Ceph/Rook, NFS с репликацией, либо managed-диски облака. Это прямое ограничение схемы «одна нода + local-path».

## 14. Почему PostgreSQL оформлен как StatefulSet, а backend — как Deployment?

Разделение по типу состояния:

**PostgreSQL — StatefulSet**, потому что это stateful-приложение с идентичностью:

- нужна **стабильная идентичность**: Pod всегда называется `db-0`, его DNS-имя через headless Service стабильно, том `data-db-0` привязан именно к этой идентичности;
- при пересоздании Pod'а (crash, обновление) тот же PVC `data-db-0` подключается заново, и данные на месте — в Deployment том был бы «привязан к экземпляру ReplicaSet'а», а не к конкретной роли;
- упорядоченный запуск/остановка (при масштабировании реплики создаются и удаляются по порядку: db-0, db-1, …);
- PostgreSQL — single-writer: одна реплика со своим томом, репликация и failover — отдельная история, для которой стабильные имена обязательны.

**backend — Deployment**, потому что это stateless-приложение:

- реплики **взаимозаменяемы**: любой Pod отвечает на любой запрос, состояние — только в БД;
- нужны **rolling update, rollback, история ревизий, масштабирование** — всё это даёт Deployment (в проекте 2 реплики с `maxUnavailable: 0, maxSurge: 1`);
- не нужны стабильные имена и собственные тома: Pod `backend-…-csztv` и `backend-…-fhmc5` ничем не отличаются, Service балансирует между ними.

Итого: уникальность и данные важны → StatefulSet; идентичность не важна, важен жизненный цикл версий → Deployment.

## 15. Что делает Ingress и почему ему нужен ingress controller?

**Ingress** — декларативный объект, описывающий правила приёма внешнего HTTP(S)-трафика:

- по какому **host** (в проекте `alerts.lab.local`);
- по каким **путям** (в проекте `/` с `pathType: Prefix`);
- в какой **Service и порт** направлять (в проекте Service `proxy`, порт 80).

Важно: объект Ingress сам **ничего не делает** — это только данные в etcd. Реально трафик принимает и маршрутизирует **ingress controller** — работающий в кластере прокси, который следит за объектами Ingress и Service и настраивает себя по ним. В k3s ingress controller — **Traefik**, установленный из коробки: он слушает порты 80/443 на адресах ноды и для каждого входящего запроса по заголовку `Host` и пути выбирает Service по правилам Ingress.

Почему нужен именно controller:

- без него некому открыть порт на ноде и принять TCP-соединение — Service типа ClusterIP снаружи недоступен;
- controller реализует TLS-терминацию, соответствие host/path, отказоустойчивость и health-check'и бэкендов;
- `ingressClassName: traefik` в манифесте указывает, какому из возможных контроллеров этот Ingress принадлежит.

Проверить:

```bash
kubectl -n msa-v3-9z9z9z9z get ingress app
curl -H 'Host: alerts.lab.local' http://192.168.1.58/api/alerts
```

## 16. Как k3s Traefik и Nginx gateway участвуют в одном HTTP-маршруте?

В проекте два уровня reverse proxy, и запрос проходит оба:

1. Клиент → `http://alerts.lab.local/...` (запись в `/etc/hosts` указывает на IP ноды `192.168.1.58`).
2. **Traefik** (ingress controller, порт 80 на ноде) принимает запрос, по Ingress `app` (host `alerts.lab.local`, path `/`) находит Service `proxy` и передаёт запрос одному из его Pod'ов.
3. **Nginx gateway** (Deployment `proxy`) — прокси уровня приложения: по своему `default.conf` из ConfigMap `proxy-config`:
   - `location /api/` → rewrite `^/api/(.*)$ /$1` → `proxy_pass http://$backend_upstream:8000` — префикс `/api/` срезается, FastAPI получает `/alerts`;
   - `location /` → `proxy_pass http://$frontend_upstream:80` — статика фронтенда.
4. Nginx резолвит FQDN `backend.msa-v3-9z9z9z9z.svc.cluster.local` через CoreDNS (`resolver kube-dns.kube-system valid=10s`), идёт на ClusterIP Service, kube-proxy доставляет запрос до готового Pod'а.

Зачем два уровня: **Traefik** — инфраструктурная точка входа (единый порт на ноде, управление правилами через Kubernetes API, потенциально TLS и multi-tenant маршрутизация), **Nginx gateway** — прикладная логика маршрутизации конкретного приложения (rewrite `/api`, заголовки `X-Forwarded-*`, переменные upstream с отложенным резолвом). Такое разделение позволяет менять правила приложения внутри ConfigMap, не трогая инфраструктурный контур, и наоборот.

## 17. Какие причины приводят к ImagePullBackOff и CrashLoopBackOff?

**ImagePullBackOff** — kubelet не может скачать образ. Типичные причины:

- образ **не опубликован** в registry или опубликован приватно, а `imagePullSecret` отсутствует/неверен (в этой работе образы `9z9z9z9z/alert-service-*` должны быть public на Docker Hub);
- **неверный тег или имя** (`:1.0.2`, которого нет, опечатка в имени репозитория);
- **нет сети** до registry или исчерпан rate-limit Docker Hub;
- неправильный registry (образ собран локально, а `imagePullPolicy: Always` требует скачивание).

Диагностика: `kubectl describe pod ...` — в Events сообщение `Failed to pull image ... : not found / unauthorized`.

**CrashLoopBackOff** — образ скачан, контейнер стартует и **сразу падает**; kubelet перезапускает его с нарастающей задержкой (backoff). Типичные причины:

- ошибка в приложении при старте (исключение, невалидный конфиг, порт занят);
- отсутствует или неверно подключён **Secret/ConfigMap** (например, не создан `db-secret` — переменная пароля пустая, приложение не может подключиться к БД и падает);
- неверная команда/entrypoint, отсутствующий файл в образе;
- нехватка памяти → **OOMKilled**;
- завалившаяся liveness-проба (если причина не в старте, а в работе).

Диагностика: `kubectl logs <pod> --previous` (лог упавшего экземпляра), `kubectl describe pod ...` (причина завершения, exit code).

## 18. Как доказать самовосстановление, обновление и откат приложения?

Все три свойства демонстрируются командами (собраны в `k8s/verify.sh`):

**Самовосстановление (self-healing).** Удалить Pod вручную и показать, что контроллер восстанавливает желаемое состояние:

```bash
kubectl -n msa-v3-9z9z9z9z delete pod <backend-pod>
kubectl -n msa-v3-9z9z9z9z wait --for=condition=Available deployment/backend
kubectl -n msa-v3-9z9z9z9z get pods -l app.kubernetes.io/name=backend -o wide
```

Появляется новый Pod с новым именем/IP, `deployment` снова 2/2. Дополнительно: DNS-имя Service `backend` остаётся стабильным при смене Pod IP (`nslookup backend` + `get endpointslices`).

**Обновление (rolling update).** Сменить образ и проследить постепенную замену:

```bash
kubectl -n msa-v3-9z9z9z9z set image deployment/backend backend=docker.io/9z9z9z9z/alert-service-backend:1.0.1
kubectl -n msa-v3-9z9z9z9z rollout status deployment/backend
kubectl -n msa-v3-9z9z9z9z get rs -l app.kubernetes.io/name=backend   # старый RS -> 0, новый -> 2
kubectl -n msa-v3-9z9z9z9z rollout history deployment/backend          # ревизии 1 и 2
```

При `maxUnavailable: 0` сервис остаётся доступным на всём протяжении — это видно по непрерывным ответам `curl /api/alerts`.

**Откат (rollback).** Вернуть предыдущую ревизию:

```bash
kubectl -n msa-v3-9z9z9z9z rollout undo deployment/backend
kubectl -n msa-v3-9z9z9z9z rollout status deployment/backend
kubectl -n msa-v3-9z9z9z9z get deployment backend -o jsonpath='{.spec.template.spec.containers[0].image}'
```

Образ снова `1.0.0` — откат доказан. **Сохранность данных** при пересоздании БД доказывается удалением `db-0`: PVC остаётся `Bound`, после перезапуска `SELECT` возвращает созданный ранее алерт (шаги 10 сценария `verify.sh`).

## 19. Почему следует использовать версионированные image tags?

Тег `latest` (или отсутствие тега) — плавающая ссылка: в разные моменты времени за ним может стоять разный образ. Последствия:

- **невоспроизводимость:** два кластера с «одинаковым» манифестом могут запустить разные версии; нельзя сказать, какая именно версия кода сейчас в проде;
- **неоднозначный rollback:** `rollout undo` вернёт ревизию шаблона, но если и там тег `latest`, образ при повторном скачивании может оказаться уже **новым**, а не старым — «откат» превратится в накат;
- **капризный кэш:** при `imagePullPolicy: IfNotPresent` нода может держать устаревший образ под тем же тегом, и реплики одной версии окажутся разными;
- **бессмысленная история ревизий:** ревизии Deployment различаются только тегом; с одинаковым `latest` история ничего не показывает.

Версионированные теги (`1.0.0`, `1.0.1`) делают каждую ревизию однозначной: образ неизменяем, обновление и откат — осмысленные смены версии, что и демонстрируется в шаге rolling update/rollback этой работы. Публикация в Docker Hub с явным тегом — обязательная часть процедуры сдачи.

## 20. Какие ограничения имеет односерверный кластер по сравнению с HA-кластером?

Односерверный k3s этой работы:

- **Единая точка отказа control plane:** API-сервер, etcd и scheduler живут на одной машине. Её отказ останавливает управление кластером целиком; etcd не реплицирована.
- **Единая точка отказа workload:** Pod'ы не могут быть перенесены на другую ноду — при отказе ноды приложение недоступно полностью, самовосстановление не сработает (некому и негде пересоздавать Pod'ы).
- **Хранилище без отказоустойчивости:** `local-path` держит данные на диске этой же ноды (см. вопрос 13) — потеря диска/ноды = потеря данных.
- **Обслуживание с простоем:** обновление ОС/k3s требует остановки единственной ноды; rolling update нод невозможен.
- **Ограниченные ресурсы:** масштабирование упирается в CPU/RAM одной машины; нет географического/стоечного разнесения.
- **Ingress тоже на одной ноде:** Traefik слушает порт 80 на её адресе — нет выделенного LB.

HA-кластер (в k3s — 3 server-ноды с embedded etcd + worker-ноды) даёт: кворум etcd и выживание control plane при отказе одной ноды, перенос Pod'ов на живые ноды (с самовосстановлением), возможность реплицированного storage (Longhorn/Ceph), обновление нод по очереди без простоя, внешний LB перед API-сервером, pod anti-affinity для разнесения реплик по нодам. Односерверная схема выбрана в работе как учебная минимальная: она полноценно демонстрирует механики Kubernetes (rolling update, probes, PVC, Ingress), но не демонстрирует отказоустойчивость инфраструктуры.

---

## Приложение. Как открыть приложение в браузере

Ingress срабатывает по заголовку `Host: alerts.lab.local`, поэтому нужна запись в `/etc/hosts` на машине, где открывается браузер:

```bash
echo "192.168.1.58 alerts.lab.local" | sudo tee -a /etc/hosts
```

`192.168.1.58` — адрес ноды k3s (виден в `kubectl get ingress app` в колонке ADDRESS). После этого:

- **http://alerts.lab.local** — фронтенд (страница алертов);
- **http://alerts.lab.local/api/alerts** — JSON ответ FastAPI через gateway.

Без правки `/etc/hosts` проверка делается curl с заголовком Host:

```bash
curl -H 'Host: alerts.lab.local' http://192.168.1.58/
curl -H 'Host: alerts.lab.local' http://192.168.1.58/api/alerts
```

Полная демонстрация всех механик (self-healing, DNS, масштабирование, rolling update → rollback, сохранность данных):

```bash
NODE_IP=192.168.1.58 ./k8s/verify.sh
```

---

## Источники для дополнительной проверки

1. [Kubernetes: Pods](https://kubernetes.io/docs/concepts/workloads/pods/)
2. [Kubernetes: Deployments и rolling update](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
3. [Kubernetes: ReplicaSet](https://kubernetes.io/docs/concepts/workloads/controllers/replicaset/)
4. [Kubernetes: StatefulSets](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/)
5. [Kubernetes: Services и EndpointSlices](https://kubernetes.io/docs/concepts/services-networking/service/)
6. [Kubernetes: DNS for Services and Pods](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/)
7. [Kubernetes: Ingress](https://kubernetes.io/docs/concepts/services-networking/ingress/)
8. [Kubernetes: ConfigMaps и Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
9. [Kubernetes: Persistent Volumes и Storage Classes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)
10. [Kubernetes: Pod Lifecycle — probes](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#container-probes)
11. [k3s документация](https://docs.k3s.io/)
12. [Rancher local-path provisioner](https://github.com/rancher/local-path-provisioner)
