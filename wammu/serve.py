"""Start the production WSGI server."""

import os
import sys
from pathlib import Path

from django.conf import settings


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "container_settings")
    granian = Path(sys.executable).with_name("granian")
    os.execv(  # noqa: S606
        granian,
        [
            str(granian),
            "--interface",
            "wsgi",
            "--host",
            "0.0.0.0",  # noqa: S104
            "--port",
            "8000",
            "--no-ws",
            "--access-log",
            "--static-path-expires",
            "3600",
            "--static-path-route",
            "/static",
            "--static-path-mount",
            str(settings.STATIC_ROOT),
            "--static-path-route",
            "/media",
            "--static-path-mount",
            str(settings.MEDIA_ROOT),
            "wsgi:application",
        ],
    )


if __name__ == "__main__":
    main()
