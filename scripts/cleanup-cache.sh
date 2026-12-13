#!/bin/bash
# Delete the PDFs downloaded for printing, keeping the index, thumbnails,
# settings and the newest Dropbox copy. Called by Close and by the foreground
# runner when its Terminal tab is closed.
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
DATA="$ROOT/data"

before="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
before="${before:-0}"

rm -rf "$DATA/cache/files" "$DATA/cache/converted"
find "$DATA/cache" -name '*.part' -delete 2>/dev/null || true

newest_dropbox="$(ls -1dt "$DATA"/cache/dropbox/*/ 2>/dev/null | head -n 1 || true)"
if [ -n "${newest_dropbox:-}" ]; then
  for folder in "$DATA"/cache/dropbox/*/; do
    [ -d "$folder" ] || continue
    [ "$folder" = "$newest_dropbox" ] && continue
    rm -rf "$folder"
  done
fi

find "$DATA/cache/thumbs" -type f -mtime +30 -delete 2>/dev/null || true

if [ -f "$DATA/server.log" ] && [ "$(stat -f%z "$DATA/server.log" 2>/dev/null || echo 0)" -gt 2000000 ]; then
  : > "$DATA/server.log"
fi

after="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
after="${after:-0}"
freed=$((before - after))
[ "$freed" -lt 0 ] && freed=0

echo "  Freed $((freed / 1024)) MB. Still on disk: $((after / 1024)) MB (index, thumbnails, Dropbox copy)."
