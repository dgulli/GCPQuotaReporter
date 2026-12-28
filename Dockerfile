FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    PORT=8080

# Install uv from official image for fast, reproducible installs
COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /bin/

# Copy dependency manifests first for better layer caching
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/

# Install production + REST API server dependencies from lockfile
RUN uv sync --frozen --no-dev --extra server

# Run as a non-root user
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080

CMD ["sh", "-c", "uvicorn gcp_quota_reporter.api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
