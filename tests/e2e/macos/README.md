# macOS XCTest desktop E2E

Drives a disposable, ad-hoc-signed **copy** of the built `canonic.app` through
Apple's UI-testing accessibility stack. This is the supported macOS path;
`tauri-driver` does not run on darwin.

```sh
# Requires an existing app bundle; this harness does not build the desktop app.
brew install xcodegen        # once
chmod +x tests/e2e/macos/run.sh
tests/e2e/macos/run.sh
```

`run.sh` copies the app, changes its bundle id to `ai.canonic.e2e`, re-signs it
ad hoc, seeds a temp Git workspace + profile, then runs the XCTest target. It
never launches the developer's installed app, and it uses `CANONIC_CONFIG_DIR`
plus `HOME` to keep state in `.runtime/`.

The test:

1. opens `Review.md` from the rendered file tree;
2. types `Desktop save verified.` as a new paragraph with real key events;
3. clicks `Save`, waits for `Review.md` bytes to match exactly;
4. verifies `Neighbor.md` is untouched;
5. terminates and relaunches the real process, reopens the document and checks
   the paragraph appears once with no dirty marker;
6. compares both files on disk again.

## Why the workarounds

- **File rows are labelled without `.md`.** The tree's `aria-label` is
  `File: Review`, not `File: Review.md`.
- **The 800x600 window uses a full-width tree drawer** that covers the editor.
  The test zooms the window via the title bar (not full screen) so the tree is
  docked beside a hittable editor on the same Space.
- **`typeText()` does not update ProseMirror's dirty state** in this WebView.
  Per-key `typeKey()` events do, which is required before `Save` enables.
- **Cmd+Down is bound to "next document"** in Canonic, so the test never uses
  it to move the caret. It clicks the end of the paragraph and presses End.

## Requirements and limits

- Accessibility/Automation must already be granted to the Xcode test runner.
  The harness cannot and does not bypass TCC; a fresh machine may need the
  permission approved once in System Settings.
- If another app covers the Canonic window, the test retries with zoom/full
  screen, then skips with a "desktop occupancy" message. Bring Canonic to the
  foreground and rerun; a skip is not a pass.
- The app bundle must exist before the run; building it is deliberately outside
  this script to avoid concurrent native builds on a shared machine.
- This target is exercised locally, not in GitHub Actions. Linux CI covers the
  cross-platform WebDriver path; see `docs/testing-desktop-e2e.md`.
