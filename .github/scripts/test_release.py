import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, call, patch

from release import (
    MANIFEST_TYPES,
    Manifest,
    Plan,
    Registry,
    next_version,
    plan_artifact,
    prepare,
    publish,
    published_by_ci,
)

REPO = "/repos/gammu/website"
COMMIT = "a" * 40
MANIFEST = Manifest(b'{"schemaVersion":2}', MANIFEST_TYPES[0])
PLAN = Plan("2026.1.12", COMMIT, MANIFEST.digest)
IMAGE = f"ghcr.io/gammu/website@{PLAN.digest}"
RUN = {
    "conclusion": "success",
    "head_sha": COMMIT,
    "head_branch": "master",
    "event": "push",
    "id": 42,
    "run_attempt": 2,
}
PUBLISH_JOB = {"name": "publish", "conclusion": "success"}


class PrepareTests(unittest.TestCase):
    def test_calendar_version(self):
        created_at = datetime(2026, 1, 1, tzinfo=UTC)
        self.assertEqual(
            next_version(["2025.12.3", "2026.01.4", "latest"], created_at),
            "2026.1.0",
        )
        self.assertEqual(
            next_version(["2026.1.9", "2026.1.11"], created_at),
            "2026.1.12",
        )

    def test_accepts_successful_publish_for_exact_commit(self):
        github = Mock()
        github.pages.side_effect = [
            [{"workflow_runs": [RUN]}],
            [{"jobs": [PUBLISH_JOB]}],
        ]
        self.assertTrue(published_by_ci(github, REPO, COMMIT))
        github.pages.assert_called_with(
            f"{REPO}/actions/runs/42/attempts/2/jobs?per_page=100",
        )

    def test_rejects_other_commit_branch_and_event(self):
        github = Mock()
        github.pages.return_value = [
            {
                "workflow_runs": [
                    RUN | {"head_sha": "b" * 40},
                    RUN | {"head_branch": "feature"},
                    RUN | {"event": "pull_request"},
                    RUN | {"conclusion": "failure"},
                ],
            },
        ]
        self.assertFalse(published_by_ci(github, REPO, COMMIT))
        github.pages.assert_called_once()

    def test_rejects_skipped_publish_before_looking_up_package(self):
        github = Mock()
        github.pages.side_effect = [
            [{"workflow_runs": [RUN]}],
            [{"jobs": [PUBLISH_JOB | {"conclusion": "skipped"}]}],
        ]
        with (
            patch("release.Registry.connect") as registry,
            self.assertRaisesRegex(ValueError, "Wait for CI"),
        ):
            prepare(github, REPO, "73", COMMIT)
        registry.assert_not_called()

    def test_uses_both_tag_namespaces_and_original_run_time(self):
        github = Mock()
        github.pages.side_effect = [
            [{"workflow_runs": [RUN]}],
            [{"jobs": [PUBLISH_JOB]}],
            [[{"ref": "refs/tags/v2026.1.9"}], [{"ref": "refs/tags/v2026.1.10"}]],
        ]
        github.get.return_value = {"created_at": "2026-01-31T23:59:59Z"}
        registry = Mock()
        registry.tags.return_value = ["2026.1.11", "2026.2.20", "latest"]
        registry.manifest.return_value = MANIFEST
        with patch("release.Registry.connect", return_value=registry):
            self.assertEqual(prepare(github, REPO, "73", COMMIT), PLAN)
        registry.manifest.assert_called_once_with(f"sha-{COMMIT}")

    def test_finds_artifact_from_earlier_attempt(self):
        github = Mock()
        github.get.return_value = {"total_count": 0, "artifacts": []}
        self.assertEqual(plan_artifact(github, REPO, "73"), "")
        github.get.return_value = {
            "total_count": 1,
            "artifacts": [{"id": 12, "expired": False}],
        }
        self.assertEqual(plan_artifact(github, REPO, "73"), "12")
        github.get.return_value["artifacts"][0]["expired"] = True
        with self.assertRaisesRegex(ValueError, "unexpired release plan"):
            plan_artifact(github, REPO, "73")


class RegistryTests(unittest.TestCase):
    def test_rejects_conflicting_version_tag(self):
        registry = Registry("gammu/website", Mock())
        other = Manifest(b"different", MANIFEST.content_type)
        with (
            patch.object(registry, "manifest", return_value=other),
            self.assertRaisesRegex(ValueError, "already points"),
        ):
            registry.promote(PLAN.version, MANIFEST)
        registry.api.request.assert_not_called()

    def test_promotes_original_manifest_bytes_and_checks_digest(self):
        api = Mock()
        registry = Registry("gammu/website", api)
        with patch.object(registry, "manifest", side_effect=[None, MANIFEST]):
            registry.promote(PLAN.version, MANIFEST)
        api.request.assert_called_once_with(
            f"/v2/gammu/website/manifests/{PLAN.version}",
            method="PUT",
            body=MANIFEST.body,
            content_type=MANIFEST.content_type,
        )


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.github = Mock()
        self.github.pages.return_value = [[]]
        self.registry = Mock(image="ghcr.io/gammu/website")
        self.registry.manifest.return_value = MANIFEST
        self.ref_path = f"{REPO}/git/ref/tags/{PLAN.git_tag}"
        self.release_path = f"{REPO}/releases/tags/{PLAN.git_tag}"
        self.release = {
            "body": f"Source commit: `{COMMIT}`\n\n"
            f"Container: `{IMAGE}`\n\n## What's Changed",
            "html_url": f"https://github.com/gammu/website/releases/tag/{PLAN.git_tag}",
            "tag_name": PLAN.git_tag,
            "draft": False,
            "prerelease": False,
        }

    def test_creates_tag_and_release_before_updating_latest(self):
        journal = Mock()
        journal.attach_mock(self.github, "github")
        journal.attach_mock(self.registry, "registry")
        self.github.get.return_value = None
        self.github.post.side_effect = [{"sha": "tag-object"}, {}, self.release]
        self.assertEqual(
            publish(self.github, self.registry, REPO, PLAN),
            self.release["html_url"],
        )
        self.assertEqual(self.github.post.call_count, 3)
        self.assertEqual(self.github.post.call_args.kwargs["make_latest"], "true")
        self.assertEqual(self.github.post.call_args_list[0].kwargs["object"], COMMIT)
        self.assertLess(
            journal.mock_calls.index(
                call.github.post(
                    *self.github.post.call_args.args,
                    **self.github.post.call_args.kwargs,
                ),
            ),
            journal.mock_calls.index(call.registry.promote("latest", MANIFEST)),
        )

    def existing_metadata(self):
        return {
            self.ref_path: {"object": {"type": "tag", "sha": "tag-object"}},
            f"{REPO}/git/tags/tag-object": {
                "tag": PLAN.git_tag,
                "object": {"type": "commit", "sha": COMMIT},
                "message": f"Release {PLAN.git_tag}\n\nImage: {IMAGE}",
            },
            self.release_path: self.release,
        }

    def test_retries_after_release_created(self):
        metadata = self.existing_metadata()
        self.github.get.side_effect = lambda path, **_kwargs: metadata[path]
        self.assertEqual(
            publish(self.github, self.registry, REPO, PLAN),
            self.release["html_url"],
        )
        self.github.post.assert_not_called()
        self.assertEqual(
            self.registry.promote.call_args_list,
            [call(PLAN.version, MANIFEST), call("latest", MANIFEST)],
        )

    def test_retries_after_annotated_tag_created(self):
        metadata = self.existing_metadata()
        self.github.get.side_effect = lambda path, **_kwargs: metadata.get(path)
        del metadata[self.release_path]
        self.github.post.return_value = self.release
        self.assertEqual(
            publish(self.github, self.registry, REPO, PLAN),
            self.release["html_url"],
        )
        self.github.post.assert_called_once()
        self.assertEqual(self.github.post.call_args.args, (f"{REPO}/releases",))

    def test_older_release_retry_leaves_latest_in_place(self):
        metadata = self.existing_metadata()
        self.github.get.side_effect = lambda path, **_kwargs: metadata[path]
        self.github.pages.return_value = [[self.release | {"tag_name": "v2026.1.13"}]]
        publish(self.github, self.registry, REPO, PLAN)
        self.registry.promote.assert_called_once_with(PLAN.version, MANIFEST)

    def test_rejects_conflicting_git_tag_before_promotion(self):
        self.github.get.return_value = {"object": {"type": "commit", "sha": COMMIT}}
        with self.assertRaisesRegex(ValueError, "different metadata"):
            publish(self.github, self.registry, REPO, PLAN)
        self.registry.promote.assert_not_called()
