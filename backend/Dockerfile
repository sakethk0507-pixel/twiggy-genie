# Build context: repository root (configured in render.yaml as dockerContext: .)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATASET_DIR=/app/twiggy_genie_v1 \
    PORT=8000

WORKDIR /app/backend

# Install runtime dependencies from backend/pyproject.toml.
COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/app /app/backend/app
COPY backend/alembic /app/backend/alembic
COPY backend/alembic.ini /app/backend/alembic.ini
RUN pip install --upgrade pip && pip install .

# Copy untouched source datasets used by idempotent startup seeding.
COPY twiggy_genie_v1 /app/twiggy_genie_v1

# Copy startup script and normalize line endings defensively.
COPY backend/start.sh /app/backend/start.sh
RUN sed -i 's/\r$//' /app/backend/start.sh && chmod +x /app/backend/start.sh

# Run as non-root user.
RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=4).read()" || exit 1

CMD ["/app/backend/start.sh"]
