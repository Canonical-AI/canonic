#!/usr/bin/env python3
"""Seed the disposable workspace/profile for the macOS XCTest run."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario import seed_profile, seed_workspace  # noqa: E402

root = Path(sys.argv[1]).resolve()
workspace = seed_workspace(root / "workspace")
seed_profile(root / "config", workspace)
(root / "home").mkdir(exist_ok=True)
print(workspace)
