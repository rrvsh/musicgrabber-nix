# musicgrabber-nix

Standalone Nix package for [the personal MusicGrabber fork](https://github.com/rrvsh/musicgrabber), pinned to v4.8.0 plus [direct URL downloads](https://github.com/rrvsh/musicgrabber/pull/1).

## Run

```console
nix run
```

The web interface listens on `http://127.0.0.1:8080` by default. Do not change `LISTEN_ADDR` to a public interface unless you have configured MusicGrabber authentication and appropriate network controls.

Runtime state defaults to:

- Any platform with `XDG_DATA_HOME` set: `$XDG_DATA_HOME/musicgrabber`
- macOS otherwise: `~/Library/Application Support/MusicGrabber`
- Linux otherwise: `~/.local/share/musicgrabber`
- Music: `~/Music/MusicGrabber`

Override these with `MUSICGRABBER_STATE_DIR`, `DB_PATH`, `COOKIES_FILE`, `MUSIC_DIR`, `LISTEN_ADDR`, or `LISTEN_PORT`.

The wrapper uses a restrictive umask for newly created state, cookies, and downloads. MusicGrabber and Mixxx can still read them when both run as the same user.

## Package boundary

The portable package includes:

- Python 3.12 dependencies locked with uv
- Chromium and Chromium headless shell for Playwright
- SeleniumBase with an exact Chromium and ChromeDriver pair
- the FLAC Verifier on Linux
- Xvfb and Xauth on Linux
- FFmpeg and ffprobe
- Chromaprint's `fpcalc`
- yt-dlp and Deno

SeleniumBase supports Amazon album extraction. The package does not download a browser or driver at runtime. SeleniumBase creates its required patched `uc_driver` under `~/Library/Caches/MusicGrabber` on macOS or `${XDG_CACHE_HOME:-$HOME/.cache}/musicgrabber` on Linux. Override this with `MUSICGRABBER_SELENIUM_CACHE_DIR`.

SeleniumBase UC mode is intentionally headed. Linux runs it inside Xvfb. On macOS, MusicGrabber must run from an interactive graphical login session so Chrome can access WindowServer.

Spotify playlist extraction uses Playwright and is supported. Monochrome uses its plain tracks API and does not require SeleniumBase, an account, or an API key.

The optional SoundCloud DRM helper is not packaged. Sound analysis is also unavailable because upstream downloads non-free model weights on first use; the Nix package keeps its no-runtime-download boundary instead. The application detects both helpers as unavailable and continues with the remaining features.

## Checks

```console
nix flake check
nix build
```

The flake checks the complete package, Python imports, application startup, native-package patch behavior, browser/driver version coordination, and SeleniumBase UC/CDP launch behavior on both Linux architectures. Darwin checks imports and exact browser/driver versions; a full Darwin UC launch requires an interactive WindowServer session and is validated manually.

Outputs and checks support `x86_64-linux`, `aarch64-linux`, and `aarch64-darwin`.

## Smoke tests

Run an isolated startup test:

```console
nix run .#smoke-test
```

Opt into networked Spotify extraction and a real, short QA download:

```console
MUSICGRABBER_SMOKE_NETWORK=1 nix run .#smoke-test
```

The networked test uses MusicGrabber's own three-track Spotify QA playlist and the short `Me at the zoo` YouTube fixture. Temporary state is removed by default. Set `MUSICGRABBER_SMOKE_KEEP=1` to retain it for debugging.

## Packaging design

The flake uses flake-parts, import-tree, and small modules under `nix/`. It has one Nixpkgs input. The Playwright component derivations are overridden with the coordinated Chromium 159 revision 1255 and FFmpeg revision 1013 assets required by the locked Python Playwright 1.65.3 wheel.

SeleniumBase uses current Nixpkgs' separate Chromium 156.0.8078.4 bundle with the exact matching ChromeDriver on every supported architecture. The application does not download either browser or either driver at runtime.

The package version comes from `pyproject.toml`. `upstream.json` records the authoritative tag, commit, source hash, upstream dependency inputs, and coordinated runtime pins. Native-package patches make paths configurable, disable a Docker-specific volume warning, and connect Amazon, shared browser-page, Zarz verification, and Tidal search extraction to the packaged Selenium browser and driver.

See [`docs/UPDATING.md`](docs/UPDATING.md) for the update workflow.

## License

MusicGrabber and this packaging repository use the Unlicense. See [`LICENSE`](LICENSE).
