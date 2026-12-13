#!/bin/bash
# Non-interactive setup shared by the simple Start script and the installer.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "  This app targets macOS."
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "  Installing uv (small Python installer)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "  Could not install uv. Install it from https://docs.astral.sh/uv/ and try again."
  exit 1
fi

if [ ! -x "$ROOT/.venv/bin/python" ]; then
  echo "  Creating the Python environment..."
  uv venv --python 3.12 "$ROOT/.venv"
fi
echo "  Installing dependencies..."
uv pip install --python "$ROOT/.venv/bin/python" -r "$ROOT/requirements.txt" >/dev/null

if [ ! -f "$ROOT/config.json" ]; then
  echo "  Creating config.json..."
  "$ROOT/.venv/bin/python" - <<'PY'
from portal import config
cfg = config.new_config()
config.save("config.json", cfg)
print("  Admin key:", cfg["access"]["admin_key"])
PY
fi
