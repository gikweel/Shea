# SHEA server container — hosts the FastAPI backend and the bundled web GUI.
#
# The container listens on 0.0.0.0:$PORT (default 8080) and stores its SQLite
# database under /data, which should be backed by a persistent volume when
# deployed (see docs/deploy.md).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SHEA_DB_PATH=/data/shea.db \
    SHEA_WORKSPACE=/data/workspace

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

# [app] pulls in fastapi, uvicorn, sse-starlette and the upload-route dependency.
RUN pip install --no-cache-dir ".[app]" \
    && useradd --create-home --uid 1000 shea \
    && mkdir -p /data \
    && chown -R shea:shea /data /app

USER shea

VOLUME /data
EXPOSE 8080

# Honour the platform-provided $PORT (Railway, Fly.io, Render, ...).
CMD ["sh", "-c", "exec uvicorn shea.api.server:create_app --factory --host 0.0.0.0 --port \"${PORT:-8080}\""]
