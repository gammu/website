# Gammu and Wammu Website

Website for Gammu and Wammu, running at <https://wammu.eu/>.

[![Translation status](https://hosted.weblate.org/widgets/gammu/-/svg-badge.svg)](https://hosted.weblate.org/engage/gammu/?utm_source=widget)
[![CI status](https://github.com/gammu/website/actions/workflows/test.yml/badge.svg)](https://github.com/gammu/website/actions/workflows/test.yml)
[![codecov](https://codecov.io/gh/gammu/website/branch/master/graph/badge.svg)](https://codecov.io/gh/gammu/website)

## Local development

The website supports the Python minor version in `.python-version`. uv uses
that version by default. Install uv and GNU gettext, then run these commands
from the repository root.

```sh
uv sync --locked
uv run --locked python manage.py compilemessages
uv run --locked python manage.py migrate
uv run --locked python manage.py bootstrap_site
uv run --locked python manage.py runserver
```

Run the tests and Git hooks with these commands.

```sh
uv run --locked python manage.py test
uv run --locked --only-group lint pre-commit install
uv run --locked --only-group lint pre-commit run --all-files
```

When a python-gammu wheel is unavailable for your platform, install a C
compiler, pkg-config, and the Gammu development libraries before running
`uv sync`. Update direct dependencies in `pyproject.toml`, run `uv lock`,
and commit both files together.

Renovate groups Python minor upgrades across `.python-version`,
`pyproject.toml`, and the Docker base image. For a manual upgrade, update
all three and regenerate `uv.lock` with `uv lock`.

## Container deployments

Build from a clean checkout and start the site with Docker Compose on Linux
AMD64. Keep the same `DJANGO_SECRET_KEY` across restarts and upgrades.

```sh
export DJANGO_SECRET_KEY="$(openssl rand -hex 32)"
docker compose build migrate
docker compose up --wait --no-build
```

Compose applies migrations and creates missing site records and product news
categories before starting the web service. The site listens on
<http://localhost:8000>. Set `WAMMU_PORT` to change the loopback port. Create
an administrator with `docker compose exec web python manage.py createsuperuser`.

The default deployment stores SQLite in the `sqlite` volume and public media
in the `media` volume. New media volumes start with the screenshots and favicon
from the image. Back up the database and media together. To move an existing
SQLite site, stop its writers, restore a consistent database backup to
`/data/db/wammu.db`, and copy its public media to `/data/media` before
starting the new web service. Preserve the paths relative to `/media/`.
The runtime user, UID 10001, needs write access to bind-mounted directories
and restored SQLite files. Granian serves the media directory publicly.

For a Compose-managed PostgreSQL server, set `WAMMU_DB_PASSWORD` and use both
Compose files for all lifecycle commands. When restoring a PostgreSQL backup,
start only the `postgres` service, restore into its `wammu` database, then
start the full stack so it can migrate the restored database.

```sh
docker compose -f compose.yml -f compose.postgresql.yml up --wait --no-build
```

For an external server, use the base Compose file with
`WAMMU_DB_ENGINE=postgresql` and set `WAMMU_DB_HOST`, `WAMMU_DB_NAME`,
`WAMMU_DB_USER`, and `WAMMU_DB_PASSWORD`. `WAMMU_DB_PORT` defaults to 5432.

For public deployments, set `DJANGO_ALLOWED_HOSTS` to a space-separated list
of public hostnames. Include each language domain you serve, since Django
selects the language from its Site record. Terminate HTTPS at the reverse
proxy, preserve the original `Host`, overwrite `X-Forwarded-Proto`, and set
`WAMMU_HTTPS=1` for secure cookies and HTTPS detection. Use
`DJANGO_CSRF_TRUSTED_ORIGINS` for additional trusted origins, with schemes.
`ROLLBAR_ACCESS_TOKEN` enables Rollbar reporting when set.

The container health check expects HTTP 200 and a body of `ok` followed by a
newline at `/healthz`. Monitor a database-backed page such as `/` as well.

## Website releases

Each successful push to `master` publishes the image that passed the SQLite
and PostgreSQL smoke tests to `ghcr.io/gammu/website:sha-<full-commit-sha>`.
Create the `ghcr-publish` GitHub environment and allow deployments from
`master` only. Set the GHCR package visibility to public if deployments need
anonymous pulls.

The **Release** workflow runs on Sundays at 10:00 UTC. For an on-demand
release, wait for **Test and publish** to pass on `master`, then select
**Actions → Release → Run workflow** on `master`. GitHub uses
`vYEAR.MONTH.RELEASE` and GHCR uses the same version without `v`. The month
is in UTC and the counter starts at zero. Rerun a failed workflow to resume
its selected version and image digest.

To upgrade an existing deployment, back up the database and media, set
`WAMMU_IMAGE` to the digest-qualified reference in the GitHub release, then
run the following with the same Compose files and environment as the
existing deployment.

```sh
docker compose pull
docker compose up --wait --no-build
```

## Upstream release synchronization

Run `./manage.py sync_github_releases` from cron to import new stable Gammu,
python-gammu, and Wammu releases from GitHub. The command can use an optional
`GITHUB_TOKEN` environment variable to increase the GitHub API rate limit.

In a container deployment, run the command from host cron using the same
Compose files and environment as the web service.

```sh
docker compose exec -T web python manage.py sync_github_releases
```

To supply the optional token, set it for the cron job and pass
`-e GITHUB_TOKEN` to `docker compose exec`.

The synchronization backfills missing releases and does not update releases
that are already present on the website.
