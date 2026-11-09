# TAW-Py task API (agent.md 5.4). Build:  docker build -t taw-py .
# Run (provider settings and an API token are required; publish on loopback only):
#   docker run --rm -p 127.0.0.1:8000:8000 -e TAW_PY_API_TOKEN=... \
#     -e TAW_PROVIDER_BASE_URL=https://api.deepseek.com -e TAW_API_KEY=... -e TAW_MODEL=deepseek-flash \
#     -v taw-data:/data -v "$PWD:/workspaces/project:ro" -e TAW_PY_WORKSPACES=/workspaces taw-py
# Local embedding models are not baked in (800 MB); search runs in keyword mode.

FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
# Dependencies first, so source edits do not reinstall them.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --extra api --extra mcp --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --extra api --extra mcp --no-editable

FROM python:3.13-slim
RUN useradd --create-home --uid 10001 taw \
    && mkdir /data /workspaces && chown taw:taw /data /workspaces
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    TAW_PY_HOME=/data \
    TAW_PY_API_HOST=0.0.0.0 \
    TAW_RETRIEVAL=keyword \
    PYTHONDONTWRITEBYTECODE=1
USER taw
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# Refuses to start without TAW_PY_API_TOKEN, because it listens beyond loopback.
CMD ["taw-api"]
