#!/usr/bin/env bash
# Run the macOS XCTest desktop journey against a disposable copy of the app.
#
# Requires: Xcode, xcodegen (`brew install xcodegen`), python3, and an already
# built canonic.app (this script never invokes the Rust/Tauri build).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
APP="${CANONIC_APP:-$REPO_ROOT/src-tauri/target/release/bundle/macos/canonic.app}"
ROOT="${CANONIC_E2E_ROOT:-$SCRIPT_DIR/.runtime}"

if [[ -z "$ROOT" || "$ROOT" == "/" ]]; then
  echo "ERROR: refusing to use $ROOT as the E2E runtime directory." >&2
  exit 2
fi
if [[ ! -d "$APP" ]]; then
  echo "ERROR: app bundle not found: $APP" >&2
  echo "Build it first (npm run tauri build -- --bundles app) or set CANONIC_APP." >&2
  exit 2
fi
if ! command -v xcodegen >/dev/null; then
  echo "ERROR: xcodegen is required (brew install xcodegen)." >&2
  exit 2
fi

rm -rf "$ROOT"
mkdir -p "$ROOT"
cp -R "$APP" "$ROOT/CanonicE2E.app"
BUNDLE_ID="ai.canonic.e2e.$(printf '%s' "$ROOT" | shasum -a 256 | cut -c1-10)"
plutil -replace CFBundleIdentifier -string "$BUNDLE_ID" "$ROOT/CanonicE2E.app/Contents/Info.plist"
plutil -replace CFBundleName -string "Canonic E2E" "$ROOT/CanonicE2E.app/Contents/Info.plist"
plutil -replace CFBundleDisplayName -string "Canonic E2E" "$ROOT/CanonicE2E.app/Contents/Info.plist"
codesign --force --deep --sign - --preserve-metadata=entitlements "$ROOT/CanonicE2E.app"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister \
  -f "$ROOT/CanonicE2E.app"

cleanup() {
  pkill -f "$ROOT/CanonicE2E.app/" 2>/dev/null || true
}
trap cleanup EXIT
cleanup

python3 "$SCRIPT_DIR/seed.py" "$ROOT" >/dev/null
python3 -c '
import json, sys
root, out = sys.argv[1], sys.argv[2]
with open(out, "w", encoding="utf-8") as handle:
    handle.write("enum E2EPaths {\n")
    handle.write("    static let root = %s\n" % json.dumps(root))
    handle.write("    static let app = %s\n" % json.dumps(root + "/CanonicE2E.app"))
    handle.write("}\n")
' "$ROOT" "$SCRIPT_DIR/Tests/GeneratedE2EPaths.swift"

cd "$SCRIPT_DIR"
xcodegen generate >/dev/null
xcodebuild test \
  -project CanonicMacDesktopE2E.xcodeproj \
  -scheme CanonicMacDesktopE2E \
  -destination 'platform=macOS' \
  -derivedDataPath "$ROOT/DerivedData" \
  -resultBundlePath "$ROOT/TestResults.xcresult"

python3 - "$ROOT" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
expected = "# Editor smoke\n\nOriginal paragraph.\n\nDesktop save verified.\n"
neighbor = "# Neighbor\n\nThis document must not change.\n"
review = (root / "workspace" / "Review.md").read_text(encoding="utf-8")
other = (root / "workspace" / "Neighbor.md").read_text(encoding="utf-8")
assert review == expected, review
assert other == neighbor, other
print("PASS: on-disk bytes match after XCTest restart")
PY

echo "Runtime artefacts: $ROOT"
