# syntax=docker/dockerfile:1
# Образ backend-сервиса «Заказ товаров для розничных сетей»
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Системные зависимости (psycopg[binary] идёт с бинарниками, libpq не нужен)
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Зависимости Python — отдельным слоем для кэширования
COPY requirements.txt .
RUN pip install -r requirements.txt

# Код проекта
COPY . .
RUN chmod +x /app/docker/entrypoint.sh \
    && mkdir -p /app/staticfiles /app/media

EXPOSE 8000

ENTRYPOINT ["/app/docker/entrypoint.sh"]
# Команду можно переопределить (например, для Celery-воркера в docker-compose)
CMD ["gunicorn", "backend.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
