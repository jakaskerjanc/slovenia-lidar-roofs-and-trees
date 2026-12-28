# Everything the pipeline needs, except data: that is in the folder mounted at /data.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.13-slim-trixie
COPY --from=uv /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ROOFER=/opt/roofer/roofer ROOFS_DATA=/data
# Gives the memory of a square back when it is done. Otherwise what is kept adds up over a chunk, to more than 2 GB for a dense one.
ENV MALLOC_MMAP_THRESHOLD_=1000000
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --compile-bytecode --no-cache
COPY roofs roofs
RUN .venv/bin/python -m roofs get --tools-only && rm /opt/roofer/*.tar.gz
ENTRYPOINT [".venv/bin/python", "-m", "roofs"]
