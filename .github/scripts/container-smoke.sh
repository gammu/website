#!/usr/bin/env bash
set -euo pipefail

database=$1
compose_files=(-f compose.yml)
case "$database" in
    sqlite3) vendor=sqlite ;;
    postgresql)
        vendor=postgresql
        compose_files+=(-f compose.postgresql.yml)
        ;;
    *) exit 2 ;;
esac

export DJANGO_SECRET_KEY=wammu-container-smoke-test
export DJANGO_ALLOWED_HOSTS=cs.wammu.eu
export WAMMU_DB_PASSWORD=wammu-container-smoke-test
export WAMMU_HTTPS=0
export WAMMU_IMAGE=${WAMMU_IMAGE:-wammu-website:local}
export WAMMU_PORT=0

compose() {
    docker compose --project-name "wammu-smoke-$database-$$" "${compose_files[@]}" "$@"
}

cleanup() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        compose logs || true
    fi
    compose down --volumes
    return "$status"
}
trap cleanup EXIT

compose up --wait --wait-timeout 120 --no-build
base_url="http://$(compose port web 8000)"

fetch() {
    curl --silent --show-error --fail --noproxy '*' "$@"
}

fetch "$base_url/healthz" | cmp - <(printf 'ok\n')
homepage=$(fetch "$base_url/")
stylesheet=$(sed -nE 's@.*href="(/static/css/own\.[0-9a-f]{12}\.css)".*@\1@p' <<< "$homepage")
test -n "$stylesheet"
fetch "$base_url$stylesheet" --output /dev/null
for asset in js/init.js admin/css/base.css; do
    asset_url=$(compose exec -T web python manage.py shell -v 0 -c \
        "from django.templatetags.static import static; print(static('$asset'))")
    [[ "$asset_url" =~ \.[0-9a-f]{12}\. ]]
    fetch "$base_url$asset_url" --output /dev/null
done

localized=$(fetch --header 'Host: cs.wammu.eu' "$base_url/")
grep -Fq '<html lang="cs">' <<< "$localized"
grep -Fq 'Obrázky' <<< "$localized"
login_page=$(fetch "$base_url/admin/login/")
grep -Fq 'name="username"' <<< "$login_page"
fetch "$base_url/gammu/" --output /dev/null
fetch "$base_url/tools/pdu-encode/" --output /dev/null
fetch "$base_url/favicon.ico" --location --output /dev/null
fetch "$base_url/wammu-32x32.png" --location --output /dev/null
fetch "$base_url/screenshots/wammu.180x120.png" --location --output /dev/null

compose exec -T web python manage.py shell -v 0 <<PYTHON
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import connection
from PIL import Image

from screenshots.models import Screenshot

assert connection.vendor == "$vendor"
image = BytesIO()
Image.new("RGB", (360, 240), "blue").save(image, format="PNG")
screenshot = Screenshot(title="Container smoke test")
screenshot.image.save("smoke.png", ContentFile(image.getvalue()))
PYTHON

fetch "$base_url/media/screenshots/smoke.png" --output /dev/null
fetch "$base_url/media/screenshots/smoke.180x120.png" --output /dev/null
compose up --wait --wait-timeout 120 --no-build --force-recreate --no-deps web
base_url="http://$(compose port web 8000)"
screenshots=$(fetch "$base_url/screenshots/")
grep -Fq 'Container smoke test' <<< "$screenshots"
fetch "$base_url/media/screenshots/smoke.180x120.png" --output /dev/null
