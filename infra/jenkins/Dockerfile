# syntax=docker/dockerfile:1
# Jenkins controller with every CI tool the pipeline needs (plan M12). Multi-arch: every
# download is selected by TARGETARCH (amd64 | arm64). Build from the repo root:
#   docker build -f infra/jenkins/Dockerfile -t tatkalguard-jenkins .
ARG JENKINS_IMAGE=jenkins/jenkins:2.580.3-lts-jdk21
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.12

FROM ${UV_IMAGE} AS uv

FROM ${JENKINS_IMAGE}
ARG TARGETARCH
ARG KIND_VERSION=v0.33.0
ARG KUBECTL_VERSION=v1.37.3
ARG VAULT_CLI_VERSION=1.21.4
ARG TRIVY_VERSION=v0.77.0
ARG GITLEAKS_VERSION=v8.30.1
ARG HADOLINT_VERSION=v2.15.1
ARG KUBECONFORM_VERSION=v0.8.0
ARG SHELLCHECK_VERSION=v0.11.0
LABEL tatkalguard.project="tatkalguard" org.opencontainers.image.title="tatkalguard-jenkins"

# Root only until entrypoint.sh has aligned the docker.sock group; it then drops to jenkins.
# hadolint ignore=DL3002,DL3066
USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Docker CLI + compose + buildx from Docker's apt repository; gosu for the entrypoint.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg unzip xz-utils make gosu \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
       > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli docker-buildx-plugin docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/*

# Single-binary tools, chosen by TARGETARCH.
RUN set -eux; \
    case "$TARGETARCH" in \
      amd64) A=amd64; X=x86_64; T=64bit; G=x64 ;; \
      arm64) A=arm64; X=aarch64; T=ARM64; G=arm64 ;; \
      *) echo "unsupported TARGETARCH $TARGETARCH"; exit 1 ;; \
    esac; \
    curl -fsSLo /usr/local/bin/kind "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-${A}"; \
    curl -fsSLo /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${A}/kubectl"; \
    curl -fsSLo /tmp/vault.zip "https://releases.hashicorp.com/vault/${VAULT_CLI_VERSION}/vault_${VAULT_CLI_VERSION}_linux_${A}.zip"; \
    unzip -q /tmp/vault.zip -d /usr/local/bin; \
    curl -fsSL "https://github.com/aquasecurity/trivy/releases/download/${TRIVY_VERSION}/trivy_${TRIVY_VERSION#v}_Linux-${T}.tar.gz" | tar -xz -C /usr/local/bin trivy; \
    curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION#v}_linux_${G}.tar.gz" | tar -xz -C /usr/local/bin gitleaks; \
    curl -fsSLo /usr/local/bin/hadolint "https://github.com/hadolint/hadolint/releases/download/${HADOLINT_VERSION}/hadolint-linux-${A/amd64/x86_64}"; \
    curl -fsSL "https://github.com/yannh/kubeconform/releases/download/${KUBECONFORM_VERSION}/kubeconform-linux-${A}.tar.gz" | tar -xz -C /usr/local/bin kubeconform; \
    curl -fsSL "https://github.com/koalaman/shellcheck/releases/download/${SHELLCHECK_VERSION}/shellcheck-${SHELLCHECK_VERSION}.linux.${X}.tar.xz" | tar -xJ -C /tmp; \
    mv "/tmp/shellcheck-${SHELLCHECK_VERSION}/shellcheck" /usr/local/bin/; \
    chmod 0755 /usr/local/bin/*; \
    rm -rf /tmp/*

COPY --from=uv /uv /uvx /usr/local/bin/

# Plugins and configuration-as-code.
COPY infra/jenkins/plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt
COPY infra/jenkins/casc.yaml /usr/share/jenkins/ref/casc/casc.yaml
COPY infra/jenkins/jobs.groovy /usr/share/jenkins/ref/casc/jobs.groovy
COPY infra/jenkins/entrypoint.sh /usr/local/bin/tg-entrypoint.sh
RUN chmod 0755 /usr/local/bin/tg-entrypoint.sh

# uv-managed Python 3.12 outside JENKINS_HOME (a volume); the base image ships Debian's 3.11.
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
RUN uv python install 3.12 && chmod -R a+rX /opt/uv-python

ENV CASC_JENKINS_CONFIG=/usr/share/jenkins/ref/casc/casc.yaml \
    JAVA_OPTS="-Djenkins.install.runSetupWizard=false" \
    TG_IN_CONTAINER=1 \
    TG_SELF_CONTAINER=tg-jenkins \
    UV_LINK_MODE=copy
# Starts as root only to align the docker.sock group, then drops to jenkins (entrypoint.sh).
ENTRYPOINT ["/usr/local/bin/tg-entrypoint.sh"]
