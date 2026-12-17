# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    HOST=0.0.0.0 \
    HARNESS_TEST_MODE=true \
    HARNESS_CHECKS_DIR=/app_checks \
    HARNESS_LOGS_IN_WORKDIR=true

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN python -m pip install --upgrade pip \
    && python -m pip install -e . \
    && mkdir -p /app_checks /app/workdir \
    && chmod -R 777 /app_checks /app/workdir

EXPOSE 8080

CMD ["python", "-m", "harness.front_door"]
