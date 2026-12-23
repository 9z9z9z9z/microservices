# Отчёт по лабораторной работе № 5

**Образовательная организация:** [название]  
**Дисциплина:** Микросервисная архитектура  
**Студент:** [ФИО]  
**Группа:** [группа]  
**Преподаватель:** [ФИО преподавателя]  
**Дата выполнения:** [дата]

**Тема:** Разработка gRPC взаимодействия API Gateway и механизмов надёжности.  
**Вариант:** 3 — оповещения об обслуживании оборудования.  
**Namespace:** msa-v3-drlivsie.  
**Ветка:** lab5-v2.

> Шаблон содержит структуру и команды экспериментов. Фактические ответы, логи, статистику и снимки экрана заполнить самостоятельно после выполнения startup/README_lab5.md. Не выдумывать результаты. Не включать Secret, пароль, kubeconfig, access token или приватный TLS-ключ.

## 1. Титульная информация и конфигурация стенда

| Параметр | Фактическое значение |
|---|---|
| Вариант | 3 — оповещения об обслуживании |
| Host | alerts.lab.local |
| Namespace | msa-v3-drlivsie |
| Безопасный RPC | GetNotice |
| RPC изменения состояния | AcknowledgeNotice |
| Deadline | 300 ms |
| Gateway limit | 10 requests/second |
| ОС VM | Ubuntu Server 24.04.5 LTS |
| k3s / Kubernetes | [вставить фактические версии] |
| Docker Engine | 29.9.3 на Linux Mint |
| Backend / frontend / PostgreSQL | Существующие ресурсы ЛР № 4 |

## 2. Итоговая архитектура

```text
Клиент
  -> HTTPS alerts.lab.local/api/v1/...
  -> Traefik Ingress (TLS termination)
  -> Service lab5-gateway
  -> Nginx API Gateway
       -> Service rest-facade:8000 (HTTP/JSON)
            -> gRPC client; deadline 300 ms; retry только GetNotice
            -> Service domain-grpc:50051 (gRPC/HTTP2)
                 -> PostgreSQL Service db:5432
                 -> существующая БД alerts, таблица alerts
```

TLS завершается на Traefik Ingress; внутренний трафик внутри учебного namespace — plaintext.
Nginx Gateway выполняет version routing, rate limit, передачу X-Request-ID и upstream timeout.
Readiness REST facade проверяет локальный HTTP-процесс, а не gRPC upstream: это сохраняет
доступность фасада во время отказа gRPC и позволяет преобразовать UNAVAILABLE в HTTP 503.

| Компонент | Kubernetes-объекты | Назначение |
|---|---|---|
| Traefik | системный Ingress Controller | HTTPS вход и маршрутизация по host/path |
| lab5-gateway | Deployment + ClusterIP Service + ConfigMap | Nginx Gateway, limit 10 r/s |
| rest-facade | Deployment + ClusterIP Service | REST/JSON → gRPC |
| domain-grpc | Deployment (2 replicas) + ClusterIP Service | NoticeService RPC |
| db | существующий StatefulSet/Service/PVC из ЛР № 4 | PostgreSQL, отдельная БД не создаётся |

## 3. Protobuf контракт и генерация

Файл: proto/domain.proto.

Фрагмент контракта:

```protobuf
syntax = "proto3";

package alerts.v1;

service NoticeService {
  rpc GetNotice(GetNoticeRequest) returns (NoticeReply);
  rpc AcknowledgeNotice(AcknowledgeNoticeRequest) returns (NoticeReply);
}

message GetNoticeRequest { string id = 1; }
message AcknowledgeNoticeRequest { string id = 1; }

message NoticeReply {
  string id = 1;
  string alert_code = 2;
  string description = 3;
  string severity = 4;
  string status = 5;
  string instance = 6;
}
```

Команда генерации:

```bash
python -m grpc_tools.protoc \
  -I ./proto \
  --python_out=./grpc_service/generated \
  --grpc_python_out=./grpc_service/generated \
  ./proto/domain.proto
```

Вставить фактический вывод успешной генерации и проверки импортов. Generated-файлы не редактируются вручную.

## 4. REST → gRPC преобразование и status code → HTTP

| HTTP маршрут | gRPC метод | Семантика | Retry |
|---|---|---|---|
| GET /api/v1/notices/{id} | GetNotice | Чтение существующего уведомления | Ограниченный, только UNAVAILABLE |
| POST /api/v1/notices/{id}/acknowledge | AcknowledgeNotice | Изменение статуса на acknowledged | Не выполняется |

| gRPC status | HTTP status | Значение |
|---|---:|---|
| INVALID_ARGUMENT | 400 | Неверные входные данные |
| NOT_FOUND | 404 | Уведомление не найдено |
| FAILED_PRECONDITION | 409 | Уведомление уже acknowledged |
| UNAVAILABLE | 503 | gRPC сервис временно недоступен |
| DEADLINE_EXCEEDED | 504 | Истёк deadline RPC |
| Остальные ошибки | 502 | Ошибка upstream/gRPC |

Вставить фрагмент фактического кода преобразования из rest_facade/main.py и ответов HTTP.

## 5. Deadline и retry

Deadline варианта 3 — 300 ms на весь RPC-вызов, включая ожидание между попытками.
Retry реализован явно в rest_facade/grpc_client.py:
- GetNotice — максимум 3 попытки всего (первоначальная + не более двух повторов);
- повтор разрешён только при статусе UNAVAILABLE;
- интервалы ожидания: 50 ms, затем 100 ms;
- все попытки и задержки укладываются в один общий deadline 300 ms;
- AcknowledgeNotice выполняется ровно один раз и автоматически не повторяется;
- дополнительная Service Config для gRPC channel не используется.

**Результат:** [вставить фрагмент Service Config, логический пример числа попыток и фактические логи.]

## 6. Kubernetes manifests и публикация образов

Манифесты находятся в k8s/lab5/:
- grpc-service.yaml — gRPC Deployment и Service;
- rest-facade.yaml — REST facade Deployment и Service;
- gateway-config.yaml — Nginx Gateway ConfigMap;
- gateway.yaml — Nginx Gateway Deployment и Service;
- ingress.yaml — Ingress /api/v1 с TLS.

Docker Hub:
- https://hub.docker.com/r/9z9z9z9z/maintenance-alert-grpc/tags
- https://hub.docker.com/r/9z9z9z9z/maintenance-alert-facade/tags

Используемые образы:
- docker.io/9z9z9z9z/maintenance-alert-grpc:1.0.0
- docker.io/9z9z9z9z/maintenance-alert-facade:1.0.1

Вставить вывод Docker Hub tags/digest и:

```bash
kubectl get pods,services,endpointslices,ingress -n msa-v3-drlivsie -o wide
kubectl get deployment domain-grpc rest-facade lab5-gateway -n msa-v3-drlivsie
kubectl exec deployment/lab5-gateway -n msa-v3-drlivsie -- nginx -t
```

## 7. Успешный gRPC и HTTPS вызов

**Direct gRPC:**

```bash
kubectl run grpcurl -n msa-v3-drlivsie --rm -it --restart=Never \
  --image=fullstorydev/grpcurl:v1.9.3 -- \
  -plaintext -H 'x-request-id: lab5-direct-01' \
  -d '{"id":"alert-001"}' \
  domain-grpc:50051 alerts.v1.NoticeService/GetNotice
```

[Вставить фактический ответ grpcurl, включая поле instance.]

**HTTPS через Gateway:**

```bash
curl -k -i -H 'X-Request-ID: lab5-http-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
```

[Вставить фактический HTTP status, JSON и response header X-Request-ID.]

## 8. Correlation ID

Использованный тестовый ID: [вставить значение].

```bash
kubectl logs deployment/lab5-gateway -n msa-v3-drlivsie --tail=100
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie \
  --all-containers=true --prefix=true --tail=100
```

[Вставить строки из логов Gateway, REST facade и gRPC с одним и тем же request ID. Показать rpc_method, grpc_code, elapsed_ms и instance.]

## 9. Эксперимент 1 — Deadline

Задать задержку 1000 ms при deadline 300 ms:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=1000
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie --prefix=true --tail=100
```

[Вставить фактический HTTP 504, gRPC DEADLINE_EXCEEDED и elapsed_ms.]

Сбросить задержку:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_DELAY_MS=0
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
```

[Вставить подтверждение восстановления.]

**Объяснение:** [объяснить, почему увеличение timeout не всегда корректно: оно увеличивает время удержания ресурсов, не устраняя медленную зависимость или отказ.]

## 10. Эксперимент 2 — Временная недоступность и retry

**Контролируемый retry чтения.** Одна реплика и одна искусственно заданная ошибка UNAVAILABLE:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=1
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_FAIL_GET_ATTEMPTS=1
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i -H 'X-Request-ID: lab5-retry-01' \
  https://alerts.lab.local/api/v1/notices/alert-001
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie --prefix=true --tail=100
```

[Вставить логи с тем же request ID: UNAVAILABLE, затем OK после retry; описать число попыток.]

Сбросить fault injection и вернуть две реплики:

```bash
kubectl set env deployment/domain-grpc -n msa-v3-drlivsie TEST_FAIL_GET_ATTEMPTS=0
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
```

**Полная недоступность:** масштабировать gRPC Deployment в ноль:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=0
kubectl get endpointslices -n msa-v3-drlivsie \
  -l kubernetes.io/service-name=domain-grpc
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
curl -k -i -X POST \
  https://alerts.lab.local/api/v1/notices/<notice-id>/acknowledge
```

[Вставить UNAVAILABLE / HTTP 503, факт отсутствия endpoints, объяснить разницу безопасного GET и операции изменения состояния.]

Восстановить:

```bash
kubectl scale deployment/domain-grpc -n msa-v3-drlivsie --replicas=2
kubectl rollout status deployment/domain-grpc -n msa-v3-drlivsie
curl -k -i https://alerts.lab.local/api/v1/notices/alert-001
```

[Вставить результат успешного повторного вызова после восстановления.]

## 11. Эксперимент 3 — Rate limiting

Параметры варианта 3: 10 requests/second, burst=4, nodelay.

```bash
seq 1 40 | xargs -P20 -I{} sh -c \
  'curl -k -s -o /dev/null -w "%{http_code}\n" \
  -H "X-Request-ID: lab5-rate-{}" \
  https://alerts.lab.local/api/v1/notices/alert-001' \
  | sort | uniq -c
```

[Вставить фактическое количество ответов по HTTP-кодам. Ожидается наличие успешных кодов и 429; точное количество 429 зависит от параллелизма и burst.]

## 12. Диагностика одной ошибки

Симптом: [фактический симптом].  
Причина: [подтверждённая причина].  
Проверка:

```bash
kubectl get pods,svc,endpointslices -n msa-v3-drlivsie
kubectl describe pod <pod-name> -n msa-v3-drlivsie
kubectl logs deployment/rest-facade -n msa-v3-drlivsie --tail=100
kubectl logs -l app=domain-grpc -n msa-v3-drlivsie --prefix=true --tail=100
kubectl get events -n msa-v3-drlivsie --sort-by=.lastTimestamp
```

Исправление: [что изменено].  
Повторная проверка: [фактическое подтверждение].

## 13. Итоговый вывод

[Заполнить по фактическим результатам: генерация protobuf, прямой gRPC, REST facade, correlation ID, deadline, retry, status mapping, Nginx rate limiting, Kubernetes Deployment/Service и временный отказ/восстановление. Отдельно указать, что retry применяется только к безопасному чтению, а AcknowledgeNotice не повторяется автоматически.]

## 14. Контрольные вопросы

1. Чем модель RPC отличается от ресурсной модели REST?
2. Почему нельзя изменять или повторно использовать номер protobuf-поля?
3. Какие четыре режима вызовов поддерживает gRPC?
4. Чем deadline отличается от timeout отдельного сетевого этапа?
5. Когда следует возвращать UNAVAILABLE, а когда FAILED_PRECONDITION?
6. Почему автоматический retry опасен для операции изменения состояния?
7. Зачем retry ограничивают общим deadline и числом попыток?
8. Какие функции API Gateway нельзя переносить в предметный сервис?
9. Почему объектная авторизация остаётся внутри бизнес-сервиса?
10. Как Kubernetes Service участвует в обнаружении gRPC-сервиса?
11. Почему HTTP 504 может появиться и в gateway, и в REST-фасаде?
12. Как correlation ID передаётся из HTTP в gRPC?
13. Что произойдёт, если retry одновременно настроен в клиенте, gateway и service mesh?
