#!/bin/bash
# Double-click to start the print station.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

if [ ! -x "$ROOT/.venv/bin/python" ]; then
  echo "  Print Station is not installed yet."
  echo "  Double-click 'Install Print Station.command' first."
  read -r -p "  Press Return to close..." _
  exit 1
fi

PORT="$("$ROOT/.venv/bin/python" - <<'PY' 2>/dev/null
from portal import config
print(config.load("config.json")["port"])
PY
)"
PORT="${PORT:-8080}"

( sleep 2; open "http://127.0.0.1:${PORT}" >/dev/null 2>&1 || true ) &

cleanup() { echo ""; echo "  Print Station stopped."; }
trap cleanup EXIT

"$ROOT/.venv/bin/python" "$ROOT/server.py"
