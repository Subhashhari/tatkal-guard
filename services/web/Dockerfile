# web: static UI + /api reverse proxy (plan §2.1). Build from the repo root:
#   docker build -f services/web/Dockerfile --build-arg GIT_SHA=<sha> --build-arg RELEASE_BANNER="..." .
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.30.6-alpine
FROM ${NGINX_IMAGE}
LABEL tatkalguard.project="tatkalguard"
ARG GIT_SHA=dev
ARG RELEASE_BANNER=""
USER 0
COPY services/web/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY services/web/public/ /usr/share/nginx/html/
# version.json drives the release footer (visible on refresh after a rolling update).
COPY services/web/write-version.sh /tmp/write-version.sh
RUN GIT_SHA="$GIT_SHA" RELEASE_BANNER="$RELEASE_BANNER" \
      sh /tmp/write-version.sh /usr/share/nginx/html/version.json \
    && rm /tmp/write-version.sh && chmod -R a+rX /usr/share/nginx/html
ENV QUEUE_UPSTREAM=queue-service:8001 BOOKING_UPSTREAM=booking-api:8000
LABEL org.opencontainers.image.title="tatkalguard-web" org.opencontainers.image.revision="${GIT_SHA}"
USER 101
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --retries=5 CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
