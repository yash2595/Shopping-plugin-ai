# Multi-stage: builder me install, runtime me sirf venv + app code.
# Image chhota, aur build tools runtime me nahi jate.
FROM node:24-slim AS frontend
WORKDIR /srv/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim-bookworm AS builder
ENV PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY constraints.txt /srv/constraints.txt
COPY ai /srv/ai
COPY backend /srv/backend
# backend declares the sibling ai/ package as a path dependency, so this one
# install pulls shopping-plugin-ai[chat,speech] from /srv/ai as well (naming
# /srv/ai separately makes pip see two different direct references and fail).
# Local Whisper ([voice] extra) image me nahi hai: live awaaz Gemini se
# aati hai, aur free tier ki memory me faster-whisper bojh banta hai.
# Local STT chahiye to compose wala raasta alag se hai.
# Versions constraints.txt se bandhe hain (CI wala hi lock) — image me
# dependency float nahi hogi, naya release chupke se nahi ghusega.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install -c constraints.txt /srv/backend

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PATH="/opt/venv/bin:$PATH"
# postgresql-client: backup/restore (app.backup) ke pg_dump/pg_restore.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 shopping \
    && useradd --uid 10001 --gid shopping --no-create-home shopping
COPY --from=builder /opt/venv /opt/venv
WORKDIR /srv/backend
COPY backend/app /srv/backend/app
COPY backend/alembic /srv/backend/alembic
COPY backend/alembic.ini /srv/backend/alembic.ini
COPY --from=frontend /srv/frontend/dist /srv/frontend-dist
USER 10001:10001
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD /opt/venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"
# Start shell se: pehle migration, phir server (exec, taaki SIGTERM seedha
# server ko mile). Render ka dockerCommand quotes sahi parse nahi karta tha
# (poori string ek command ban gayi, status 127), isliye start yahin hai —
# koi platform override nahi chahiye. Compose me migrate/worker apna
# command override karte hain, api ke liye migration dobara chalna harmless
# hai (alembic head par no-op).
# Workers/timeout/graceful-shutdown config se (app.server), yahan nahi.
CMD sh -c '/opt/venv/bin/python -m alembic upgrade head && exec /opt/venv/bin/python -m app.server'
