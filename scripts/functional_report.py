#!/usr/bin/env python3
"""Build a per-run Markdown functional-evidence report for Canonic.

The report answers a narrow question: *which user-facing journeys are actually
proven by the test artifacts collected for this run?*  It deliberately does not
turn a passing unit test into desktop evidence, and it never turns a missing or
skipped test into a pass.

Evidence consumed (recursively under --input):

* ``vitest*.json``  -- Vitest JSON reporter output
* ``desktop*.xml``  -- pytest JUnit XML
* ``rust*.log``     -- ``cargo test`` console output

Journey coverage is matched by exact testcase name.  The manifest below records
the real names from this repository; a renamed or deleted test is reported as
missing instead of being silently matched by a keyword.
"""

from __future__ import annotations

import argparse
import fnmatch
import html
import json
import re
import shlex
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

VITEST = "JavaScript (Vitest)"
RUST = "Rust (cargo test)"
DESKTOP = "Desktop E2E (pytest)"
SUITE_ORDER = (VITEST, RUST, DESKTOP)

PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"
MISSING = "missing"


# ---------------------------------------------------------------------------
# Journey manifest
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TestRef:
    """One exact testcase expected to support a journey."""

    suite: str
    name: str
    file: str | None = None


@dataclass(frozen=True)
class Journey:
    area: str
    title: str
    behavior: str
    expected: tuple[TestRef, ...] = ()
    complete: bool = True
    limits: str = ""


def js(name: str, file: str) -> TestRef:
    return TestRef(VITEST, name, file)


def desktop(name: str) -> TestRef:
    return TestRef(DESKTOP, name)


DOCS = "tests/integration/documents.test.js"
DIRS = "tests/integration/directories.test.js"
TREE = "tests/integration/file-tree-navigation.test.js"
FIND = "tests/integration/find-replace.test.js"
FIND_UNIT = "tests/unit/findReplacePlugin.test.js"
HOTKEY = "tests/unit/hotkey.test.js"
EDITOR_FIND = "tests/integration/editor-find-view.test.js"
WIKI_REMARK = "tests/unit/wikiLinkRemark.test.js"
WIKI_EDITOR = "tests/integration/wiki-link-editor.test.js"
IMAGES = "tests/integration/images.test.js"
SYNC = "tests/integration/external-change-sync.test.js"
REF_CONFLICT = "tests/integration/ref-pane-external-conflict.test.js"

DESKTOP_SAVE = "tests.e2e.test_desktop_save_restart"
DESKTOP_RELOAD = "tests.e2e.test_external_reload"
DESKTOP_CONFLICT = "tests.e2e.test_reference_conflict"

DESKTOP_CRUD = desktop("tests.e2e.test_document_lifecycle::test_create_save_cancel_trash_restore_and_reopen_document")
DESKTOP_BOLD = desktop(
    "tests.e2e.test_everyday_writing::test_replace_bold_undo_redo_save_and_reopen"
)

JOURNEYS: tuple[Journey, ...] = (
    Journey(
        "Document",
        "Create",
        "Create a Markdown document and see it in the file list.",
        (
            js("document CRUD createFile() creates a new md file and opens it", DOCS),
            js("document CRUD createFile() appears in file list", DOCS),
            DESKTOP_CRUD,
        ),
        limits="The desktop case exercises the New Document control in a disposable workspace.",
    ),
    Journey(
        "Document",
        "Read / open",
        "Open a document and load its content, search index and comments.",
        (
            js("document CRUD openFile() loads content into store", DOCS),
            js("document CRUD openFile() indexes content for search", DOCS),
            js("document CRUD openFile() loads associated comments", DOCS),
            desktop(f"{DESKTOP_SAVE}::test_seeded_workspace_opens_in_real_app"),
        ),
        limits="The desktop open journey exists but is skipped where tauri-driver is unsupported.",
    ),
    Journey(
        "Document",
        "Update / save / restart",
        "Save edits and reopen the exact bytes after a desktop process restart.",
        (
            js("document CRUD saveFile() writes content and clears dirty flag", DOCS),
            js(
                "document CRUD preserves newer edits when a slow save finishes (switch tab: false)",
                DOCS,
            ),
            js(
                "document CRUD preserves newer edits when a slow save finishes (switch tab: true)",
                DOCS,
            ),
            desktop(f"{DESKTOP_SAVE}::test_save_then_restart_round_trips_through_disk"),
        ),
        limits="Restart is proven only by the desktop test; store tests use a mocked bridge.",
    ),
    Journey(
        "Document",
        "Delete / trash / restore",
        "Delete a document or directory, trash a tree item, undo the trash and restore it.",
        (
            DESKTOP_CRUD,
            js("document CRUD delete via files.delete removes file from mock store", DOCS),
            js("directory CRUD delete removes file from nested directory", DIRS),
            js(
                "file tree keyboard navigation trashFocused / undoLastTrash "
                "trashFocused removes a file and pushes to undo stack",
                TREE,
            ),
            js(
                "file tree keyboard navigation trashFocused / undoLastTrash "
                "undoLastTrash pops the stack",
                TREE,
            ),
            js(
                "file tree keyboard navigation trashFocused / undoLastTrash "
                "undoLastTrash is a no-op when stack is empty",
                TREE,
            ),
        ),
        complete=False,
        limits=(
            "Restore from the trash after closing or restarting the app has no automated "
            "test; the desktop lifecycle restores before restarting."
        ),
    ),
    Journey(
        "Writer",
        "Typing paragraphs",
        "Type a paragraph into the real editor and have that exact paragraph persisted.",
        (
            desktop(f"{DESKTOP_SAVE}::test_save_then_restart_round_trips_through_disk"),
        ),
        limits="Only the desktop journey types with real key events; it is skipped on unsupported hosts.",
    ),
    Journey(
        "Writer",
        "Edit / undo / redo",
        "Replace text, apply bold, undo and redo the changes, then save and reopen.",
        (
            js(
                "moves the visible search highlight and refreshes matches after replacing, "
                "undoing and redoing",
                EDITOR_FIND,
            ),
            DESKTOP_BOLD,
        ),
        limits=(
            "One real-ProseMirror find-bar scenario plus one desktop scenario that "
            "replaces text, toggles bold, undoes and redoes, then saves and reopens; "
            "broader editing history is not covered."
        ),
    ),
    Journey(
        "Writer",
        "Formatting",
        "Apply bold to selected text, undo and redo it, and keep it through save and reopen.",
        (DESKTOP_BOLD,),
        complete=False,
        limits=(
            "Bold only. No automated test applies italic, strikethrough, headings, "
            "lists or blockquotes and checks the serialized Markdown, so the journey "
            "stays Partial even when the bold scenario passes."
        ),
    ),
    Journey(
        "Writer",
        "Tables",
        "Insert and edit a Markdown table and round-trip it through save.",
        (),
        complete=False,
        limits="No automated test inserts, edits or serializes a table.",
    ),
    Journey(
        "Writer",
        "Links",
        "Insert, parse, navigate and round-trip links.",
        (
            js("wikiLinkRemarkPlugin parses a basic wiki link", WIKI_REMARK),
            js("wikiLinkRemarkPlugin parses a wiki link with heading anchor", WIKI_REMARK),
            js("wikiLinkRemarkPlugin parses a wiki link with line anchor", WIKI_REMARK),
            js("wikiLinkRemarkPlugin parses multiple wiki links in one paragraph", WIKI_REMARK),
            js("wikiLinkRemarkPlugin does not parse incomplete brackets", WIKI_REMARK),
            js("wikiLinkRemarkPlugin trims whitespace from name", WIKI_REMARK),
            js(
                "wiki links in the real editor inserts a wiki-link node from the picker "
                "and round-trips it",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor inserts at the start of a paragraph "
                "without consuming its text",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor dismissing the picker keeps literal [[ "
                "in the document",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor creates and opens a document when an "
                "unresolved chip is clicked",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor captures the parent document as AI context "
                "before navigating away",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor does not create documents from a read-only editor",
                WIKI_EDITOR,
            ),
            js(
                "wiki links in the real editor opens an existing file when the index is stale "
                "instead of failing creation",
                WIKI_EDITOR,
            ),
        ),
        complete=False,
        limits="Wiki links only; ordinary external URL links have no automated test.",
    ),
    Journey(
        "Writer",
        "Images",
        "Paste or insert an image, store the asset and render it in the document.",
        (
            js("image assets saveAsset() writes binary to assets/ dir and returns canonic-asset URL", IMAGES),
            js("image assets saveAsset() normalises jpeg extension to jpg", IMAGES),
            js("image assets saveAsset() returns null when not in a workspace", IMAGES),
            js("image assets saveAsset() returns null and skips write in demo mode", IMAGES),
            js("image assets saveAsset() returns null when IPC write fails", IMAGES),
            js("image assets maybeDeleteAsset() deletes asset file when not tracked in git", IMAGES),
            js("image assets maybeDeleteAsset() keeps asset when tracked in git", IMAGES),
            js("image assets maybeDeleteAsset() no-ops in demo mode", IMAGES),
            js("image assets maybeDeleteAsset() no-ops when no workspace", IMAGES),
            js("image assets maybeDeleteAsset() ignores non-canonic-asset URLs", IMAGES),
        ),
        complete=False,
        limits=(
            "Asset persistence and cleanup only; paste, decode, render, resize and save "
            "round-trip of an embedded image are untested."
        ),
    ),
    Journey(
        "Writer",
        "Find",
        "Find and replace in the document and workspace, cycle matches and use find shortcuts.",
        (
            js("computeMatches returns empty array for empty query", FIND_UNIT),
            js("computeMatches returns all matches case-insensitive by default", FIND_UNIT),
            js("computeMatches respects case-sensitive option", FIND_UNIT),
            js("computeMatches respects whole-word option", FIND_UNIT),
            js("computeMatches handles regex option", FIND_UNIT),
            js("computeMatches returns empty array for invalid regex without throwing", FIND_UNIT),
            js("computeMatches escapes special chars when regex is off", FIND_UNIT),
            js("cycleIndex next wraps from last to first", FIND_UNIT),
            js("cycleIndex prev wraps from first to last", FIND_UNIT),
            js("cycleIndex moves forward in middle", FIND_UNIT),
            js("cycleIndex returns -1 when no matches", FIND_UNIT),
            js("workspace find/replace searchViewOpen defaults to false", FIND),
            js("workspace find/replace openWorkspaceSearchResult closes searchViewOpen", FIND),
            js("workspace find/replace openFile closes searchViewOpen", FIND),
            js("workspace find/replace wsSearch slice exists with defaults", FIND),
            js("workspace find/replace runWorkspaceSearch calls IPC and stores results", FIND),
            js("workspace find/replace empty query does not call IPC", FIND),
            js("workspace find/replace replaceAll dirties open file", FIND),
            js("workspace find/replace replaceAll on closed file writes to unsavedBuffer", FIND),
            js("workspace find/replace replaceAll skips cross-branch matches", FIND),
            js("workspace find/replace demo mode runWorkspaceSearch uses in-memory files", FIND),
            js("workspace find/replace demo mode replaceAll is read-only", FIND),
            js("find keybindings config defaults include find shortcuts", FIND),
            js("find keybindings custom hotkeys from config override defaults", FIND),
            js(
                "moves the visible search highlight and refreshes matches after replacing, "
                "undoing and redoing",
                EDITOR_FIND,
            ),
            js("matchesHotkey matches Mod-f with cmd+f on mac", HOTKEY),
            js("matchesHotkey matches Mod-f with ctrl+f on windows", HOTKEY),
        ),
        limits="Store and pure-function coverage; the packaged app's find bar is not driven.",
    ),
    Journey(
        "Writer",
        "Conflicts",
        "Detect an external edit and either keep the local draft or reload the disk version.",
        (
            js(
                "external change sync (primary editor) reloads a clean doc on files:index-update "
                "and remounts the editor",
                SYNC,
            ),
            js(
                "external change sync (primary editor) reloads a clean doc on git:branch-updated "
                "(checkout/merge)",
                SYNC,
            ),
            js(
                "external change sync (primary editor) reloads a doc the agent just saved "
                "before a branch-only update",
                SYNC,
            ),
            js(
                "external change sync (primary editor) preserves a dirty buffer and shows the "
                "notice on index updates",
                SYNC,
            ),
            js(
                "external change sync (primary editor) preserves a dirty buffer during a "
                "branch update",
                SYNC,
            ),
            js(
                "external change sync (primary editor) does not nag when a dirty buffer already "
                "matches disk",
                SYNC,
            ),
            js(
                "external change sync (primary editor) RACE: switching tabs during the read "
                "never writes A's content into B",
                SYNC,
            ),
            js(
                "external change sync (primary editor) RACE: typing during the read wins over "
                "the disk result",
                SYNC,
            ),
            js(
                "external change sync (primary editor) RACE: a save invalidates a watcher read "
                "that started before it",
                SYNC,
            ),
            js(
                "external change sync (primary editor) RACE: an agent doc update invalidates "
                "the watcher read in flight",
                SYNC,
            ),
            js(
                "external change sync (primary editor) applies a doc:external-update to the "
                "active doc and clears its notice",
                SYNC,
            ),
            js(
                "external change sync (primary editor) ignores a doc:external-update that "
                "targets another document",
                SYNC,
            ),
            js(
                "external change sync (primary editor) reloadCurrentFromDisk reloads the "
                "notice's own file and clears dirty state + buffer",
                SYNC,
            ),
            js(
                "external change sync (primary editor) reloadCurrentFromDisk never reloads "
                "another doc's bytes into the tab the user switched to",
                SYNC,
            ),
            js(
                "external change sync (primary editor) reloadCurrentFromDisk aborts when the "
                "user types while the reload read is pending",
                SYNC,
            ),
            js(
                "external change sync (primary editor) ExternalChangeToast names the changed "
                "file and reloads it when it is active",
                SYNC,
            ),
            js(
                "external change sync (primary editor) ExternalChangeToast offers Open instead "
                "of Reload when the notice is for another doc",
                SYNC,
            ),
            js(
                "external change sync (primary editor) ExternalChangeToast auto-dismisses "
                "after 8s and clears the timer on unmount",
                SYNC,
            ),
            js(
                "RefDocPane external-edit conflict stops autosave and offers an explicit choice "
                "when an external edit lands on a dirty pane",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict writes the local buffer only after the user "
                "picks 'Keep my edits'",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict loads the disk version and drops the local "
                "buffer on 'Reload from disk'",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict still reloads external edits silently when "
                "the pane has no unsaved edits",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict does not treat the watcher event from its "
                "own autosave as a conflict",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict keeps autosave frozen while the user keeps "
                "typing during a conflict",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict does not overwrite the external edit when "
                "the conflicted pane unmounts",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict refuses to close the pane while a conflict "
                "is unresolved",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict refuses to switch documents while a conflict "
                "is unresolved",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict restores the draft and conflict when the "
                "pane remounts",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict keeps the conflict and the draft when "
                "'Keep my edits' fails to write",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict recovers an unsaved draft after the teardown "
                "write is rejected",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict blocks close when a save failed, and retries it",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict ignores an external-change read that "
                "resolves after the pane's own save",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict still closes normally when the pane has no "
                "conflict and its edits save",
                REF_CONFLICT,
            ),
            js(
                "RefDocPane external-edit conflict scopes a saved draft to its workspace",
                REF_CONFLICT,
            ),
            desktop(
                f"{DESKTOP_RELOAD}::test_notice_reload_targets_its_own_file_and_preserves_the_other"
            ),
            desktop(
                f"{DESKTOP_CONFLICT}::test_keep_my_edits_overwrites_the_external_version"
            ),
            desktop(
                f"{DESKTOP_CONFLICT}::test_reload_from_disk_keeps_the_external_version"
            ),
        ),
        limits="Desktop conflict tests are collected as JUnit only where tauri-driver runs.",
    ),
)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


class ParseError(Exception):
    pass


@dataclass
class Result:
    suite: str
    file: Path
    file_key: str
    name: str
    status: str
    platform: str
    message: str = ""
    duration: float | None = None

    @property
    def layer(self) -> str:
        if self.suite == DESKTOP:
            return "desktop E2E (real app)"
        if self.suite == RUST:
            return "native unit"
        low = self.file_key.lower()
        if "/unit/" in low:
            return "unit"
        return "integration (mocked bridge)"


@dataclass
class EvidenceFile:
    suite: str
    path: Path
    platform: str
    results: list[Result] = field(default_factory=list)
    error: str = ""

    @property
    def state(self) -> str:
        if self.error:
            return "unreadable"
        if not self.results:
            return "empty"
        return "parsed"


@dataclass
class Bundle:
    root: Path
    files: list[EvidenceFile] = field(default_factory=list)

    @property
    def results(self) -> list[Result]:
        return [r for f in self.files for r in f.results]

    def suite_files(self, suite: str) -> list[EvidenceFile]:
        return [f for f in self.files if f.suite == suite]


def platform_from_name(path: Path, hostname: str = "") -> str:
    """Best-effort platform label from the artifact filename (never guessed)."""
    text = f"{path.stem} {hostname}".lower()
    tokens = set(re.split(r"[^a-z0-9]+", text))
    if "darwin" in tokens or "macos" in tokens or "mac" in tokens:
        return "macOS"
    if "ubuntu" in tokens:
        return "Ubuntu"
    if "linux" in tokens:
        return "Linux"
    if "windows" in tokens or "win32" in tokens or "win" in tokens:
        return "Windows"
    return "unknown"


def normalize_file_key(raw: str) -> str:
    raw = raw.replace("\\", "/")
    for marker in ("/tests/", "/src/"):
        index = raw.rfind(marker)
        if index != -1:
            return raw[index + 1 :]
    if raw.startswith(("tests/", "src/")):
        return raw
    return Path(raw).name


def vitest_status(raw: str | None) -> str:
    value = (raw or "").lower()
    if value == "passed":
        return PASSED
    if value in {"failed", "failure"}:
        return FAILED
    if value in {"skipped", "pending", "todo", "disabled"}:
        return SKIPPED
    return SKIPPED


def parse_vitest(path: Path) -> list[Result]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParseError(f"not valid JSON ({type(exc).__name__}: {exc})") from exc
    if not isinstance(data, dict):
        raise ParseError("JSON root is not an object")
    test_results = data.get("testResults")
    if not isinstance(test_results, list):
        raise ParseError("JSON has no testResults array")

    platform = platform_from_name(path)
    results: list[Result] = []
    for test_file in test_results:
        if not isinstance(test_file, dict):
            continue
        raw_file = str(test_file.get("name") or "")
        file_key = normalize_file_key(raw_file) if raw_file else path.name
        assertions = test_file.get("assertionResults")
        if not isinstance(assertions, list):
            continue
        for assertion in assertions:
            if not isinstance(assertion, dict):
                continue
            ancestors = [str(a) for a in assertion.get("ancestorTitles") or []]
            title = str(assertion.get("title") or "")
            name = str(assertion.get("fullName") or " ".join(ancestors + [title])).strip()
            if not name:
                continue
            messages = assertion.get("failureMessages") or []
            if not isinstance(messages, list):
                messages = [str(messages)]
            results.append(
                Result(
                    suite=VITEST,
                    file=path,
                    file_key=file_key,
                    name=name,
                    status=vitest_status(assertion.get("status")),
                    platform=platform,
                    message="\n".join(str(m) for m in messages),
                    duration=_float_or_none(assertion.get("duration")),
                )
            )
    if not results:
        raise ParseError("Vitest report contains no test cases")
    return results


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if _local_name(child.tag) == name:
            return child
    return None


def parse_junit(path: Path) -> list[Result]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ParseError(f"not valid JUnit XML ({type(exc).__name__}: {exc})") from exc

    hostname = ""
    for suite_el in root.iter():
        if _local_name(suite_el.tag) != "testsuite":
            continue
        hostname = suite_el.get("hostname", "") or suite_el.get("name", "")
        if hostname:
            break
    platform = platform_from_name(path, hostname)

    results: list[Result] = []
    for case in root.iter():
        if _local_name(case.tag) != "testcase":
            continue
        classname = case.get("classname", "")
        name = case.get("name", "")
        if not name:
            continue
        full_name = f"{classname}::{name}" if classname else name
        status = PASSED
        message = ""
        failure = _child(case, "failure")
        error = _child(case, "error")
        skipped = _child(case, "skipped")
        if failure is not None:
            status = FAILED
            message = _element_message(failure)
        elif error is not None:
            status = FAILED
            message = _element_message(error)
        elif skipped is not None:
            status = SKIPPED
            message = _element_message(skipped)
        results.append(
            Result(
                suite=DESKTOP,
                file=path,
                file_key=classname or path.name,
                name=full_name,
                status=status,
                platform=platform,
                message=message,
                duration=_float_or_none(case.get("time")),
            )
        )
    if not results:
        raise ParseError("JUnit report contains no test cases")
    return results


def _element_message(element: ET.Element) -> str:
    text = (element.get("message") or "").strip()
    body = (element.text or "").strip()
    if text and body and text not in body:
        return f"{text}\n{body}"
    return text or body


def parse_rust(path: Path) -> list[Result]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ParseError(f"cannot read log ({exc})") from exc

    platform = platform_from_name(path)
    pattern = re.compile(r"^test\s+(.+?)\s+\.\.\.\s+(ok|FAILED|ignored)\b", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if not matches:
        first_error = next(
            (line.strip() for line in text.splitlines() if line.strip().startswith("error")),
            "",
        )
        detail = f" ({first_error[:160]})" if first_error else ""
        raise ParseError(f"cargo test produced no test results{detail}")

    results: list[Result] = []
    for match in matches:
        name = match.group(1).strip()
        word = match.group(2)
        status = {"ok": PASSED, "FAILED": FAILED, "ignored": SKIPPED}[word]
        message = ""
        if status == FAILED:
            message = _rust_failure_message(text, name)
        elif status == SKIPPED:
            message = "ignored"
        results.append(
            Result(
                suite=RUST,
                file=path,
                file_key=path.name,
                name=name,
                status=status,
                platform=platform,
                message=message,
            )
        )
    return results


def _rust_failure_message(text: str, name: str) -> str:
    marker = f"---- {name} stdout ----"
    start = text.find(marker)
    if start != -1:
        rest = text[start + len(marker) :]
        end = len(rest)
        for stop in ("\n----", "\nfailures:"):
            pos = rest.find(stop)
            if pos != -1:
                end = min(end, pos)
        detail = rest[:end].strip()
        if detail:
            return detail
    return "cargo reported FAILED"


def _float_or_none(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def discover(root: Path) -> Bundle:
    bundle = Bundle(root=root)
    if not root.exists() or not root.is_dir():
        return bundle
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        if fnmatch.fnmatch(name, "vitest*.json"):
            suite, parser = VITEST, parse_vitest
        elif fnmatch.fnmatch(name, "desktop*.xml"):
            suite, parser = DESKTOP, parse_junit
        elif fnmatch.fnmatch(name, "rust*.log"):
            suite, parser = RUST, parse_rust
        else:
            continue
        evidence = EvidenceFile(suite=suite, path=path, platform=platform_from_name(path))
        try:
            evidence.results = parser(path)
        except ParseError as exc:
            evidence.error = str(exc)
        bundle.files.append(evidence)
    return bundle


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


@dataclass
class UniqueTest:
    suite: str
    name: str
    file_key: str
    runs: list[Result]

    @property
    def platforms(self) -> tuple[str, ...]:
        return tuple(sorted({r.platform for r in self.runs}))

    @property
    def status(self) -> str:
        statuses = {r.status for r in self.runs}
        if FAILED in statuses:
            return FAILED
        if PASSED in statuses:
            return PASSED
        return SKIPPED

    @property
    def messages(self) -> list[str]:
        return [r.message for r in self.runs if r.message]


def identity(result: Result) -> tuple[str, str, str]:
    if result.suite == VITEST:
        return (result.suite, result.file_key, result.name)
    return (result.suite, "", result.name)


def unique_tests(results: Iterable[Result]) -> dict[tuple[str, str, str], UniqueTest]:
    grouped: dict[tuple[str, str, str], list[Result]] = defaultdict(list)
    for result in results:
        grouped[identity(result)].append(result)
    out: dict[tuple[str, str, str], UniqueTest] = {}
    for key, runs in grouped.items():
        first = runs[0]
        out[key] = UniqueTest(first.suite, first.name, first.file_key, runs)
    return out


def counts_for(results: Iterable[Result]) -> Counter:
    unique = unique_tests(results).values()
    counter = Counter()
    for test in unique:
        counter[test.status] += 1
    counter["total"] = sum(1 for _ in unique)
    return counter


@dataclass
class SuiteSummary:
    suite: str
    files: list[EvidenceFile]
    unique: list[UniqueTest]
    counts: Counter
    state: str
    platforms: tuple[str, ...]


def summarize_suite(bundle: Bundle, suite: str) -> SuiteSummary:
    files = bundle.suite_files(suite)
    results = [r for f in files for r in f.results]
    unique = list(unique_tests(results).values())
    counts = Counter({PASSED: 0, FAILED: 0, SKIPPED: 0})
    for test in unique:
        counts[test.status] += 1
    counts["total"] = len(unique)

    parsed_files = [f for f in files if not f.error and f.results]
    platforms = tuple(sorted({r.platform for r in results}))

    if not files:
        state = MISSING
    elif not unique:
        state = "unreadable" if any(f.error for f in files) else "empty"
    elif counts[FAILED]:
        state = "failed"
    elif any(f.error for f in files):
        state = "incomplete"
    elif counts[SKIPPED] == counts["total"]:
        state = "all skipped"
    elif counts[SKIPPED]:
        state = "pass with skips"
    else:
        state = "pass"
    return SuiteSummary(suite, files, unique, counts, state, platforms)


@dataclass
class RefCoverage:
    ref: TestRef
    status: str
    runs: list[Result]

    @property
    def platforms(self) -> tuple[str, ...]:
        return tuple(sorted({r.platform for r in self.runs}))


def match_ref(ref: TestRef, results: Sequence[Result]) -> RefCoverage:
    matches = [
        r
        for r in results
        if r.suite == ref.suite
        and r.name == ref.name
        and (ref.file is None or r.file_key.endswith(ref.file))
    ]
    if not matches:
        return RefCoverage(ref, MISSING, [])
    statuses = {r.status for r in matches}
    if FAILED in statuses:
        status = FAILED
    elif PASSED in statuses:
        status = PASSED
    else:
        status = SKIPPED
    return RefCoverage(ref, status, matches)


@dataclass
class JourneySummary:
    journey: Journey
    refs: list[RefCoverage]
    counts: Counter
    verdict: str
    platforms: tuple[str, ...]
    layers: tuple[str, ...]


def _short_layer(layer: str) -> str:
    if layer.startswith("desktop"):
        return "Desktop"
    if layer.startswith("integration"):
        return "Integration"
    if layer == "unit":
        return "Unit"
    if layer == "native unit":
        return "Rust unit"
    return layer


def summarize_journey(journey: Journey, results: Sequence[Result]) -> JourneySummary:
    refs = [match_ref(ref, results) for ref in journey.expected]
    counts = Counter({PASSED: 0, FAILED: 0, SKIPPED: 0, MISSING: 0})
    for ref in refs:
        counts[ref.status] += 1
    counts["total"] = len(refs)

    if not journey.expected:
        verdict = "No test"
    elif counts[FAILED]:
        verdict = "Fail"
    elif counts[MISSING] and counts[PASSED]:
        verdict = "Partial"
    elif counts[MISSING] and counts[SKIPPED]:
        verdict = "Partial"
    elif counts[MISSING]:
        verdict = "Missing"
    elif counts[SKIPPED] and counts[PASSED]:
        verdict = "Partial"
    elif counts[SKIPPED]:
        verdict = "Skipped"
    elif counts[PASSED] and not journey.complete:
        verdict = "Partial"
    elif counts[PASSED]:
        verdict = "Pass"
    else:
        verdict = "Missing"

    platforms = tuple(sorted({p for ref in refs for p in ref.platforms}))
    passed_runs = [run for ref in refs for run in ref.runs if run.status == PASSED]
    layer_runs = passed_runs or [run for ref in refs for run in ref.runs]
    order = {"Desktop": 0, "Integration": 1, "Unit": 2, "Rust unit": 3}
    layers = tuple(
        sorted(
            {_short_layer(run.layer) for run in layer_runs},
            key=lambda value: (order.get(value, 9), value),
        )
    )
    return JourneySummary(journey, refs, counts, verdict, platforms, layers)


def overall_verdict(
    suites: Sequence[SuiteSummary], journeys: Sequence[JourneySummary]
) -> str:
    bad_suite = {"missing", "unreadable", "empty", "failed"}
    if any(s.state in bad_suite for s in suites):
        return "FAIL"
    if any(j.verdict == "Fail" for j in journeys):
        return "FAIL"
    if all(s.state == "pass" for s in suites) and all(
        j.verdict == "Pass" for j in journeys
    ):
        return "PASS"
    return "INCOMPLETE"


def overall_reason(
    suites: Sequence[SuiteSummary], journeys: Sequence[JourneySummary]
) -> str:
    missing = [s.suite for s in suites if s.state == MISSING]
    unreadable = [
        s.suite for s in suites if s.state in {"unreadable", "empty", "incomplete"}
    ]
    failed = [j.journey.title for j in journeys if j.verdict == "Fail"]
    if missing:
        return "evidence missing for " + ", ".join(missing)
    if unreadable:
        return "unreadable or incomplete evidence for " + ", ".join(unreadable)
    if failed:
        return "failed tests in " + ", ".join(failed)
    not_green = [f"{s.suite} ({s.state})" for s in suites if s.state != "pass"]
    if not_green:
        return "suite evidence is not fully green: " + ", ".join(not_green)
    weak = [j.journey.title for j in journeys if j.verdict != "Pass"]
    if weak:
        return (
            f"{len(weak)} of {len(journeys)} journeys are not fully proven "
            "(partial, skipped, missing or untested); see the table"
        )
    return "every expected test and every journey passed"


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def esc(text: str) -> str:
    return html.escape(str(text), quote=False)


def attr(text: str) -> str:
    return html.escape(str(text), quote=True)


def code(text: str) -> str:
    text = str(text)
    if "`" not in text:
        return f"`{text}`"
    return f"`` {text} ``"


def cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def md_table(
    headers: Sequence[str], rows: Sequence[Sequence[str]], left: int = 1
) -> list[str]:
    align = ["---"] * min(left, len(headers)) + ["---:"] * max(
        0, len(headers) - left
    )
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
    ]
    lines.extend("| " + " | ".join(cell(c) for c in row) + " |" for row in rows)
    return lines


def github_slug(title: str) -> str:
    """Approximate GitHub's heading slugger so detail links actually land."""
    value = title.strip().lower()
    value = re.sub(r"[^\w\s-]", "", value, flags=re.UNICODE)
    value = re.sub(r"\s", "-", value)
    return value


def short_path(path: Path) -> str:
    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return str(path)


def commit_url(run_url: str | None, sha: str) -> str | None:
    if not run_url:
        return None
    match = re.match(r"^(https://github\.com/[^/]+/[^/]+)/actions/runs/", run_url)
    if match and sha and sha != "unknown":
        return f"{match.group(1)}/commit/{sha}"
    return None


def render_summary(
    bundle: Bundle,
    sha: str,
    run_url: str | None,
    generated: datetime,
) -> list[str]:
    suites = [summarize_suite(bundle, s) for s in SUITE_ORDER]
    journeys = [summarize_journey(j, bundle.results) for j in JOURNEYS]
    overall = overall_verdict(suites, journeys)
    verdict_counts = Counter(j.verdict for j in journeys)
    total = len(journeys)
    pieces = ", ".join(
        f"{verdict_counts[name]} {label}"
        for name, label in (
            ("Pass", "pass"),
            ("Partial", "partial"),
            ("Skipped", "skipped"),
            ("Missing", "missing"),
            ("No test", "no test"),
            ("Fail", "fail"),
        )
        if verdict_counts[name]
    )

    revision = code(sha)
    link = commit_url(run_url, sha)
    if link:
        revision = f"[{code(sha)}]({attr(link)})"

    lines = [
        "# Canonic functional evidence",
        "",
        "Per-run coverage built from the collected test artifacts. "
        "**A missing, skipped or unreadable test is not a pass.**",
        "",
        f"- **Revision:** {revision}",
    ]
    if run_url:
        lines.append(f"- **Workflow run:** [open run]({attr(run_url)})")
    else:
        lines.append("- **Workflow run:** not supplied")
    lines += [
        f"- **Generated:** {generated.strftime('%Y-%m-%d %H:%M:%SZ')}",
        f"- **Evidence root:** {code(str(bundle.root))}",
        f"- **Journeys:** {pieces or 'none'} ({total} total)",
        f"- **Overall:** **{overall}** — {esc(overall_reason(suites, journeys))}",
        "",
    ]
    return lines


def render_journey_table(journeys: Sequence[JourneySummary]) -> list[str]:
    rows = []
    for summary in journeys:
        counts = summary.counts
        anchor = f"#detail-{github_slug(summary.journey.title)}"
        rows.append(
            [
                summary.journey.area,
                f"[{summary.journey.title}]({anchor})",
                ", ".join(summary.layers) or "—",
                str(counts["total"]),
                str(counts[PASSED]),
                str(counts[FAILED]),
                str(counts[SKIPPED]),
                str(counts[MISSING]),
                ", ".join(summary.platforms) or "—",
                f"**{summary.verdict}**",
            ]
        )
    return md_table(
        [
            "Area",
            "Journey",
            "Strongest layer",
            "Tests",
            "Passed",
            "Failed",
            "Skipped",
            "Missing",
            "Platforms",
            "Verdict",
        ],
        rows,
        left=3,
    )


def render_suite_table(suites: Sequence[SuiteSummary]) -> list[str]:
    rows = []
    for suite in suites:
        rows.append(
            [
                suite.suite,
                str(len(suite.files)),
                ", ".join(suite.platforms) or "—",
                str(suite.counts["total"]),
                str(suite.counts[PASSED]),
                str(suite.counts[FAILED]),
                str(suite.counts[SKIPPED]),
                f"**{suite.state}**",
            ]
        )
    return md_table(
        [
            "Suite",
            "Evidence files",
            "Platforms",
            "Unique tests",
            "Passed",
            "Failed",
            "Skipped",
            "State",
        ],
        rows,
        left=3,
    )


def render_suite_details(suites: Sequence[SuiteSummary]) -> list[str]:
    lines: list[str] = []
    for suite in suites:
        lines += [
            "### Detail: " + suite.suite,
            "",
            "<details>",
            f"<summary>{esc(suite.suite)} — {len(suite.files)} file(s), "
            f"{suite.counts['total']} unique test(s), state: {esc(suite.state)}</summary>",
            "",
        ]
        if not suite.files:
            lines.append("- No matching artifact was found.")
        else:
            for evidence in suite.files:
                if evidence.error:
                    detail = f"unreadable — {evidence.error}"
                else:
                    file_counts = counts_for(evidence.results)
                    test_files = len({r.file_key for r in evidence.results})
                    detail = (
                        f"{test_files} test file(s), {file_counts['total']} test(s): "
                        f"{file_counts[PASSED]} passed, "
                        f"{file_counts[FAILED]} failed, {file_counts[SKIPPED]} skipped"
                    )
                lines.append(
                    f"- {code(short_path(evidence.path))} — platform {esc(evidence.platform)} — {detail}"
                )
        lines += ["", "</details>", ""]
    return lines


def render_journey_details(journeys: Sequence[JourneySummary]) -> list[str]:
    lines: list[str] = []
    for summary in journeys:
        journey = summary.journey
        counts = summary.counts
        lines += [
            f"### Detail: {journey.title}",
            "",
            "<details>",
            f"<summary>{esc(journey.title)} — {counts['total']} expected, "
            f"{counts[PASSED]} passed, {counts[FAILED]} failed, "
            f"{counts[SKIPPED]} skipped, {counts[MISSING]} missing</summary>",
            "",
            f"**Behavior:** {esc(journey.behavior)}",
            "",
        ]
        if not journey.expected:
            lines += [
                "**No automated test is registered for this journey.** "
                "This is not a pass; it is an evidence gap.",
                "",
            ]
        else:
            rows = []
            for coverage in summary.refs:
                ref = coverage.ref
                if coverage.runs:
                    seen: set[tuple[str, str, str]] = set()
                    outcomes = []
                    for run in sorted(
                        coverage.runs, key=lambda r: (r.platform, r.status, r.message)
                    ):
                        key = (run.platform, run.status, run.message)
                        if key in seen:
                            continue
                        seen.add(key)
                        outcomes.append(
                            f"{esc(run.platform)}: {esc(run.status)}"
                            + (f" ({esc(_first_line(run.message))})" if run.message else "")
                        )
                    outcome_html = "<br>".join(outcomes)
                else:
                    outcome_html = "not found"
                if ref.file:
                    location = ref.file
                elif coverage.runs:
                    location = coverage.runs[0].file_key
                elif "::" in ref.name:
                    location = ref.name.split("::", 1)[0]
                else:
                    location = "—"
                rows.append(
                    [
                        code(ref.name),
                        esc(ref.suite),
                        code(location),
                        outcome_html,
                    ]
                )
            lines += md_table(
                ["Expected test (exact name)", "Suite", "File", "Platform outcomes"],
                rows,
                left=4,
            )
            lines.append("")
            for coverage in summary.refs:
                for run in coverage.runs:
                    if run.status == FAILED and run.message:
                        lines += [
                            f"<details><summary>Failure output: {esc(run.name)} "
                            f"({esc(run.platform)})</summary>",
                            "",
                            "<pre>",
                            esc(run.message[:4000]),
                            "</pre>",
                            "",
                            "</details>",
                            "",
                        ]
        if journey.limits:
            lines += [f"**Limits:** {esc(journey.limits)}", ""]
        lines += ["</details>", ""]
    return lines


def _first_line(text: str, limit: int = 180) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def render_problems(
    bundle: Bundle,
    suites: Sequence[SuiteSummary],
    journeys: Sequence[JourneySummary],
) -> list[str]:
    lines: list[str] = []
    missing_suites = [s for s in suites if s.state == MISSING]
    unreadable = [s for s in suites if s.state in {"unreadable", "empty", "incomplete"}]
    if missing_suites:
        lines += ["### Evidence not collected", ""]
        patterns = {VITEST: "vitest*.json", RUST: "rust*.log", DESKTOP: "desktop*.xml"}
        for suite in missing_suites:
            lines.append(
                f"- **{suite.suite}** — no {code(patterns[suite.suite])} file under "
                f"{code(str(bundle.root))}"
            )
        lines.append("")
    if unreadable:
        lines += ["### Unreadable or incomplete evidence", ""]
        for suite in unreadable:
            if suite.files:
                for evidence in suite.files:
                    if evidence.error:
                        lines.append(
                            f"- **{suite.suite}** — {code(evidence.path.name)}: {esc(evidence.error)}"
                        )
            else:
                lines.append(f"- **{suite.suite}** — {esc(suite.state)}")
        lines.append("")

    failed = _unique_runs(r for r in bundle.results if r.status == FAILED)
    lines += ["### Failed tests", ""]
    if failed:
        for run in failed:
            lines.append(
                f"- **{esc(run.suite)}** — {code(run.name)} ({esc(run.platform)})"
                + (f" — {esc(_first_line(run.message))}" if run.message else "")
            )
    else:
        lines.append("None reported.")
    lines.append("")

    skipped = _unique_runs(r for r in bundle.results if r.status == SKIPPED)
    lines += ["### Skipped tests (not passes)", ""]
    if skipped:
        for run in skipped:
            lines.append(
                f"- **{esc(run.suite)}** — {code(run.name)} ({esc(run.platform)})"
                + (f" — {esc(_first_line(run.message))}" if run.message else "")
            )
    else:
        lines.append("None reported.")
    lines.append("")

    no_test = [j for j in journeys if not j.journey.expected]
    lines += ["### Journeys with no automated test", ""]
    if no_test:
        for summary in no_test:
            lines.append(f"- **{summary.journey.area} / {summary.journey.title}**")
    else:
        lines.append("None.")
    lines.append("")

    missing_refs: list[RefCoverage] = []
    seen_refs: set[tuple[str, str, str]] = set()
    for summary in journeys:
        for coverage in summary.refs:
            if coverage.status != MISSING:
                continue
            ref = coverage.ref
            key = (ref.suite, ref.name, ref.file or "")
            if key in seen_refs:
                continue
            seen_refs.add(key)
            missing_refs.append(coverage)
    lines += ["### Expected tests not found", ""]
    if missing_refs:
        for coverage in missing_refs:
            ref = coverage.ref
            location = f" — {code(ref.file)}" if ref.file else ""
            lines.append(f"- **{esc(ref.suite)}** — {code(ref.name)}{location}")
    else:
        lines.append("None; every expected testcase name was found.")
    lines.append("")
    return lines


def _unique_runs(runs: Iterable[Result]) -> list[Result]:
    seen: set[tuple[str, str, str]] = set()
    out: list[Result] = []
    for run in runs:
        key = (run.suite, run.name, run.platform)
        if key in seen:
            continue
        seen.add(key)
        out.append(run)
    return out


def render_limitations(
    bundle: Bundle, suites: Sequence[SuiteSummary], journeys: Sequence[JourneySummary]
) -> list[str]:
    lines = ["## Limitations", ""]
    lines += [
        "- Vitest `integration` cases run against a mocked `window.canonic` bridge. "
        "They prove store and component behavior, not the packaged desktop app.",
        "- `Strongest layer` names the highest layer among the tests that passed; if no "
        "test passed, it names the layer where the expected test exists. `Desktop` means "
        "pytest JUnit, `Integration` means Vitest integration, `Unit` means pure unit tests. "
        "A `Pass` at `Integration` is not desktop evidence.",
        "- Counts are unique testcase identities. A test that runs on several platforms "
        "is counted once; the `Platforms` column and each detail table show where it ran.",
        "- Platform labels come from the artifact filename. `unknown` means the filename "
        "did not identify a platform; the report does not guess.",
        "- A skip is not a pass. If a suite is present but every collected test was "
        "skipped, the suite state is `all skipped` and the journey remains unverified.",
        "- Journey coverage is an explicit list of exact testcase names. Renaming a test "
        "makes it `Missing` until the manifest is updated; the report never falls back "
        "to keyword matching.",
        "- A testcase can support more than one journey (for example the editor "
        "find/undo/redo test). Row counts are per journey and are not additive.",
        "- This generator consumes only `vitest*.json`, `desktop*.xml` (pytest JUnit) and "
        "`rust*.log`. XCTest `.xcresult` bundles and manual smoke runs are not parsed.",
    ]

    skipped_platforms = sorted(
        {
            r.platform
            for r in bundle.results
            if r.suite == DESKTOP and r.status == SKIPPED
        }
    )
    if skipped_platforms:
        lines.append(
            "- Desktop JUnit evidence was collected on "
            + ", ".join(esc(p) for p in skipped_platforms)
            + " but every testcase was skipped. That host is not desktop evidence."
        )

    gaps = [j for j in journeys if j.journey.limits]
    if gaps:
        lines.append("")
        lines.append("Journey-specific gaps recorded by the manifest:")
        lines.append("")
        for summary in gaps:
            lines.append(f"- **{summary.journey.title}** — {esc(summary.journey.limits)}")

    lines += [
        "",
        "Absence of evidence is not proof that the product is broken. It means these "
        "collected artifacts do not verify the behavior.",
        "",
    ]
    return lines


def render_report(
    bundle: Bundle,
    sha: str,
    run_url: str | None = None,
    generated: datetime | None = None,
) -> str:
    generated = generated or datetime.now(timezone.utc)
    suites = [summarize_suite(bundle, s) for s in SUITE_ORDER]
    journeys = [summarize_journey(j, bundle.results) for j in JOURNEYS]

    lines = render_summary(bundle, sha, run_url, generated)

    lines += [
        "## User journeys",
        "",
        "The primary table is ordered by the document lifecycle and then the writer. "
        "`Verdict` describes the matched tests only; `Strongest layer` says how far that "
        "evidence reaches. `No test` and `Missing` are evidence gaps, not passes.",
        "",
    ]
    lines += render_journey_table(journeys)
    lines += [
        "",
        "**Verdicts:** **Pass** — every expected name was found and passed; "
        "**Partial** — some passed but another was skipped or missing, or a known "
        "behavior gap remains; **Skipped** — every expected test was skipped; "
        "**Missing** — no expected testcase name was found; **No test** — the manifest "
        "has no automated test for this journey; **Fail** — at least one expected test failed.",
        "",
    ]

    lines += [
        "## Evidence suites",
        "",
    ]
    lines += render_suite_table(suites)
    lines += [
        "",
        "Unique tests are de-duplicated across platform runs. `Evidence files` counts "
        "collected artifacts, not testcases; one Vitest JSON can contain many test files.",
        "",
    ]

    lines += ["## Failed, skipped and missing evidence", ""]
    lines += render_problems(bundle, suites, journeys)

    lines += ["## Journey detail", ""]
    lines += render_journey_details(journeys)

    lines += ["## Suite detail", ""]
    lines += render_suite_details(suites)

    lines += render_limitations(bundle, suites, journeys)

    lines += [
        "## Reproduce",
        "",
        "```sh",
        f"python3 scripts/functional_report.py --input {shlex.quote(str(bundle.root))} "
        f"--output report.md --sha {shlex.quote(sha)}"
        + (f" --run-url {shlex.quote(run_url)}" if run_url else ""),
        "```",
        "",
    ]
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a per-run Markdown functional-evidence report."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="directory containing vitest*.json, desktop*.xml and rust*.log (recursive)",
    )
    parser.add_argument("--output", required=True, type=Path, help="Markdown file to write")
    parser.add_argument("--sha", default="unknown", help="git revision for the run")
    parser.add_argument("--run-url", default=None, help="workflow run URL")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.input.exists() or not args.input.is_dir():
        print(f"error: --input is not a directory: {args.input}", file=sys.stderr)
        return 2
    bundle = discover(args.input)
    report = render_report(bundle, args.sha, args.run_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())