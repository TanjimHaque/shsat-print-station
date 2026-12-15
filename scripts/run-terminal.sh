#!/bin/bash
# Foreground print station: runs the site in this Terminal tab and cleans up
# the downloaded PDFs when the tab is closed (or on Ctrl-C).
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
PY="$ROOT/.venv/bin/python"
DATA="$ROOT/data"

if [ ! -x "$PY" ] || ! "$PY" -c "import pypdf, segno" >/dev/null 2>&1; then
  echo "  First-time setup..."
  bash "$ROOT/scripts/setup.sh" || { echo "  Setup failed."; exit 1; }
fi
[ -f "$ROOT/config.json" ] || bash "$ROOT/scripts/setup.sh" || { echo "  Setup failed."; exit 1; }
mkdir -p "$DATA"

# Refuse to double-start: the second server would exit and its cleanup would
# delete a running instance's cache on the way out.
port="$("$PY" -c 'import json; print(json.load(open("config.json"))["port"])' 2>/dev/null || echo 8080)"
if "$PY" - "$port" <<'PY'
import json
import sys
import urllib.request

try:
    with urllib.request.urlopen(
        "http://127.0.0.1:" + sys.argv[1] + "/api/health", timeout=1.5
    ) as resp:
        data = json.load(resp)
    sys.exit(0 if data.get("ok") else 1)
except Exception:
    sys.exit(1)
PY
then
  echo "  Print Station is already running on this Mac."
  echo "  Close that window first (or quit the other copy), then start again."
  exit 1
fi

CLEANED=0
SERVER_PID=""

cleanup() {
  [ "$CLEANED" = 1 ] && return
  CLEANED=1
  echo ""
  if [ -n "${SERVER_PID:-}" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    for _ in $(seq 1 40); do
      kill -0 "$SERVER_PID" 2>/dev/null || break
      sleep 0.25
    done
    kill -0 "$SERVER_PID" 2>/dev/null && kill -KILL "$SERVER_PID" 2>/dev/null || true
  fi
  echo "  Stopping Print Station and removing today's downloaded files..."
  bash "$ROOT/scripts/cleanup-cache.sh"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

echo "  Tanjim's Khan's Print Station"
echo "  ============================================================"
"$PY" "$ROOT/server.py" &
SERVER_PID=$!

# Open the browser once the server has written its URL.
(
  for _ in $(seq 1 120); do
    [ -s "$DATA/url.txt" ] && break
    sleep 0.25
  done
  url=""
  [ -s "$DATA/url.txt" ] && url="$(cat "$DATA/url.txt")"
  if [ -z "$url" ]; then
    port="$("$PY" -c 'import json; print(json.load(open("config.json"))["port"])' 2>/dev/null || echo 8080)"
    url="http://127.0.0.1:${port}"
  fi
  [ -z "${PS_NO_BROWSER:-}" ] && open "$url" >/dev/null 2>&1
) &

echo "  Keep this tab open while people print."
echo "  Closing this tab (or Ctrl-C) stops the site and frees the downloaded PDFs."
echo ""

wait "$SERVER_PID"
