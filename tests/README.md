# Testing Canonic

Run from the repository root. For a fresh checkout use `npm ci`; reuse `node_modules` while iterating. The Vue and Pinia suites run without launching Tauri or opening your personal workspace.

```sh
npm run test:local -- tests/integration/workspace-picker.test.js  # one user journey
npm run test:local:watch -- tests/integration/workspace-picker.test.js
npm run test:unit         # utility and component tests, one file at a time
npm run test:integration  # integration tests, one file at a time
npm run test:local        # full JavaScript suite, one file at a time
```

Use the targeted command during development and the full serial suite before handoff. No coverage output, native compiler or second checkout is needed for this loop. Use `npm run test:coverage` separately when investigating JS coverage; it does not measure the native backend.

For a feature-by-feature summary of what was tested in the running app, what was tested only in components, and what remains unverified, see the [functional coverage report](../docs/functional-test-results.md).

## What a passing test proves

- `integration/workspace-picker.test.js` mounts the real Vue picker. The store and navigation are substituted so a failed create can be retried deterministically. It does not create a real workspace.
- `integration/documents.test.js`, `setup.test.js`, `editor-tabs.test.js` and `backup.test.js` exercise distinct parts of the document lifecycle. Check each test's bridge setup before interpreting a pass as filesystem or Git evidence.
- For UI regressions, drive the rendered control and assert the visible result, recovery action, and resulting state. For async persistence, control completion order and exercise failure, not just a successful write.
- PR validation uses a locked npm install and runs JS on CI. Native validation requires the tracked `src-tauri` project. Do not restore a missing native tree over local work merely to run tests.

## Disposable desktop smoke test (macOS/Linux)

From the repo root run `node scripts/editor-smoke.mjs init`. Open the **printed workspace** in the desktop build under test, not a personal workspace. Open `Review.md`, add a separate final paragraph reading exactly `Desktop save verified.`, save, switch to `Neighbor.md`, quit, and reopen. Check both documents in the UI, then run `node scripts/editor-smoke.mjs verify '<printed workspace>'`. The verifier compares both files byte-for-byte without writing anything. Record the build identity and whether the UI matched after restart. Running the verifier alone proves only file contents, not how they got there.

## Automated desktop E2E (Linux)

`tests/e2e/` drives the compiled Tauri binary. On Linux it uses `tauri-driver` + `WebKitWebDriver` under Xvfb; on macOS `tests/e2e/macos/run.sh` runs an XCTest case against a disposable copy of the built `.app`. `tauri-driver` itself does not support macOS. See `docs/testing-desktop-e2e.md` for the platform matrix, isolation rules and CI job.

```sh
tests/e2e/macos/run.sh                      # macOS, app already built
xvfb-run -a python -m pytest tests/e2e -v   # Linux, binary already built
```

## Remaining release checks

1. **Repeat the slow-save checks on desktop:** `integration/documents.test.js` now holds a bridge write open while editing the same or a different tab, then verifies the newer draft survives switching away and back. This covers store behavior, not recovery after a process restart.
2. **Repeat first-run retry on desktop:** `integration/setup-screen.test.js` verifies that rejected and unsuccessful writes show an alert and permit retry with the same profile. Confirm that an actual permission failure in a disposable profile is recoverable too.
3. **Native persistence gate:** in a disposable workspace on a complete checkout, create a document, save and reopen it after restarting, create a Git checkpoint, and recover a deleted document. Compare real files and Git history; a mocked bridge cannot establish these outcomes. Use disposable data for permission-denied and write-failure checks.
