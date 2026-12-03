# Desktop E2E (real Tauri binary)

These suites drive the compiled Canonic desktop app, not the browser preview and
not the mocked `window.canonic` bridge used by the Vitest suites. A pass means
the WebView UI, the Rust IPC commands, the Markdown serializer and the file on
disk all agreed, including after a full process restart.

Two supported platforms:

- **macOS:** `macos/run.sh` — XCTest against an ad-hoc-signed copy of the built
  `.app`. This is the path that was executed and passed on this workstation.
- **Linux:** `test_desktop_save_restart.py` — Python + Selenium through
  `tauri-driver` and `WebKitWebDriver` under Xvfb. Wired for CI; not executed
  locally here because no Linux runtime/Docker/Xvfb is installed.

Tauri's `tauri-driver` does not support macOS; it exits with
`tauri-driver is not supported on this platform`. Do not present the Linux
harness as macOS coverage.

## What is exercised

1. A disposable Git workspace (`Review.md`, `Neighbor.md`) is seeded on disk.
2. A disposable profile (`CANONIC_CONFIG_DIR`) is written so first-run setup is
   skipped. No API key, no telemetry, no personal workspace is used.
3. The real app is launched: on macOS by XCTest, on Linux by `tauri-driver`
   (which starts `WebKitWebDriver` and the binary).
4. `Review.md` is opened from the rendered tree, the editor is focused, and a
   paragraph is typed with real key events.
5. `Save` is clicked; the test waits for the dirty marker to clear, then
   compares `Review.md` bytes exactly and `Neighbor.md` bytes exactly. The
   Linux suite also verifies that saving did not create a Git commit.
6. The app is terminated and relaunched from the same profile; the document is
   reopened and the UI must show the saved paragraph exactly once.
7. Disk is compared byte-for-byte once more after the restart.

Expected contents match `scripts/editor-smoke.mjs`, so the automated run and the
manual smoke test make the same claim.

## Layout

```
tests/e2e/
  scenario.py              shared workspace/profile seeding
  tauri_webdriver.py       Linux driver process + Selenium helpers
  test_desktop_save_restart.py
  conftest.py
  requirements.txt
  macos/
    run.sh                 copy app, re-sign, seed, xcodegen, xcodebuild
    seed.py
    project.yml
    Tests/CanonicDesktopE2ETests.swift
```

## macOS quick start

```sh
brew install xcodegen
tests/e2e/macos/run.sh
```

The harness requires an already-built
`src-tauri/target/release/bundle/macos/canonic.app`; it never invokes
`tauri build`. See `macos/README.md` for the app-copy, signing and accessibility
details, and `docs/testing-desktop-e2e.md` for why the test zooms the window and
uses per-key events.

## Linux quick start

```sh
npm ci
cargo install tauri-driver --locked
npm run tauri build -- --no-bundle
python3 -m venv .venv-e2e
. .venv-e2e/bin/activate
pip install -r tests/e2e/requirements.txt
xvfb-run -a -s "-screen 0 1440x1000x24" python -m pytest tests/e2e -v
```

Set `CANONIC_BINARY` to another build, or `E2E_ARTIFACTS` to redirect failure
screenshots/page dumps (default `tests/e2e/artifacts/`).

## Isolation and safety

- `CANONIC_CONFIG_DIR` points at a temp directory. The app's own
  `get_config_dir()` honours it, so settings, recents, comments and caches stay
  out of `~/.config/canonic`.
- `HOME` and `XDG_CONFIG_HOME` also point inside the temp tree.
- The macOS runner copies the app, changes its bundle id and re-signs it, so a
  running personal instance is never terminated.
- The only workspace opened is the generated one. No folder picker, no native
  dialog, no existing repository.
- `autoUpdate` is disabled in the seeded config.
- Tests never assert on or read personal data, tokens or recent-workspace
  history from the developer's machine.

## CI

`.github/workflows/desktop-e2e.yml` runs the Linux suite on `ubuntu-latest`,
installs `webkit2gtk-driver` + `xvfb`, builds the release binary with
`--no-bundle`, and uploads failure diagnostics. The macOS XCTest suite is local:
GitHub macOS runners need an interactive Accessibility grant.

## Platform evidence

| Run | Result |
| --- | --- |
| macOS XCTest, real app copy, isolated profile | **PASS** — 37–53 s; exact bytes before/after restart; neighbour untouched |
| macOS `tauri-driver` | Not supported by Tauri (binary exits) |
| Linux WebDriver on this Mac | Not runnable — no Docker/Podman/Lima/Xvfb |
| Linux CI workflow | Defined; not triggered (no push/commit) |

The Linux suite still collects and skips with an explicit reason on macOS.
