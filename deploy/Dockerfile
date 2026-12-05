# AWS AI Lens — production image for Linux build servers.
# NEVER copy AWS credentials into this image. Use the host/instance IAM role
# or an injected temporary credential provider at runtime only.

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AWS_OPS_DAEMON_HOME=/opt/ai-lens

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin ailens

WORKDIR ${AWS_OPS_DAEMON_HOME}

COPY pyproject.toml README.md AGENTS.md ./
COPY src ./src
COPY config.example.yaml ./config.example.yaml

RUN pip install --upgrade pip \
    && pip install . \
    && mkdir -p /data /config \
    && chown -R ailens:ailens /data /config ${AWS_OPS_DAEMON_HOME}

USER ailens

VOLUME ["/data", "/config"]

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:8080/health" || exit 1

# Default: serve API. Override command for collect/report/doctor in Compose/cron.
CMD ["ai-lens", "serve", "--config", "/config/config.yaml"]
