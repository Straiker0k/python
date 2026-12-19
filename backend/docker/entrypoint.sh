#!/bin/sh
# Точка входа контейнера: ожидание БД, миграции, первичный импорт товаров,
# затем запуск переданной команды (gunicorn, celery, ...).
set -e

echo "==> Ожидание базы данных..."
python - <<'PY'
import os
import sys
import time

if not os.getenv("POSTGRES_DB"):
    print("POSTGRES_DB не задан — используется SQLite")
    sys.exit(0)

import psycopg

for attempt in range(30):
    try:
        conn = psycopg.connect(
            dbname=os.environ["POSTGRES_DB"],
            user=os.getenv("POSTGRES_USER", "postgres"),
            password=os.getenv("POSTGRES_PASSWORD", "postgres"),
            host=os.getenv("POSTGRES_HOST", "db"),
            port=os.getenv("POSTGRES_PORT", "5432"),
        )
        conn.close()
        print("База данных доступна")
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        print(f"Попытка {attempt + 1}/30: {exc}")
        time.sleep(1)
sys.exit("База данных недоступна")
PY

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  echo "==> Миграции..."
  python manage.py migrate --noinput
fi

if [ "${RUN_IMPORT:-1}" = "1" ]; then
  echo "==> Импорт товаров из data/*.yaml (если ещё не выполнялся)..."
  python manage.py import_products || echo "Импорт завершился с ошибкой — пропускаем"
fi

if [ "${CREATE_SUPERUSER:-0}" = "1" ] && [ -n "${DJANGO_SUPERUSER_EMAIL:-}" ]; then
  echo "==> Создание суперпользователя..."
  python manage.py createsuperuser --noinput || true
fi

echo "==> Запуск: $*"
exec "$@"
