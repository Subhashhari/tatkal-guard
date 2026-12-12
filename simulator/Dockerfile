# syntax=docker/dockerfile:1
# Locust simulator image (plan M10). Build from the repo root.
#   docker run --rm <image> --headless -u 100 -r 20 -t 60s --host http://web:8080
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
    uv sync --frozen --no-dev --no-editable --package tatkal-sim

FROM ${PYTHON_IMAGE}
ARG GIT_SHA=dev
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app
COPY --from=build /app/.venv /app/.venv
COPY simulator/src/tatkal_sim/locustfile.py /app/locustfile.py
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
LABEL tatkalguard.project="tatkalguard" \
      org.opencontainers.image.title="tatkalguard-simulator" \
      org.opencontainers.image.revision="${GIT_SHA}"
WORKDIR /app
USER 10001:10001
EXPOSE 8089
ENTRYPOINT ["locust", "-f", "/app/locustfile.py"]
