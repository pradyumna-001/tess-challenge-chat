# syntax=docker/dockerfile:1
# Frontend build stage — produces frontend/dist/ inside the image.
FROM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ .
RUN npm run build

# Python builder stage — installs dependencies into a virtualenv.
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies for asyncpg/psycopg wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies into a virtualenv
ENV VIRTUAL_ENV=/opt/venv
RUN python -m venv $VIRTUAL_ENV
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -e ".[dev]"

# Runtime stage
FROM python:3.11-slim

WORKDIR /app

# Install libpq for asyncpg/psycopg at runtime, plus Tesseract for
# local OCR of scanned PDF pages (issue #123; por+eng language data)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 tesseract-ocr tesseract-ocr-por && \
    rm -rf /var/lib/apt/lists/*

ENV VIRTUAL_ENV=/opt/venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY --from=builder $VIRTUAL_ENV $VIRTUAL_ENV
# Frontend SPA build served by FastAPI (single-container, ADR 026)
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

COPY . .

# Create non-root user
RUN useradd --create-home --shell /bin/bash appuser && \
    chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

CMD ["sh", "-c", "alembic upgrade head && python scripts/seed_dev_user.py && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
