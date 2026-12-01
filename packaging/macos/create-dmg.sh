#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
APP_BUNDLE="$ROOT_DIR/dist/Shea.app"
ARCH="${1:-$(uname -m)}"
OUTPUT="$ROOT_DIR/dist/Shea-macos-${ARCH}.dmg"

if [[ ! -d "$APP_BUNDLE" ]]; then
    echo "Missing desktop app bundle: $APP_BUNDLE" >&2
    echo "Build it first with: pyinstaller --noconfirm --clean packaging/shea.spec" >&2
    exit 1
fi

mkdir -p "$ROOT_DIR/dist"
hdiutil create \
    -volname "Shea" \
    -srcfolder "$APP_BUNDLE" \
    -ov \
    -format UDZO \
    "$OUTPUT"

echo "Created $OUTPUT"