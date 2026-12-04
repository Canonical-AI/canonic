"""Real-desktop document lifecycle: create, write, save, cancel, trash, restore.

This is the highest-value CRUD journey the functional report calls out: click
**New document**, name it, write and save body text, attempt a delete and cancel
the confirmation, delete for real, restore from the sidebar Trash, then restart
the process and reopen the document.  Every write goes through the real UI
(modal + ProseMirror key events + Save button); nothing calls the store or the
IPC bridge directly and nothing is mocked.

Two details come straight from the app source:

* ``Editor.confirmDelete`` (``src/components/editor/Editor.vue``) calls
  ``window.confirm``.  ``tauri-plugin-dialog`` 2.7.1 injects ``init-iife.js``,
  which replaces it with an async call to the unregistered
  ``plugin:dialog|confirm`` command, so the test accepts either a real
  WebDriver alert or the in-app ``ConfirmModal`` and fails with a precise
  message if Delete proceeds with no prompt at all.
* ``files_new`` (``src-tauri/src/commands.rs``) writes exactly ``# <title>\\n``
  and the serializer round trip adds a blank line before the typed paragraph,
  so the expected bytes are asserted exactly at each step.

The neighbouring ``Neighbor.md`` is compared byte-for-byte throughout, and the
Git checkpoint count must not move (saving is not committing).
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from selenium.common.exceptions import (
    NoAlertPresentException,
    UnexpectedAlertPresentException,
)
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from scenario import NEIGHBOR_SEED
from tauri_webdriver import TREE_NODE_BY_LABEL, wait_until

DOC = "Lifecycle"
DOC_FILE = f"{DOC}.md"
BODY = "Desktop lifecycle verified."

NEW_DOC_BYTES = f"# {DOC}\n".encode("utf-8")
SAVED_BYTES = f"# {DOC}\n\n{BODY}\n".encode("utf-8")
NEIGHBOR_BYTES = NEIGHBOR_SEED.encode("utf-8")

# Stable anchors from src/components; one edit here if markup moves.
NEW_DOC_BUTTON = (
    By.XPATH,
    "//div[contains(@class,'tree-header')]//button[@title='New document (Ctrl+=)']",
)
NEW_DOC_MODAL = (
    By.XPATH,
    "//div[contains(@class,'modal-backdrop')]//h3[normalize-space()='New document']",
)
DOC_NAME_INPUT = (By.CSS_SELECTOR, ".modal-backdrop input[placeholder='Document name']")
CREATE_BUTTON = (
    By.XPATH,
    "//div[contains(@class,'modal-backdrop')]//button[normalize-space()='Create']",
)
DOC_TITLE = (By.CSS_SELECTOR, ".editor-topbar .doc-title")
ACTION_MENU = (By.CSS_SELECTOR, ".editor-topbar button[title='Document actions']")
DELETE_ITEM = (By.CSS_SELECTOR, ".editor-topbar .action-popover .popover-item--danger")
EMPTY_STATE = (By.CSS_SELECTOR, ".editor-area .empty-state")
CONFIRM_DIALOG = (
    By.CSS_SELECTOR,
    ".modal-backdrop [role='dialog'][aria-modal='true']",
)
TRASH_BIN = (By.CSS_SELECTOR, ".trash-bin")
TRASH_HEADER = (By.CSS_SELECTOR, ".trash-bin .trash-header")
TRASH_ITEM = (By.CSS_SELECTOR, ".trash-bin .trash-item")
TRASH_COUNT = (By.CSS_SELECTOR, ".trash-bin .trash-count")
RESTORE_BUTTON = (By.CSS_SELECTOR, ".trash-bin .trash-item button[title='Restore']")


def _commit_count(workspace: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(workspace), "rev-list", "--count", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _tree_node(name: str) -> tuple[str, str]:
    return By.XPATH, TREE_NODE_BY_LABEL.format(name=name)


def _title(driver) -> str:
    elements = driver.find_elements(*DOC_TITLE)
    return elements[0].text.strip() if elements else ""


def _editor_text(app) -> str:
    """Editor text, tolerating the remount window while the document loads."""
    try:
        return app.editor_text()
    except Exception:
        return ""


def _hover(driver, element) -> None:
    """Reveal hover-only controls; fall back to the DOM event on old drivers."""
    try:
        ActionChains(driver).move_to_element(element).perform()
    except Exception:
        driver.execute_script(
            "arguments[0].dispatchEvent(new MouseEvent('mouseenter', {bubbles: true}))",
            element,
        )


def _delete_and_resolve(app, document: Path, *, accept: bool) -> str:
    """Open the document action menu, click Delete, and answer the prompt.

    ``Editor.confirmDelete`` currently calls ``window.confirm``.  That is a
    native WebDriver alert only while the webview's own confirm is intact;
    ``tauri-plugin-dialog`` 2.7.1 replaces it with an async call to the removed
    ``plugin:dialog|confirm`` command, so the test also accepts the in-app
    ``ConfirmModal`` and fails immediately if the document disappears with no
    prompt at all.

    Returns the prompt text so the caller can assert it names this document.
    """
    driver = app.driver
    driver.find_element(*ACTION_MENU).click()
    WebDriverWait(driver, 10).until(lambda d: d.find_elements(*DELETE_ITEM))
    delete_item = driver.find_element(*DELETE_ITEM)
    # A blocking dialog can stall the click response; schedule the real click
    # on the event loop and resolve the prompt from this thread instead.
    try:
        driver.execute_script("setTimeout(() => arguments[0].click(), 50)", delete_item)
    except UnexpectedAlertPresentException:
        pass

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            alert = driver.switch_to.alert
        except NoAlertPresentException:
            alert = None
        if alert is not None:
            prompt = alert.text
            if accept:
                alert.accept()
            else:
                alert.dismiss()
            return prompt

        dialogs = driver.find_elements(*CONFIRM_DIALOG)
        if dialogs:
            dialog = dialogs[0]
            prompt = dialog.text
            selector = (
                ".modal-actions .btn-primary"
                if accept
                else ".modal-actions .btn-ghost"
            )
            dialog.find_element(By.CSS_SELECTOR, selector).click()
            return prompt

        if not document.exists():
            pytest.fail(
                "Delete removed the document with no confirmation prompt. "
                "tauri-plugin-dialog 2.7.1's init-iife.js replaces window.confirm "
                "with an async plugin:dialog|confirm call that is not registered, "
                "so the returned Promise is truthy and Editor.confirmDelete "
                "proceeds without asking."
            )
        time.sleep(0.1)

    pytest.fail(
        "Delete showed no confirmation prompt (native alert or in-app "
        "ConfirmModal). Editor.confirmDelete uses window.confirm, which "
        "tauri-plugin-dialog 2.7.1 replaces with an async "
        "plugin:dialog|confirm call; that command is not registered, so the "
        "Promise is truthy and the delete proceeds without asking."
    )


def test_create_save_cancel_trash_restore_and_reopen_document(
    app, workspace: Path, neighbor_file: Path
) -> None:
    app.wait_for_workspace()
    driver = app.driver
    document = workspace / DOC_FILE
    node = _tree_node(DOC)

    # The seeded workspace has one commit; creating and saving must not add one.
    commits_before = _commit_count(workspace)
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES

    # ── 1. New -> name: real modal, default heading on disk ────────────────
    driver.find_element(*NEW_DOC_BUTTON).click()
    WebDriverWait(driver, 10).until(lambda d: d.find_elements(*NEW_DOC_MODAL))
    name_input = driver.find_element(*DOC_NAME_INPUT)
    assert not driver.find_element(*CREATE_BUTTON).is_enabled()
    name_input.click()
    name_input.send_keys(DOC)
    WebDriverWait(driver, 5).until(lambda d: d.find_element(*CREATE_BUTTON).is_enabled())
    driver.find_element(*CREATE_BUTTON).click()

    wait_until(
        lambda: document.exists() and document.read_bytes() == NEW_DOC_BYTES,
        timeout=20,
        description=f"{DOC_FILE} to be created with exactly '# {DOC}\\n'",
    )
    wait_until(
        lambda: _title(driver) == DOC,
        timeout=20,
        description=f"the editor title to show {DOC}",
    )
    wait_until(
        lambda: not driver.find_elements(*NEW_DOC_MODAL),
        timeout=10,
        description="the New document modal to close after Create",
    )
    wait_until(
        lambda: driver.find_elements(*node),
        timeout=10,
        description="the new document to appear in the sidebar",
    )
    assert DOC in _editor_text(app)
    assert not app.save_button().is_enabled(), "a freshly created document is clean"
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES
    assert _commit_count(workspace) == commits_before

    # ── 2. Write -> save: real key events, exact bytes ─────────────────────
    app.append_paragraph(BODY)
    app.wait_unsaved()
    assert BODY in _editor_text(app)
    assert app.save_button().is_enabled()
    app.save_button().click()
    app.wait_saved()

    wait_until(
        lambda: document.read_bytes() == SAVED_BYTES,
        timeout=20,
        description=f"{DOC_FILE} to contain the saved paragraph exactly",
    )
    assert BODY in _editor_text(app)
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES
    assert _commit_count(workspace) == commits_before

    # ── 3. Cancel deletion: prompt dismissed, nothing changes ──────────────
    prompt = _delete_and_resolve(app, document, accept=False)
    assert DOC_FILE in prompt, prompt
    assert document.read_bytes() == SAVED_BYTES, "Cancel must not touch the file"
    assert _title(driver) == DOC
    assert driver.find_elements(*node)
    assert driver.find_elements(*TRASH_BIN) == [], "Cancel must not add a trash entry"
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES

    # ── 4. Trash: accept the prompt, file leaves the tree and editor ───────
    prompt = _delete_and_resolve(app, document, accept=True)
    assert DOC_FILE in prompt, prompt
    wait_until(
        lambda: not document.exists(),
        timeout=20,
        description=f"{DOC_FILE} to leave the workspace after Delete",
    )
    wait_until(
        lambda: not driver.find_elements(*node),
        timeout=20,
        description="the deleted document to leave the sidebar",
    )
    empty = WebDriverWait(driver, 20).until(EC.visibility_of_element_located(EMPTY_STATE))
    assert "Open a document" in empty.text
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES

    wait_until(
        lambda: driver.find_elements(*TRASH_BIN),
        timeout=20,
        description=(
            "the sidebar Trash bin to list the deleted document "
            "(files_trash_list in src-tauri/src/commands.rs returns [] and "
            "files_trash_restore is a no-op, so this is a native-backend bug)"
        ),
    )

    # ── 5. Restore from Trash: same bytes come back ────────────────────────
    driver.find_element(*TRASH_HEADER).click()
    wait_until(
        lambda: driver.find_elements(*TRASH_ITEM),
        timeout=10,
        description="the deleted document to appear under Trash",
    )
    assert driver.find_element(*TRASH_COUNT).text.strip() == "1"
    assert driver.find_element(*TRASH_ITEM).find_element(
        By.CSS_SELECTOR, ".item-name"
    ).text.strip() == DOC_FILE

    # Restore only renders while the row is hovered.
    _hover(driver, driver.find_element(*TRASH_ITEM))
    WebDriverWait(driver, 10).until(lambda d: d.find_elements(*RESTORE_BUTTON))
    driver.find_element(*RESTORE_BUTTON).click()

    wait_until(
        lambda: document.exists() and document.read_bytes() == SAVED_BYTES,
        timeout=20,
        description=f"{DOC_FILE} to be restored with its saved bytes",
    )
    wait_until(
        lambda: driver.find_elements(*node),
        timeout=20,
        description="the restored document to return to the sidebar",
    )
    wait_until(
        lambda: not driver.find_elements(*TRASH_BIN),
        timeout=10,
        description="the Trash bin to empty after Restore",
    )
    app.open_document(DOC_FILE)
    restored = _editor_text(app)
    assert DOC in restored and restored.count(BODY) == 1
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES

    # ── 6. Restart -> reopen: content came from disk, not memory ───────────
    app.restart()
    app.wait_for_workspace()
    driver = app.driver
    app.open_document(DOC_FILE)
    reopened = _editor_text(app)
    assert DOC in reopened
    assert reopened.count(BODY) == 1
    assert not driver.find_elements(By.CSS_SELECTOR, ".editor-topbar .unsaved-label")

    assert document.read_bytes() == SAVED_BYTES
    assert neighbor_file.read_bytes() == NEIGHBOR_BYTES
    assert _commit_count(workspace) == commits_before
