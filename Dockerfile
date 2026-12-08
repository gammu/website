FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv
FROM python:3.15-slim-bookworm@sha256:498829c717b1e59fc42f0e7865eafe4e04ca0f70a3769d4ae70ba218df54507c AS base

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH \
    DJANGO_SETTINGS_MODULE=container_settings \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends gettext \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-build-package python-gammu
COPY manage.py settings.py container_settings.py urls.py wsgi.py ./
COPY donate/ donate/
COPY downloads/ downloads/
COPY html/ html/
COPY links/ links/
COPY locale/ locale/
COPY news/ news/
COPY phonedb/ phonedb/
COPY screenshots/ screenshots/
COPY tools/ tools/
COPY wammu/ wammu/
RUN DJANGO_SECRET_KEY=asset-build-only python manage.py compilemessages \
    && DJANGO_SECRET_KEY=asset-build-only python manage.py collectstatic --noinput

FROM base
LABEL org.opencontainers.image.source="https://github.com/gammu/website"
ENV PATH=/opt/venv/bin:$PATH \
    DJANGO_SETTINGS_MODULE=container_settings \
    GRANIAN_BLOCKING_THREADS=4 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 django \
    && useradd --system --uid 10001 --gid django --no-create-home django \
    && install -d -o django -g django /data/db /data/media
COPY --from=build /opt/venv/ /opt/venv/
COPY --from=build /app/ /app/
COPY --chown=10001:10001 media/ /data/media/
USER django
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD response="$(curl -fsS --noproxy '*' --max-time 3 --write-out '%{http_code}' http://127.0.0.1:8000/healthz)" \
    && [ "$response" = "$(printf 'ok\n200')" ]
CMD ["python", "-m", "wammu.serve"]
