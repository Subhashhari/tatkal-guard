# syntax=docker/dockerfile:1
# tatkalguard-ops image (plan M14/M16): ops CLIs run as Kubernetes Jobs and CronJobs.
#   args: ["tatkal_ops.prescale", "--mode", "up", "--config", "/config/targets.yaml"]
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
    uv sync --frozen --no-dev --no-editable --package tatkal-ops

FROM ${PYTHON_IMAGE}
ARG GIT_SHA=dev
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
# ELK setup Jobs (plan M15) run observability/setup_elk.py with its template and saved objects.
COPY observability/setup_elk.py /app/observability/setup_elk.py
COPY observability/elasticsearch/index_template.json /app/observability/elasticsearch/index_template.json
COPY observability/kibana/saved_objects.ndjson /app/observability/kibana/saved_objects.ndjson
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 VERSION=${GIT_SHA}
LABEL tatkalguard.project="tatkalguard" \
      org.opencontainers.image.title="tatkalguard-ops" \
      org.opencontainers.image.revision="${GIT_SHA}"
WORKDIR /app
USER 10001:10001
ENTRYPOINT ["python", "-m"]
CMD ["tatkal_ops.events", "--help"]
