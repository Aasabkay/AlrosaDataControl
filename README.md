# AlrosaDataControl

Сверка справочника ИТ-активов по трём источникам: файл бухгалтерии (XLSX),
выгрузка CMDB (CSV) и акт инвентаризации (CSV). Система сопоставляет записи,
находит расхождения по десяти кодам замечаний и отдаёт отчёт в JSON и XLSX.

Стек: FastAPI + SQLAlchemy 2 (asyncpg) + PostgreSQL 18 + Alembic, фронтенд -
React + Vite, развёртывание - Docker Compose + nginx.

## Что умеет

- загрузка файлов трёх форматов с разбором, валидацией строк и журналом ошибок;
- сопоставление записей по инвентарному номеру, серийному номеру и названию;
- десять кодов замечаний: отсутствие в источнике, конфликт названий, расхождение
  полей, дубли, битые строки, недопустимый статус и тип актива и другие;
- отчёт со сводкой, постраничными списками активов и замечаний, листом расхождений;
- роли `user` / `admin`, JWT, лимит попыток входа, закрытая регистрация по умолчанию.

## Структура

```
app/            FastAPI: api/, database/ (models, repositories), pipeline/, rules/
alembic/        миграции схемы
frontend/       React + Vite (src/, dist собирается, в git не хранится)
tests/          pytest: парсер, матчер, детекторы, отчёт, API, сквозной сценарий
deploy/         nginx, docker-compose.prod.yml, .env.example, инструкция
tools/          сиды, генератор демо-данных, backup.sh, restore.sh, CLI сверки
```

## Локальный запуск

Нужны Python 3.12+, PostgreSQL 18 (или Docker) и Node 20+ для фронтенда.

```bash
# 1. База
cp deploy/.env.example .env
docker compose up -d db          # postgres на 127.0.0.1:${DB_PORT}

# 2. Бэкенд
python -m venv .venv
.venv/Scripts/activate           # Windows; на Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
python -m tools.seed_dictionaries
python -m tools.seed_demo_sources
uvicorn app.main:app --reload
```

`JWT_SECRET` обязателен: приложение не стартует с пустым или коротким ключом.
Сгенерировать: `python -c "import secrets; print(secrets.token_hex(32))"`.

```bash
# 3. Фронтенд
cd frontend
npm ci
npm run dev                      # http://localhost:5173, проксирует API на :8000
```

Демо-данные: три файла из `sample_data/demo/` дают 20 активов и 17 замечаний,
ожидаемые числа зафиксированы в `sample_data/demo/expected.json`.

## Переменные окружения

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `DB_URL` | строка подключения SQLAlchemy | собирается из `DB_*` |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` | части строки подключения | - |
| `JWT_SECRET` | подпись токенов, минимум 16 символов | обязательна |
| `UPLOAD_DIR` | каталог загруженных файлов | `uploads` |
| `ALLOW_SELF_REGISTRATION` | разрешить `POST /auth/register` | `false` |
| `LOGIN_MAX_ATTEMPTS` | попыток входа до блокировки | `5` |
| `LOGIN_WINDOW_SECONDS` | окно блокировки, секунды | `60` |
| `REPORT_ORGANIZATION`, `REPORT_RESPONSIBLE` | шапка акта | пусто |
| `REPORT_PERIOD_START`, `REPORT_PERIOD_END` | период инвентаризации | пусто |
| `REPORT_COMMISSION` | состав комиссии через `;` | пусто |

## Миграции

```bash
alembic upgrade head             # применить
alembic revision --autogenerate -m "описание"
alembic downgrade -1             # откатить последнюю
```

## Тесты

```bash
pytest -q                        # все тесты, нужна доступная PostgreSQL
pytest tests/test_api_guards.py -v   # лимитер, регистрация, 404, формулы Excel
npm run build --prefix frontend      # проверка сборки фронтенда
```

Тесты идут на реальной БД через `DB_URL`: каждая транзакционная фикстура
откатывается, сквозной сценарий создаёт свои источники и батчи.

## API

`GET /health`, `POST /auth/login`, `GET /auth/me`, `POST /auth/register` (если разрешено),
`GET|POST /users/`, `PATCH /users/{user_id}`, `GET|PUT /rules/`,
`GET|POST /sources/`, `POST /imports/`, `GET /imports/{batch_id}/log`,
`POST /reconciliations/`, `GET /reconciliations/{run_id}`,
`GET /reconciliations/{run_id}/status`,
`GET /reconciliations/{run_id}/summary`, `GET /reconciliations/{run_id}/issues/page`,
`GET /reconciliations/{run_id}/assets`, `GET /reconciliations/{run_id}/report?format=xlsx|json`.
Схема: `/docs`.

## Ограничения

- Счётчик попыток входа хранится в памяти процесса: рассчитан на одну реплику API.
- Файл загрузки - до 100 МБ; значения ячеек длиннее 32 767 символов обрезаются.
- Название источника и имя актива - до 100 символов; строка длиннее отклоняет файл с 422.
- JWT_SECRET - минимум 32 символа, плейсхолдеры из примеров не принимаются.
- Текст, начинающийся с `=`, `+`, `-` или `@`, в XLSX пишется как строка, а не формула.

## Развёртывание

См. [deploy/README.md](deploy/README.md): Docker Compose, nginx с HTTPS,
резервное копирование (`tools/backup.sh`), восстановление (`tools/restore.sh`).
