"""Real reference-pane external-edit conflict on the packaged desktop app.

This drives the compiled Tauri binary through ``tauri-driver`` +
``WebKitWebDriver`` (Linux) — no browser preview and no mocked bridge.  The
reference pane is opened through the real Split control, the unsaved edit is
typed as real key events, and the external change is a genuine write to the
file on disk (the app's ``notify`` watcher is what notices it).  Nothing here
fakes a watcher event, so a pass means the UI, the IPC read/write path, the
dirty guard and the bytes on disk all agreed.

Two user choices are covered, each with the exact bytes asserted:

* **Keep my edits** — the pane's 800 ms autosave must stay frozen while the
  conflict is unresolved, and choosing Keep must put the local buffer on disk
  and remove the external version.
* **Reload from disk** — choosing Reload must show the external version and
  leave the file untouched (no local bytes, no rewrite of the disk bytes).

Timing is part of the contract, so it is guarded rather than assumed:
``RefDocPane`` schedules autosave 800 ms after the last edit, and the Rust
watcher adds ~100 ms of debounce plus ~250 ms of frontend coalescing before a
pane re-checks the file.  The test therefore (a) checks *before* touching the
file that the external write can still beat the autosave window, failing with
that reason rather than a confusing timeout, and (b) waits past the autosave
window afterwards to prove the buffer stayed frozen instead of quietly
overwriting the external edit.

``app``, ``workspace``, ``config_dir`` and ``artefact_dir`` are redefined in
this module on purpose: they shadow the fixtures from ``conftest.py`` so each
conflict journey seeds its own two-document workspace and starts its own app
process (session-scoped conflict drafts live inside the WebView, and a fresh
file set keeps the Split control's document choice deterministic).
Production code is not modified by this module.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import WebDriverWait

from tauri_webdriver import TREE_NODE_BY_LABEL, wait_until

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = REPO_ROOT / "src-tauri" / "target" / "release" / "canonic"

# Two documents only, so the Split control's "next document" choice is
# deterministic: the editor holds Main.md and the reference pane gets Pane.md.
MAIN_DOC = "Main.md"
PANE_DOC = "Pane.md"
MAIN_SEED = "# Main\n\nPrimary document stays untouched.\n"
PANE_SEED = "# Pane\n\nOriginal pane text.\n"

# A paragraph typed into the reference pane, and the version that lands on disk
# from outside the app.  Both markers are unique so the tests can prove which
# version survived.
PANE_LOCAL_EDIT = "Local edit kept from the pane."
EXTERNAL_MARKER = "External edit written to disk."

# Milkdown serializes an appended paragraph as "<seed>\n<paragraph>\n"; the
# store's normalizeMarkdown() then only enforces a single trailing newline.
LOCAL_BYTES = (PANE_SEED + "\n" + PANE_LOCAL_EDIT + "\n").encode("utf-8")
EXTERNAL_BYTES = (PANE_SEED + "\n" + EXTERNAL_MARKER + "\n").encode("utf-8")

# RefDocPane.scheduleSave(): setTimeout(flush, 800).  An external write that
# lands after this has already lost the race to the pane's own save.
AUTOSAVE_SECONDS = 0.8
# Well past the autosave window: proves the conflict froze the timer instead of
# writing over the external edit.
CONFLICT_GRACE_SECONDS = 1.5
CONFLICT_TIMEOUT = 20.0

SPLIT_BUTTON = (
    By.XPATH,
    "//div[contains(@class,'editor-topbar')]//button[normalize-space()='Split']",
)
REF_PANE = (By.CSS_SELECTOR, ".ref-pane")
REF_EDITOR = (By.CSS_SELECTOR, ".ref-pane .ref-content .ProseMirror")

# One round trip that reads everything the conflict assertions need, so the
# external write can follow the last keystroke with as little delay as possible.
_REF_STATE_JS = """
return (() => {
  const pane = document.querySelector('.ref-pane');
  if (!pane) return null;
  const label = pane.querySelector('.ref-save-state');
  const switcher = pane.querySelector('.switcher-label');
  const editor = pane.querySelector('.ref-content .ProseMirror');
  const conflict = pane.querySelector('.ref-conflict');
  const active = document.activeElement;
  return {
    label: label ? label.textContent.trim() : null,
    switcher: switcher ? switcher.textContent.trim() : null,
    focused: !!editor && (active === editor || editor.contains(active)),
    conflicted: !!conflict,
    conflictText: conflict ? conflict.textContent.trim() : '',
    buttons: Array.from(pane.querySelectorAll('.ref-conflict-btn')).map((b) =>
      b.textContent.trim(),
    ),
    text: editor ? editor.innerText : '',
  };
})()
"""

# The same caret-to-end dance the save/restart suite uses, scoped to the pane.
# Selection is set through the DOM (reliable across WebKitWebDriver versions);
# the text itself is typed as real key events so ProseMirror's input pipeline,
# dirty tracking and autosave all run for real.
_FOCUS_REF_END_JS = """
return (() => {
  const el = document.querySelector('.ref-pane .ref-content .ProseMirror');
  if (!el) return false;
  el.focus();
  const last = el.lastElementChild || el;
  const selection = window.getSelection();
  const range = document.createRange();
  range.selectNodeContents(last);
  range.collapse(false);
  selection.removeAllRanges();
  selection.addRange(range);
  return true;
})()
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _commit_count(workspace: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(workspace), "rev-list", "--count", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


# ---------------------------------------------------------------------------
# Fixtures (module-local; see the module docstring for why they shadow conftest)
# ---------------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir(parents=True)
    (root / MAIN_DOC).write_text(MAIN_SEED, encoding="utf-8")
    (root / PANE_DOC).write_text(PANE_SEED, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "--", MAIN_DOC, PANE_DOC)
    _git(
        root,
        "-c",
        "user.name=Canonic E2E",
        "-c",
        "user.email=e2e@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-qm",
        "Seed reference-conflict workspace",
    )
    return root


# UI / disk helpers
# ---------------------------------------------------------------------------


def _ref_state(driver) -> dict | None:
    return driver.execute_script(_REF_STATE_JS)


def _pane_state(driver) -> dict:
    """Pane state, or an empty dict when the reference pane is not mounted."""
    return _ref_state(driver) or {}


def _open_reference_pane(app) -> None:
    """Open Main.md, then put Pane.md beside it with the real Split control."""
    driver = app.driver
    app.wait_for_workspace()
    # Both seeded documents must be in the tree/index before Split can pick the
    # reference pane, otherwise its "next document" choice is not deterministic.
    for doc in (MAIN_DOC, PANE_DOC):
        stem = Path(doc).stem
        WebDriverWait(driver, 25).until(
            lambda d, stem=stem: d.find_elements(
                By.XPATH, TREE_NODE_BY_LABEL.format(name=stem)
            )
        )

    app.open_document(MAIN_DOC)
    wait_until(
        lambda: "Primary document stays untouched." in app.editor_text(),
        timeout=20,
        description="Main.md to render in the primary editor",
    )

    split = WebDriverWait(driver, 20).until(lambda d: d.find_element(*SPLIT_BUTTON))
    WebDriverWait(driver, 10).until(lambda _: split.is_enabled())
    split.click()

    WebDriverWait(driver, 20).until(lambda d: d.find_elements(*REF_PANE))
    WebDriverWait(driver, 20).until(lambda d: d.find_elements(*REF_EDITOR))
    wait_until(
        lambda: "Original pane text." in (_ref_state(driver) or {}).get("text", ""),
        timeout=20,
        description="reference pane to render Pane.md",
    )
    wait_until(
        lambda: (_ref_state(driver) or {}).get("label") == "Saved",
        timeout=10,
        description="reference pane to load clean",
    )
    # Split must have added a pane beside the editor, not replaced it.
    assert "Primary document stays untouched." in app.editor_text()


def _type_local_edit(app) -> tuple[float, dict]:
    """Append a paragraph to the reference pane with real key events.

    Returns when the last keystroke was dispatched plus one atomic read of the
    pane state, so the caller can write the external version with as little
    delay as possible.
    """
    driver = app.driver
    pane = driver.find_element(*REF_PANE)

    assert driver.execute_script(_FOCUS_REF_END_JS), "could not focus the reference pane"
    editor = pane.find_element(By.CSS_SELECTOR, ".ref-content .ProseMirror")
    editor.send_keys(Keys.ENTER)
    editor.send_keys(PANE_LOCAL_EDIT)
    typed_at = time.monotonic()

    # ProseMirror renders before Milkdown's debounced Markdown update marks the pane dirty.
    state = WebDriverWait(driver, 5, poll_frequency=0.025).until(
        lambda d: (s if (s := _ref_state(d)) and s["label"] == "Edited" else False)
    )
    # Guard the two preconditions the conflict flow depends on: the keystrokes
    # must have registered as a real edit, and the pane must hold focus (that is
    # what RefDocPane requires before it marks itself dirty).
    assert state["label"] == "Edited", state
    assert state["focused"], state
    assert PANE_LOCAL_EDIT in state["text"], state
    return typed_at, state


def _write_external(pane_file: Path) -> float:
    """Genuine in-place write with fsync, like another editor saving.

    The app has to notice this through its filesystem watcher; nothing tells it
    from inside the test.
    """
    with pane_file.open("wb") as handle:
        handle.write(EXTERNAL_BYTES)
        handle.flush()
        os.fsync(handle.fileno())
    return time.monotonic()


def _guard_autosave_window(typed_at: float) -> None:
    """Refuse to run the journey if the external write cannot beat autosave.

    ``RefDocPane`` flushes 800 ms after the last keystroke.  The external write
    must land inside that window or the pane saves first and there is no
    conflict to exercise.  The budget is checked *before* mutating the file so a
    machine too slow to hold the window reports that plainly instead of leaving
    a half-run journey behind.
    """
    elapsed = time.monotonic() - typed_at
    if elapsed >= AUTOSAVE_SECONDS * 0.75:
        pytest.fail(
            "the external write could not be issued inside the reference pane's "
            f"{AUTOSAVE_SECONDS * 1000:.0f}ms autosave window "
            f"(one WebDriver round trip took {elapsed * 1000:.0f}ms). "
            "This host is too slow to exercise the conflict deterministically."
        )


def _wait_for_conflict(driver, pane_file: Path) -> dict:
    def _conflicted():
        state = _ref_state(driver)
        return state if state and state["conflicted"] else False

    state = wait_until(
        _conflicted,
        timeout=CONFLICT_TIMEOUT,
        description=(
            "reference pane conflict banner after a real external write "
            "(a timeout here means the 800ms autosave beat the watcher)"
        ),
    )
    assert state["label"] == "Conflict", state
    assert "changed on disk" in state["conflictText"], state
    assert state["buttons"] == ["Keep my edits", "Reload from disk"], state

    # The user's buffer is still shown, while the external version is what is
    # actually on disk: both versions are accounted for, byte for byte.
    assert PANE_LOCAL_EDIT in state["text"], state
    assert EXTERNAL_MARKER not in state["text"], state
    assert pane_file.read_bytes() == EXTERNAL_BYTES, (
        "the pane autosaved over the external write before the conflict was raised"
    )
    return state


def _hold_past_autosave(driver, pane_file: Path) -> dict:
    """Sit through more than one autosave window with the conflict unresolved."""
    time.sleep(CONFLICT_GRACE_SECONDS)
    state = _ref_state(driver)
    assert state is not None and state["conflicted"], state
    assert state["label"] == "Conflict", state
    assert pane_file.read_bytes() == EXTERNAL_BYTES, (
        "autosave wrote the local buffer over the external edit while the "
        "conflict was still unresolved"
    )
    return state


def _click_conflict_choice(driver, label: str) -> None:
    locator = (
        By.XPATH,
        "//div[contains(concat(' ', normalize-space(@class), ' '), "
        "' ref-conflict ')]//button"
        f"[normalize-space()='{label}']",
    )
    button = WebDriverWait(driver, 15).until(
        expected_conditions.element_to_be_clickable(locator)
    )
    button.click()


def _wait_for_resolution(driver) -> dict:
    wait_until(
        lambda: not (_ref_state(driver) or {}).get("conflicted", True),
        timeout=20,
        description="reference pane conflict banner to clear",
    )
    return wait_until(
        lambda: (_ref_state(driver) or {}).get("label") == "Saved",
        timeout=20,
        description="reference pane to report the buffer as saved",
    )


# ---------------------------------------------------------------------------
# Journeys
# ---------------------------------------------------------------------------


def test_keep_my_edits_overwrites_the_external_version(app, workspace):
    """Keep my edits: the frozen buffer wins and lands on disk exactly."""
    pane_file = workspace / PANE_DOC
    main_file = workspace / MAIN_DOC
    assert pane_file.read_bytes() == PANE_SEED.encode("utf-8")
    assert main_file.read_bytes() == MAIN_SEED.encode("utf-8")
    commits_before = _commit_count(workspace)

    _open_reference_pane(app)
    assert _pane_state(app.driver)["switcher"] == "Pane"

    typed_at, _ = _type_local_edit(app)
    _guard_autosave_window(typed_at)
    _write_external(pane_file)
    _wait_for_conflict(app.driver, pane_file)
    _hold_past_autosave(app.driver, pane_file)

    _click_conflict_choice(app.driver, "Keep my edits")
    resolved = _wait_for_resolution(app.driver)
    assert "Conflict" not in resolved["label"], resolved
    assert resolved["buttons"] == [], resolved

    wait_until(
        lambda: pane_file.read_bytes() == LOCAL_BYTES,
        timeout=20,
        description="the kept local buffer to reach disk",
    )
    assert pane_file.read_bytes() == LOCAL_BYTES
    assert EXTERNAL_MARKER.encode("utf-8") not in pane_file.read_bytes()

    after = _pane_state(app.driver)
    assert PANE_LOCAL_EDIT in after["text"], after
    assert EXTERNAL_MARKER not in after["text"], after

    # The neighbouring document is never part of this journey, and resolving a
    # conflict is a save, not a Git checkpoint.
    assert main_file.read_bytes() == MAIN_SEED.encode("utf-8")
    assert _commit_count(workspace) == commits_before


def test_reload_from_disk_keeps_the_external_version(app, workspace):
    """Reload from disk: the external version wins and is not rewritten."""
    pane_file = workspace / PANE_DOC
    main_file = workspace / MAIN_DOC
    assert pane_file.read_bytes() == PANE_SEED.encode("utf-8")
    commits_before = _commit_count(workspace)

    _open_reference_pane(app)
    assert _pane_state(app.driver)["switcher"] == "Pane"

    typed_at, _ = _type_local_edit(app)
    _guard_autosave_window(typed_at)
    _write_external(pane_file)
    _wait_for_conflict(app.driver, pane_file)
    _hold_past_autosave(app.driver, pane_file)

    # Reload must discard the local buffer without touching the file: capture
    # the disk metadata of the external write and require it to survive.
    external_stat = pane_file.stat()
    _click_conflict_choice(app.driver, "Reload from disk")
    resolved = _wait_for_resolution(app.driver)
    assert resolved["buttons"] == [], resolved

    wait_until(
        lambda: EXTERNAL_MARKER in _pane_state(app.driver).get("text", ""),
        timeout=20,
        description="reference pane to show the version loaded from disk",
    )
    after = _pane_state(app.driver)
    assert PANE_LOCAL_EDIT not in after["text"], after

    # Give any stray delayed write the chance to appear, then compare bytes.
    time.sleep(CONFLICT_GRACE_SECONDS)
    assert pane_file.read_bytes() == EXTERNAL_BYTES
    assert PANE_LOCAL_EDIT.encode("utf-8") not in pane_file.read_bytes()
    current_stat = pane_file.stat()
    assert current_stat.st_mtime_ns == external_stat.st_mtime_ns, (
        "reload-from-disk rewrote the file instead of only reading it"
    )
    assert current_stat.st_size == external_stat.st_size

    assert _pane_state(app.driver)["label"] == "Saved"
    assert main_file.read_bytes() == MAIN_SEED.encode("utf-8")
    assert _commit_count(workspace) == commits_before