# Personal OS MCP server. One instance per workspace.
#   docker build -t personal-os-engine .
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.11.6 \
 && apt-get update && apt-get install -y --no-install-recommends git openssh-client && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory /vault

WORKDIR /engine
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never

# Dependencies first: this layer only changes when the lock changes.
COPY compat/.claude/scripts/pyproject.toml compat/.claude/scripts/uv.lock compat/.claude/scripts/.python-version compat/.claude/scripts/
RUN uv sync --frozen --no-dev --project compat/.claude/scripts

COPY . /engine
# Files copied with a restrictive mode on the host must be readable by the service user.
RUN chmod -R a+rX /engine

# The vault and local data arrive as volumes; no data lives in the image.
ENV SECOND_BRAIN_ROOT=/vault \
    SECOND_BRAIN_DATA_DIR=/runtime/data \
    SECOND_BRAIN_MODELS_DIR=/runtime/models \
    SECOND_BRAIN_MCP_SEM_SYNC=1 \
    HF_HUB_OFFLINE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN useradd --uid 10001 --create-home engine
USER engine

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
  CMD ["/engine/compat/.claude/scripts/.venv/bin/python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status==200 else 1)"]
CMD ["/engine/compat/.claude/scripts/.venv/bin/python", "/engine/server/app.py"]
