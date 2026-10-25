# Лабораторная работа № 3 — контейнеризация сервиса оповещений

Проект основан на ветке `lab3` репозитория `microservices`, сервис `alert_service` (вариант 3 — оповещения оборудования). Все действия пользователя выполняются через `http://localhost:8080`.

## Запуск на Linux Mint

Нужны Docker Engine и Compose v2 (`docker compose version`). Из каталога проекта выполните:

```bash
docker compose up --build
```

При успешном старте откройте:

- UI: <http://localhost:8080>
- Swagger UI: <http://localhost:8080/api/docs>
- OpenAPI JSON: <http://localhost:8080/api/openapi.json>
- liveness: <http://localhost:8080/api/health/live>
- readiness (проверяет PostgreSQL): <http://localhost:8080/api/health/ready>

Для фонового запуска используйте `docker compose up --build -d`. Просмотр логов: `docker compose logs -f`; остановка: `docker compose down`.

## Проверка

```bash
# Статус контейнеров и healthcheck
docker compose ps

# Проверить синтаксис Nginx внутри контейнера
docker compose exec frontend nginx -t

# Liveness, не обращающийся к БД
curl -i http://localhost:8080/api/health/live

# Readiness, выполняющий SELECT 1
curl -i http://localhost:8080/api/health/ready

# Список тревог
curl -i http://localhost:8080/api/alerts
```

Команда `docker compose exec frontend nginx -t` должна завершиться сообщением `syntax is ok` и `test is successful`. Swagger UI доступен под публичным префиксом `/api`.

## Переменные окружения

Compose передаёт конфигурацию БД через окружение. В учебном режиме есть настройки по умолчанию: `POSTGRES_DB=alerts`, `POSTGRES_USER=alerts`, `POSTGRES_PASSWORD=alerts_dev_password`. Для изменения создайте локальный `.env` из шаблона:

```bash
cp .env.example .env
nano .env
```

`.env` не включается в архив и находится в `.gitignore`. Пароль по умолчанию годится только для локальной учебной среды.

## Переключение темы интерфейса

В левом нижнем углу боковой панели находится переключатель светлой и тёмной темы. Тёмный режим использует чёрно-фиолетовую палитру со светлым текстом; выбор хранится в `localStorage` браузера и сохраняется при перезагрузке страницы. API и данные PostgreSQL от выбранной темы не зависят.

## Хранение данных

PostgreSQL хранит файлы БД в именованном томе Docker `postgres_data`. Поэтому данные сохраняются при `docker compose down` и последующем `docker compose up --build`. Обычная пересборка/пересоздание контейнера БД том не удаляет.

**Внимание:** `docker compose down -v` удаляет том `postgres_data` вместе с данными. Не используйте `-v`, если нужно сохранить созданные записи.

При первом создании схемы в пустую таблицу вставляются две демонстрационные тревоги `alert-001` и `alert-002`. Начальные записи не добавляются заново при каждом запуске, если таблица уже содержит данные.

## Архитектура

- `frontend` — существующий React/Vite UI, собранный в статические файлы и раздаваемый Nginx.
- `backend` — FastAPI + SQLAlchemy 2.x + драйвер PostgreSQL `psycopg`.
- `db` — PostgreSQL 16; healthcheck `pg_isready`.
- `frontend` публикуется на `localhost:8080`; backend и БД не публикуют порты на хост.
- Nginx передаёт `/` frontend-контейнеру. Запросы `/api/...` отправляются в FastAPI, при этом `/api/` удаляется: например, `/api/alerts` внутри backend становится `/alerts`. Nginx передаёт `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto` и `X-Forwarded-Prefix`. Для upstream используется встроенный DNS Docker `127.0.0.11` и переменная в `proxy_pass`, поэтому имя `backend` разрешается при поступлении запроса, а не во время старта Nginx.
- Драйвер и соединение с БД настраиваются переменными среды `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` (или `DATABASE_URL`). Секреты не прописаны в Python-коде.
- SQL-сессия создаётся на запрос и закрывается гарантированно; исключения приводят к откату транзакции. Создание, обновление, подтверждение и удаление выполняются в транзакциях.

## API и совместимость с ЛР № 2

Сохранены URI backend, методы, DTO, основные коды ответов и допустимые переходы статуса:

| Метод | URI | Назначение |
|---|---|---|
| `GET` | `/health` | Совместимый health endpoint ЛР № 2 |
| `GET` | `/health/live` | Liveness без обращения к БД |
| `GET` | `/health/ready` | Readiness с SQL `SELECT 1` |
| `GET` | `/alerts` | Список, фильтры `alert_code`, `description`, `status` |
| `GET` | `/alerts/{alert_id}` | Получить тревогу |
| `POST` | `/alerts` | Создать тревогу (`201`, заголовок `Location`) |
| `PATCH` | `/alerts/{alert_id}` | Изменить `description`, `severity` или `status` |
| `POST` | `/alerts/{alert_id}/acknowledge` | Подтвердить открытую тревогу |
| `POST` | `/alerts/delete_alert/{alert_id}` | Удалить тревогу (совместимый URI ЛР № 2) |

Статусы остаются `open` и `acknowledged`; повторное подтверждение, повторное создание открытой тревоги с одинаковыми `alert_code` и `description`, попытка повторного открытия подтверждённой тревоги и PATCH без фактических изменений дают `409`. Для пустого списка без фильтров возвращается `200 []`; при фильтрации без результатов — `404`, а комбинация по отдельности совпадающих, но противоречащих фильтров возвращает `400`.

## Схема БД и ограничение учебного решения

SQLAlchemy ORM создаёт таблицу `alerts` и индексы через `Base.metadata.create_all()` при старте backend. Частичный уникальный индекс PostgreSQL на паре `(alert_code, description)` только для `status = 'open'` дополняет проверку API и защищает от конкурентного создания дубликатов.

`create_all()` подходит для учебной работы и создания новой схемы, но **не является системой миграций**: он не изменяет существующие таблицы при изменении модели и не даёт версионированного отката структуры. Для последующих изменений схемы следует использовать Alembic.

## Запуск тестов локально (необязательно)

При установленном Python 3.11+:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
pytest -q
```

Тесты используют in-memory SQLite через `DATABASE_URL` и не требуют запущенного PostgreSQL. В Docker Compose приложение использует PostgreSQL.
