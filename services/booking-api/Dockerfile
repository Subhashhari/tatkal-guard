# syntax=docker/dockerfile:1
# booking-api image. Also runs migrations: `alembic -c /app/alembic.ini upgrade head`.
# Build from the repo root (workspace libs are needed):
#   docker build -f services/booking-api/Dockerfile --build-arg GIT_SHA=$(git rev-parse --short HEAD) .
ARG PYTHON_IMAGE=python:3.12.16-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.12

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3 UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package booking-api

FROM ${PYTHON_IMAGE}
ARG GIT_SHA=dev
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app \
    && mkdir -p /var/log/tatkalguard && chown 10001:10001 /var/log/tatkalguard
COPY --from=build /app/.venv /app/.venv
COPY services/booking-api/alembic.ini /app/alembic.ini
COPY services/booking-api/migrations /app/migrations
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SERVICE_NAME=booking-api VERSION=${GIT_SHA} UVICORN_WORKERS=2
LABEL tatkalguard.project="tatkalguard" \
      org.opencontainers.image.title="tatkalguard-booking-api" \
      org.opencontainers.image.revision="${GIT_SHA}"
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"]
CMD ["sh", "-c", "exec uvicorn booking_api.main:app --host 0.0.0.0 --port 8000 --workers \"$UVICORN_WORKERS\" --backlog 4096 --timeout-graceful-shutdown 20 --no-access-log"]
