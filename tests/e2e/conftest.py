"""Fixtures for the real-desktop E2E suite.

Everything the app can write lives under a pytest temporary directory:
``CANONIC_CONFIG_DIR`` for settings/recents and a seeded Git workspace for the
documents.  Nothing touches the developer's real profile, and no API key is
needed (the app skips first-run setup when config.json exists).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from scenario import seed_profile, seed_workspace
from tauri_webdriver import DesktopApp

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = REPO_ROOT / "src-tauri" / "target" / "release" / "canonic"


@pytest.fixture(scope="session")
def artefact_dir() -> Path:
    path = Path(
        os.environ.get("E2E_ARTIFACTS", REPO_ROOT / "tests" / "e2e" / "artifacts")
    )
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def work_root(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("canonic-e2e")


@pytest.fixture(scope="session")
def workspace(work_root: Path) -> Path:
    return seed_workspace(work_root / "workspace")


@pytest.fixture(scope="session")
def config_dir(work_root: Path, workspace: Path) -> Path:
    config_dir = work_root / "config"
    seed_profile(config_dir, workspace)
    return config_dir


@pytest.fixture(scope="session")
def app(work_root: Path, workspace: Path, config_dir: Path, artefact_dir: Path):
    if sys.platform != "linux":
        pytest.skip(
            "Tauri WebDriver E2E is supported on Linux (WebKitWebDriver) and "
            "Windows (Edge WebDriver) only; tauri-driver exits on macOS. "
            "Use the macOS XCTest path for this platform."
        )

    binary = Path(os.environ.get("CANONIC_BINARY", DEFAULT_BINARY)).resolve()
    desktop = DesktopApp(
        binary=binary,
        config_dir=config_dir,
        home_dir=work_root / "home",
        log_path=artefact_dir / "tauri-driver.log",
    )
    desktop.start()
    try:
        yield desktop
    finally:
        desktop.close()


@pytest.fixture(scope="session")
def review_file(workspace: Path) -> Path:
    return workspace / "Review.md"


@pytest.fixture(scope="session")
def neighbor_file(workspace: Path) -> Path:
    return workspace / "Neighbor.md"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if not report.failed or call.when != "call":
        return

    desktop = item.funcargs.get("app")
    if desktop is None or desktop.driver is None:
        return
    artefacts = item.funcargs.get("artefact_dir") or desktop.log_path.parent

    safe = item.name.replace("/", "_")
    shot = Path(artefacts) / f"{safe}.png"
    desktop.screenshot(shot)
    if shot.exists():
        report.sections.append(("screenshot", str(shot)))
    try:
        source = desktop.driver.page_source
        html_path = Path(artefacts) / f"{safe}.html"
        html_path.write_text(source, encoding="utf-8")
        report.sections.append(("page source", str(html_path)))
    except Exception:
        pass
