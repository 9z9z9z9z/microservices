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


