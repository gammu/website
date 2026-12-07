"""Publish a GitHub release for an image already tested and pushed by CI."""

import base64
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

VERSION = re.compile(r"[0-9]{4}\.(?:[1-9]|1[0-2])\.(?:0|[1-9][0-9]*)")
COMMIT = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
ARTIFACT = "release-plan"
MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
)


class API:
    def __init__(self, base, authorization, accept="application/json"):
        """Create a client for one API origin."""
        self.base = base
        self.authorization = authorization
        self.accept = accept

    def request(
        self,
        path,
        *,
        method="GET",
        body=None,
        content_type="application/json",
    ):
        url = urljoin(f"{self.base}/", path)
        if not url.startswith(f"{self.base}/"):
            msg = f"Unexpected API URL: {url}"
            raise ValueError(msg)
        request = Request(  # noqa: S310
            url,
            data=body,
            headers={
                "Accept": self.accept,
                "Content-Type": content_type,
                "User-Agent": "wammu-website-release",
            },
            method=method,
        )
        request.add_unredirected_header("Authorization", self.authorization)
        with urlopen(request, timeout=30) as response:  # noqa: S310
            return response.read(), response.headers

    def get(self, path, *, missing_ok=False):
        try:
            body, _ = self.request(path)
        except HTTPError as error:
            if missing_ok and error.code == HTTPStatus.NOT_FOUND:
                return None
            raise
        return json.loads(body)

    def pages(self, path):
        while path:
            body, headers = self.request(path)
            yield json.loads(body)
            match = NEXT_LINK.search(headers.get("Link", ""))
            path = match[1] if match else None

    def post(self, path, **fields):
        body, _ = self.request(path, method="POST", body=json.dumps(fields).encode())
        return json.loads(body)


@dataclass(frozen=True)
class Manifest:
    body: bytes
    content_type: str

    @property
    def digest(self):
        return f"sha256:{hashlib.sha256(self.body).hexdigest()}"


class Registry:
    def __init__(self, repository, api):
        """Limit registry operations to one image repository."""
        self.image = f"ghcr.io/{repository}"
        self.path = f"/v2/{repository}"
        self.api = api

    @classmethod
    def connect(cls, repository, *, write):
        repository = repository.lower()
        credentials = f"{os.environ['GITHUB_ACTOR']}:{os.environ['GH_TOKEN']}"
        basic_token = base64.b64encode(credentials.encode()).decode()
        url = "https://ghcr.io"
        access = "pull,push" if write else "pull"
        query = urlencode(
            {"service": "ghcr.io", "scope": f"repository:{repository}:{access}"},
        )
        token = API(url, f"Basic {basic_token}").get(f"/token?{query}")["token"]
        return cls(repository, API(url, f"Bearer {token}", ", ".join(MANIFEST_TYPES)))

    def tags(self):
        for page in self.api.pages(f"{self.path}/tags/list?n=100"):
            yield from page["tags"] or ()

    def manifest(self, reference):
        try:
            body, headers = self.api.request(f"{self.path}/manifests/{reference}")
        except HTTPError as error:
            if error.code == HTTPStatus.NOT_FOUND:
                return None
            raise
        manifest = Manifest(body, headers.get_content_type())
        if (
            manifest.content_type not in MANIFEST_TYPES
            or manifest.digest != headers.get("Docker-Content-Digest")
        ):
            msg = f"Invalid manifest returned for {reference}"
            raise ValueError(msg)
        return manifest

    def promote(self, tag, manifest):
        existing = self.manifest(tag)
        if existing and existing.digest == manifest.digest:
            return
        if existing and tag != "latest":
            msg = f"Image tag {tag} already points to {existing.digest}"
            raise ValueError(msg)
        self.api.request(
            f"{self.path}/manifests/{tag}",
            method="PUT",
            body=manifest.body,
            content_type=manifest.content_type,
        )
        published = self.manifest(tag)
        if not published or published.digest != manifest.digest:
            msg = f"Image tag {tag} does not resolve to {manifest.digest}"
            raise ValueError(msg)


def version_key(version):
    return tuple(map(int, version.split("."))) if VERSION.fullmatch(version) else ()


def next_version(tags, created_at):
    month = f"{created_at.year}.{created_at.month}."
    counters = (
        version_key(tag)[2]
        for tag in tags
        if tag.startswith(month) and VERSION.fullmatch(tag)
    )
    return f"{month}{max(counters, default=-1) + 1}"


@dataclass(frozen=True)
class Plan:
    version: str
    commit: str
    digest: str

    def __post_init__(self):
        if not (
            VERSION.fullmatch(self.version)
            and COMMIT.fullmatch(self.commit)
            and DIGEST.fullmatch(self.digest)
        ):
            raise ValueError("Invalid version, commit, or digest in the release plan")

    @property
    def git_tag(self):
        return f"v{self.version}"


def plan_artifact(github, repo, run_id):
    artifacts = github.get(f"{repo}/actions/runs/{run_id}/artifacts?name={ARTIFACT}")
    if artifacts["total_count"] == 0:
        return ""
    if artifacts["total_count"] != 1 or artifacts["artifacts"][0]["expired"]:
        raise ValueError("Expected one unexpired release plan for this run")
    return str(artifacts["artifacts"][0]["id"])


def published_by_ci(github, repo, commit):
    query = urlencode({"branch": "master", "event": "push", "head_sha": commit})
    for page in github.pages(f"{repo}/actions/workflows/test.yml/runs?{query}"):
        for run in page["workflow_runs"]:
            if (
                run["conclusion"] != "success"
                or run["head_sha"] != commit
                or run["head_branch"] != "master"
                or run["event"] != "push"
            ):
                continue
            attempt = f"/{run['id']}/attempts/{run['run_attempt']}"
            jobs = github.pages(f"{repo}/actions/runs{attempt}/jobs?per_page=100")
            if any(
                job["name"] == "publish" and job["conclusion"] == "success"
                for page in jobs
                for job in page["jobs"]
            ):
                return True
    return False


def prepare(github, repo, run_id, commit):
    if not COMMIT.fullmatch(commit):
        raise ValueError("Invalid release commit")
    if not published_by_ci(github, repo, commit):
        msg = f"Wait for CI to publish the tested image for {commit}, then rerun."
        raise ValueError(
            msg,
        )
    registry = Registry.connect(repo.removeprefix("/repos/"), write=False)
    manifest = registry.manifest(f"sha-{commit}")
    if manifest is None:
        msg = f"The tested SHA image for {commit} is missing from GHCR."
        raise ValueError(msg)
    run = github.get(f"{repo}/actions/runs/{run_id}")
    created_at = datetime.fromisoformat(run["created_at"]).astimezone(UTC)
    prefix = f"{repo}/git/matching-refs/tags/v{created_at.year}.{created_at.month}."
    tags = (
        ref["ref"].removeprefix("refs/tags/v")
        for page in github.pages(prefix)
        for ref in page
    )
    return Plan(
        next_version([*tags, *registry.tags()], created_at),
        commit,
        manifest.digest,
    )


def verify_tag(github, repo, plan, ref, message):
    if ref["object"]["type"] == "tag":
        tag = github.get(f"{repo}/git/tags/{ref['object']['sha']}")
        if (
            tag["tag"] == plan.git_tag
            and tag["object"]["type"] == "commit"
            and tag["object"]["sha"] == plan.commit
            and tag["message"].rstrip() == message
        ):
            return
    msg = f"Git tag {plan.git_tag} already exists with different metadata"
    raise ValueError(msg)


def publish(github, registry, repo, plan):
    manifest = registry.manifest(plan.digest)
    if manifest is None or manifest.digest != plan.digest:
        msg = f"The planned image {plan.digest} is unavailable"
        raise ValueError(msg)

    git_tag = plan.git_tag
    image = f"{registry.image}@{plan.digest}"
    message = f"Release {git_tag}\n\nImage: {image}"
    body = f"Source commit: `{plan.commit}`\n\nContainer: `{image}`"
    ref = github.get(f"{repo}/git/ref/tags/{git_tag}", missing_ok=True)
    if ref:
        verify_tag(github, repo, plan, ref, message)
    release = github.get(f"{repo}/releases/tags/{git_tag}", missing_ok=True)
    if release and (
        release["draft"]
        or release["prerelease"]
        or not (release["body"] or "").startswith(body)
    ):
        msg = f"GitHub release {git_tag} already exists with different metadata"
        raise ValueError(
            msg,
        )

    registry.promote(plan.version, manifest)
    if not ref:
        tag = github.post(
            f"{repo}/git/tags",
            tag=git_tag,
            message=message,
            object=plan.commit,
            type="commit",
            tagger={
                "name": "github-actions[bot]",
                "email": "41898282+github-actions[bot]@users.noreply.github.com",
                "date": datetime.now(UTC).isoformat(),
            },
        )
        github.post(f"{repo}/git/refs", ref=f"refs/tags/{git_tag}", sha=tag["sha"])

    mark_latest = not any(
        version_key(other["tag_name"].removeprefix("v")) > version_key(plan.version)
        for page in github.pages(f"{repo}/releases?per_page=100")
        for other in page
        if not other["draft"]
        and not other["prerelease"]
        and other["tag_name"].startswith("v")
    )
    if not release:
        release = github.post(
            f"{repo}/releases",
            tag_name=git_tag,
            name=git_tag,
            body=body,
            generate_release_notes=True,
            make_latest="true" if mark_latest else "false",
        )
    if mark_latest:
        registry.promote("latest", manifest)
    return release["html_url"]


def main(command, path=None):
    repository = os.environ["GITHUB_REPOSITORY"]
    repo = f"/repos/{repository}"
    github = API(
        "https://api.github.com",
        f"Bearer {os.environ['GH_TOKEN']}",
        "application/vnd.github+json",
    )
    run_id = os.environ["GITHUB_RUN_ID"]
    if command == "find-plan":
        artifact_id = plan_artifact(github, repo, run_id)
        sys.stdout.write(f"artifact_id={artifact_id}\n")
        return
    commit = os.environ["GITHUB_SHA"]
    plan_path = Path(path)
    if command == "prepare":
        plan = prepare(github, repo, run_id, commit)
        plan_path.write_text(json.dumps(asdict(plan)), encoding="utf-8")
        sys.stdout.write(f"Selected {plan.git_tag} for {commit} ({plan.digest})\n")
    elif command == "publish":
        plan = Plan(**json.loads(plan_path.read_text(encoding="utf-8")))
        if plan.commit != commit:
            raise ValueError("The release plan targets a different commit")
        registry = Registry.connect(repository, write=True)
        url = publish(github, registry, repo, plan)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open(
            "a",
            encoding="utf-8",
        ) as summary:
            print(f"## [{plan.git_tag}]({url})\n", file=summary)
            print(f"- Source commit: `{commit}`", file=summary)
            print(f"- Container: `{registry.image}@{plan.digest}`", file=summary)
    else:
        msg = f"Unknown release command: {command}"
        raise ValueError(msg)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, URLError) as error:
        sys.exit(str(error))
