#!/usr/bin/env bash
# Восстановление AlrosaDataControl из бэкапа tools/backup.sh.
# Запуск: tools/restore.sh /opt/alrosa-backups/alrosa_db_20261210_030000.sql.gz
# Скрипт перезаписывает текущую БД: перед запуском сделайте свежий бэкап.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-deploy/docker-compose.prod.yml}"
DB_DUMP="${1:-}"

if [ -z "$DB_DUMP" ] || [ ! -f "$DB_DUMP" ]; then
    echo "Использование: $0 <файл.sql.gz> [архив_загрузок.tar.gz]" >&2
    exit 2
fi

read_env() {
    [ -f deploy/.env ] || return 0
    [ -n "${!1:-}" ] && return 0
    local value
    value="$(grep -m1 "^$1=" deploy/.env | cut -d= -f2-)"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    export "$1=$value"
}
for key in DB_USER DB_PASSWORD DB_NAME; do read_env "$key"; done

: "${DB_USER:?DB_USER не задан}"
: "${DB_NAME:?DB_NAME не задан}"
: "${DB_PASSWORD:?DB_PASSWORD не задан}"
# docker compose exec передаёт значение из окружения, пароль не попадает в argv
export PGPASSWORD="$DB_PASSWORD"

gzip -t "$DB_DUMP"

UPLOADS_ARCHIVE="${2:-}"
if [ -n "$UPLOADS_ARCHIVE" ]; then
    [ -f "$UPLOADS_ARCHIVE" ] || { echo "архив загрузок не найден: $UPLOADS_ARCHIVE" >&2; exit 2; }
    gzip -t "$UPLOADS_ARCHIVE"
fi

echo "[$(date '+%F %T')] остановка api"
docker compose -f "$COMPOSE_FILE" stop api > /dev/null

echo "[$(date '+%F %T')] восстановление БД $DB_NAME из $DB_DUMP"
docker compose -f "$COMPOSE_FILE" exec -T -e PGPASSWORD db \
    psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME" \
    < <(gunzip -c "$DB_DUMP") > /dev/null

echo "[$(date '+%F %T')] проверка: количество сверок"
docker compose -f "$COMPOSE_FILE" exec -T -e PGPASSWORD db \
    psql -U "$DB_USER" -d "$DB_NAME" -tAc \
    "select 'users=' || (select count(*) from users) || ' runs=' || (select count(*) from reconciliation_run) || ' batches=' || (select count(*) from import_batch);"

if [ -n "$UPLOADS_ARCHIVE" ]; then
    echo "[$(date '+%F %T')] восстановление загрузок из $UPLOADS_ARCHIVE"
    docker compose -f "$COMPOSE_FILE" start api > /dev/null
    docker compose -f "$COMPOSE_FILE" exec -T api \
        sh -c 'rm -rf /app/uploads.next && mkdir -p /app/uploads.next'
    docker compose -f "$COMPOSE_FILE" exec -T api \
        tar -xzf - -C /app/uploads.next < "$UPLOADS_ARCHIVE"
    docker compose -f "$COMPOSE_FILE" exec -T api sh -c \
        'rm -rf /app/uploads/* && cp -a /app/uploads.next/uploads/. /app/uploads/ && rm -rf /app/uploads.next && ls /app/uploads | wc -l'
fi

echo "[$(date '+%F %T')] готово, перезапуск api"
docker compose -f "$COMPOSE_FILE" restart api
