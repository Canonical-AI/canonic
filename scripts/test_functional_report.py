"""Standard-library tests for scripts/functional_report.py.

Run from the repository root:

    python3 -m unittest discover -s scripts -p 'test_*.py'

Set CANONIC_REAL_EVIDENCE to a directory containing the previous run's
``vitest*.json`` to exercise the real 359-case artifact as well.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import functional_report as fr  # noqa: E402

FIXED = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def write_vitest(
    root: Path,
    filename: str,
    entries: list[dict],
) -> Path:
    """Write a minimal Vitest JSON report.

    Each entry is {"file": "tests/...", "name": str, "status": str, "message": str}.
    """
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        grouped.setdefault(entry["file"], []).append(entry)

    test_results = []
    for file_key, items in grouped.items():
        assertions = []
        for item in items:
            assertions.append(
                {
                    "ancestorTitles": [],
                    "fullName": item["name"],
                    "status": item.get("status", "passed"),
                    "title": item["name"],
                    "duration": 1.0,
                    "failureMessages": [item["message"]] if item.get("message") else [],
                    "meta": {},
                    "tags": [],
                }
            )
        test_results.append(
            {
                "name": f"/tmp/canonic/{file_key}",
                "status": "passed",
                "assertionResults": assertions,
            }
        )

    payload = {
        "numTotalTestSuites": len(test_results),
        "numTotalTests": len(entries),
        "numPassedTests": sum(1 for e in entries if e.get("status") == "passed"),
        "numFailedTests": sum(1 for e in entries if e.get("status") == "failed"),
        "numPendingTests": sum(1 for e in entries if e.get("status") == "skipped"),
        "success": not any(e.get("status") == "failed" for e in entries),
        "testResults": test_results,
    }
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def write_junit(
    root: Path,
    filename: str,
    cases: list[dict],
    hostname: str = "",
) -> Path:
    """Write a minimal pytest JUnit file.

    Each case is {"classname": str, "name": str, "status": str, "message": str}.
    """
    failures = sum(1 for c in cases if c.get("status") == "failed")
    errors = sum(1 for c in cases if c.get("status") == "error")
    skipped = sum(1 for c in cases if c.get("status") == "skipped")
    suite_attr = (
        f'name="pytest" tests="{len(cases)}" failures="{failures}" '
        f'errors="{errors}" skipped="{skipped}" time="0.1"'
    )
    if hostname:
        suite_attr += f' hostname="{xml_escape(hostname)}"'

    parts = [f"<testsuites><testsuite {suite_attr}>"]
    for case in cases:
        attrs = (
            f'classname="{xml_escape(case["classname"])}" '
            f'name="{xml_escape(case["name"])}" time="0.01"'
        )
        status = case.get("status", "passed")
        message = xml_escape(case.get("message", ""))
        if status in {"failed", "error"}:
            element = "failure" if status == "failed" else "error"
            parts.append(
                f'<testcase {attrs}><{element} message="{message}">{message}</{element}></testcase>'
            )
        elif status == "skipped":
            parts.append(f'<testcase {attrs}><skipped message="{message}">{message}</skipped></testcase>')
        else:
            parts.append(f"<testcase {attrs} />")
    parts.append("</testsuite></testsuites>")
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(parts), encoding="utf-8")
    return path


def write_rust(root: Path, filename: str, tests: list[tuple[str, str, str]]) -> Path:
    """Write a cargo-test-like log. Each test is (name, status, message)."""
    lines = [f"running {len(tests)} tests"]
    for name, status, _message in tests:
        word = {"passed": "ok", "failed": "FAILED", "skipped": "ignored"}[status]
        lines.append(f"test {name} ... {word}")
    for name, status, message in tests:
        if status != "failed":
            continue
        lines += [
            "",
            "failures:",
            "",
            f"---- {name} stdout ----",
            message or "thread panicked",
            "",
            "failures:",
            f"    {name}",
        ]
    passed = sum(1 for _, status, _ in tests if status == "passed")
    failed = sum(1 for _, status, _ in tests if status == "failed")
    skipped = sum(1 for _, status, _ in tests if status == "skipped")
    lines += [
        "",
        f"test result: {'FAILED' if failed else 'ok'}. "
        f"{passed} passed; {failed} failed; {skipped} ignored; 0 measured; 0 filtered out",
        "",
    ]
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def render(root: Path, sha: str = "cafebabe", url: str | None = None) -> str:
    bundle = fr.discover(root)
    return fr.render_report(bundle, sha, url, generated=FIXED)


def row_for(report: str, journey: str) -> list[str]:
    for line in report.splitlines():
        if line.startswith("| ") and f"[{journey}]" in line:
            return [part.strip() for part in line.strip("|").split("|")]
    raise AssertionError(f"journey row not found: {journey}")


# ---------------------------------------------------------------------------
# Primary table and journey semantics
# ---------------------------------------------------------------------------


class JourneyTableTests(unittest.TestCase):
    def test_all_journeys_appear_in_required_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        headings = re.findall(r"\| (Document|Writer) \| \[([^\]]+)\]", report)
        self.assertEqual(
            [name for _, name in headings],
            [
                "Create",
                "Read / open",
                "Update / save / restart",
                "Delete / trash / restore",
                "Typing paragraphs",
                "Edit / undo / redo",
                "Formatting",
                "Tables",
                "Links",
                "Images",
                "Find",
                "Conflicts",
            ],
        )
        self.assertEqual([area for area, _ in headings][:4], ["Document"] * 4)
        self.assertEqual([area for area, _ in headings][4:], ["Writer"] * 8)

    def test_no_test_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        formatting = row_for(report, "Formatting")
        tables = row_for(report, "Tables")
        # Formatting has one expected desktop case; with no artifacts it is
        # Missing, not a pass, and not silently treated as untested.
        self.assertEqual(formatting[3], "1")
        self.assertEqual(formatting[7], "1")
        self.assertEqual(formatting[-1], "**Missing**")
        self.assertEqual(tables[3], "0")
        self.assertEqual(tables[7], "0")
        self.assertEqual(tables[-1], "**No test**")
        self.assertIn("**No automated test is registered for this journey.**", report)
        self.assertNotIn("**Overall:** **PASS**", report)

    def test_journey_links_use_github_heading_slugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        self.assertIn("[Read / open](#detail-read--open)", report)
        self.assertIn("[Update / save / restart](#detail-update--save--restart)", report)
        self.assertIn("### Detail: Read / open", report)
        self.assertIn("### Detail: Update / save / restart", report)

    def test_details_are_collapsible_and_balanced(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        self.assertEqual(report.count("### Detail: "), len(fr.JOURNEYS) + len(fr.SUITE_ORDER))
        self.assertGreaterEqual(report.count("<details>"), len(fr.JOURNEYS) + len(fr.SUITE_ORDER))
        self.assertEqual(report.count("<details>"), report.count("</details>"))

    def test_overall_verdict_contract(self):
        from types import SimpleNamespace

        suites = [SimpleNamespace(state="pass") for _ in range(3)]
        journeys = [SimpleNamespace(verdict="Pass") for _ in range(12)]
        self.assertEqual(fr.overall_verdict(suites, journeys), "PASS")  # type: ignore[arg-type]

        journeys[-1] = SimpleNamespace(verdict="Partial")
        self.assertEqual(fr.overall_verdict(suites, journeys), "INCOMPLETE")  # type: ignore[arg-type]

        journeys[-1] = SimpleNamespace(verdict="Fail")
        self.assertEqual(fr.overall_verdict(suites, journeys), "FAIL")  # type: ignore[arg-type]

        suites[0] = SimpleNamespace(state="missing")
        self.assertEqual(fr.overall_verdict(suites, journeys), "FAIL")  # type: ignore[arg-type]

    def test_incomplete_journey_cannot_pass_even_when_tests_do(self):
        delete = next(j for j in fr.JOURNEYS if j.title == "Delete / trash / restore")
        fixtures = []
        for ref in delete.expected:
            if ref.suite == fr.DESKTOP:
                continue
            fixtures.append({"file": ref.file, "name": ref.name, "status": "passed"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(root, "vitest-ubuntu.json", fixtures)
            module, name = fr.DESKTOP_CRUD.name.split("::")
            write_junit(root, "desktop-linux.xml", [{"classname": module, "name": name}])
            bundle = fr.discover(root)
        summary = fr.summarize_journey(delete, bundle.results)
        self.assertEqual(summary.counts[fr.PASSED], len(delete.expected))
        self.assertEqual(summary.verdict, "Partial")


# ---------------------------------------------------------------------------
# Exact matching
# ---------------------------------------------------------------------------


class ExactMatchingTests(unittest.TestCase):
    def test_exact_names_match_but_near_misses_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(
                root,
                "vitest-ubuntu.json",
                [
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new md file and opens it",
                        "status": "passed",
                    },
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() appears in file list",
                        "status": "passed",
                    },
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new md file and opens it (copy)",
                        "status": "passed",
                    },
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD saveFile() writes content and clears dirty flag (near miss)",
                        "status": "passed",
                    },
                ],
            )
            report = render(root)
        create = row_for(report, "Create")
        self.assertEqual(create[2], "Integration")
        self.assertEqual(create[3:8], ["3", "2", "0", "0", "1"])
        self.assertEqual(create[-1], "**Partial**")
        update = row_for(report, "Update / save / restart")
        self.assertEqual(update[3:8], ["4", "0", "0", "0", "4"])
        self.assertEqual(update[-1], "**Missing**")
        self.assertNotIn("(copy)` | JavaScript", report)

    def test_renamed_test_is_missing_not_silently_matched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(
                root,
                "vitest-ubuntu.json",
                [
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new markdown file and opens it",
                        "status": "passed",
                    }
                ],
            )
            report = render(root)
        create = row_for(report, "Create")
        self.assertEqual(create[3:8], ["3", "0", "0", "0", "3"])
        self.assertEqual(create[-1], "**Missing**")
        self.assertIn("### Expected tests not found", report)

    def test_duplicate_expected_ref_across_journeys_is_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        missing = report.split("### Expected tests not found", 1)[1].split(
            "## Journey detail", 1
        )[0]
        name = "tests.e2e.test_desktop_save_restart::test_save_then_restart_round_trips_through_disk"
        self.assertEqual(missing.count(name), 1)


# ---------------------------------------------------------------------------
# Everyday-writing (bold) mapping
# ---------------------------------------------------------------------------


EVERYDAY_MODULE = "tests.e2e.test_everyday_writing"
EVERYDAY_BOLD = f"{EVERYDAY_MODULE}::test_replace_bold_undo_redo_save_and_reopen"


class EverydayWritingMappingTests(unittest.TestCase):
    """The bold desktop case feeds edit history and bold, and nothing else."""

    def assert_mapping(self):
        edit = next(j for j in fr.JOURNEYS if j.title == "Edit / undo / redo")
        formatting = next(j for j in fr.JOURNEYS if j.title == "Formatting")
        tables = next(j for j in fr.JOURNEYS if j.title == "Tables")
        self.assertIn(fr.DESKTOP_BOLD, edit.expected)
        self.assertEqual(formatting.expected, (fr.DESKTOP_BOLD,))
        self.assertFalse(formatting.complete, "only bold is exercised")
        self.assertIn("Bold only", formatting.limits)
        self.assertEqual(tables.expected, (), "tables stay untested")

    def render_bold(self, status: str, message: str = "") -> str:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_junit(
                root,
                "desktop-linux.xml",
                [
                    {
                        "classname": EVERYDAY_MODULE,
                        "name": "test_replace_bold_undo_redo_save_and_reopen",
                        "status": status,
                        "message": message,
                    }
                ],
                hostname="linux-runner",
            )
            report = render(root)
        return report

    def test_passing_bold_case_is_partial_not_pass(self):
        report = self.render_bold("passed")
        formatting = row_for(report, "Formatting")
        self.assertEqual(formatting[2], "Desktop")
        self.assertEqual(formatting[3:9], ["1", "1", "0", "0", "0", "Linux"])
        self.assertEqual(formatting[-1], "**Partial**")

        edit = row_for(report, "Edit / undo / redo")
        self.assertEqual(edit[2], "Desktop")
        self.assertEqual(edit[3:8], ["2", "1", "0", "0", "1"])
        self.assertEqual(edit[-1], "**Partial**")
        self.assertEqual(row_for(report, "Tables")[-1], "**No test**")

    def test_skipped_bold_case_is_not_a_pass(self):
        report = self.render_bold("skipped", "tauri-driver exits on macOS")
        formatting = row_for(report, "Formatting")
        self.assertEqual(formatting[3:8], ["1", "0", "0", "1", "0"])
        self.assertEqual(formatting[-1], "**Skipped**")
        self.assertEqual(row_for(report, "Edit / undo / redo")[-1], "**Partial**")
        self.assertIn("### Skipped tests (not passes)", report)
        self.assertIn(EVERYDAY_BOLD, report)
        self.assertNotIn("**Overall:** **PASS**", report)

    def test_missing_bold_case_is_missing_not_untested(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = render(Path(tmp))
        formatting = row_for(report, "Formatting")
        self.assertEqual(formatting[3:8], ["1", "0", "0", "0", "1"])
        self.assertEqual(formatting[-1], "**Missing**")
        self.assertEqual(row_for(report, "Edit / undo / redo")[-1], "**Missing**")
        missing = report.split("### Expected tests not found", 1)[1]
        self.assertIn(EVERYDAY_BOLD, missing)
        self.assertEqual(row_for(report, "Tables")[-1], "**No test**")

    def test_failed_bold_case_fails_both_journeys(self):
        report = self.render_bold("failed", "AssertionError: expected **bold** on disk")
        self.assertEqual(row_for(report, "Formatting")[-1], "**Fail**")
        self.assertEqual(row_for(report, "Edit / undo / redo")[-1], "**Fail**")
        self.assertIn("AssertionError: expected **bold** on disk", report)
        self.assertIn("**Overall:** **FAIL**", report)
        self.assertNotIn("**Overall:** **PASS**", report)

    def test_manifest_maps_the_bold_case_once(self):
        self.assert_mapping()
        where = [
            journey.title
            for journey in fr.JOURNEYS
            if fr.DESKTOP_BOLD in journey.expected
        ]
        self.assertEqual(where, ["Edit / undo / redo", "Formatting"])


# ---------------------------------------------------------------------------
# Parsing and status
# ---------------------------------------------------------------------------


class ParsingTests(unittest.TestCase):
    def test_vitest_pass_fail_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(
                root,
                "vitest-ubuntu.json",
                [
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new md file and opens it",
                        "status": "passed",
                    },
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() appears in file list",
                        "status": "failed",
                        "message": "AssertionError: expected 1 to be 2",
                    },
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD openFile() loads content into store",
                        "status": "skipped",
                    },
                ],
            )
            report = render(root)
        create = row_for(report, "Create")
        self.assertEqual(create[4:8], ["1", "1", "0", "1"])
        self.assertEqual(create[-1], "**Fail**")
        self.assertIn("AssertionError: expected 1 to be 2", report)
        self.assertIn("### Failed tests", report)
        self.assertIn("**Overall:** **FAIL**", report)

    def test_junit_name_status_and_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_junit(
                root,
                "desktop-linux.xml",
                [
                    {
                        "classname": "tests.e2e.test_desktop_save_restart",
                        "name": "test_seeded_workspace_opens_in_real_app",
                        "status": "passed",
                    },
                    {
                        "classname": "tests.e2e.test_reference_conflict",
                        "name": "test_keep_my_edits_overwrites_the_external_version",
                        "status": "failed",
                        "message": "AssertionError: expected kept text",
                    },
                    {
                        "classname": "tests.e2e.test_reference_conflict",
                        "name": "test_reload_from_disk_keeps_the_external_version",
                        "status": "skipped",
                        "message": "tauri-driver unsupported here",
                    },
                ],
                hostname="linux-runner",
            )
            bundle = fr.discover(root)
        desktop = [r for r in bundle.results if r.suite == fr.DESKTOP]
        self.assertEqual(len(desktop), 3)
        self.assertEqual(desktop[0].platform, "Linux")
        self.assertEqual(
            desktop[1].name,
            "tests.e2e.test_reference_conflict::test_keep_my_edits_overwrites_the_external_version",
        )
        self.assertEqual(desktop[1].status, fr.FAILED)
        self.assertIn("expected kept text", desktop[1].message)
        self.assertEqual(desktop[2].status, fr.SKIPPED)

    def test_junit_root_testsuite_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "desktop-generic.xml"
            path.write_text(
                '<testsuite name="pytest" tests="1" failures="0" skipped="0">'
                '<testcase classname="tests.e2e.test_x" name="test_y" />'
                "</testsuite>",
                encoding="utf-8",
            )
            bundle = fr.discover(root)
        self.assertEqual(len(bundle.results), 1)
        self.assertEqual(bundle.results[0].name, "tests.e2e.test_x::test_y")

    def test_namespaced_junit_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "desktop-generic.xml"
            path.write_text(
                '<testsuites xmlns="https://example.test/junit">'
                '<testsuite name="pytest" tests="1" failures="1" skipped="0">'
                '<testcase classname="tests.e2e.test_x" name="test_y">'
                '<failure message="boom" />'
                "</testcase></testsuite></testsuites>",
                encoding="utf-8",
            )
            bundle = fr.discover(root)
        self.assertEqual(len(bundle.results), 1)
        self.assertEqual(bundle.results[0].status, fr.FAILED)
        self.assertEqual(bundle.results[0].message, "boom")

    def test_recursive_discovery_finds_nested_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(
                root,
                "nested/deep/vitest-ubuntu.json",
                [
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new md file and opens it",
                        "status": "passed",
                    }
                ],
            )
            write_junit(
                root,
                "desktop/deep/desktop-darwin.xml",
                [
                    {
                        "classname": "tests.e2e.test_desktop_save_restart",
                        "name": "test_seeded_workspace_opens_in_real_app",
                        "status": "skipped",
                        "message": "unsupported",
                    }
                ],
            )
            write_rust(root, "rust/logs/rust-ubuntu.log", [("tests::adds", "passed", "")])
            bundle = fr.discover(root)
        self.assertEqual(len(bundle.files), 3)
        self.assertEqual(len(bundle.results), 3)

    def test_rust_log_ok_failed_and_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_rust(
                root,
                "rust-ubuntu.log",
                [
                    ("tests::adds", "passed", ""),
                    ("tests::fails_on_purpose", "failed", "assertion `left == right` failed"),
                    ("tests::opt_in", "skipped", ""),
                ],
            )
            bundle = fr.discover(root)
        results = {r.name: r for r in bundle.results}
        self.assertEqual(results["tests::adds"].status, fr.PASSED)
        self.assertEqual(results["tests::fails_on_purpose"].status, fr.FAILED)
        self.assertIn("assertion `left == right` failed", results["tests::fails_on_purpose"].message)
        self.assertEqual(results["tests::opt_in"].status, fr.SKIPPED)
        self.assertEqual(results["tests::adds"].platform, "Ubuntu")

    def test_unreadable_artifacts_are_not_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vitest-bad.json").write_text("nope", encoding="utf-8")
            (root / "desktop-bad.xml").write_text("<testsuites/>", encoding="utf-8")
            (root / "rust-bad.log").write_text("error[E0425]: cannot find value", encoding="utf-8")
            report = render(root)
        self.assertIn("not valid JSON", report)
        self.assertIn("JUnit report contains no test cases", report)
        self.assertIn("cargo test produced no test results", report)
        self.assertIn("**Overall:** **FAIL**", report)
        self.assertNotIn("**Overall:** **PASS**", report)

    def test_valid_json_with_no_cases_is_empty_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vitest-empty.json").write_text(
                '{"numTotalTests": 0, "testResults": []}', encoding="utf-8"
            )
            report = render(root)
        self.assertIn("| JavaScript (Vitest) | 1 | — | 0 | 0 | 0 | 0 | **unreadable** |", report)
        self.assertNotIn("**Overall:** **PASS**", report)


# ---------------------------------------------------------------------------
# Platform de-duplication
# ---------------------------------------------------------------------------


class PlatformTests(unittest.TestCase):
    def test_same_tests_on_two_platforms_count_once(self):
        entries = [
            {
                "file": "tests/integration/documents.test.js",
                "name": "document CRUD createFile() creates a new md file and opens it",
                "status": "passed",
            },
            {
                "file": "tests/integration/documents.test.js",
                "name": "document CRUD createFile() appears in file list",
                "status": "passed",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(root, "vitest-ubuntu-latest.json", entries)
            write_vitest(root, "vitest-windows-latest.json", entries)
            report = render(root)
        create = row_for(report, "Create")
        self.assertEqual(create[3:8], ["3", "2", "0", "0", "1"])
        self.assertEqual(create[8], "Ubuntu, Windows")
        suite_row = next(
            line for line in report.splitlines() if line.startswith("| JavaScript (Vitest) |")
        )
        cells = [part.strip() for part in suite_row.strip("|").split("|")]
        self.assertEqual(cells[1], "2")  # evidence files
        self.assertEqual(cells[2], "Ubuntu, Windows")
        self.assertEqual(cells[3], "2")  # unique tests, not 4
        self.assertNotIn("Ubuntu: passed<br>Ubuntu: passed", report)

    def test_duplicate_artifacts_from_one_platform_do_not_inflate(self):
        entries = [
            {
                "file": "tests/integration/documents.test.js",
                "name": "document CRUD createFile() creates a new md file and opens it",
                "status": "passed",
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_vitest(root, "vitest-ubuntu-1.json", entries)
            write_vitest(root, "vitest-ubuntu-2.json", entries)
            report = render(root)
        suite_row = next(
            line for line in report.splitlines() if line.startswith("| JavaScript (Vitest) |")
        )
        cells = [part.strip() for part in suite_row.strip("|").split("|")]
        self.assertEqual(cells[1], "2")
        self.assertEqual(cells[2], "Ubuntu")
        self.assertEqual(cells[3], "1")

    def test_skipped_desktop_run_is_not_a_pass(self):
        cases = [
            {
                "classname": "tests.e2e.test_desktop_save_restart",
                "name": "test_seeded_workspace_opens_in_real_app",
                "status": "skipped",
                "message": "tauri-driver exits on macOS",
            },
            {
                "classname": "tests.e2e.test_desktop_save_restart",
                "name": "test_save_then_restart_round_trips_through_disk",
                "status": "skipped",
                "message": "tauri-driver exits on macOS",
            },
            {
                "classname": "tests.e2e.test_external_reload",
                "name": "test_notice_reload_targets_its_own_file_and_preserves_the_other",
                "status": "skipped",
                "message": "tauri-driver exits on macOS",
            },
            {
                "classname": "tests.e2e.test_reference_conflict",
                "name": "test_keep_my_edits_overwrites_the_external_version",
                "status": "skipped",
                "message": "tauri-driver exits on macOS",
            },
            {
                "classname": "tests.e2e.test_reference_conflict",
                "name": "test_reload_from_disk_keeps_the_external_version",
                "status": "skipped",
                "message": "tauri-driver exits on macOS",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_junit(root, "desktop-darwin.xml", cases, hostname="Mac")
            report = render(root)
        typing = row_for(report, "Typing paragraphs")
        self.assertEqual(typing[3:8], ["1", "0", "0", "1", "0"])
        self.assertEqual(typing[-1], "**Skipped**")
        self.assertIn("| Desktop E2E (pytest) | 1 | macOS | 5 | 0 | 0 | 5 | **all skipped** |", report)
        self.assertIn("### Skipped tests (not passes)", report)
        self.assertIn("tauri-driver exits on macOS", report)
        self.assertNotIn("**Overall:** **PASS**", report)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "functional_report.py"), *args],
            capture_output=True,
            text=True,
            cwd=REPO,
        )

    def test_cli_writes_report_and_links_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evidence"
            root.mkdir()
            write_vitest(
                root,
                "vitest-ubuntu.json",
                [
                    {
                        "file": "tests/integration/documents.test.js",
                        "name": "document CRUD createFile() creates a new md file and opens it",
                        "status": "passed",
                    }
                ],
            )
            output = Path(tmp) / "nested" / "report.md"
            result = self.run_cli(
                "--input",
                str(root),
                "--output",
                str(output),
                "--sha",
                "abc1234",
                "--run-url",
                "https://github.com/Canonical-AI/canonic/actions/runs/99",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
        self.assertIn("abc1234", text)
        self.assertIn("https://github.com/Canonical-AI/canonic/commit/abc1234", text)
        self.assertIn("https://github.com/Canonical-AI/canonic/actions/runs/99", text)
        self.assertIn("2026-", text)

    def test_cli_rejects_missing_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.md"
            result = self.run_cli(
                "--input",
                str(Path(tmp) / "does-not-exist"),
                "--output",
                str(output),
                "--sha",
                "abc1234",
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(output.exists())
            self.assertIn("not a directory", result.stderr)

    def test_run_url_is_html_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "report.md"
            result = self.run_cli(
                "--input",
                str(root),
                "--output",
                str(output),
                "--sha",
                "abc1234",
                "--run-url",
                "https://example.com/run?a=1&b=2",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
        self.assertIn("a=1&amp;b=2", text)


# ---------------------------------------------------------------------------
# Optional real previous artifact
# ---------------------------------------------------------------------------


class RealEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = os.environ.get("CANONIC_REAL_EVIDENCE", "")
        cls.root = Path(raw) if raw else None

    def setUp(self):
        if not self.root or not self.root.is_dir():
            self.skipTest("set CANONIC_REAL_EVIDENCE to the previous run's evidence directory")

    def test_real_vitest_artifact_dedupes_to_359(self):
        root = self.root
        assert root is not None
        bundle = fr.discover(root)
        suite = fr.summarize_suite(bundle, fr.VITEST)
        self.assertGreaterEqual(len(suite.files), 1)
        self.assertEqual(suite.counts["total"], 359)
        self.assertEqual(suite.counts[fr.PASSED], 359)
        self.assertEqual(suite.counts[fr.FAILED], 0)
        create = fr.summarize_journey(
            next(j for j in fr.JOURNEYS if j.title == "Create"), bundle.results
        )
        self.assertEqual(create.verdict, "Partial")
        formatting = fr.summarize_journey(
            next(j for j in fr.JOURNEYS if j.title == "Formatting"), bundle.results
        )
        if any(r.suite == fr.DESKTOP for r in bundle.results):
            self.assertNotEqual(formatting.verdict, "No test")
        else:
            # The bold case is the only Formatting evidence and it is desktop-only.
            self.assertEqual(formatting.verdict, "Missing")
        missing_js = [
            ref.name
            for journey in fr.JOURNEYS
            for ref in journey.expected
            if ref.suite == fr.VITEST and fr.match_ref(ref, bundle.results).status == fr.MISSING
        ]
        self.assertEqual(missing_js, [])

    def test_real_report_keeps_no_test_rows(self):
        root = self.root
        assert root is not None
        bundle = fr.discover(root)
        report = fr.render_report(bundle, "83e1234", None, generated=FIXED)
        self.assertIn("359", report)
        # Formatting now has an expected case, so it can never render as 0 tests.
        self.assertNotIn("| Writer | [Formatting](#detail-formatting) | — | 0 |", report)
        if not any(r.suite == fr.DESKTOP for r in bundle.results):
            self.assertIn(
                "| Writer | [Formatting](#detail-formatting) | — | 1 | 0 | 0 | 0 | 1 | — | **Missing** |",
                report,
            )
        self.assertIn("| Writer | [Tables](#detail-tables) | — | 0 | 0 | 0 | 0 | 0 | — | **No test** |", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)