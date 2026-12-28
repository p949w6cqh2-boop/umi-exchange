# ── Multi-stage Dockerfile for UMI Exchange ──
# Convenience alias so a bare `docker build .` works. The canonical production
# Dockerfile is docker/Dockerfile — it is what CI's Docker Build Test builds
# (.github/workflows/ci.yml). KEEP THE TWO
# IDENTICAL: this copy once carried an extra libffi-dev, so a droplet built
# from here shipped an image CI had never proved.

# ── Stage 1: Build dependencies ──
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS builder
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev gcc && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
# Exact versions, and pip refuses a file whose fingerprint isn't in the list (scripts/renew-lock.sh).
RUN pip install --no-cache-dir --require-hashes --prefix=/install -r requirements.txt

# ── Stage 2: Production image ──
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Non-root user
RUN groupadd -r umi && useradd -r -g umi -d /app -s /sbin/nologin umi
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 curl && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local
WORKDIR /app
COPY --chown=umi:umi . .
RUN mkdir -p /app/logs /app/staticfiles /app/geo && chown -R umi:umi /app/logs /app/staticfiles /app/geo

USER umi

# collectstatic MUST run under production settings so the WhiteNoise manifest
# (CompressedManifestStaticFilesStorage) is generated. The dev default uses a non-manifest
# storage and would ship an EMPTY manifest -> prod 500s "Missing staticfiles manifest entry".
# USER umi is set first so the collected tree is owned by the runtime user. Errors are NOT
# swallowed: a broken static build must fail the image build, not ship silently. The throwaway
# build-only env just lets production settings import (there is no .env at build time); the
# running container reads the real .env via compose.
RUN DJANGO_SETTINGS_MODULE=config.settings.production \
    SECRET_KEY=build-only-not-used-at-runtime \
    ENCRYPTION_KEY="$(python -c 'import base64; print(base64.urlsafe_b64encode(b"0"*32).decode())')" \
    BLIND_INDEX_KEY=build-only-blind-index-not-a-kek \
    DATABASE_URL="postgres://u:p@localhost:5432/db" \
    REDIS_URL="redis://localhost:6379/0" \
    ALLOWED_HOSTS="localhost" \
    DEBUG="False" \
    python manage.py collectstatic --noinput
EXPOSE 8000
# X-Forwarded-Proto: production sets SECURE_SSL_REDIRECT, so a plain-HTTP probe is
# 301'd by SecurityMiddleware before any app code runs — and `curl --fail` only trips
# on >=400, so the old probe exited 0 without ever reaching the DB check and the
# container reported healthy while every request 500'd. The token suffix keeps the
# probe honest the other way: /health/ 403s without ?token= once one is configured.
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -sf -H 'X-Forwarded-Proto: https' "http://localhost:8000/health/${HEALTH_CHECK_TOKEN:+?token=$HEALTH_CHECK_TOKEN}" || exit 1
# The commit this image was built from, reported on /health/ so a deploy can be checked from
# outside the host. Declared last so a new commit invalidates no cached layer above. Without the
# build argument /health/ says "unknown"; an undeclared --build-arg is dropped without a word.
ARG GIT_SHA=""
ENV GIT_SHA=${GIT_SHA}
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "120", "--error-logfile", "-"]
