#!/bin/bash
# Delete the PDFs downloaded for printing, keeping the index, thumbnails,
# settings and the per-source Dropbox copies. Called by Close and by the
# foreground runner when its Terminal tab is closed.
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
DATA="$ROOT/data"

before="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
before="${before:-0}"

rm -rf "$DATA/cache/files" "$DATA/cache/converted"
find "$DATA/cache" -name '*.part' -delete 2>/dev/null || true

# Dropbox copies are kept per source under cache/dropbox/<source>/ and pruned to
# the newest copy for each source by the server during sync. Do not delete them
# here: another configured source may still be using its copy.

find "$DATA/cache/thumbs" -type f -mtime +30 -delete 2>/dev/null || true

if [ -f "$DATA/server.log" ] && [ "$(stat -f%z "$DATA/server.log" 2>/dev/null || echo 0)" -gt 2000000 ]; then
  : > "$DATA/server.log"
fi

after="$(du -sk "$DATA" 2>/dev/null | awk '{print $1}')"
after="${after:-0}"
freed=$((before - after))
[ "$freed" -lt 0 ] && freed=0

echo "  Freed $((freed / 1024)) MB. Still on disk: $((after / 1024)) MB (index, thumbnails, Dropbox copies)."
