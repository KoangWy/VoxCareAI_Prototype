# VoxCare + VoxCom application image (docs/ops/DEPLOYMENT.md).
#   docker build -t voxcare:local .
#   docker build -t voxcare:local --build-arg LOCAL_SPEECH=1 .   # adds Vosk + Piper (offline speech)
#
# The app resolves static/ and docs/policies/ relative to the source tree, so the image keeps
# the repository layout under /app and runs from source instead of installing a wheel.

FROM python:3.12-slim AS build

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_PYTHON_DOWNLOADS=never \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./

# Runtime dependencies only: no dev tools, no embedded PostgreSQL (the stack has a real one).
ARG LOCAL_SPEECH=0
RUN if [ "$LOCAL_SPEECH" = "1" ]; then \
      uv sync --frozen --no-default-groups --group demo --no-install-project; \
    else \
      uv sync --frozen --no-default-groups --no-install-project; \
    fi


FROM python:3.12-slim

# Unprivileged account: the process never runs as root.
RUN groupadd --system --gid 10001 voxcare \
 && useradd --system --uid 10001 --gid voxcare --create-home --home-dir /home/voxcare voxcare

WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY src ./src
COPY static ./static
COPY docs/policies ./docs/policies
COPY docs/policy ./docs/policy

# data/ holds the Chroma policy index; ~/.cache holds the embedding model (≈80 MB, fetched once).
RUN mkdir -p /app/data /home/voxcare/.cache \
 && chown -R voxcare:voxcare /app/data /home/voxcare

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VOXCARE_LOG_FORMAT=json

USER voxcare
EXPOSE 8000

# Store health only: /healthz?wss=1 (the voice handshake) is for the uptime probe, not for restarts.
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]

# One worker on purpose: session state and the stock/order-code lock live in this process
# (src/voxcare/ops/core.py). Scale up, not out, until that state moves to Redis.
CMD ["uvicorn", "voxcare.app:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20"]
