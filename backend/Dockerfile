# CashCycle backend: serves both the API and the arq worker.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Build tooling for psycopg/lxml wheels that have no manylinux build.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
# Install dependencies first so application edits do not bust the layer cache.
# The editable install needs the package to exist, so a stub is created here
# and overwritten by the real COPY below; the editable path hook points at
# /app/app either way.
RUN mkdir -p app && touch app/__init__.py \
    && python -m pip install --upgrade pip setuptools wheel \
    && python -m pip install -e ".[dev,agents]"

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY tests ./tests

RUN useradd --create-home --uid 1000 cashcycle \
    && mkdir -p /data \
    && chown -R cashcycle:cashcycle /app /data
USER cashcycle

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=10 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
