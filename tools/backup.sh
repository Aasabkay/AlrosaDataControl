#!/usr/bin/env bash
# Ежедневный бэкап AlrosaDataControl: дамп БД + архив загруженных файлов.
# Запуск на сервере из корня репозитория:  tools/backup.sh
# Переменные: DB_USER, DB_NAME (или .env рядом с deploy), BACKUP_DIR, RETENTION_DAYS.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-deploy/docker-compose.prod.yml}"
BACKUP_DIR="${BACKUP_DIR:-/opt/alrosa-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP="$(date +%Y%m%d_%H%M%S)"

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

mkdir -p "$BACKUP_DIR"

echo "[$(date '+%F %T')] дамп БД $DB_NAME"
docker compose -f "$COMPOSE_FILE" exec -T -e PGPASSWORD db \
    pg_dump -U "$DB_USER" -d "$DB_NAME" --clean --if-exists \
        --no-owner --no-privileges \
    | gzip -9 > "$BACKUP_DIR/alrosa_db_$STAMP.sql.gz"

echo "[$(date '+%F %T')] архив загрузок"
docker compose -f "$COMPOSE_FILE" exec -T api \
    tar -czf - -C /app uploads > "$BACKUP_DIR/alrosa_uploads_$STAMP.tar.gz"

gzip -t "$BACKUP_DIR/alrosa_db_$STAMP.sql.gz"
gzip -t "$BACKUP_DIR/alrosa_uploads_$STAMP.tar.gz"

echo "[$(date '+%F %T')] удаление копий старше $RETENTION_DAYS дней"
find "$BACKUP_DIR" -name 'alrosa_*' -type f -mtime "+$RETENTION_DAYS" -print -delete

du -sh "$BACKUP_DIR"
