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
3. 



