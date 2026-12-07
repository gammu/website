"""Django settings for the published container."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

import settings as base
from settings import *  # noqa: F403

DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY.")

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    *os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(),
]
CSRF_TRUSTED_ORIGINS = os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split()
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.environ.get("WAMMU_HTTPS") == "1"
SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https") if SESSION_COOKIE_SECURE else None
)
USE_X_FORWARDED_HOST = False
USE_X_FORWARDED_PORT = False

INSTALLED_APPS = tuple(app for app in base.INSTALLED_APPS if app != "debug_toolbar")
ROLLBAR = {
    **base.ROLLBAR,
    "access_token": os.environ.get("ROLLBAR_ACCESS_TOKEN", ""),
    "environment": "production",
    "root": base.WEB_ROOT,
}
MIDDLEWARE = [
    middleware
    for middleware in base.MIDDLEWARE
    if middleware != "debug_toolbar.middleware.DebugToolbarMiddleware"
    and (
        ROLLBAR["access_token"]
        or middleware != "rollbar.contrib.django.middleware.RollbarNotifierMiddleware"
    )
]

STATIC_ROOT = Path("/app/staticfiles")
MEDIA_ROOT = Path(os.environ.get("WAMMU_MEDIA_ROOT", "/data/media"))
FILES_ROOT = os.environ.get("WAMMU_FILES_ROOT", "/data/legacy-downloads")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage",
    },
}

database_engine = os.environ.get("WAMMU_DB_ENGINE", "sqlite3")
if database_engine == "sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("WAMMU_DB_NAME") or "/data/db/wammu.db",
        },
    }
elif database_engine == "postgresql":
    database = {
        key: os.environ.get(f"WAMMU_DB_{key}", "")
        for key in ("NAME", "USER", "PASSWORD", "HOST")
    }
    missing = [f"WAMMU_DB_{key}" for key, value in database.items() if not value]
    if missing:
        msg = f"Set {', '.join(missing)}."
        raise ImproperlyConfigured(msg)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "PORT": os.environ.get("WAMMU_DB_PORT") or "5432",
            **database,
        },
    }
else:
    msg = f"Unsupported WAMMU_DB_ENGINE: {database_engine}"
    raise ImproperlyConfigured(msg)
