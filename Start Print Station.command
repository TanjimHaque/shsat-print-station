#!/bin/bash
# Print Station - one double-click to set up (first time) and start the site.
# The site keeps running in the background after this window closes.
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
PY="$ROOT/.venv/bin/python"
DATA="$ROOT/data"
URL_FILE="$DATA/url.txt"
PID_FILE="$DATA/server.pid"

finish() {
  echo ""
  read -r -p "  Press Return to close this window. " _
}

fail() {
  echo ""
  echo "  $1"
  if [ -f "$DATA/server.log" ]; then
    echo "  ---- last lines of the log ----"
    tail -n 15 "$DATA/server.log" 2>/dev/null | sed 's/^/  /'
  fi
  finish
  exit 1
}

clear 2>/dev/null || true
echo ""
echo "  SHSAT Print Station"
echo "  ============================================================"

if [ ! -x "$PY" ] || ! "$PY" -c "import pypdf, segno" >/dev/null 2>&1; then
  echo "  First-time setup (this takes about a minute)..."
  bash "$ROOT/scripts/setup.sh" || fail "Setup did not finish."
fi
[ -f "$ROOT/config.json" ] || bash "$ROOT/scripts/setup.sh" || fail "Could not create config.json."
mkdir -p "$DATA"

# Already running?
if [ -f "$PID_FILE" ]; then
  old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [ -n "${old_pid:-}" ] && kill -0 "$old_pid" 2>/dev/null; then
    url="$(cat "$URL_FILE" 2>/dev/null || echo http://127.0.0.1:8080)"
    echo "  Already running at $url"
    [ -z "${PS_NO_BROWSER:-}" ] && open "$url" >/dev/null 2>&1
    finish
    exit 0
  fi
fi
rm -f "$PID_FILE" "$URL_FILE"

# Clear anything left over from earlier days that was not cleaned up.
find "$DATA/cache/files" "$DATA/cache/converted" -type f -mtime +2 -delete 2>/dev/null || true
find "$DATA/cache" -name '*.part' -mtime +1 -delete 2>/dev/null || true
if [ -f "$DATA/server.log" ] && [ "$(stat -f%z "$DATA/server.log" 2>/dev/null || echo 0)" -gt 2000000 ]; then
  : > "$DATA/server.log"
fi

echo "  Starting..."
nohup "$PY" "$ROOT/server.py" >> "$DATA/server.log" 2>&1 &
disown 2>/dev/null || true

for _ in $(seq 1 48); do
  [ -s "$URL_FILE" ] && break
  sleep 0.25
done

url=""
[ -s "$URL_FILE" ] && url="$(cat "$URL_FILE")"
if [ -z "$url" ]; then
  # Older installs do not write url.txt; find the server on its configured port.
  port="$("$PY" -c 'import json; print(json.load(open("config.json"))["port"])' 2>/dev/null || echo 8080)"
  for _ in $(seq 1 40); do
    if curl -fsS --max-time 1 "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
      url="http://127.0.0.1:${port}"
      break
    fi
    sleep 0.25
  done
fi
if [ -z "$url" ]; then
  fail "Print Station did not start."
fi
[ -z "${PS_NO_BROWSER:-}" ] && open "$url" >/dev/null 2>&1

"$PY" - "$url" <<'PY'
import json
import sys
import urllib.request

base = sys.argv[1]
try:
    with urllib.request.urlopen(base + "/api/health", timeout=8) as resp:
        health = json.load(resp)
    urls = health.get("urls", {})
    printer = health.get("printer", {})
    print("")
    print("  Local:    " + urls.get("local", base))
    print("  Branch:   " + urls.get("lan", "?"))
    print("  Bonjour:  " + urls.get("bonjour", "?"))
    print("  Printer:  " + printer.get("display", "?") + " (" + printer.get("state", "?") + ")")
    if health.get("admin_url"):
        print("  Admin:    " + urls.get("local", base) + health["admin_url"])
    print("")
    print("  Staff open the Branch or Bonjour address, or scan the QR in Share.")
except Exception as exc:
    print("")
    print("  The site is starting; open " + base)
    print("  (" + str(exc) + ")")
PY

echo "  ------------------------------------------------------------"
echo "  Keep this Mac awake while people are printing."
echo "  To stop it and free the downloaded files:"
echo "      double-click  Close Print Station.command"
echo ""
used="$(du -sh "$DATA/cache/files" 2>/dev/null | awk '{print $1}')"
echo "  Storage used by downloaded PDFs: ${used:-0 B}"
echo ""
finish
