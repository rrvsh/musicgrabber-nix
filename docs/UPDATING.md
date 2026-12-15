# Updating MusicGrabber

This repository keeps application source, Python packages, browser bundles, native helpers, and Nix inputs on separate pins. Update only the boundaries that changed upstream, and validate them together before opening a pull request.

## Current upstream record

The packaged stable release is:

- tag: `v4.7.1`
- version: `4.7.1`
- release commit: `4c6fdd460ca44d8cdb644ca6715992dab8f0f10c`
- source hash: `sha256-BE+rYqu6KRaVCd+x5xe2hNBr+rvBU25oJcTHwPIYwqI=`
- upstream commit date: `2026-12-05`
- upstream tag page: <https://gitlab.com/g33kphr33k/musicgrabber/-/tags/v4.7.1>

`upstream.json` is the machine-readable copy of this record. The revision is the commit behind the annotated tag, not the tag object's SHA.

### Dependency changes from 4.4.3

Upstream's main Docker dependency constraints changed as follows:

- Python image: `3.12-slim` to `3.15-slim`
- FastAPI: `~=0.128.0` to `~=0.165.0`
- Uvicorn: `~=0.40.0` to `~=0.54.0`
- httpx: `~=0.28.1` to `~=0.29.0`
- Pydantic: `~=2.12.5` to `~=2.14.4`
- Mutagen: `~=1.47.0` to `~=1.48.1`
- Playwright: `~=1.58.0` to `~=1.65.2`
- Apprise: `~=1.9.3` to `>=2.3,<3`
- bcrypt: `~=4.2.0` to `~=4.3.0`
- pycryptodome: `~=3.23.0` to `~=4.6.0`
- SeleniumBase: `>=4.54,<5` to `>=4.59,<5`
- added `PyJWT[crypto]~=2.15.1`
- added `certifi>=2026.11.20`

The Nix lock resolves Playwright 1.65.3, SeleniumBase 4.60.1, Apprise 2.4.0, FastAPI 0.165.2, Uvicorn 0.54.0, pycryptodome 4.6.0, PyJWT 2.15.1, and cryptography 51.0.1. yt-dlp is deliberately pinned to stable tag `2026.12.06` because upstream's main image downloads its latest release instead of naming a version.

The Nix package remains on stable Python 3.12. Upstream source and all locked main dependencies still support it; the available Nixpkgs Python 3.15 was a release candidate when this package was updated. Reconsider this deliberately when stable Python 3.15 is packaged.

### Relevant release changes

The 4.5 through 4.7 series is a large application update. Packaging-relevant changes include:

- OpenID Connect support, adding PyJWT and cryptography.
- Native and Winamp players, offline player support, scrobbling, retagging, naming templates, library health work, and many new static assets and routes.
- Playwright 1.65 with Chromium 159 and FFmpeg revision 1013.
- shared Selenium browser-page extraction in addition to Amazon album extraction.
- FLAC Verifier 4.1.4 as a small standalone Linux binary.
- optional sound analysis whose model weights are downloaded on first use upstream.
- optional protected SoundCloud support with its own Python environment, Bento4, Widevine tooling, and plugin.
- security fixes around authentication, long-form URL handling, settings ownership, symlinks, source credentials, and database failures.

This package includes the FLAC Verifier on Linux. It intentionally leaves sound analysis and the protected SoundCloud helper unavailable: packaging them would add separate runtimes and, for sound analysis, permit a runtime model download. That would break this repository's no-runtime-download package boundary.

## 1. Discover the latest stable release

Use both the upstream tag list and the repository metadata. MusicGrabber uses annotated Git tags rather than GitLab Releases.

```console
git ls-remote --tags --refs https://gitlab.com/g33kphr33k/musicgrabber.git
curl -fsSL 'https://gitlab.com/api/v4/projects/g33kphr33k%2Fmusicgrabber/repository/tags?per_page=100&order_by=updated&sort=desc'
```

Choose the highest `vMAJOR.MINOR.PATCH` tag. Ignore development branches and pre-release suffixes. Record:

- the tag name;
- `commit.id` from the GitLab tag API;
- `commit.committed_date`;
- the top of `CHANGELOG.md` at that tag;
- the tagged `Dockerfile` dependency blocks;
- `core/constants.py`'s `VERSION`.

The `check` command verifies the source hash, Docker dependencies, native patch and version of the release pinned in `upstream.json`. It does not discover new releases or review the changelog. Check those separately before updating.

```console
python3 scripts/update_musicgrabber.py check
```

## 2. Prefetch and inspect source

Prefetch the exact commit behind the tag:

```console
revision=4c6fdd460ca44d8cdb644ca6715992dab8f0f10c
nix store prefetch-file --json --unpack \
  "https://gitlab.com/g33kphr33k/musicgrabber/-/archive/$revision/musicgrabber-$revision.tar.gz"
```

Put the returned SRI hash, revision, tag, date, and version in `upstream.json`. `nix/package.nix` reads the revision and hash from that file.

Review the source diff from the currently packaged revision. Pay particular attention to:

- imports and Python constraints;
- subprocess calls and hard-coded `/opt`, `/data`, or `/music` paths;
- browser and driver setup;
- code that downloads tools, models, plugins, or updates at runtime;
- new executable or licence requirements;
- startup routes used by `nix/smoke-test.nix`.

## 3. Update Python dependencies and uv lock

Copy the main `pip install` constraints and the separate SeleniumBase constraint from the tagged Dockerfile into `pyproject.toml`. Keep additions made by this package explicit, such as the exact yt-dlp version.

Refresh and verify the lock:

```console
nix develop -c uv lock
nix develop -c uv lock --check
```

Read the resolver summary and `git diff -- uv.lock`. Confirm every direct dependency in `pyproject.toml` appears in the root package metadata. Do not accept unrelated interpreter or platform removals.

The project currently uses Python 3.12. Changing the interpreter is a separate decision: check source syntax, wheel availability on all three systems, and native dependency support before changing `requires-python` and `pkgs.python312` together.

## 4. Coordinate Playwright assets

Read `playwright/driver/package/browsers.json` from the exact locked wheel, not only from the minimum constraint. Record the locked wheel version, Chromium revision and browser version, and FFmpeg revision in `upstream.json`.

Update all entries in `playwrightSources` together:

- Chromium for `x86_64-linux`, `aarch64-linux`, and `aarch64-darwin`;
- Chromium headless shell for all three systems;
- Playwright FFmpeg for all three systems;
- the link-farm revision directory names.

Use `nixpkgs.lib.fakeHash` for one source at a time and build the affected derivation to obtain the exact hash. The Nixpkgs Playwright component derivations do not all use the same archive-root handling, so a generic unpack hash can differ from the fixed-output hash Nix expects.

After updating, launch Chromium through the locked Python Playwright package. The `application` flake check does this without network access.

## 5. Coordinate SeleniumBase, Chromium, and ChromeDriver

SeleniumBase uses a separate exact browser/driver pair from current Nixpkgs.

1. Read `pkgs.playwright-driver.browsersJSON.chromium.browserVersion`.
2. Confirm ChromeDriver archives exist for `mac-arm64`, `linux64`, and `linux-arm64` at Chrome for Testing.
3. Update `seleniumVersion` and all three fixed-output hashes together.
4. Keep `SE_OFFLINE=true` and the SeleniumBase download rejection in `nix/checks.nix`.
5. Refresh every browser call site in `patches/native-package.patch`; upstream may add a new standalone Selenium script.
6. Build the Selenium check on both Linux architectures and test UC/CDP from an interactive Apple Silicon login session.

Never let Selenium Manager or `sbase get` run at application runtime.

## 6. Refresh native helpers

For each helper added or changed upstream:

- pin its version and source;
- verify upstream checksums against the downloaded archive;
- install its licence with the binary;
- include only supported platforms;
- expose its path through a native-package environment variable rather than a hard-coded Docker path;
- test that an absent optional helper is reported unavailable rather than downloaded.

The FLAC Verifier release contains static Linux binaries for x86_64 and aarch64. Darwin therefore evaluates and runs MusicGrabber without that optional check.

Sound analysis remains unavailable until its analyser, architecture-specific tract wheel, model licence, and model files can all be packaged reproducibly without a runtime fetch. The protected SoundCloud helper is another separate packaging project and is not part of the main Python environment.

## 7. Refresh the native package patch

Check the patch before editing it:

```console
source_dir=$(nix store prefetch-file --json --unpack \
  "https://gitlab.com/g33kphr33k/musicgrabber/-/archive/$revision/musicgrabber-$revision.tar.gz" \
  | sed -n 's/.*"storePath":"\([^"]*\)".*/\1/p')
patch --dry-run -p1 -d "$source_dir" < patches/native-package.patch
```

When a hunk moves, clone or check out the exact revision in a temporary directory, make only the native-package changes, and regenerate the patch with `git diff --binary`. The current patch:

- makes the cookies path configurable;
- makes FLAC Verifier and sound-analyser paths configurable;
- bypasses the Docker mount heuristic for the native package;
- adds the packaged Selenium browser/driver preparation module;
- routes every Selenium call site, including Amazon, shared browser-page, Zarz verification, and Tidal search extraction, through that module.

Run another clean `patch --dry-run` after regeneration. Do not carry rejected hunks, `.orig` files, or local paths into the repository.

## 8. Nix inputs and lock file

Do not update Nixpkgs merely because MusicGrabber changed. If a runtime or browser pair requires a Nixpkgs update, do it separately and review all changed inputs:

```console
nix flake update nixpkgs
nix flake metadata --no-write-lock-file
```

If no flake input changed, `flake.lock` should remain byte-for-byte unchanged. Always inspect it before commit.

## 9. Validate

Run the strongest checks the available builders support:

```console
python3 -m unittest tests/test_update_musicgrabber.py
python3 scripts/update_musicgrabber.py check
nix fmt -- --ci .
nix develop -c uv lock --check
nix flake metadata --no-write-lock-file
nix flake check --all-systems --no-build
nix flake check
nix build
nix run .#smoke-test
MUSICGRABBER_SMOKE_NETWORK=1 nix run .#smoke-test
nix path-info -Sh ./result
```

Then evaluate each supported package explicitly:

```console
nix eval .#packages.x86_64-linux.musicgrabber.drvPath
nix eval .#packages.aarch64-linux.musicgrabber.drvPath
nix eval .#packages.aarch64-darwin.musicgrabber.drvPath
```

Build each system only where a native or trusted remote builder is available. Record results in three groups:

- **passed**: command executed and succeeded;
- **evaluated only**: Nix evaluated the derivation but no compatible builder was available;
- **unavailable**: required hardware, interactive WindowServer, network fixture, or credentials were not available.

The network smoke test is optional and should never be described as passed unless it actually ran. A full Darwin Selenium UC launch must use an interactive graphical login session; a sandboxed derivation can only verify imports and exact versions.

## 10. Review and open the pull request

Review the complete diff for:

- exact tag, commit, hashes, and version agreement;
- dependency and licence changes;
- runtime downloads or update mechanisms;
- workflow permissions and immutable action pins;
- generated files and local paths;
- supported-system regressions;
- patch scope and maintainability.

Create a feature branch, use a conventional commit, push it, and open a PR against `prime`:

```console
git switch -c update/musicgrabber-<version>
git add .
git commit -m "feat: update MusicGrabber to <version>"
git push -u origin update/musicgrabber-<version>
gh pr create --base prime --head update/musicgrabber-<version>
```

The PR body must name the upstream tag, revision, and source hash; summarize package and release changes; explain updater safety boundaries; list exact passed, evaluated-only, and unavailable validation; and state remaining optional-feature limitations. Do not merge the PR as part of the update task.

## Automatic updater

`.github/workflows/update-musicgrabber.yml` runs weekly and on demand.

The read-only job:

1. discovers the highest stable semantic-version tag through the GitLab API;
2. prefetches the exact commit and source hash with Nix;
3. parses the Docker dependency blocks as data;
4. dry-runs the native patch without executing upstream code;
5. updates only version, revision, source hash, README pin, and uv root-project version when dependencies are unchanged;
6. runs updater tests, formatting, lock verification, flake evaluation, native flake checks, and the offline startup smoke test;
7. uploads a patch artifact.

A separate job has `contents: write` and `pull-requests: write`. It does not run Nix or upstream code. It applies only the reviewed artifact, rejects unexpected paths, force-updates the dedicated `automation/musicgrabber-update` branch, and opens or updates a PR against `prime`.

If the Python image, dependency constraints, or patch changed, automation stops at the safety boundary. It opens or updates a draft PR containing only `docs/UPSTREAM_UPDATE_REQUIRED.md`, with exact source data, dependency differences, patch output, and manual follow-up instructions. Repeat runs replace the same branch and PR, so the process is idempotent and never pushes to `prime`.
