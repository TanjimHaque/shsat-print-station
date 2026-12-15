#!/bin/bash
# Print Station - double-click when the day is done.
# Stops the site and frees the PDFs it downloaded for printing.
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
DATA="$ROOT/data"
PID_FILE="$DATA/server.pid"
URL_FILE="$DATA/url.txt"

clear 2>/dev/null || true
echo ""
echo "  Closing Tanjim's Khan's Print Station"
echo "  ============================================================"

# If someone installed the old background service, stop it so it cannot restart.
launchctl bootout "gui/$(id -u)/com.printstation.server" >/dev/null 2>&1 || true

stopped=""
pid=""
if [ -f "$PID_FILE" ]; then
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
fi
if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 40); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.25
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL "$pid" 2>/dev/null || true
  fi
  stopped="yes"
fi

# Fallback: any server started from this folder.
for other in $(pgrep -f -- "$ROOT/server.py" 2>/dev/null || true); do
  kill -TERM "$other" 2>/dev/null || true
  stopped="yes"
done
sleep 0.5

rm -f "$PID_FILE" "$URL_FILE"

echo "  Removing downloaded PDFs..."
bash "$ROOT/scripts/cleanup-cache.sh"

echo ""
echo "  Stopped."
echo ""
echo "  The next Start re-downloads only the files people actually print."
echo "  Your settings, admin key and library index are kept."
echo ""
read -r -p "  Press Return to close this window. " _
