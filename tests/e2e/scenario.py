"""Disposable workspace/profile data for the desktop E2E journey."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REVIEW_SEED = "# Editor smoke\n\nOriginal paragraph.\n"
NEIGHBOR_SEED = "# Neighbor\n\nThis document must not change.\n"
SAVED_PARAGRAPH = "Desktop save verified."
EXPECTED_REVIEW = REVIEW_SEED + "\n" + SAVED_PARAGRAPH + "\n"


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def seed_workspace(root: Path) -> Path:
    """Create the smoke workspace from scripts/editor-smoke.mjs (no user data)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Review.md").write_text(REVIEW_SEED, encoding="utf-8")
    (root / "Neighbor.md").write_text(NEIGHBOR_SEED, encoding="utf-8")

    _git(root, "init", "-q")
    _git(root, "add", "--", "Review.md", "Neighbor.md")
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
        "Seed E2E workspace",
    )
    return root


def seed_profile(config_dir: Path, workspace: Path) -> None:
    """Write a valid profile so first-run setup is skipped without any API key."""
    config_dir.mkdir(parents=True, exist_ok=True)
    config = {
        "displayName": "Canonic E2E",
        "defaultWorkspacePath": str(workspace.parent),
        "telemetryEnabled": False,
        "autoUpdate": False,
        "autoShareWorkspace": False,
        "autoShareAllWorkspaces": False,
        "providers": [],
        "sharingDefaults": {"scope": "none", "permission": "view"},
    }
    (config_dir / "config.json").write_text(
        json.dumps(config, indent=2) + "\n", encoding="utf-8"
    )
    recents = {
        "recents": [
            {
                "path": str(workspace),
                "name": workspace.name,
                "openedAt": 1_700_000_000_000,
            }
        ]
    }
    (config_dir / "workspaces.json").write_text(
        json.dumps(recents, indent=2) + "\n", encoding="utf-8"
    )
