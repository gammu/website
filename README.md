# Gammu and Wammu Website

Website for Gammu and Wammu, running at <https://wammu.eu/>.

[![Translation status](https://hosted.weblate.org/widgets/gammu/-/svg-badge.svg)](https://hosted.weblate.org/engage/gammu/?utm_source=widget)
[![CI status](https://github.com/gammu/website/actions/workflows/test.yml/badge.svg)](https://github.com/gammu/website/actions/workflows/test.yml)
[![codecov](https://codecov.io/gh/gammu/website/branch/master/graph/badge.svg)](https://codecov.io/gh/gammu/website)

## Local development

Install uv and GNU gettext, then run these commands from the repository root.
uv uses the Python version in `.python-version` by default.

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

## Release synchronization

Run `./manage.py sync_github_releases` from cron to import new stable Gammu,
python-gammu, and Wammu releases from GitHub. The command can use an optional
`GITHUB_TOKEN` environment variable to increase the GitHub API rate limit.

The synchronization backfills missing releases and does not update releases
that are already present on the website.
