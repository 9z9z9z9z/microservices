# Вариант 3. Оповещения.

#### В варианте должны быть: 
1) GET-фильтр по `status` и `alert_code`;
2) PATCH на изменение существующего ресурса (с ограничением на редактирование полей: `desciption`, `severity`, либо его "открытость");

3) `Location`, который возвращается при создании;
4) Диагностические заголовки;
5) Учитывание `https`;
6) ТЕСТЫ;
---

# Отчёт по выполнению лабораторной работы

## 1.
``` bash
    source ../.venv/bin/activate
    pytest -q
```

Результат выполнения (зафиксирован на момент начала выполненя ЛР):
``` bash
 $ pytest -q
...........                     [100%]
11 passed in 0.44s
```
---
## 2. 
В первом терминале: `uvicorn main:app --reload`

Открываем второй терминал...
И выполняем:
``` bash
$ curl -v -H 'X-Request-ID: lab2-demo' http://127.0.0.1:8000/health

*   Trying 127.0.0.1:8000...
* Connected to 127.0.0.1 (127.0.0.1) port 8000
> GET /health HTTP/1.1
> Host: 127.0.0.1:8000
> User-Agent: curl/8.5.0
> Accept: */*
> X-Request-ID: lab2-demo
> 
< HTTP/1.1 200 OK
< date: Thu, 24 Sep 2026 16:53:52 GMT
< server: uvicorn
< content-length: 71
< content-type: application/json
< 
* Connection #0 to host 127.0.0.1 left intact
{"status":"ok","service":"maintenance-alert-service","version":"0.1.0"
```
Всё в порядке, двигаемся дальше

| Наблюдение | Уровень | 
|---|---|
| 127.0.0.1 | Наш IP-шник |
| 8000 | Используемый порт |
| GET /health | тип и endpoint запроса |
| 200 ОК | Код возврата |
| application/json | Медиатип |

---
## 3. 

Теперь GET запрос у нас умный и позволяет, при наличии фильтров, отсеять ненужные алярмы.

Пример работы:

``` bash
> curl -i http:/127.0.0.1:8000/alerts

HTTP/1.1 200 OK
date: Mon, 28 Sep 2026 13:06:56 GMT
server: uvicorn
content-length: 237
content-type: application/json

[{"alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","id":"alert-001","status":"open"},{"alert_code":"123","description":"some_alert","severity":"warning","id":"b39c7808-f0cf-41fd-901b-f57f737ebe75","status":"open"}]
```

``` bash
> curl -i http:/127.0.0.1:8000/alerts?status=opea

HTTP/1.1 422 Unprocessable Content
date: Mon, 28 Sep 2026 13:08:17 GMT
server: uvicorn
content-length: 172
content-type: application/json

{"detail":[{"type":"literal_error","loc":["query","status"],"msg":"Input should be 'open' or 'acknowledged'","input":"opea","ctx":{"expected":"'open' or 'acknowledged'"}}]}
```

``` bash
> curl -i http:/127.0.0.1:8000/alerts?status=open
HTTP/1.1 200 OK
date: Mon, 28 Sep 2026 13:08:54 GMT
server: uvicorn
content-length: 237
content-type: application/json

[{"alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","id":"alert-001","status":"open"},{"alert_code":"123","description":"some_alert","severity":"warning","id":"b39c7808-f0cf-41fd-901b-f57f737ebe75","status":"open"}]
```
---

## 4.

Далее пройдёмся по PATCH запросу с ограничениями.

Пример связки для демонстрации:

``` bash
> curl -i http://127.0.0.1:8000/alerts
HTTP/1.1 200 OK
date: Mon, 28 Sep 2026 15:12:12 GMT
server: uvicorn
content-length: 108
content-type: application/json

[{"alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","id":"alert-001","status":"open"}]

> curl -i -X PATCH http://127.0.0.1:8000/alerts/alert-001 \
    -H 'Content-Type: application/json' -d '{"status":"acknowledged"}'

HTTP/1.1 200 OK
date: Mon, 28 Sep 2026 15:14:33 GMT
server: uvicorn
content-length: 114
content-type: application/json

{"alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","id":"alert-001","status":"acknowledged"}

> curl -i http://127.0.0.1:8000/alerts

HTTP/1.1 200 OK
date: Mon, 28 Sep 2026 15:14:41 GMT
server: uvicorn
content-length: 116
content-type: application/json

[{"alert_code":"press-07","description":"TEMP_HIGH","severity":"critical","id":"alert-001","status":"acknowledged"}]
```

---

## 5.

Далее работаем с уже существующим POST-методом для создания alert-а и добавляем к возврату location новой сущности.

``` bash
> curl -i -X POST http://127.0.0.1:8000/alerts \
          -H 'Content-Type: application/json' \
          -d '{"alert_code":"123","description":"some_info","severity":"warning"}'

HTTP/1.1 201 Created
date: Mon, 28 Sep 2026 15:24:14 GMT
server: uvicorn
content-length: 127
content-type: application/json
location: /alerts/b2702b79-3a0c-4899-b34a-f3ce9777bd35

{"alert_code":"123","description":"some_info","severity":"warning","id":"b2702b79-3a0c-4899-b34a-f3ce9777bd35","status":"open"
```

## 6. Добавляем корреляцию и измерение времени в заголовки

Пример ответа, взятый из `/docs`:
```json
	
Response body

{
  "status": "ok",
  "service": "maintenance-alert-service",
  "version": "0.1.0"
}

Response headers

 content-length: 71 
 content-type: application/json 
 date: Mon,19 Oct 2026 17:38:19 GMT 
 server: uvicorn 
 x-process-time-ms: Hi! 1.85 
 x-request-id: 64af5244-daa7-4f0e-bf6a-3c6cb58d5b64 
```

## 7. Теперь шагаем по проверке `OpenAPI` и `Swagger UI`.

1. Открываем `http://127.0.0.1:8000/docs` - готово
2. Усиленно ищем GET запрос `/alerts` и вводим в графу `alert_id`- "alert-001":
3. Невероятным образом сопоставляем:
``` json
Request URL
http://127.0.0.1:8000/alerts/alert-001
```
``` json
curl -X 'GET' \
  'http://127.0.0.1:8000/alerts/alert-001' \
  -H 'accept: */*'
```
``` json
Response body
{
  "alert_code": "press-07",
  "description": "TEMP_HIGH",
  "severity": "critical",
  "id": "alert-001",
  "status": "open"
}

Response headers
 content-length: 106 
 content-type: application/json 
 date: Mon,19 Oct 2026 17:47:21 GMT 
 server: uvicorn 
 x-process-time-ms: Hi! 0.89 
 x-request-id: 0de11a73-1d49-4d21-b97f-40a295614756 
```

4. Выполняем POST alert-а:
``` json
Curl
curl -X 'POST' \
  'http://127.0.0.1:8000/alerts' \
  -H 'accept: */*' \
  -H 'Content-Type: application/json' \
  -d '{
  "alert_code": "a",
  "description": "bb",
  "severity": "warning"
    }'
```
``` json
Request URL
http://127.0.0.1:8000/alerts
```

``` json
Code
201	
Response body
{
  "alert_code": "a",
  "description": "bb",
  "severity": "warning",
  "id": "47fe2f48-9909-47b7-add4-7328cb65fdb4",
  "status": "open"
}

Response headers
 content-length: 118 
 content-type: application/json 
 date: Mon,19 Oct 2026 17:55:51 GMT 
 location: /alerts/47fe2f48-9909-47b7-add4-7328cb65fdb4 
 server: uvicorn 
 x-process-time-ms: Hi! 0.93 
 x-request-id: e092eb9b-3593-465e-997c-c28b4774905b 
```
5. Дальше проверяем PATCH:
(Успешный вариант 200)
``` json
Response body
{
  "alert_code": "a",
  "description": "string",
  "severity": "warning",
  "id": "47fe2f48-9909-47b7-add4-7328cb65fdb4",
  "status": "open"
}

Response headers
 content-length: 122 
 content-type: application/json 
 date: Mon,19 Oct 2026 18:00:01 GMT 
 server: uvicorn 
 x-process-time-ms: Hi! 1.15 
 x-request-id: a6fe2cd6-2951-4a6b-93b4-3f01ebf0c7a3 
```

(Неуспешный 404)
``` json
Error: Not Found

Response body
{
  "detail": "Alert 47fe2f48-9909-47b7-add4-\\ not found"
}

Response headers
 content-length: 55 
 content-type: application/json 
 date: Mon,19 Oct 2026 18:01:14 GMT 
 server: uvicorn 
 x-process-time-ms: Hi! 0.92 
 x-request-id: 4c9989a9-5c2f-4e2d-ad6f-6e355880456e 
```

6. Открываем `http://127.0.0.1:8000/openapi.json` и вычленяем paths, parameters, responses, components/schemas:

![](../imgs/paths.png)

![](../imgs/alerts_patch_example.png)

![](../imgs/components_schemas.png)

---

## 8. Пытаемся запустить сервис по https

``` bash
mkdir -p certs

openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
    -keyout certs/dev-key.pem -out certs/dev-cert.pem \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

uvicorn main:app --host 127.0.0.1 --port 8443 \
    --ssl-keyfile certs/dev-key.pem \
    --ssl-certfile certs/dev-cert.pem
```
Swagger открывается

![](../imgs/https.png)

## 9. Делаем великолепный nginx

``` bash
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
    -keyout certs/dev-key.pem -out certs/dev-cert.pem \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

chmod 600 certs/dev-key.pem
```

``` bash
sudo install -m 644 \
  /home/nikolay/dev/microservices/.certs/dev-cert.pem \
  /etc/ssl/certs/alerts-dev-cert.pem

sudo install -m 600 \
  /home/nikolay/dev/microservices/.certs/dev-key.pem \
  /etc/ssl/private/alerts-dev-key.pem
```

Создаём nginx.conf и переносим его:
``` bash
sudo touch /etc/nginx/conf.d/alerts.conf
```
Содержимое
``` nginx
upstream alerts_backend {
    server 127.0.0.1:8001;
    server 127.0.0.1:8002;
}

server {
    listen 8443 ssl;
    server_name localhost;

    # TLS-сертификат и приватный ключ
    ssl_certificate     /etc/ssl/certs/alerts-dev-cert.pem;
    ssl_certificate_key /etc/ssl/private/alerts-dev-key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 1m;

    location / {
	      # Вот этой штукой как раз и делаем распределение
        proxy_pass http://alerts_backend;

        # Заголовки исходного запроса
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
	      proxy_set_header X-Request-IP $request_id;

	proxy_connect_timeout 2s;
	proxy_read_timeout 5s;
    }
}

# Перенаправление HTTP на HTTPS
server {
    listen 8080;
    server_name localhost 127.0.0.1;

    return 301 https://$host:8443$request_uri;
}
```

Примеры того, что всё работает
``` bash
  curl \
    --cacert ../.certs/dev-cert.pem \
    https://localhost:8443/health

{"status":"ok","service":"alert-instance-1","version":"0.1.0"}⏎

  curl \
    --cacert /home/nikolay/dev/microservices/.certs/dev-cert.pem \
    -X POST https://localhost:8443/alerts \
    -H "Content-Type: application/json" \
    -d '{"alert_code": "press-08", "description": "PRESSURE_HIGH", "severity": "warning"}'

{"alert_code":"press-08","description":"PRESSURE_HIGH","severity":"warning","id":"37093119-e54b-44a5-a207-e1c94517650e","status":"open"}⏎ 
```
## 10. А теперь тесты
Таблица с информацией по тестам:

| №	| Тест	| Что проверяет	| Ожидаемый код |
| ---| --- | --- | --- |
1	| test_health | Эндпоинт проверки состояния сервиса /health доступен	200
2	| test_seed_alert_is_readable | Начальная тревога alert-001 доступна; её severity равен critical | 200
3	| test_get_unknown_alert_404 | Запрос тревоги с несуществующим ID возвращает ошибку | 404
4	| test_create_alert_201 | Создание тревоги; проверяются поля ответа, ID и статус open, затем созданная тревога удаляется | 201, затем 200
5	| test_publish_existing_alert_409 | Повторное создание открытой тревоги с теми же кодом и описанием запрещено | 201, затем 409
6	| test_deleting_exiting_alert_200 | Создание тревоги и успешное удаление существующей записи | 201, затем 200
7	| test_deleting_unknown_alert_404 | Удаление тревоги с несуществующим ID | 404
8	| test_create_invalid_payload_422 | Некорректные поля при создании: пустой alert_code, слишком короткое описание и недопустимый severity | 422
9	| test_acknowledge_alert_200 | Создание открытой тревоги и её успешное подтверждение; проверяются ID и новый статус | 201, затем 200
10 | test_acknowledge_unknown_alert_404 | Подтверждение несуществующей тревоги | 404
11 | test_acknowledge_acknowledged_alert_409 | Повторное подтверждение уже подтверждённой тревоги запрещено | 201, затем 200, затем 409
12 | test_filter_by_status | Фильтр по status возвращает только ожидаемую тревогу alert-002 | 200
13 | test_filter_by_two_fields | Одновременная фильтрация по alert_code и status | 200
14 | test_filter_invalid_status_422 | Недопустимое значение фильтра, например status=closed | 422
15 | test_filter_contradictory_filters_400 | Два фильтра по отдельности совпадают с данными, но их комбинация противоречива | 400
16 | test_patch_changes_only_provided_field | PATCH меняет только description, не затрагивая остальные поля тревоги | 200
17 | test_patch_empty_payload_400 | Пустое тело PATCH не принимается | 400
18 | test_patch_reopen_acknowledged_alert_409 | Подтверждённую тревогу нельзя перевести обратно в open через PATCH | 409
19 | test_creation_returns_location_header | Создание возвращает 201 и заголовок Location с URI новой тревоги | 201
20 | test_http_request_diagnostic_headers | Возврат X-Request-ID и числового неотрицательного X-Process-Time-ms | 200

---


# Таблица с маршрутами.

| Метод | URI | Входные данные | Успешный статус | Ошибки |
| :---: | :---: | :---: | :---: | :---: |
| GET | /health | Нет | 200 OK | —
| GET | /alerts | Query-параметры: alert_code, description, status | 200 OK — найден список тревог | <ul><li>400 — противоречивые фильтры;</li> <li>404 — нет подходящих тревог;</li> <li>422 — недопустимые query-параметры;</li></ul>|
| GET | /alerts/{alert_id} | alert_id в URI | 200 OK — тревога найдена | 404 — тревога не найдена |
| POST | /alerts | JSON: alert_code, description, severity | 201 Created | <ul><li>409 — уже есть открытая тревога с теми же кодом и описанием;</li><li>422 — невалидное тело запроса </li></ul>|
| POST | /alerts/delete_alert/{alert_id} | alert_id в URI | 200 OK | 404 — тревога не найдена |
| PATCH | /alerts/{alert_id} | alert_id в URI; JSON с полями description, severity, status | 200 OK — тревога обновлена | <ul><li>400 — пустое тело;</li><li>404 — тревога не найдена;</li><li>409 — нет фактических изменений или запрещён переход статуса;</li><li>422 — невалидное тело запроса</li></ul>|
| POST | /alerts/{alert_id}/acknowledge | alert_id в URI | 200 OK — тревога подтверждена | 404 — тревога не найдена; 409 — тревога уже подтверждена |
---

