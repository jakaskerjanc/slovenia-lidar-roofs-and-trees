# Everything the pipeline needs, except data: that is in the folder mounted at /data.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.13-slim-trixie
COPY --from=uv /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ROOFER=/opt/roofer/roofer ROOFS_DATA=/data
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --compile-bytecode --no-cache
COPY roofs roofs
RUN .venv/bin/python -m roofs get --tools-only && rm /opt/roofer/*.tar.gz
ENTRYPOINT [".venv/bin/python", "-m", "roofs"]
