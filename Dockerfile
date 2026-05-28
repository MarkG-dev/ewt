# Multi-stage build: install deps with uv, then copy into a slim runtime image.
# Optimized for fast rebuilds (deps layer is cached unless pyproject changes).

FROM python:3.12-slim AS builder

# Install uv (fast Python package manager)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copy lock + project file first so the deps layer caches separately
COPY pyproject.toml uv.lock ./

# Install dependencies into a venv at /app/.venv
RUN uv sync --frozen --no-dev --no-install-project

# Now copy the source code and install the project itself
COPY src/ ./src/
RUN uv sync --frozen --no-dev

# -------- Runtime image --------
FROM python:3.12-slim AS runtime

WORKDIR /app

# Copy the prepared venv + source from the builder
COPY --from=builder /app /app

# Make sure the venv's python is used
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Fly will inject secrets as env vars at runtime; no .env baked in.
CMD ["python", "-m", "src.main"]
