"""Small WebDriver harness for the real Canonic desktop binary.

The desktop shell is a Tauri application, so the browser is not reachable with a
normal browser driver.  Tauri ships ``tauri-driver``, an intermediary WebDriver
node that starts the platform native driver (WebKitWebDriver on Linux) and
launches the application binary.  This module owns that process plus the
Selenium session so tests never talk to a mocked bridge.

Supported hosts: Linux (WebKitWebDriver) and Windows (Edge WebDriver).  Tauri's
driver deliberately exits on macOS with "tauri-driver is not supported on this
platform"; macOS coverage belongs in XCTest, not here.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.options import ArgOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

# Stable UI anchors in src/components.  Kept in one place so a markup change is
# a single edit, not a hunt through the suite.
FILE_TREE = (By.CSS_SELECTOR, ".file-tree")
TREE_NODE_BY_LABEL = '//*[@role="treeitem" and @aria-label="File: {name}"]'
EDITOR = (By.CSS_SELECTOR, ".editor-content .ProseMirror")
SAVE_BUTTON = (By.XPATH, "//div[contains(@class,'editor-topbar')]//button[normalize-space()='Save']")
UNSAVED_LABEL = (By.CSS_SELECTOR, ".editor-topbar .unsaved-label")


class TauriOptions(ArgOptions):
    """Capabilities understood by tauri-driver (browserName ``wry``)."""

    def __init__(self, application: Path):
        super().__init__()
        self._binary_location = str(application)
        self.set_capability("browserName", "wry")
        self.set_capability("tauri:options", {"application": str(application)})


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_port(port: int, process: subprocess.Popen, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"tauri-driver exited early with code {process.returncode}; "
                "see the captured driver log"
            )
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"tauri-driver did not listen on 127.0.0.1:{port}")


def wait_until(predicate, timeout: float = 20.0, interval: float = 0.2, description: str = "condition"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout:.0f}s waiting for {description} (last={last!r})")


class DesktopApp:
    """One real app process, restarted only through a full driver teardown."""

    def __init__(
        self,
        binary: Path,
        config_dir: Path,
        home_dir: Path,
        log_path: Path,
        tauri_driver: str | None = None,
    ):
        self.binary = Path(binary).resolve()
        self.config_dir = Path(config_dir).resolve()
        self.home_dir = Path(home_dir).resolve()
        self.log_path = Path(log_path).resolve()
        self.tauri_driver = tauri_driver or shutil.which("tauri-driver") or ""
        self.driver = None
        self._driver_process: subprocess.Popen | None = None
        self._log_handle = None

    # -- environment -----------------------------------------------------
    def _environment(self) -> dict[str, str]:
        env = os.environ.copy()
        # Isolate every writable location.  CANONIC_CONFIG_DIR is the app's own
        # supported override; HOME keeps default paths out of the real profile.
        env["CANONIC_CONFIG_DIR"] = str(self.config_dir)
        env["HOME"] = str(self.home_dir)
        env["XDG_CONFIG_HOME"] = str(self.home_dir / ".config")
        # Software rendering under Xvfb; no GPU is present in CI.
        env["WEBKIT_DISABLE_COMPOSITING_MODE"] = "1"
        env["WEBKIT_DISABLE_DMABUF_RENDERER"] = "1"
        env["LIBGL_ALWAYS_SOFTWARE"] = "1"
        env["GDK_BACKEND"] = "x11"
        return env

    # -- lifecycle -------------------------------------------------------
    def start(self) -> "DesktopApp":
        if not self.binary.is_file():
            raise FileNotFoundError(
                f"desktop binary not found: {self.binary}. Build it first "
                "(npm run tauri build -- --no-bundle) or set CANONIC_BINARY."
            )
        if not self.tauri_driver:
            raise FileNotFoundError(
                "tauri-driver not found on PATH. Install it with "
                "`cargo install tauri-driver --locked`."
            )

        port = free_port()
        native_port = free_port()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = self.log_path.open("ab")
        self._driver_process = subprocess.Popen(
            [
                self.tauri_driver,
                "--port",
                str(port),
                "--native-port",
                str(native_port),
            ],
            env=self._environment(),
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
        )
        wait_for_port(port, self._driver_process)

        last_error = None
        for attempt in range(3):
            try:
                self.driver = webdriver.Remote(
                    command_executor=f"http://127.0.0.1:{port}",
                    options=TauriOptions(self.binary),
                )
                break
            except Exception as error:  # driver needs a moment after listening
                last_error = error
                time.sleep(1 + attempt)
        if self.driver is None:
            raise RuntimeError(f"could not create WebDriver session: {last_error}")

        self.driver.set_window_size(1280, 900)
        return self

    def close(self) -> None:
        if self.driver is not None:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
        if self._driver_process is not None:
            self._driver_process.terminate()
            try:
                self._driver_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._driver_process.kill()
                self._driver_process.wait(timeout=5)
            self._driver_process = None
        if self._log_handle is not None:
            self._log_handle.close()
            self._log_handle = None

    def restart(self) -> None:
        """Quit the real process, then launch it again with the same profile."""
        self.close()
        time.sleep(0.5)
        self.start()

    # -- UI helpers ------------------------------------------------------
    def _require_driver(self):
        if self.driver is None:
            raise RuntimeError("desktop session is not running")
        return self.driver

    def wait_for_workspace(self, timeout: float = 45.0) -> None:
        self._require_driver()
        WebDriverWait(self.driver, timeout).until(
            lambda d: d.find_elements(*FILE_TREE)
        )

    def open_document(self, name: str, timeout: float = 20.0) -> None:
        self._require_driver()
        # The tree labels rows with the display name, which omits ".md".
        stem = name[:-3] if name.endswith(".md") else name
        node = WebDriverWait(self.driver, timeout).until(
            lambda d: d.find_element(By.XPATH, TREE_NODE_BY_LABEL.format(name=stem))
        )
        node.click()
        WebDriverWait(self.driver, timeout).until(
            lambda d: d.find_elements(*EDITOR)
        )

    def editor_text(self) -> str:
        return self._require_driver().find_element(*EDITOR).text

    def editor_html(self) -> str:
        return self._require_driver().find_element(*EDITOR).get_attribute("innerHTML") or ""

    def save_button(self):
        return self._require_driver().find_element(*SAVE_BUTTON)

    def wait_unsaved(self, timeout: float = 10.0) -> None:
        WebDriverWait(self._require_driver(), timeout).until(
            lambda d: d.find_elements(*UNSAVED_LABEL)
        )

    def wait_saved(self, timeout: float = 20.0) -> None:
        WebDriverWait(self._require_driver(), timeout).until(
            lambda d: not d.find_elements(*UNSAVED_LABEL)
        )

    def append_paragraph(self, text: str) -> None:
        """Focus the ProseMirror surface, move the caret to the end, type.

        Selection is set through the DOM (reliable across WebKitWebDriver
        versions); the text itself is typed as real key events so ProseMirror's
        input pipeline, dirty tracking and save path all run.

        ProseMirror's trailing-node rule gives a document whose last block is
        not a paragraph (a brand-new file is one heading) an empty paragraph at
        the end.  That empty line *is* the paragraph the user would type into,
        so splitting it with Enter would leave a stray blank paragraph in the
        saved Markdown.  Press Enter only when the last block already holds
        text; otherwise type straight into the trailing empty paragraph.
        """
        driver = self._require_driver()
        editor = driver.find_element(*EDITOR)
        empty_tail = driver.execute_script(
            """
            const el = document.querySelector('.editor-content .ProseMirror');
            el.focus();
            const last = el.lastElementChild || el;
            const selection = window.getSelection();
            const range = document.createRange();
            range.selectNodeContents(last);
            range.collapse(false);
            selection.removeAllRanges();
            selection.addRange(range);
            return last.tagName === 'P' && !last.textContent.trim();
            """,
        )
        from selenium.webdriver.common.keys import Keys
        if not empty_tail:
            editor.send_keys(Keys.ENTER)
        editor.send_keys(text)

    def screenshot(self, path: Path) -> None:
        if self.driver is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.driver.save_screenshot(str(path))
        except Exception:
            pass
