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
echo "  Closing SHSAT Print Station"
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

before="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
before="${before:-0}"

echo "  Removing downloaded PDFs..."
rm -rf "$DATA/cache/files" "$DATA/cache/converted"
find "$DATA/cache" -name '*.part' -delete 2>/dev/null || true

# Keep only the newest Dropbox copy (the app points at it).
newest_dropbox="$(ls -1dt "$DATA"/cache/dropbox/*/ 2>/dev/null | head -n 1 || true)"
if [ -n "${newest_dropbox:-}" ]; then
  for folder in "$DATA"/cache/dropbox/*/; do
    [ -d "$folder" ] || continue
    [ "$folder" = "$newest_dropbox" ] && continue
    rm -rf "$folder"
  done
fi

# Old thumbnails: keep recent ones for fast browsing, drop stale ones.
find "$DATA/cache/thumbs" -type f -mtime +30 -delete 2>/dev/null || true

if [ -f "$DATA/server.log" ] && [ "$(stat -f%z "$DATA/server.log" 2>/dev/null || echo 0)" -gt 2000000 ]; then
  : > "$DATA/server.log"
fi

after="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
after="${after:-0}"
freed=$((before - after))
[ "$freed" -lt 0 ] && freed=0

echo ""
echo "  Stopped. Freed $((freed / 1024)) MB."
echo "  Still on disk: $((after / 1024)) MB (file index, thumbnails, Dropbox copy)."
echo ""
echo "  The next Start re-downloads only the files people actually print."
echo "  Your settings, admin key and library index are kept."
echo ""
read -r -p "  Press Return to close this window. " _
