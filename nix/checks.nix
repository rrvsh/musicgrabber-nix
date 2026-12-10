{ projectRoot, ... }:
{
  perSystem =
    {
      pkgs,
      self',
      ...
    }:
    let
      musicgrabber = self'.packages.musicgrabber;
    in
    {
      checks = {
        package = musicgrabber;

        updater =
          pkgs.runCommand "musicgrabber-updater-check"
            {
              nativeBuildInputs = [ pkgs.python3 ];
            }
            ''
              cd ${projectRoot}
              python -m unittest tests/test_update_musicgrabber.py
              touch "$out"
            '';

        application =
          pkgs.runCommand "musicgrabber-application-check"
            {
              nativeBuildInputs = [ musicgrabber.pythonEnv ];
            }
            ''
              export HOME="$TMPDIR/home"
              export DB_PATH="$TMPDIR/state/music_grabber.db"
              export COOKIES_FILE="$TMPDIR/state/cookies.txt"
              export MUSIC_DIR="$TMPDIR/music"
              export MUSICGRABBER_NATIVE_PACKAGE=true
              export PLAYWRIGHT_BROWSERS_PATH="${musicgrabber.browsers}"
              ${pkgs.lib.optionalString pkgs.stdenv.hostPlatform.isLinux ''
                export MUSICGRABBER_LOSSLESS_CHECK_BINARY="${musicgrabber.losslessVerifier}/bin/flac-verifier-rs"
                "$MUSICGRABBER_LOSSLESS_CHECK_BINARY" --version
              ''}
              mkdir -p "$HOME" "$MUSIC_DIR" "$(dirname "$DB_PATH")"
              cd ${musicgrabber.application}/share/musicgrabber
              ${musicgrabber.pythonEnv}/bin/python - <<'PY'
              import apprise
              import bcrypt
              import cryptography
              import Crypto
              import fastapi
              import httpx
              import jwt
              import mutagen
              import playwright
              import pydantic
              import selenium
              import seleniumbase
              import uvicorn
              import app
              import platforms.amazonalbum
              import platforms.browserpage
              from core.constants import COOKIES_FILE, VERSION
              from library import sound_analysis
              from platforms.selenium_runtime import browser_options
              from playwright.sync_api import sync_playwright
              from routes.basic import _is_volume_mounted

              assert VERSION == "${musicgrabber.version}"
              assert str(COOKIES_FILE).endswith("state/cookies.txt")
              assert _is_volume_mounted() is True
              assert sound_analysis.available() is False

              with sync_playwright() as playwright_runtime:
                  browser = playwright_runtime.chromium.launch(headless=True)
                  page = browser.new_page()
                  page.set_content("<title>MusicGrabber Nix probe</title>")
                  assert page.title() == "MusicGrabber Nix probe"
                  browser.close()
              PY
              touch "$out"
            '';

        selenium =
          if pkgs.stdenv.hostPlatform.isLinux then
            pkgs.runCommand "musicgrabber-selenium-check"
              {
                nativeBuildInputs = [
                  musicgrabber.pythonEnv
                  pkgs.xauth
                  pkgs.xvfb
                ];
              }
              ''
                export HOME="$TMPDIR/home"
                export MUSICGRABBER_SELENIUM_BROWSER="${musicgrabber.seleniumBrowserBinary}"
                export MUSICGRABBER_SELENIUM_DRIVER_SOURCE="${musicgrabber.seleniumDriver}/bin/chromedriver"
                export MUSICGRABBER_SELENIUM_DRIVER_DIR="$TMPDIR/driver"
                export MUSICGRABBER_SELENIUM_VERSION="${musicgrabber.seleniumVersion}"
                export SE_OFFLINE=true
                export SELENIUM_CHECK_MARKER="$TMPDIR/selenium-check-passed"

                mkdir -p "$HOME"
                cd ${musicgrabber.application}/share/musicgrabber

                ${musicgrabber.pythonEnv}/bin/python - <<'PY'
                import os
                from pathlib import Path

                from seleniumbase.console_scripts import sb_install

                def reject_download(*args, **kwargs):
                    raise RuntimeError(
                        f"Runtime Selenium download attempted: {args} {kwargs}"
                    )

                sb_install.main = reject_download

                from seleniumbase import SB
                from platforms.selenium_runtime import browser_options

                marker = Path(os.environ["SELENIUM_CHECK_MARKER"])
                with SB(**browser_options()) as browser:
                    browser.activate_cdp_mode(
                        "data:text/html,"
                        "<title>Selenium Nix probe</title>"
                        '<h1 id="ok">working</h1>'
                    )
                    assert browser.cdp.evaluate("document.title") == "Selenium Nix probe"
                    assert (
                        browser.cdp.evaluate(
                            "document.querySelector('#ok').textContent"
                        )
                        == "working"
                    )
                    marker.write_text("passed\n")
                PY

                test -f "$SELENIUM_CHECK_MARKER"
                touch "$out"
              ''
          else
            pkgs.runCommand "musicgrabber-selenium-check"
              {
                nativeBuildInputs = [ musicgrabber.pythonEnv ];
              }
              ''
                export HOME="$TMPDIR/home"
                mkdir -p "$HOME"

                browser_version="$("${musicgrabber.seleniumBrowserBinary}" --version)"
                driver_version="$(${musicgrabber.seleniumDriver}/bin/chromedriver --version)"

                case "$browser_version" in
                  *"${musicgrabber.seleniumVersion}"*) ;;
                  *)
                    printf 'Unexpected browser version: %s\n' "$browser_version" >&2
                    exit 1
                    ;;
                esac

                case "$driver_version" in
                  *"${musicgrabber.seleniumVersion}"*) ;;
                  *)
                    printf 'Unexpected driver version: %s\n' "$driver_version" >&2
                    exit 1
                    ;;
                esac

                ${musicgrabber.pythonEnv}/bin/python - <<'PY'
                import selenium
                import seleniumbase
                PY

                touch "$out"
              '';
      };
    };
}
