#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
APP_DIR="$(mktemp -d "$DIST_DIR/shea-appimage.XXXXXX")"
chmod 755 "$APP_DIR"
trap 'rm -rf -- "$APP_DIR"' EXIT

mkdir -p \
    "$APP_DIR/usr/bin" \
    "$APP_DIR/usr/share/applications" \
    "$APP_DIR/usr/share/icons/hicolor/scalable/apps"
cp -R "$DIST_DIR/Shea/." "$APP_DIR/usr/bin/"
cp "$ROOT_DIR/packaging/linux/shea.desktop" "$APP_DIR/usr/share/applications/shea.desktop"
cp "$ROOT_DIR/src/shea/gui/web/favicon.svg" \
    "$APP_DIR/usr/share/icons/hicolor/scalable/apps/shea.svg"

cat > "$APP_DIR/AppRun" <<'APPRUN'
#!/usr/bin/env sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/Shea" "$@"
APPRUN

chmod +x "$APP_DIR/AppRun" "$APP_DIR/usr/bin/Shea"
cd "$DIST_DIR"
export DEPLOY_GTK_VERSION=3
linuxdeploy --appdir "$APP_DIR" --plugin gtk --output appimage
APPIMAGE_PATH="$(find "$DIST_DIR" -maxdepth 1 -type f -name '*.AppImage' -print -quit)"
if [[ -z "$APPIMAGE_PATH" ]]; then
    echo "linuxdeploy did not produce an AppImage." >&2
    exit 1
fi
mv "$APPIMAGE_PATH" "$DIST_DIR/Shea-Linux-x86_64.AppImage"