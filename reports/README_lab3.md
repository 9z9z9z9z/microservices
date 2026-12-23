# Лабораторная работа № 3 — контейнеризация сервиса оповещений

Проект основан на ветке `lab3` репозитория `microservices`, сервис `alert_service` (вариант 3 — оповещения об обслуживании оборудования). Пользователь работает через единственную внешнюю точку входа `http://localhost:8080`.

## Архитектура

Compose описывает ровно четыре долгоживущих сервиса:

| Сервис | Назначение | Сеть | Публикация на хосте |
|---|---|---|---|
| `proxy` | Отдельный Nginx reverse proxy и единственная внешняя точка входа | `edge` | `8080:80` (или значение `APP_PORT`) |
| `frontend` | Сборка React/Vite и раздача статических файлов Nginx | `edge` | Нет |
| `backend` | FastAPI, SQLAlchemy 2.x и драйвер `psycopg` | `edge`, `data` | Нет; внутренний порт `8000` |
| `db` | PostgreSQL 16 и постоянное хранение | `data` | Нет; внутренний порт `5432` |

`edge` — пользовательская bridge-сеть для HTTP-контура. В ней находятся `proxy`, `frontend` и `backend`. `data` — отдельная bridge-сеть с `internal: true`, в ней находятся только `backend` и `db`. Backend соединяет два контура, а reverse proxy не имеет сетевого доступа к PostgreSQL. PostgreSQL не подключён к `edge`.

У `proxy`, `frontend` и `backend` нет прямой публикации портов на хост. Внешний порт публикует только `proxy`. `EXPOSE` и `expose` описывают внутренние порты и сами по себе не открывают их на хостовой машине.

## Подготовка и запуск на Linux Mint

Нужны Docker Engine и Docker Compose v2. Убедитесь, что системный сервис, уже занимающий порт `8080` (например, локальный Nginx), остановлен либо измените `APP_PORT` в `.env`.

1. Создайте локальный файл окружения:

```bash
cp .env.example .env
nano .env
```

2. Укажите собственный пароль вместо `replace_with_a_local_password`. Например:

```dotenv
POSTGRES_DB=alerts
POSTGRES_USER=alerts
POSTGRES_PASSWORD=ЗАДАЙТЕ_СВОЙ_ПАРОЛЬ
APP_PORT=8080
```

3. Если используется **уже существующий том** `microservices_postgres_data` из предыдущей версии проекта и пароль ранее не менялся, укажите в `.env` прежнее значение `alerts_dev_password`: PostgreSQL применяет `POSTGRES_PASSWORD` только при первой инициализации пустого тома. Для нового пустого тома задайте собственный пароль. Изменение `.env` само по себе не меняет пароль пользователя в существующей БД; для ротации выполните `ALTER ROLE` в PostgreSQL и синхронно обновите `.env`.

4. Ограничьте права доступа к локальному файлу и проверьте конфигурацию Compose:

```bash
chmod 600 .env
docker compose config -q
```

5. Соберите и запустите весь стек:

```bash
docker compose up --build
```

Для фонового запуска:

```bash
docker compose up --build -d
```

Compose сам создаёт обе сети и именованный том. Параметры `POSTGRES_DB`, `POSTGRES_USER` и `POSTGRES_PASSWORD` обязательны: если они отсутствуют, Compose выдаёт ошибку до запуска контейнеров. В репозитории хранится только `.env.example`, а локальный `.env` исключён через `.gitignore`.

После запуска откройте:

- UI: <http://localhost:8080>
- Swagger UI: <http://localhost:8080/api/docs>
- OpenAPI JSON: <http://localhost:8080/api/openapi.json>
- liveness: <http://localhost:8080/api/health/live>
- readiness (выполняет SQL `SELECT 1`): <http://localhost:8080/api/health/ready>

## Проверка запуска и архитектуры

```bash
# Должно быть четыре долгоживущих сервиса: db, backend, frontend, proxy.
docker compose ps

# Итоговая конфигурация Compose без вывода значений секретов в терминал.
docker compose config -q

# Проверка конфигурации reverse proxy и статического frontend Nginx.
docker compose exec proxy nginx -t
docker compose exec frontend nginx -t

# Проверка готовности PostgreSQL.
docker compose exec db sh -lc 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

# Проверки backend через единственный опубликованный вход.
curl -i http://localhost:8080/api/health/live
curl -i http://localhost:8080/api/health/ready
curl -i http://localhost:8080/api/alerts

# Убедиться, что опубликован только порт сервиса proxy.
docker ps --format 'table {{.Names}}\t{{.Ports}}'
docker compose port proxy 80

# Посмотреть состав сетей.
docker network inspect microservices_edge
docker network inspect microservices_data
```

В выводе `docker ps` только контейнер `proxy` должен иметь host mapping вида `0.0.0.0:8080->80/tcp` (или выбранный адрес/порт хоста). У `frontend`, `backend` и `db` публикаций на хост быть не должно. В `edge` должны находиться `proxy`, `frontend` и `backend`; в `data` — `backend` и `db`.

Healthcheck базы использует `pg_isready`. Backend зависит от `db` с условием `service_healthy`, а его собственный healthcheck обращается к `/health/ready`, который выполняет `SELECT 1`. Proxy запускается после готовности frontend и backend. Это проверяет не только запуск процесса backend, но и его готовность обслуживать запросы с использованием БД. Отдельный `/health/live` не обращается к БД и остаётся liveness-проверкой.

## Маршрутизация Nginx

Контейнер `proxy` принимает HTTP-трафик на порту `80` и направляет:

- `/` в `frontend:80`;
- `/api/...` в `backend:8000`.

Префикс `/api/` удаляется до передачи запроса в FastAPI: публичный `/api/alerts` превращается во внутренний `/alerts`. В конфигурации proxy используется `rewrite` и переменная в `proxy_pass`. DNS Docker `127.0.0.11` разрешает имена сервисов во время обработки запроса; это предотвращает отказ Nginx при старте, если адрес backend ещё не разрешается. Для backend передаются `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto` и `X-Forwarded-Prefix`.

В FastAPI префикс корневого пути задаётся на уровне Uvicorn параметром `--root-path /api`, поэтому документация Swagger доступна через `/api/docs`, хотя Nginx передаёт backend путь без `/api`.

## Переменные окружения и база данных

Compose передаёт PostgreSQL параметры инициализации через `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`. Backend получает отдельные параметры подключения `DB_HOST=db`, `DB_PORT=5432`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. Адрес `db` — DNS-имя Compose-сервиса в сети `data`; `localhost` внутри backend указывал бы на сам backend-контейнер.

Переменные `POSTGRES_*` официального образа PostgreSQL применяются при первоначальной инициализации пустого каталога данных. Изменение этих переменных не меняет пароль пользователя в уже инициализированной базе. Для изменения существующих учётных данных требуется выполнить SQL-команду или отдельную процедуру администрирования.

`.env` — локальный файл конфигурации, а не полноценное защищённое хранилище секретов. Он хранится вне Git и имеет ограниченные права доступа. Для production следует применять секрет-хранилище платформы/оркестратора. Не публикуйте вывод `docker compose config`, `docker inspect` или окружение контейнера, если в них присутствуют секреты.

## Постоянство данных

PostgreSQL хранит файлы БД в именованном томе Docker `postgres_data`. Compose project name зафиксирован как `microservices`, поэтому имя тома остаётся `microservices_postgres_data` и совпадает с предыдущей версией проекта. Существующие данные сохраняются при пересоздании контейнера с тем же томом.

Проверка персистентности:

```bash
# Создать тестовую запись через UI или API, затем остановить стек.
docker compose down

# Запустить снова с тем же томом.
docker compose up --build -d

# Убедиться, что ранее созданная запись осталась.
curl -i http://localhost:8080/api/alerts
```

`docker compose down` не удаляет именованный том. **Не используйте `docker compose down -v`, если требуется сохранить данные:** флаг `-v` удаляет том `postgres_data` вместе с базой.

При первой инициализации пустой таблицы в неё добавляются две демонстрационные тревоги `alert-001` и `alert-002`. Повторно они не добавляются, если в таблице уже есть записи.

## Frontend

Frontend — одностраничное React-приложение. Все API-запросы выполняются по относительным адресам `/api/...`, а значит браузер обращается к тому же origin (`http://localhost:8080`) и CORS для обычной работы UI не требуется.

Доступны просмотр списка оповещений, фильтрация, создание, изменение и подтверждение статусов, удаление. После успешной операции список обновляется без ручного изменения URL. Отображаются состояния загрузки, пустого списка и ошибки. В левом нижнем углу находится переключатель светлой/тёмной темы; тёмная тема использует чёрно-фиолетовую палитру, выбор сохраняется в `localStorage`.

## API и совместимость с ЛР № 2

Сохранены URI backend, HTTP-методы, DTO, основные коды ответов и допустимые переходы статусов:

| Метод | URI backend | Назначение |
|---|---|---|
| `GET` | `/health` | Совместимый health endpoint ЛР № 2 |
| `GET` | `/health/live` | Liveness без обращения к БД |
| `GET` | `/health/ready` | Readiness с SQL `SELECT 1` |
| `GET` | `/alerts` | Список, фильтры `alert_code`, `description`, `status` |
| `GET` | `/alerts/{alert_id}` | Получить оповещение |
| `POST` | `/alerts` | Создать оповещение (`201`, заголовок `Location`) |
| `PATCH` | `/alerts/{alert_id}` | Изменить `description`, `severity` или `status` |
| `POST` | `/alerts/{alert_id}/acknowledge` | Подтвердить открытое оповещение |
| `POST` | `/alerts/delete_alert/{alert_id}` | Удалить оповещение (совместимый URI ЛР № 2) |

Публичные URI для API имеют префикс `/api`, который proxy удаляет перед передачей backend. Сами маршруты backend не меняются. Статусы остаются `open` и `acknowledged`; повторное подтверждение, повторное создание открытой тревоги с одинаковыми `alert_code` и `description`, попытка повторного открытия подтверждённой тревоги и PATCH без фактических изменений дают `409`.

## Схема БД и ограничение учебного решения

SQLAlchemy ORM создаёт таблицу `alerts` и индексы через `Base.metadata.create_all()` при старте backend. Частичный уникальный индекс PostgreSQL на паре `(alert_code, description)` только для `status = 'open'` дополняет проверку API и защищает от конкурентного создания дубликатов.

`create_all()` подходит для учебной работы и создания новой схемы, но **не является системой миграций**: он не изменяет существующие таблицы при изменении модели и не даёт версионированного отката структуры. Для дальнейшего развития схемы следует использовать Alembic.

## Запуск тестов локально (необязательно)

При установленном Python 3.11+:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
pytest -q
```

Тесты используют in-memory SQLite через `DATABASE_URL` и не требуют запущенного PostgreSQL. В Docker Compose приложение использует PostgreSQL.
