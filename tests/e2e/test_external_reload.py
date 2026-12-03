"""Real-desktop regression: reload acts on the file the notice names.

The external-change toast outlives tab switches (``store.externalChangeNotice``
keeps a ``file`` path, and ``reloadCurrentFromDisk`` refuses to touch any file
other than that path).  The bug this guards against: acting on a stale notice
after the user moved to another document reloads *the active tab* with the
changed document's bytes, silently replacing a second dirty buffer.

The journey below is the exact interleaving that used to corrupt data:

1. type in ``Alpha.md`` (dirty A),
2. rewrite ``Alpha.md`` on disk with a real Python file write (notice for A),
3. switch to ``Beta.md`` and type there (dirty B),
4. act on A's notice while B is active — B's buffer and B's bytes must survive,
5. reload A from disk — only A's buffer changes, A's bytes are never written,
6. compare exact bytes for both files.

Driven through the compiled Tauri app (WebDriver), not a mocked bridge and not
the browser preview.
"""

from __future__ import annotations

from pathlib import Path

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from tauri_webdriver import wait_until

# Stable anchors from src/components/layout/ExternalChangeToast.vue.
TOAST = (By.CSS_SELECTOR, ".ext-change-toast")
TOAST_RELOAD = (By.CSS_SELECTOR, ".ext-change-toast .reload")
TOAST_OPEN = (By.CSS_SELECTOR, ".ext-change-toast .open")
UNSAVED_LABEL = (By.CSS_SELECTOR, ".editor-topbar .unsaved-label")

ALPHA = "Alpha.md"
BETA = "Beta.md"

ALPHA_SEED = "# Alpha\n\nAlpha original paragraph.\n"
BETA_SEED = "# Beta\n\nBeta original paragraph.\n"

ALPHA_TYPED = "Alpha unsaved edit typed in the app."
BETA_TYPED = "Beta unsaved edit must survive the reload."
ALPHA_DISK_BODY = "Alpha rewritten on disk by an external editor."
ALPHA_DISK = f"# Alpha\n\n{ALPHA_DISK_BODY}\n"
# Saving is a serializer round trip; the typed paragraph follows a blank line
# and the file keeps a single trailing newline (see store.normalizeMarkdown).
BETA_SAVED = BETA_SEED + "\n" + BETA_TYPED + "\n"


# -- small local helpers (no edits to the shared harness) -------------------
def _editor_text(app) -> str:
    """Editor text, tolerating the remount window after a revision bump."""
    try:
        return app.editor_text()
    except Exception:
        return ""


def _toast(app):
    elements = app.driver.find_elements(*TOAST)
    return elements[0] if elements else None


def _wait_notice(app, file_name: str, timeout: float = 20.0):
    def check():
        element = _toast(app)
        if element is None:
            return False
        return element if file_name in element.text else False

    return wait_until(
        check,
        timeout=timeout,
        description=f"external-change notice naming {file_name}",
    )


def _wait_toast_gone(app, timeout: float = 10.0) -> None:
    wait_until(
        lambda: _toast(app) is None,
        timeout=timeout,
        description="external-change notice to clear",
    )


def _wait_notice_action(app, file_name: str, selector, timeout: float = 5.0):
    """Wait until the notice names ``file_name`` *and* renders ``selector``.

    The toast re-renders when the active doc changes (``v-if``/``v-else`` swap
    the button), so every poll re-finds the element instead of holding a ref.
    """

    def check():
        element = _toast(app)
        if element is None or file_name not in element.text:
            return False
        return element if element.find_elements(*selector) else False

    return wait_until(
        check,
        timeout=timeout,
        description=f"notice for {file_name} showing {selector[1]}",
    )


def _wait_notice_without(app, file_name: str, selector, timeout: float = 5.0):
    """Inverse of :func:`_wait_notice_action`: the action must be absent."""

    def check():
        element = _toast(app)
        if element is None or file_name not in element.text:
            return False
        return element if not element.find_elements(*selector) else False

    return wait_until(
        check,
        timeout=timeout,
        description=f"notice for {file_name} not showing {selector[1]}",
    )


def _seed_documents(workspace: Path) -> tuple[Path, Path]:
    """Real file writes: the regression is about bytes on disk, not mocks."""
    alpha = workspace / ALPHA
    beta = workspace / BETA
    alpha.write_bytes(ALPHA_SEED.encode("utf-8"))
    beta.write_bytes(BETA_SEED.encode("utf-8"))
    return alpha, beta


def test_notice_reload_targets_its_own_file_and_preserves_the_other(
    app, workspace
):
    alpha_file, beta_file = _seed_documents(workspace)

    app.wait_for_workspace()

    # 1. Dirty A: open Alpha and type with real key events.
    app.open_document(ALPHA)
    wait_until(
        lambda: "Alpha original paragraph." in _editor_text(app),
        description="Alpha's seed content to render",
    )
    app.append_paragraph(ALPHA_TYPED)
    app.wait_unsaved()
    wait_until(
        lambda: ALPHA_TYPED in _editor_text(app),
        description="typed paragraph to land in Alpha's editor",
    )

    # 2. External change to A while A is dirty: real bytes written by Python.
    alpha_file.write_bytes(ALPHA_DISK.encode("utf-8"))
    _wait_notice(app, "Alpha")
    _wait_notice_action(app, "Alpha", TOAST_RELOAD)
    # The dirty buffer is preserved — nothing was reloaded behind the user.
    assert ALPHA_TYPED in _editor_text(app)
    assert ALPHA_DISK_BODY not in _editor_text(app)

    # 3. Dirty B: switch to Beta and type there.
    app.open_document(BETA)
    wait_until(
        lambda: "Beta original paragraph." in _editor_text(app),
        description="Beta's seed content to render",
    )
    app.append_paragraph(BETA_TYPED)
    app.wait_unsaved()
    beta_text = _editor_text(app)
    assert BETA_TYPED in beta_text
    # B shows B's content; A's disk bytes never bled into the active tab.
    assert ALPHA_DISK_BODY not in beta_text
    assert ALPHA_TYPED not in beta_text

    # 4. Act on A's notice while B is active.  The toast must offer "Open"
    #    (not "Reload from disk"), and opening A must keep both dirty buffers.
    _wait_notice_without(app, "Alpha", TOAST_RELOAD)
    _wait_notice(app, "Alpha")
    WebDriverWait(app.driver, 10).until(
        lambda d: d.find_element(*TOAST_OPEN)
    ).click()

    wait_until(
        lambda: ALPHA_TYPED in _editor_text(app),
        timeout=20,
        description="Alpha's unsaved buffer to be restored after opening it",
    )
    # Opening A did not silently load A's new disk content over the buffer.
    assert ALPHA_DISK_BODY not in _editor_text(app)
    # B was never written by any of this.
    assert beta_file.read_bytes() == BETA_SEED.encode("utf-8")

    # 5. Now that A is active, the notice offers the disk reload.  Take it.
    reload_button = WebDriverWait(app.driver, 5).until(
        lambda d: d.find_element(*TOAST_RELOAD)
    )
    reload_button.click()

    wait_until(
        lambda: ALPHA_DISK_BODY in _editor_text(app),
        timeout=20,
        description="Alpha's editor to show the on-disk content",
    )
    wait_until(
        lambda: ALPHA_TYPED not in _editor_text(app),
        timeout=10,
        description="Alpha's discarded buffer to leave the editor",
    )
    _wait_toast_gone(app)

    # Reload discards A's buffer and is clean: the Save control must be dark.
    assert not app.save_button().is_enabled()
    assert app.driver.find_elements(*UNSAVED_LABEL) == []

    # Reload reads disk and never writes it: bytes are exactly what Python put
    # there, and B's file is still untouched.
    assert alpha_file.read_bytes() == ALPHA_DISK.encode("utf-8")
    assert beta_file.read_bytes() == BETA_SEED.encode("utf-8")

    # 6. B's buffer survived the whole episode: switching back restores it,
    #    dirty, and saving round-trips those exact bytes to disk.
    app.open_document(BETA)
    wait_until(
        lambda: BETA_TYPED in _editor_text(app),
        timeout=20,
        description="Beta's preserved buffer to be restored",
    )
    restored = _editor_text(app)
    assert "Beta original paragraph." in restored
    assert restored.count(BETA_TYPED) == 1
    wait_until(
        lambda: bool(app.driver.find_elements(*UNSAVED_LABEL)),
        description="Beta's unsaved marker after restoring its buffer",
    )
    assert app.save_button().is_enabled()

    app.save_button().click()
    app.wait_saved()
    wait_until(
        lambda: beta_file.read_bytes() == BETA_SAVED.encode("utf-8"),
        timeout=20,
        description="Beta.md to contain the preserved paragraph exactly",
    )

    # Final byte check: B holds its own edit, A holds the external rewrite.
    assert beta_file.read_bytes() == BETA_SAVED.encode("utf-8")
    assert alpha_file.read_bytes() == ALPHA_DISK.encode("utf-8")
