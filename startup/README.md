# Запуск проекта 0 (текущее состояние)

Документ описывает запуск **текущей версии проекта из ветки `lab3-v2`**. Это инструкция по развёртыванию уже подготовленного приложения, а не инструкция по установке Docker, Python, Node.js, PostgreSQL или других приложений на рабочую машину.

## 1. Что запускается

В корне репозитория находится `compose.yaml`. Он поднимает четыре сервиса:

| Сервис | Назначение | Внутренний адрес |
|---|---|---|
| `proxy` | Единая внешняя точка входа; Nginx маршрутизирует UI и API | порт 80 |
| `frontend` | Собранный React-интерфейс, который раздаёт Nginx | `frontend:80` |
| `backend` | FastAPI, SQLAlchemy и бизнес-логика тревог | `backend:8000` |
| `db` | PostgreSQL 16 | `db:5432` |

Схема обращения:

```text
Браузер
  |
  | http://localhost:8080
  v
proxy (Nginx)
  |-- /           --> frontend (статические файлы React)
  |
  \-- /api/...    --> backend (FastAPI; префикс /api снимается Nginx)
                           |
                           v
                       db (PostgreSQL 16)
                           |
                           v
                  volume: postgres_data
```

На хост публикуется только порт Nginx. Порты backend и PostgreSQL наружу не пробрасываются. Сеть `data` помечена как internal; backend подключён к обеим внутренним сетям — `edge` и `data`.

## 2. Подготовка конфигурации проекта

Все команды ниже выполняются **из корня репозитория**, где расположен `compose.yaml`.

1. Убедитесь, что используете нужную ветку и актуальную рабочую копию:

   ```bash
   git status --short
   git branch --show-current
   ```

   Для описанного состояния ожидается ветка `lab3-v2`. Если репозиторий уже получен и ветка выбрана, повторно клонировать его не нужно.

2. Создайте локальный файл конфигурации из шаблона:

   ```bash
   cp .env.example .env
   ```

3. Откройте `.env` и задайте значения:

   ```dotenv
   POSTGRES_DB=alerts
   POSTGRES_USER=alerts
   POSTGRES_PASSWORD=replace_with_a_local_password
   APP_PORT=8080
   ```

   Замените `POSTGRES_PASSWORD` на собственный пароль для локального окружения. Значения БД должны быть согласованы: Compose передаёт их контейнеру PostgreSQL и backend. `APP_PORT` — порт на хосте, на котором будет доступен Nginx; если он занят, укажите свободный порт.

   Файл `.env` исключён из Git через `.gitignore`. Не добавляйте его в коммиты и не публикуйте пароль.

4. Проверьте итоговую конфигурацию Compose:

   ```bash
   docker compose config --quiet
   ```

   Команда должна завершиться без ошибок. Не выводите полный результат `docker compose config` в публичные логи или переписку: в нём могут присутствовать значения переменных окружения.

## 3. Запуск

Для первоначального запуска или пересборки приложения из текущего исходного кода:

```bash
docker compose up --build -d
```

Compose соберёт образы backend, frontend и proxy по Dockerfile проекта, затем запустит контейнеры и дождётся зависимостей, заданных через `depends_on`. Образ PostgreSQL 16 будет получен из реестра, если его ещё нет локально.

Для просмотра состояния:

```bash
docker compose ps
```

Дождитесь состояния `healthy` у сервисов с healthcheck. У `db` проверяется доступность PostgreSQL через `pg_isready`; у backend — `/health/ready`; у frontend и proxy — HTTP-ответ на корневой путь.

Если нужно следить за запуском:

```bash
docker compose logs -f
```

Для просмотра логов одного компонента:

```bash
docker compose logs -f db
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f proxy
```

Остановить просмотр логов можно сочетанием `Ctrl+C`; это не останавливает контейнеры, если команда запущена только для чтения логов.

## 4. Проверка доступности

При стандартном `APP_PORT=8080` откройте в браузере:

| Назначение | Адрес |
|---|---|
| Основной интерфейс | http://localhost:8080/ |
| Swagger UI | http://localhost:8080/api/docs |
| OpenAPI JSON | http://localhost:8080/api/openapi.json |
| Liveness backend | http://localhost:8080/api/health/live |
| Readiness backend с проверкой БД | http://localhost:8080/api/health/ready |
| Список тревог | http://localhost:8080/api/alerts |

Если задан другой `APP_PORT`, замените `8080` в адресах на него.

Проверки из терминала:

```bash
# Проверка контейнеров и healthcheck
docker compose ps

# Проверка Nginx именно во внешнем proxy-контейнере
docker compose exec proxy nginx -t

# Liveness: проверяет, что backend отвечает
curl -i http://localhost:8080/api/health/live

# Readiness: дополнительно выполняет запрос к PostgreSQL
curl -i http://localhost:8080/api/health/ready

# Получение списка тревог
curl -i http://localhost:8080/api/alerts
```

Для `nginx -t` ожидаются сообщения `syntax is ok` и `test is successful`. В health-ответах ожидается HTTP 200. В API используется публичный префикс `/api`: Nginx удаляет его перед отправкой запроса в backend.

## 5. Данные PostgreSQL

Данные БД хранятся в именованном Docker volume `postgres_data`, смонтированном в `/var/lib/postgresql/data`.

- Обычная остановка через `docker compose stop` сохраняет контейнеры и данные.
- `docker compose down` удаляет контейнеры и сеть Compose, но **сохраняет** volume с данными.
- Повторный `docker compose up -d` подключает существующий volume.
- **Не используйте `docker compose down -v`**, если нужно сохранить записи: ключ `-v` удаляет volume `postgres_data`.

При первом запуске на пустой БД backend создаёт таблицу `alerts` и добавляет две демонстрационные записи: `alert-001` и `alert-002`. Примеры добавляются только тогда, когда таблица пуста; последующие запуски не должны заново заполнять уже используемую таблицу.

В текущем проекте создание схемы выполняется через SQLAlchemy `Base.metadata.create_all()`. Это учебный механизм инициализации, а не версионируемая система миграций.

## 6. Повторный запуск и обновление кода

Если контейнеры уже существуют и исходники не менялись:

```bash
docker compose up -d
```

Если исходники изменились и образы требуется пересобрать:

```bash
docker compose up --build -d
```

После обновления проверьте результат:

```bash
docker compose ps
docker compose logs --tail=100 backend
docker compose logs --tail=100 proxy
curl -i http://localhost:8080/api/health/ready
```

Не удаляйте volume БД при обычном обновлении приложения.

## 7. Остановка и очистка

Остановить работающие контейнеры, сохранив данные:

```bash
docker compose stop
```

Остановить и удалить контейнеры и сеть проекта, сохранив volume:

```bash
docker compose down
```

Удаление данных PostgreSQL — отдельная разрушительная операция. Команду `docker compose down -v` выполняйте только если намеренно хотите полностью очистить учебную БД и понимаете, что восстановить её записи из volume будет нельзя.

## 8. Диагностика типовых проблем

### Порт 8080 уже занят

Проверьте занятый порт и измените `APP_PORT` в `.env` на свободный, например `8081`. Затем примените конфигурацию:

```bash
docker compose up -d
```

### Backend не становится healthy

Посмотрите логи backend и БД:

```bash
docker compose logs --tail=150 db backend
docker compose ps
```

Проверьте, что `POSTGRES_DB`, `POSTGRES_USER` и `POSTGRES_PASSWORD` заданы в `.env`, а backend получает согласованные значения. Если PostgreSQL уже был инициализирован в существующем volume, изменение пароля в `.env` само по себе не меняет пароль пользователя внутри уже созданной БД.

### Proxy не отдаёт интерфейс или API

Проверьте состояние трёх сервисов, конфигурацию Nginx и логи:

```bash
docker compose ps
docker compose exec proxy nginx -t
docker compose logs --tail=100 proxy frontend backend
```

В текущей схеме публичная маршрутизация выполняется сервисом `proxy`; конфигурация статического frontend не является внешним API gateway.

### Readiness возвращает HTTP 503

Readiness проверяет соединение с PostgreSQL. Сначала проверьте `db` и его healthcheck, затем backend:

```bash
docker compose ps
docker compose logs --tail=150 db
docker compose logs --tail=150 backend
```

Не удаляйте `postgres_data` в качестве первой попытки исправления.

---

## Границы этой инструкции

Эта инструкция соответствует файлам текущей ветки `lab3-v2`: корневому `compose.yaml`, `.env.example`, `alert_service/backend`, `alert_service/frontend` и `alert_service/proxy`.

Она не описывает установку приложений на хост, развёртывание в Kubernetes/k3s, gRPC, Kafka, Prometheus/Loki или другие компоненты из последующих лабораторных работ. В текущем Compose-файле эти компоненты не разворачиваются.
