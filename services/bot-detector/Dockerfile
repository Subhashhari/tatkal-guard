# syntax=docker/dockerfile:1
# bot-detector image: service code only; the model arrives in MODEL_DIR at runtime (plan D7).
# Build from the repo root (workspace libs are needed):
#   docker build -f services/bot-detector/Dockerfile --build-arg GIT_SHA=$(git rev-parse --short HEAD) .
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
    uv sync --frozen --no-dev --no-editable --package bot-detector

FROM ${PYTHON_IMAGE}
ARG GIT_SHA=dev
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app \
    && mkdir -p /app/model /var/log/tatkalguard \
    && chown 10001:10001 /app/model /var/log/tatkalguard
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SERVICE_NAME=bot-detector VERSION=${GIT_SHA} UVICORN_WORKERS=2 MODEL_DIR=/app/model
LABEL tatkalguard.project="tatkalguard" \
      org.opencontainers.image.title="tatkalguard-bot-detector" \
      org.opencontainers.image.revision="${GIT_SHA}"
WORKDIR /app
USER 10001:10001
EXPOSE 8002
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health/live', timeout=2)"]
CMD ["sh", "-c", "exec uvicorn bot_detector.main:app --host 0.0.0.0 --port 8002 --workers \"$UVICORN_WORKERS\" --timeout-graceful-shutdown 20 --no-access-log"]
