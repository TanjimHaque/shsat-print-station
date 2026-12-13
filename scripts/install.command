#!/bin/bash
# One-time setup for Print Station on a Mac.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

echo ""
echo "  Print Station - installer"
echo "  ============================================"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "  This app targets macOS. Linux/Windows support is not packaged yet."
  echo "  You can still run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

if [ ! -x "$ROOT/.venv/bin/python" ]; then
  if ! command -v uv >/dev/null 2>&1; then
    echo "  Installing uv (a small Python installer)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "  Could not install uv. Install it from https://docs.astral.sh/uv/ and re-run."
    exit 1
  fi
  echo "  Creating a private Python environment..."
  uv venv --python 3.12 "$ROOT/.venv"
  uv pip install --python "$ROOT/.venv/bin/python" -r "$ROOT/requirements.txt"
else
  echo "  Python environment already exists; refreshing dependencies..."
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$ROOT/.venv/bin/python" -r "$ROOT/requirements.txt"
  else
    "$ROOT/.venv/bin/python" -m pip install --quiet -r "$ROOT/requirements.txt" || true
  fi
fi

if [ ! -x "/Applications/LibreOffice.app/Contents/MacOS/soffice" ] && ! command -v soffice >/dev/null 2>&1; then
  echo ""
  echo "  Word/Excel files in the shared folders need LibreOffice to print."
  echo "  PDFs work without it."
  if command -v brew >/dev/null 2>&1; then
    read -r -p "  Install LibreOffice now with Homebrew? (y/N): " INSTALL_LO
    case "$INSTALL_LO" in
      [yY]*) brew install --cask libreoffice || echo "  LibreOffice install failed; PDFs still work." ;;
      *) echo "  Skipped. You can install it later from libreoffice.org." ;;
    esac
  else
    echo "  Install it later from libreoffice.org (optional; PDFs work without it)."
  fi
fi

if [ ! -f "$ROOT/config.json" ]; then
  echo "  Creating config.json..."
  "$ROOT/.venv/bin/python" - <<'PY'
from portal import config
cfg = config.new_config()
config.save("config.json", cfg)
print("  Admin key:", cfg["access"]["admin_key"])
PY
fi

chmod +x "$ROOT/scripts/"*.command 2>/dev/null || true
echo ""
echo "  Done. Double-click 'Start Print Station.command' to run."
echo "  Optional: double-click 'Install Background Service.command' so it"
echo "  starts automatically when you log in."
echo ""
read -r -p "  Press Return to close..." _
