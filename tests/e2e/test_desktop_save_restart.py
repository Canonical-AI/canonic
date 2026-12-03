"""Real packaged-desktop journey: edit, save, restart, compare bytes on disk.

These tests drive the compiled Tauri app through its WebView (not a browser
preview and not a mocked bridge).  They fail if the UI, the IPC save path, the
Markdown serializer or the on-disk file disagree.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from selenium.webdriver.common.by import By

from scenario import (
    EXPECTED_REVIEW,
    NEIGHBOR_SEED,
    REVIEW_SEED,
    SAVED_PARAGRAPH,
)
from tauri_webdriver import wait_until


def _commit_count(workspace: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(workspace), "rev-list", "--count", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_seeded_workspace_opens_in_real_app(app, review_file, neighbor_file):
    app.wait_for_workspace()
    assert review_file.read_text(encoding="utf-8") == REVIEW_SEED
    assert neighbor_file.read_text(encoding="utf-8") == NEIGHBOR_SEED

    app.open_document("Review.md")
    assert "Original paragraph." in app.editor_text()
    assert SAVED_PARAGRAPH not in app.editor_text()

    # A freshly opened file is clean, so the Save control must be unavailable.
    assert not app.save_button().is_enabled()


def test_save_then_restart_round_trips_through_disk(
    app, workspace, review_file, neighbor_file
):
    # Guard the precondition in case this test is selected on its own.
    assert review_file.read_text(encoding="utf-8") == REVIEW_SEED
    commits_before = _commit_count(workspace)

    app.open_document("Review.md")
    app.append_paragraph(SAVED_PARAGRAPH)

    app.wait_unsaved()
    assert SAVED_PARAGRAPH in app.editor_text()
    assert app.save_button().is_enabled()

    app.save_button().click()
    app.wait_saved()

    # The save path is IPC -> Rust -> disk.  Compare the exact bytes the smoke
    # test expects, not just a substring of the UI.
    wait_until(
        lambda: review_file.read_text(encoding="utf-8") == EXPECTED_REVIEW,
        timeout=20,
        description="Review.md to contain the saved paragraph exactly once",
    )
    assert review_file.read_bytes() == EXPECTED_REVIEW.encode("utf-8")
    assert neighbor_file.read_bytes() == NEIGHBOR_SEED.encode("utf-8")
    # Saving is not committing: the checkpoint count must not move.
    assert _commit_count(workspace) == commits_before

    # A process restart is the only way to prove the content came back from
    # disk rather than from in-memory state.
    app.restart()
    app.wait_for_workspace()
    app.open_document("Review.md")

    text = app.editor_text()
    assert "Original paragraph." in text
    assert text.count(SAVED_PARAGRAPH) == 1
    # Reopened documents start clean; a stale dirty buffer would show "Unsaved".
    assert app.driver.find_elements(By.CSS_SELECTOR, ".editor-topbar .unsaved-label") == []

    assert review_file.read_bytes() == EXPECTED_REVIEW.encode("utf-8")
    assert neighbor_file.read_bytes() == NEIGHBOR_SEED.encode("utf-8")
