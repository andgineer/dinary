# syntax=docker/dockerfile:1.6

# Stage 1: build the Vue 3 PWA into _static/
# The output is the same for every platform, so it is built without emulation.
FROM --platform=$BUILDPLATFORM node:22-slim AS webapp-build
WORKDIR /webapp
COPY webapp/package.json webapp/package-lock.json ./
# npm ci has a long-standing bug with optional dependencies that makes it
# skip the platform-specific Rollup native binary (npm/cli#4828); npm
# install resolves and installs it correctly for the build platform.
RUN npm install --no-audit --no-fund
COPY webapp/ ./
ARG VERSION=0.0.0
RUN APP_VERSION=$VERSION npm run build && test -f /_static/index.html

# Stage 2: Python runtime
FROM python:3.13-slim
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

# hatchling aborts without the license and readme files that pyproject.toml names.
COPY LICENSE README.md ./
COPY src/ src/
# The build context has no Git data to take the version from.
ARG VERSION=0.0.0
# Editable: the server looks for _static/ and data/ beside src/.
RUN SETUPTOOLS_SCM_PRETEND_VERSION=$VERSION uv sync --frozen --no-dev --no-cache

# Vue PWA build output served by FastAPI at /.
COPY --from=webapp-build /_static/ _static/

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "dinary.main:app", "--host", "0.0.0.0", "--port", "8000"]
