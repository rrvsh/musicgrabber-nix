from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).parents[1] / "scripts" / "update_musicgrabber.py"
SPEC = importlib.util.spec_from_file_location("update_musicgrabber", SCRIPT)
assert SPEC and SPEC.loader
updater = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = updater
SPEC.loader.exec_module(updater)


class UpdateMusicGrabberTests(unittest.TestCase):
    def test_upstream_tag_cannot_bypass_fork_changes(self) -> None:
        release = updater.Release("v4.9.0", "4.9.0", "a" * 40, "2027-01-01")
        with (
            patch.object(updater, "latest_stable_release", return_value=release),
            patch.object(updater, "load_metadata", return_value={"version": "4.8.0"}),
            patch.object(updater, "request_json", side_effect=[{"sha": "a" * 40}, {"sha": "b" * 40}]),
            patch.object(updater, "prefetch_source") as fetch,
        ):
            with self.assertRaisesRegex(updater.UpdateError, "promote"):
                updater.prepare_update(Path("."), False)
            fetch.assert_not_called()
        self.assertEqual(
            updater.archive_url(release.revision),
            "https://codeload.github.com/rrvsh/musicgrabber/tar.gz/" + release.revision,
        )

    def test_selects_highest_stable_semver_tag(self) -> None:
        tags = [
            {
                "name": "v4.7.1",
                "commit": {
                    "id": "a" * 40,
                    "committed_date": "2026-12-05T13:50:46+00:00",
                },
            },
            {
                "name": "v4.8.0-rc1",
                "commit": {
                    "id": "b" * 40,
                    "committed_date": "2026-12-06T00:00:00+00:00",
                },
            },
            {
                "name": "v4.10.0",
                "commit": {
                    "id": "c" * 40,
                    "committed_date": "2027-01-01T00:00:00Z",
                },
            },
        ]

        release = updater.stable_release_from_tags(tags)

        self.assertEqual(release.tag, "v4.10.0")
        self.assertEqual(release.version, "4.10.0")
        self.assertEqual(release.revision, "c" * 40)
        self.assertEqual(release.released_at, "2027-01-01")

    def test_parses_only_main_docker_dependencies(self) -> None:
        dockerfile = """\
FROM python:3.15-slim AS build
RUN pip install --no-cache-dir --upgrade pip setuptools wheel
FROM python:3.15-slim
RUN pip install --no-cache-dir -r /tmp/requirements.txt
RUN /other/bin/pip install unrelated
"""
        requirements = """\
# Main dependencies
fastapi~=0.165.0
apprise>=2.3,<3
PyJWT[crypto]~=2.15.1
seleniumbase>=4.59,<5
"""
        inputs = updater.parse_docker_inputs(dockerfile, requirements)
        with self.assertRaises(updater.UpdateError):
            updater.parse_docker_inputs(dockerfile, requirements + "seleniumbase>=5\n")

        self.assertEqual(inputs.python_image, "3.15-slim")
        self.assertEqual(
            inputs.dependencies,
            ["fastapi~=0.165.0", "apprise>=2.3,<3", "PyJWT[crypto]~=2.15.1"],
        )
        self.assertEqual(inputs.selenium_base, "seleniumbase>=4.59,<5")

    def test_dependency_changes_block_automatic_update(self) -> None:
        metadata = {
            "docker": {
                "pythonImage": "3.15-slim",
                "dependencies": ["fastapi~=0.165.0"],
                "seleniumBase": "seleniumbase>=4.59,<5",
            }
        }
        changed = updater.DockerInputs(
            python_image="3.16-slim",
            dependencies=["fastapi~=0.166.0"],
            selenium_base="seleniumbase>=4.60,<5",
        )

        blockers = updater.dependency_blockers(metadata, changed)

        self.assertEqual(len(blockers), 3)
        self.assertIn("Python image changed", blockers[0])
        self.assertIn("dependency constraints changed", blockers[1])
        self.assertIn("SeleniumBase changed", blockers[2])

    def test_workflow_separates_read_only_validation_from_pr_writes(self) -> None:
        workflow = (SCRIPT.parents[1] / ".github/workflows/update-musicgrabber.yml").read_text()

        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertIn("contents: write\n      pull-requests: write", workflow)
        self.assertIn("persist-credentials: false", workflow)
        action_refs = re.findall(r"uses: [^@\n]+@([^\s#]+)", workflow)
        self.assertTrue(action_refs)
        for action_ref in action_refs:
            self.assertRegex(action_ref, r"^[0-9a-f]{40}$")

        write_job = workflow.split("  open-or-update-pr:", 1)[1]
        self.assertNotIn("nix flake", write_job)
        self.assertNotIn("scripts/update_musicgrabber.py", write_job)
        self.assertIn("git apply --check", write_job)

    def test_current_release_emits_no_workspace_diff(self) -> None:
        self.assertEqual(updater.git_diff([]), "")

    def test_bounded_update_changes_only_version_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "docs").mkdir()
            (root / "pyproject.toml").write_text(
                '[project]\nname = "musicgrabber-runtime"\nversion = "4.7.1"\n'
            )
            (root / "uv.lock").write_text(
                'version = 1\n\n[[package]]\nname = "musicgrabber-runtime"\n'
                'version = "4.7.1"\nsource = { virtual = "." }\n'
            )
            (root / "README.md").write_text("Package pinned to v4.7.1.\n")
            metadata_path = root / "upstream.json"
            metadata = {
                "tag": "v4.7.1",
                "version": "4.7.1",
                "revision": "a" * 40,
                "sourceHash": "sha256-old",
                "releasedAt": "2026-12-05",
                "docker": {},
            }
            metadata_path.write_text(json.dumps(metadata))
            blocked_path = root / "docs" / "UPSTREAM_UPDATE_REQUIRED.md"
            blocked_path.write_text("remove me\n")
            release = updater.Release("v4.7.2", "4.7.2", "b" * 40, "2026-12-10")

            original_root = updater.ROOT
            original_metadata = updater.METADATA_PATH
            original_blocked = updater.BLOCKED_REPORT_PATH
            try:
                updater.ROOT = root
                updater.METADATA_PATH = metadata_path
                updater.BLOCKED_REPORT_PATH = blocked_path
                updater.update_bounded_files(metadata, release, "sha256-new")
            finally:
                updater.ROOT = original_root
                updater.METADATA_PATH = original_metadata
                updater.BLOCKED_REPORT_PATH = original_blocked

            self.assertIn('version = "4.7.2"', (root / "pyproject.toml").read_text())
            self.assertIn('version = "4.7.2"', (root / "uv.lock").read_text())
            self.assertIn("pinned to v4.7.2", (root / "README.md").read_text())
            updated_metadata = json.loads(metadata_path.read_text())
            self.assertEqual(updated_metadata["revision"], "b" * 40)
            self.assertEqual(updated_metadata["sourceHash"], "sha256-new")
            self.assertFalse(blocked_path.exists())


if __name__ == "__main__":
    unittest.main()
