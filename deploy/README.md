# Развёртывание на VPS — alrosadatacontrol.top

Стек: **Postgres 18 + FastAPI (uvicorn) + nginx** (статика фронтенда и прокси на API).
Node на сервере не нужен: `frontend/dist` собирается на машине разработчика
и копируется на сервер (`frontend/dist` в git не хранится).

Всё, что нужно серверу: Docker + docker compose, открытые порты 80/443.

---

## 1. DNS

В панели регистратора домена `alrosadatacontrol.top` добавить A-записи:

| Тип | Имя | Значение |
|---|---|---|
| A | `@` | `<IP VPS>` |
| A | `www` | `<IP VPS>` |

Проверка (с любого компьютера):

```bash
nslookup alrosadatacontrol.top
```

Должен вернуться IP сервера. DNS может обновляться до 24 часов (обычно 5–15 минут).

---

## 2. Подготовка сервера (Ubuntu/Debian, один раз)

```bash
# Docker + compose plugin
curl -fsSL https://get.docker.com | sh
apt install -y docker-compose-plugin   # если не поставился вместе с Docker
docker --version && docker compose version

# Порты
ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
```

---

## 3. Запуск приложения

Порядок важен: nginx поднимается только с готовым TLS-сертификатом, а статику
фронтенда нужно собрать до первого `up`.

```bash
git clone https://github.com/Aasabkay/AlrosaDataControl.git alrosa
cd alrosa
```

**3.1. Конфигурация**

```bash
cp deploy/.env.example deploy/.env
nano deploy/.env          # ОБЯЗАТЕЛЬНО сменить DB_PASSWORD и JWT_SECRET
```

Там же задаются лимит попыток входа (`LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS`),
флаг `ALLOW_SELF_REGISTRATION`, шапка отчёта (`REPORT_ORGANIZATION`,
`REPORT_RESPONSIBLE`, `REPORT_PERIOD_START`, `REPORT_PERIOD_END`, `REPORT_COMMISSION`)
и `DEMO_SEED` (1 — создать демо-источники при старте, по умолчанию 0).

**3.2. Сертификат (до первого запуска nginx)**

```bash
mkdir -p deploy/certbot/conf deploy/certbot/www

docker run --rm -p 80:80 \
  -v "$PWD/deploy/certbot/conf:/etc/letsencrypt" \
  certbot/certbot certonly --standalone \
  -d alrosadatacontrol.top -d www.alrosadatacontrol.top \
  --email <ваша почта> --agree-tos --no-eff-email
```

Если порт 80 занят (например, уже идёт `docker compose up`), сначала остановите
стек: `docker compose -f deploy/docker-compose.prod.yml down`.

**3.3. Статика фронтенда**

На машине с Node 20+ (серверу Node не нужен):

```bash
cd frontend && npm ci && npm run build && cd ..
rsync -a --delete frontend/dist/ root@<IP VPS>:/root/alrosa/frontend/dist/
```

Либо, если Node есть на сервере: `cd frontend && npm ci && npm run build`.

**3.4. Запуск стека**

```bash
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

Проверка:

```bash
docker compose -f deploy/docker-compose.prod.yml ps
curl -sI http://localhost/            # 301 + Location: https://alrosadatacontrol.top/
curl -sk https://localhost/health     # {"status":"ok"}
```

Открыть в браузере: `https://alrosadatacontrol.top`.
Swagger API: `https://alrosadatacontrol.top/docs`.

Миграции Alembic и наполнение справочников выполняет `entrypoint.sh` контейнера `api`
при каждом старте - отдельно ничего запускать не нужно. Демо-источники создаются
только при `DEMO_SEED=1` в окружении контейнера: в локальном `docker-compose.yml`
флаг включён, в проде (`deploy/docker-compose.prod.yml`) — нет, там демо-данные
не создаются.
---

## 3.1. Демо-сценарий (проверка, что всё живо)

1. Открыть сайт → «Загрузка». В списке источников уже есть «Бухгалтерия (XLSX)»,
   «Выгрузка CMDB (CSV)», «Акт инвентаризации (CSV)».
2. Загрузить три файла из `sample_data/demo/`:

   | Файл | Источник |
   |---|---|
   | `source_1_buh.xlsx` | Бухгалтерия (XLSX) |
   | `source_2_cmdb.csv` | Выгрузка CMDB (CSV) |
   | `source_3_act.csv` | Акт инвентаризации (CSV) |

3. В блоке «Запуск сверки» нажать **«Запустить сверку»** — сверяются последние
   загрузки по каждому источнику.
4. «Дашборд»: **20 активов, 17 замечаний**, разбивка по кодам.
   «Отчёт» → «Скачать XLSX».

Те же числа зафиксированы в `sample_data/demo/expected.json` — это доказательство,
что система находит ровно засеянные ошибки.

---

## 3.3. Вход и регистрация

Сайт пускает только после входа. На старте открывается форма «Вход / Регистрация»:

- `POST /auth/register` — JSON `{"login": "...", "password": "..."}`, создаёт роль `user`;
- `POST /auth/login` — form-data `username` / `password`, возвращает `access_token`;
- токен хранится в браузере и уходит во все запросы как `Authorization: Bearer <token>`;
- при истечении токена (30 мин) форма входа появляется снова.

В `deploy/.env` обязательно должен быть `JWT_SECRET` длиной от 32 символов — сгенерировать:

```bash
openssl rand -hex 32
```

Все операции с данными (источники, загрузки, сверки, отчёты, пользователи, правила
форматов) доступны только роли `admin`: пользователь с ролью `user` получает 403.
Администратор создаётся на сервере:

```bash
docker compose -f deploy/docker-compose.prod.yml exec api python -m tools.create_admin_user
```

---

## 4. HTTPS (Let's Encrypt)

`deploy/nginx.conf` уже содержит два сервера: порт 80 отдаёт 301 на https
(кроме `/.well-known/acme-challenge/`), порт 443 — сайт с HSTS,
`X-Content-Type-Options`, `X-Frame-Options` и `Referrer-Policy`.
Сертификат должен существовать до первого запуска nginx: сначала выпускаем его
на остановленном nginx (standalone-режим), затем поднимаем стек.

```bash
# из корня репозитория (папка alrosa)
mkdir -p deploy/certbot/conf deploy/certbot/www

docker run --rm -p 80:80 \
  -v "$PWD/deploy/certbot/conf:/etc/letsencrypt" \
  certbot/certbot certonly --standalone \
  -d alrosadatacontrol.top -d www.alrosadatacontrol.top \
  --email <ваша почта> --agree-tos --no-eff-email

docker compose -f deploy/docker-compose.prod.yml up -d --build
```

Проверка:

```bash
curl -I http://alrosadatacontrol.top      # 301, Location: https://...
curl -I https://alrosadatacontrol.top     # 200 + strict-transport-security
```

Продление (сертификат на 90 дней) — добавить в `crontab -e`:

```
0 3 * * * cd /root/alrosa && docker run --rm -v "$PWD/deploy/certbot/conf:/etc/letsencrypt" -v "$PWD/deploy/certbot/www:/var/www/certbot" certbot/certbot renew --webroot -w /var/www/certbot --quiet && docker compose -f deploy/docker-compose.prod.yml exec -T nginx nginx -s reload
```

---

## 4.1. Резервное копирование и восстановление

`frontend/dist` в git не хранится: на сервер он попадает сборкой (см. раздел 5).

```bash
# бэкап БД и загрузок, хранение 14 дней, каталог /opt/alrosa-backups
tools/backup.sh
```

Скрипт читает `deploy/.env` (`DB_USER`, `DB_NAME`), делает `pg_dump` с
`--clean --if-exists`, архивирует `/app/uploads`, проверяет архивы `gzip -t`
и удаляет копии старше `RETENTION_DAYS` (по умолчанию 14).

Ежедневный запуск по расписанию:

```
30 2 * * * cd /root/alrosa && tools/backup.sh >> /var/log/alrosa-backup.log 2>&1
```

Восстановление на чистую БД:

```bash
tools/restore.sh /opt/alrosa-backups/alrosa_db_20261210_023000.sql.gz
tools/restore.sh /opt/alrosa-backups/alrosa_db_20261210_023000.sql.gz \
    /opt/alrosa-backups/alrosa_uploads_20261210_023000.tar.gz
```

Скрипт печатает контрольные суммы записей (`users=`, `runs=`, `batches=`)
после восстановления и перезапускает `api`. Перед восстановлением сделайте
свежий бэкап: дамп перезаписывает текущую БД.

---

## 5. Обновление версии

Фронтенд собирается вне сервера, чтобы не ставить Node на VPS:

```bash
# на машине разработчика
cd frontend && npm ci && npm run build
rsync -a --delete frontend/dist/ root@<IP VPS>:/root/alrosa/frontend/dist/
```

```bash
# на сервере
cd alrosa && git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

nginx отдаёт статику из смонтированного `../frontend/dist`, поэтому после
`rsync` достаточно `docker compose ... exec -T nginx nginx -s reload`.
Если Node на сервере есть, сборку можно делать и там: `cd frontend && npm ci && npm run build`.

---

## 6. Эксплуатация

```bash
# логи
docker compose -f deploy/docker-compose.prod.yml logs -f api
docker compose -f deploy/docker-compose.prod.yml logs -f nginx

# перезапуск
docker compose -f deploy/docker-compose.prod.yml restart api

# бэкап базы и загрузок (ретеншен 14 дней)
tools/backup.sh
```

Данные лежат в docker-томах `deploy_pgdata` и `deploy_uploads-data`
(имена с префиксом проекта). `docker compose down` их не удаляет;
`down -v` — **удаляет**, использовать осторожно.


---

## 7. Если что-то не работает

| Симптом | Что проверить |
|---|---|
| `502 Bad Gateway` на сайте | `docker compose ... ps` — контейнер `api` жив? `logs api` |
| Сайт открывается по IP, но не по домену | DNS ещё не обновился / A-запись неверная (`nslookup`) |
| `502` и в логах api `connection refused` к db | не совпал пароль: `DB_PASSWORD` в `deploy/.env`; после смены — `down` и `up` (том с прежним паролем) |
| Ошибка `password authentication failed` после смены пароля | старый том хранит старый пароль: `docker compose ... down -v` (данные пропадут) или `ALTER USER` в psql |
| Certbot: `Timeout during connect` | порт 80 закрыт фаерволом / DNS ещё не указывает на сервер |
| Пустая страница, в консоли 404 на `/assets/...` | на сервере нет собранного `frontend/dist` — повторить раздел 5 (`npm run build` + `rsync`) |
