#!/bin/bash
# Build the standalone macOS app + DMG.
#
# Needs a Python 3.12 with Tkinter and uv. Set PYTHON if your default python3
# does not have Tkinter (e.g. PYTHON=/path/to/python3.12 ./scripts/build-macos-app.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
APP_NAME="Tanjim's Khan's Print Station"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' portal/__init__.py)"
PYTHON="${PYTHON:-python3}"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "This build script is for macOS."; exit 1
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "Install uv first: https://docs.astral.sh/uv/"; exit 1
fi
if ! "$PYTHON" -c "import tkinter" >/dev/null 2>&1; then
  echo "The chosen Python ($PYTHON) has no Tkinter. Set PYTHON to a Tk-capable Python 3.12."; exit 1
fi

BUILD_VENV="$ROOT/.build-venv"
uv venv --clear --python "$PYTHON" "$BUILD_VENV"
uv pip install --python "$BUILD_VENV/bin/python" pyinstaller pypdf segno

rm -rf "$ROOT/build" "$ROOT/dist"
"$BUILD_VENV/bin/pyinstaller" --noconfirm --clean --windowed \
  --name "$APP_NAME" \
  --osx-bundle-identifier com.tanjimkhans.printstation \
  --icon "$ROOT/macapp/AppIcon.icns" \
  --paths "$ROOT" \
  --add-data "$ROOT/static:static" \
  --add-data "$ROOT/macapp/logo.png:macapp" \
  --collect-all pypdf \
  "$ROOT/macapp/app.py"

APP="$ROOT/dist/$APP_NAME.app"
PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 11.0" "$PLIST" 2>/dev/null || true
codesign --force --deep --sign - "$APP"

STAGE="$ROOT/dist/dmg"
mkdir -p "$STAGE"
rm -rf "$STAGE/$APP_NAME.app"
cp -R "$APP" "$STAGE/"
ln -sfn /Applications "$STAGE/Applications"
DMG="$ROOT/dist/Tanjim-Khans-Print-Station-$VERSION.dmg"
rm -f "$DMG"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null

echo ""
echo "App:  $APP"
echo "DMG:  $DMG"
echo "This app is ad-hoc signed, NOT notarized. First launch needs right-click > Open."
