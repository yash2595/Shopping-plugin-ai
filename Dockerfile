# Multi-stage: builder me install, runtime me sirf venv + app code.
# Image chhota, aur build tools runtime me nahi jate.
FROM python:3.12-slim-bookworm AS builder
ENV PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY ai /srv/ai
COPY backend /srv/backend
# backend declares the sibling ai/ package as a path dependency, so this one
# install pulls shopping-plugin-ai[chat,speech] from /srv/ai as well (naming
# /srv/ai separately makes pip see two different direct references and fail).
# [voice] installs faster-whisper so local transcription can run in the image;
# the model weights are never baked in or downloaded at runtime (mount them
# and set AI_LOCAL_STT_MODEL_PATH, see compose.yaml).
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install '/srv/backend[voice]'

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PATH="/opt/venv/bin:$PATH"
# postgresql-client: backup/restore (app.backup) ke pg_dump/pg_restore.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 shopping \
    && useradd --uid 10001 --gid shopping --no-create-home shopping
COPY --from=builder /opt/venv /opt/venv
WORKDIR /srv/backend
COPY backend/app /srv/backend/app
COPY backend/alembic /srv/backend/alembic
COPY backend/alembic.ini /srv/backend/alembic.ini
USER 10001:10001
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"
# Workers/timeout/graceful-shutdown config se (app.server), yahan nahi.
CMD ["python", "-m", "app.server"]
