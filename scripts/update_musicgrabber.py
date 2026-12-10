#!/usr/bin/env python3
"""Check for and prepare bounded MusicGrabber source updates."""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import re
import shlex
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
METADATA_PATH = ROOT / "upstream.json"
PATCH_PATH = ROOT / "patches/native-package.patch"
BLOCKED_REPORT_PATH = ROOT / "docs/UPSTREAM_UPDATE_REQUIRED.md"
PROJECT_API = "https://gitlab.com/api/v4/projects/g33kphr33k%2Fmusicgrabber"
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


class UpdateError(RuntimeError):
    pass


@dataclasses.dataclass(frozen=True)
class Release:
    tag: str
    version: str
    revision: str
    released_at: str


@dataclasses.dataclass(frozen=True)
class DockerInputs:
    python_image: str
    dependencies: list[str]
    selenium_base: str


def request_json(url: str) -> Any:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "musicgrabber-nix-updater"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def stable_release_from_tags(tags: list[dict[str, Any]]) -> Release:
    candidates: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for tag in tags:
        match = TAG_RE.fullmatch(str(tag.get("name", "")))
        if match:
            candidates.append((tuple(map(int, match.groups())), tag))
    if not candidates:
        raise UpdateError("GitLab returned no stable vMAJOR.MINOR.PATCH tags")
    _, tag = max(candidates, key=lambda item: item[0])
    commit = tag.get("commit") or {}
    revision = str(commit.get("id", ""))
    committed_at = str(commit.get("committed_date", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise UpdateError(f"Tag {tag['name']} did not resolve to a full commit revision")
    try:
        released_at = dt.datetime.fromisoformat(committed_at.replace("Z", "+00:00")).date().isoformat()
    except ValueError as error:
        raise UpdateError(f"Tag {tag['name']} has an invalid commit date") from error
    return Release(
        tag=str(tag["name"]),
        version=str(tag["name"])[1:],
        revision=revision,
        released_at=released_at,
    )


def latest_stable_release() -> Release:
    tags = request_json(f"{PROJECT_API}/repository/tags?per_page=100&order_by=updated&sort=desc")
    if not isinstance(tags, list):
        raise UpdateError("GitLab tags response was not a list")
    return stable_release_from_tags(tags)


def archive_url(revision: str) -> str:
    return (
        "https://gitlab.com/g33kphr33k/musicgrabber/-/archive/"
        f"{revision}/musicgrabber-{revision}.tar.gz"
    )


def prefetch_source(revision: str) -> tuple[str, Path]:
    result = subprocess.run(
        ["nix", "store", "prefetch-file", "--json", "--unpack", archive_url(revision)],
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    data = json.loads(result.stdout)
    source_hash = str(data.get("hash", ""))
    store_path = Path(str(data.get("storePath", "")))
    if not source_hash.startswith("sha256-") or not store_path.is_dir():
        raise UpdateError("Nix did not return an unpacked source path and SRI hash")
    return source_hash, store_path


def parse_docker_inputs(dockerfile: str) -> DockerInputs:
    images = re.findall(r"^FROM python:([^\s]+)", dockerfile, flags=re.MULTILINE)
    if not images:
        raise UpdateError("Could not find a Python base image in upstream Dockerfile")

    lines = dockerfile.splitlines()
    try:
        start = next(
            index + 1
            for index, line in enumerate(lines)
            if line.strip()
            in {"pip install --no-cache-dir \\", "RUN pip install --no-cache-dir \\"}
        )
    except StopIteration as error:
        raise UpdateError("Could not find upstream's main pip dependency block") from error
    dependency_lines: list[str] = []
    for line in lines[start:]:
        stripped = line.strip()
        continued = stripped.endswith("\\")
        dependency_lines.append(stripped.removesuffix("\\").strip())
        if not continued:
            break
    dependencies = shlex.split(" ".join(dependency_lines))
    if not dependencies or not any(item.startswith("fastapi") for item in dependencies):
        raise UpdateError("Upstream's main pip dependency block was not recognised")

    selenium_match = re.search(
        r'RUN pip install --no-cache-dir ["\'](seleniumbase[^"\']+)["\']',
        dockerfile,
    )
    if not selenium_match:
        raise UpdateError("Could not find upstream's SeleniumBase constraint")

    return DockerInputs(
        python_image=images[-1],
        dependencies=dependencies,
        selenium_base=selenium_match.group(1),
    )


def patch_applies(source_path: Path) -> tuple[bool, str]:
    result = subprocess.run(
        ["patch", "--batch", "--dry-run", "--silent", "-p1", "-i", str(PATCH_PATH)],
        cwd=source_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    details = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
    return result.returncode == 0, details


def load_metadata() -> dict[str, Any]:
    return json.loads(METADATA_PATH.read_text())


def dependency_blockers(metadata: dict[str, Any], inputs: DockerInputs) -> list[str]:
    expected = metadata["docker"]
    blockers: list[str] = []
    if inputs.python_image != expected["pythonImage"]:
        blockers.append(
            f"Python image changed: {expected['pythonImage']} -> {inputs.python_image}"
        )
    if inputs.dependencies != expected["dependencies"]:
        blockers.append("Main Python dependency constraints changed")
    if inputs.selenium_base != expected["seleniumBase"]:
        blockers.append(
            f"SeleniumBase changed: {expected['seleniumBase']} -> {inputs.selenium_base}"
        )
    return blockers


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise UpdateError(f"Expected exactly one {label} value, found {count}")
    return text.replace(old, new, 1)


def update_bounded_files(metadata: dict[str, Any], release: Release, source_hash: str) -> None:
    old_version = str(metadata["version"])
    metadata.update(
        {
            "tag": release.tag,
            "version": release.version,
            "revision": release.revision,
            "sourceHash": source_hash,
            "releasedAt": release.released_at,
        }
    )
    METADATA_PATH.write_text(json.dumps(metadata, indent=2) + "\n")

    pyproject = (ROOT / "pyproject.toml").read_text()
    pyproject = replace_once(
        pyproject,
        f'version = "{old_version}"',
        f'version = "{release.version}"',
        "pyproject version",
    )
    (ROOT / "pyproject.toml").write_text(pyproject)

    lock = (ROOT / "uv.lock").read_text()
    marker = 'name = "musicgrabber-runtime"\n'
    start = lock.index(marker) + len(marker)
    before, after = lock[:start], lock[start:]
    after = replace_once(
        after,
        f'version = "{old_version}"',
        f'version = "{release.version}"',
        "uv root package version",
    )
    (ROOT / "uv.lock").write_text(before + after)

    readme = (ROOT / "README.md").read_text()
    readme = replace_once(
        readme,
        f"pinned to v{old_version}",
        f"pinned to v{release.version}",
        "README pin",
    )
    (ROOT / "README.md").write_text(readme)
    BLOCKED_REPORT_PATH.unlink(missing_ok=True)


def markdown_list(values: list[str]) -> str:
    return "\n".join(f"- `{value}`" for value in values)


def write_blocked_report(
    metadata: dict[str, Any],
    release: Release,
    source_hash: str,
    inputs: DockerInputs,
    blockers: list[str],
    patch_details: str,
) -> None:
    blocker_text = "\n".join(f"- {item}" for item in blockers)
    patch_text = patch_details or "Patch dry-run failed without output."
    report = f"""# MusicGrabber {release.version} update needs manual work

The automatic updater found stable upstream tag `{release.tag}` but deliberately did not change the package. The update crosses a dependency or patch boundary that must be reviewed with read-only credentials and validated manually.

- Current packaged version: `{metadata['version']}`
- Upstream tag: `{release.tag}`
- Upstream revision: `{release.revision}`
- Upstream source hash: `{source_hash}`
- Upstream commit date: `{release.released_at}`

## Why automation stopped

{blocker_text}

## Upstream dependency inputs

- Python image: `{inputs.python_image}`
- SeleniumBase: `{inputs.selenium_base}`
- Main Python constraints:
{markdown_list(inputs.dependencies)}

## Patch dry-run

```text
{patch_text}
```

## Manual follow-up

1. Follow `docs/UPDATING.md` from dependency review through lock and browser refresh.
2. Refresh `patches/native-package.patch` against `{release.revision}`.
3. Run all documented validation, update this PR with the real package changes, and remove this report before merge.

This report is generated from upstream files as data. The updater did not execute upstream release code.
"""
    BLOCKED_REPORT_PATH.write_text(report)


def git_diff(paths: list[str]) -> str:
    if not paths:
        return ""

    result = subprocess.run(
        ["git", "diff", "--binary", "--", *paths],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    pieces = [result.stdout]
    for relative_path in paths:
        path = ROOT / relative_path
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", relative_path],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode == 0
        if path.exists() and not tracked:
            untracked = subprocess.run(
                ["git", "diff", "--no-index", "--binary", "/dev/null", relative_path],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            if untracked.returncode not in (0, 1):
                raise UpdateError(f"Could not create patch for {relative_path}")
            pieces.append(untracked.stdout)
    return "".join(pieces)


def write_artifacts(
    output_dir: Path,
    status: str,
    release: Release,
    blockers: list[str],
    changed_paths: list[str],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    patch = git_diff(changed_paths)
    (output_dir / "update.patch").write_text(patch)
    status_data = {
        "status": status,
        "tag": release.tag,
        "version": release.version,
        "revision": release.revision,
        "blockers": blockers,
        "changedPaths": changed_paths if patch else [],
    }
    (output_dir / "status.json").write_text(json.dumps(status_data, indent=2) + "\n")

    if status == "blocked":
        body = f"""## Automatic update stopped safely

Stable upstream `{release.tag}` at `{release.revision}` needs manual dependency or patch work. This draft PR contains only a generated report; it does not contain a buildable version update.

{chr(10).join(f'- {item}' for item in blockers)}

See `docs/UPSTREAM_UPDATE_REQUIRED.md` and `docs/UPDATING.md` for the exact follow-up steps. The discovery job had read-only repository permission and did not execute upstream release code.
"""
    else:
        body = f"""## Automatic MusicGrabber update

Updates the bounded source-only fields to stable upstream `{release.tag}` at `{release.revision}`. Upstream dependency constraints are unchanged and `patches/native-package.patch` still applies.

The read-only update job refreshed the source hash, package version, README pin, and uv root-project version; then ran formatting and flake validation. It did not execute upstream release code with write credentials. The write-enabled job only applies this prebuilt patch and opens or updates this PR.
"""
    (output_dir / "pr-body.md").write_text(body)


def check_current(metadata: dict[str, Any]) -> None:
    release = Release(
        tag=str(metadata["tag"]),
        version=str(metadata["version"]),
        revision=str(metadata["revision"]),
        released_at=str(metadata["releasedAt"]),
    )
    source_hash, source_path = prefetch_source(release.revision)
    if source_hash != metadata["sourceHash"]:
        raise UpdateError(
            f"Pinned source hash mismatch: {metadata['sourceHash']} != {source_hash}"
        )
    inputs = parse_docker_inputs((source_path / "Dockerfile").read_text())
    blockers = dependency_blockers(metadata, inputs)
    applies, details = patch_applies(source_path)
    if not applies:
        blockers.append(f"Native package patch no longer applies: {details or 'no details'}")
    constants = (source_path / "core/constants.py").read_text()
    if f'VERSION = "{release.version}"' not in constants:
        blockers.append("Upstream core/constants.py version does not match the pinned tag")
    if blockers:
        raise UpdateError("; ".join(blockers))
    print(
        f"Pinned {release.tag} verified: revision {release.revision}, hash {source_hash}, dependencies and patch match."
    )


def prepare_update(output_dir: Path, allow_blocked_pr: bool) -> int:
    metadata = load_metadata()
    release = latest_stable_release()
    if release.version == metadata["version"]:
        write_artifacts(output_dir, "current", release, [], [])
        print(f"Already at latest stable release {release.tag}.")
        return 0

    source_hash, source_path = prefetch_source(release.revision)
    inputs = parse_docker_inputs((source_path / "Dockerfile").read_text())
    blockers = dependency_blockers(metadata, inputs)
    applies, patch_details = patch_applies(source_path)
    if not applies:
        blockers.append("Native package patch no longer applies")
    constants = (source_path / "core/constants.py").read_text()
    if f'VERSION = "{release.version}"' not in constants:
        blockers.append("Upstream core/constants.py version does not match the tag")

    if blockers:
        write_blocked_report(
            metadata,
            release,
            source_hash,
            inputs,
            blockers,
            patch_details,
        )
        write_artifacts(
            output_dir,
            "blocked",
            release,
            blockers,
            ["docs/UPSTREAM_UPDATE_REQUIRED.md"],
        )
        print("Automatic update blocked:\n- " + "\n- ".join(blockers), file=sys.stderr)
        return 0 if allow_blocked_pr else 2

    update_bounded_files(metadata, release, source_hash)
    changed_paths = [
        "README.md",
        "pyproject.toml",
        "upstream.json",
        "uv.lock",
        "docs/UPSTREAM_UPDATE_REQUIRED.md",
    ]
    write_artifacts(output_dir, "updated", release, [], changed_paths)
    print(f"Prepared bounded update to {release.tag}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("check", help="verify the currently pinned release")
    update_parser = subparsers.add_parser("update", help="prepare the latest stable update")
    update_parser.add_argument("--output-dir", type=Path, required=True)
    update_parser.add_argument("--allow-blocked-pr", action="store_true")
    args = parser.parse_args()

    try:
        if args.command == "check":
            check_current(load_metadata())
            return 0
        return prepare_update(args.output_dir, args.allow_blocked_pr)
    except (OSError, subprocess.SubprocessError, UpdateError, ValueError, KeyError) as error:
        print(f"update failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
