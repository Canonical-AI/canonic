# Desktop end-to-end testing

Canonic has three layers of automated checks, and they prove different things:

| Layer | Command | Proves |
| --- | --- | --- |
| Unit / integration (Vitest) | `npm test` | Vue and store behaviour against a mocked bridge |
| macOS desktop E2E (XCTest) | `tests/e2e/macos/run.sh` | The real `.app` saves through IPC to disk and survives a process restart |
| Linux desktop E2E (WebDriver) | `python -m pytest tests/e2e` on Linux | The same save/restart/disk journey through `tauri-driver` + `WebKitWebDriver` |
| Manual smoke | `node scripts/editor-smoke.mjs` | A human-visible save/reopen journey on any desktop |

The desktop suites are the only automated checks that cross the WebView, Rust
IPC, filesystem and process-restart boundaries at once. Both use a disposable
profile and workspace; they must never run against a personal workspace.

## Platform support and status

| Host | Harness | Status |
| --- | --- | --- |
| macOS (this workstation, macOS 27.2 / Xcode 27.2) | XCTest UI test against an ad-hoc-signed copy of the built `.app` | **Executed and passing.** Save, restart, exact disk bytes and untouched neighbour verified |
| Linux CI (`ubuntu-24.04`) | Python + Selenium + `tauri-driver` + `WebKitWebDriver` + Xvfb | Runs the compiled app; use the PR’s functional report for that revision’s results. |
| macOS via `tauri-driver` | Tauri WebDriver | **Unsupported by design.** `tauri-driver` prints `tauri-driver is not supported on this platform` and exits on darwin |

The Python suite still collects and skips cleanly on macOS with an explicit
reason, which is useful for validating the tests without pretending they ran:

```sh
python -m pytest tests/e2e -v
# SKIPPED ... tauri-driver exits on macOS
```

### What the macOS run actually proved

`tests/e2e/macos/run.sh` was run on this host against
`src-tauri/target/release/bundle/macos/canonic.app` copied to a temp directory,
with a new bundle id and an ad-hoc signature. The XCTest case:

1. launched the real `.app` with `CANONIC_CONFIG_DIR` and `HOME` pointing at a
   temp profile (no setup screen, no API key, no personal data);
2. opened `Review.md` from the rendered file tree;
3. typed `Desktop save verified.` as a new final paragraph with real key events;
4. clicked `Save` and waited for the exact bytes
   `# Editor smoke\n\nOriginal paragraph.\n\nDesktop save verified.\n` on disk;
5. verified `Neighbor.md` remained byte-identical;
6. terminated and relaunched the process, reopened the document, and required
   the paragraph exactly once with no dirty marker;
7. re-compared both files on disk.

The run passed locally (37–53 s depending on window state), and `run.sh`
repeated the byte comparison outside XCTest as an independent check. The
harness does not run a Tauri/Rust build; it uses the already-built app bundle
and only compiles the small XCTest target.

If another app covers the Canonic window, the test retries by zooming and then
by entering full screen. If the editor is still not hittable, it skips with an
explicit "desktop occupancy" message instead of reporting a product failure.
That skip is not a pass; rerun with Canonic in the foreground.

### What the Linux run would prove

`tests/e2e/test_desktop_save_restart.py` performs the same journey through
Tauri's WebDriver intermediary:

1. seeds a temp Git workspace and a profile containing `config.json` +
   `workspaces.json`, so the app auto-opens the workspace without setup;
2. opens `Review.md` from the tree, focuses `.ProseMirror`, moves the caret to
   the end and types the paragraph as key events;
3. clicks `Save`, waits for `Unsaved` to clear, and asserts:
   - `Review.md` equals the expected Markdown byte-for-byte;
   - `Neighbor.md` is byte-identical to its seed;
   - `git rev-list --count HEAD` is unchanged (save is not commit);
4. quits the app via WebDriver teardown, starts a new session against the same
   profile, reopens the document and asserts the paragraph appears once;
5. repeats the byte comparisons after the restart.

`tests/e2e/tauri_webdriver.py` owns the `tauri-driver` process, Selenium session,
isolated environment and UI helpers. `tests/e2e/scenario.py` owns the shared
fixture data (used by both harnesses).

This Linux suite is **not** claimed as a pass; it is wired for CI and can be run
on any Linux host with the dependencies below.

### Everyday writing: bold

`tests/e2e/test_everyday_writing.py::test_replace_bold_undo_redo_save_and_reopen`
drives the real editor through replace text, bold, undo, redo, save and reopen,
then checks the document content again. It is the only automated formatting
evidence, and it covers **bold only**: italic, strikethrough, headings, lists
and blockquotes have no desktop test. `scripts/functional_report.py` therefore
lists the case under both **Edit / undo / redo** and **Formatting**, keeps
Formatting **Partial** even when the case passes, and leaves **Tables** as
**No test**.

## Running the macOS XCTest suite

```sh
brew install xcodegen        # once
# Requires an existing app bundle; the harness never runs `tauri build`.
tests/e2e/macos/run.sh
```

`run.sh` copies the app, assigns a unique bundle id, re-signs ad hoc, registers
it with LaunchServices, seeds `.runtime/`, and runs the test. It kills only its
own copy on exit. `CANONIC_APP` overrides the source bundle;
`CANONIC_E2E_ROOT` overrides `.runtime/`.

### macOS quirks encoded in the test

- File rows are labelled without the extension (`File: Review`).
- The default 800x600 window uses a full-width tree drawer over the editor. The
  test **zooms the window** (double-click the title bar, not full screen) to get
  the docked layout on the same Space. Full screen was avoided because it moves
  the app to another Space where keystrokes can be stolen by a foreground app.
- `typeText()` can mutate the WebView without firing ProseMirror's input
  handlers. Per-key `typeKey()` events do fire them, which is required before
  `Save` enables.
- `Cmd+Down` is bound to "next document"; the test never uses it. It clicks the
  end of the paragraph and presses End instead.
- Another foreground app can steal focus mid-run. The test activates and zooms
  its window before typing, but a full-screen app on the same display can still
  interrupt UI automation. Close or move such apps for a clean local run.

## Running the Linux WebDriver suite

```sh
npm ci
cargo install tauri-driver --locked
npm run tauri build -- --no-bundle
python3 -m venv .venv-e2e
. .venv-e2e/bin/activate
pip install -r tests/e2e/requirements.txt
xvfb-run -a -s "-screen 0 1440x1000x24" python -m pytest tests/e2e -v
```

Requirements: Linux with WebKitGTK 4.1, `tauri-driver`, `webkit2gtk-driver`,
Xvfb, Python 3.12. `CANONIC_BINARY` overrides the default release binary path;
`E2E_ARTIFACTS` redirects failure screenshots/page dumps.

`DesktopApp` passes `CANONIC_CONFIG_DIR`, `HOME` and `XDG_CONFIG_HOME` into the
driver process, which the app inherits. `autoUpdate` is disabled in the seeded
config. The only workspace opened is the generated one; no folder picker or
existing repository is involved.

### Failure modes

- `tauri-driver exited early` — usually missing `WebKitWebDriver`
  (`webkit2gtk-driver`) or a startup crash. Read
  `tests/e2e/artifacts/tauri-driver.log`.
- Timeout waiting for `.file-tree` — the seeded profile did not auto-open the
  workspace. Confirm `workspaces.json` uses the absolute path and
  `config.json` exists.
- No `Save`/`.ProseMirror` after clicking the row — check the failure
  screenshot and page dump in `tests/e2e/artifacts/`.
- Typing does not dirty the buffer — WebKitWebDriver focus race; the helper
  explicitly focuses ProseMirror before `send_keys`.

## CI

`pr-validate.yml` calls `.github/workflows/desktop-e2e.yml` on pull requests to `main` and `dev`. The desktop workflow also supports manual dispatch:

- installs `webkit2gtk-driver`, `xvfb`, GTK/WebKit build deps;
- builds the real release binary (`npm run tauri build -- --no-bundle`);
- runs `xvfb-run -a python -m pytest tests/e2e -v`;
- uploads screenshots, page source and `tauri-driver.log` on failure.

To review a PR, open its **PR Build Validation** Actions run and download **functional-report** under **Artifacts**. Start with document CRUD and writing, then expand individual cases. The **functional-evidence** download contains the underlying results. Desktop runs alongside JS and Rust; the report collects all three. The macOS XCTest suite is
not in CI: GitHub's macOS runners need an interactive Accessibility grant for
UI testing, and there is no guarantee the runner has one. Run it locally.

## Why `--no-bundle` on Linux

WebDriver must launch an executable. `--no-bundle` builds the production binary
without spending time on `.deb`/AppImage packaging; the WebView, IPC and
filesystem code under test are identical. If installer-level coverage is needed
later, add a job that installs the `.deb` and points `CANONIC_BINARY` at the
installed path without changing assertions.
