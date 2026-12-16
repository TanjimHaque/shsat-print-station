#!/bin/bash
# Installer / launcher for Tanjim's Khan's Print Station.
#
# The GitHub repository is PRIVATE. Either download print-station.zip from the
# Releases page while signed in, or use a token:
#
#   TOKEN=ghp_...
#   curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw" \
#     "https://api.github.com/repos/TanjimHaque/tanjims-khans-printstation/contents/scripts/install.sh?ref=main" \
#     | PS_GITHUB_TOKEN=$TOKEN bash
#
# Installs to ~/Applications/shsat-print-station (first run), strips the macOS
# quarantine flag so nothing asks for Privacy & Security approval, and then runs
# the site in this Terminal tab. Closing the tab stops the site and deletes the
# PDFs downloaded for printing.
#
# Env switches:
#   PS_GITHUB_TOKEN  token with access to the private repo (optional; enables
#                    the authenticated one-liner)
#   PS_UPDATE=1      re-download the newest source (keeps config + data)
#   PS_NO_START=1    install only, do not start
#   PS_ZIP=path      install from a local zip (testing)
#   PS_INSTALL_DIR=/path
set -euo pipefail

TARGET="${PS_INSTALL_DIR:-$HOME/Applications/shsat-print-station}"
ZIP_URL="https://github.com/TanjimHaque/tanjims-khans-printstation/releases/latest/download/print-station.zip"
SOURCE_URL="https://api.github.com/repos/TanjimHaque/tanjims-khans-printstation/zipball/main"
NO_START="${PS_NO_START:-}"
UPDATE="${PS_UPDATE:-}"
TOKEN="${PS_GITHUB_TOKEN:-}"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "  Print Station targets macOS."
  exit 1
fi

if [ -x "$TARGET/.venv/bin/python" ] && [ -f "$TARGET/config.json" ] && [ -z "$UPDATE" ]; then
  echo "  Print Station is already installed at $TARGET"
else
  echo "  Installing Print Station into $TARGET"
  mkdir -p "$(dirname "$TARGET")"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT

  if [ -n "${PS_ZIP:-}" ]; then
    cp "$PS_ZIP" "$TMP/app.zip"
  elif [ -n "$TOKEN" ]; then
    echo "  Downloading the latest source (private repo)..."
    if ! curl -fL --retry 2 --connect-timeout 15 \
      -H "Authorization: Bearer $TOKEN" \
      -H "Accept: application/vnd.github+json" \
      -o "$TMP/app.zip" "$SOURCE_URL"; then
      echo "  Download failed. Check that the token has access to the repo."
      exit 1
    fi
  else
    echo "  Downloading the latest release..."
    if ! curl -fL --retry 2 --connect-timeout 15 -o "$TMP/app.zip" "$ZIP_URL"; then
      echo "  Download failed. The repository is private: download the release zip"
      echo "  while signed in to GitHub, or use PS_GITHUB_TOKEN."
      exit 1
    fi
  fi

  mkdir -p "$TMP/unpack"
  unzip -q "$TMP/app.zip" -d "$TMP/unpack"
  if [ -n "$TOKEN" ]; then
    SRC="$(find "$TMP/unpack" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  else
    SRC="$TMP/unpack/shsat-print-station"
  fi
  if [ -z "${SRC:-}" ] || [ ! -d "$SRC" ]; then
    echo "  The download did not contain the expected folder."
    exit 1
  fi

  # Keep an existing config + library/history when upgrading.
  if [ -d "$TARGET" ]; then
    if [ -f "$TARGET/config.json" ]; then
      cp "$TARGET/config.json" "$SRC/config.json"
    fi
    if [ -d "$TARGET/data" ]; then
      cp -R "$TARGET/data" "$SRC/data"
      rm -f "$SRC/data/server.pid" "$SRC/data/url.txt"
    fi
    rm -rf "$TARGET.old"
    mv "$TARGET" "$TARGET.old"
  fi

  mv "$SRC" "$TARGET"
  rm -rf "$TARGET.old"

  # Locally created/downloaded-by-curl files have no quarantine, but strip it
  # anyway so a copied folder behaves the same.
  xattr -dr com.apple.quarantine "$TARGET" 2>/dev/null || true
  chmod +x "$TARGET/Start Print Station.command" "$TARGET/Close Print Station.command" 2>/dev/null || true
  chmod +x "$TARGET"/scripts/*.sh "$TARGET"/scripts/*.command 2>/dev/null || true

  bash "$TARGET/scripts/setup.sh"
  echo "  Installed."
fi

echo ""
echo "  Next time, either run this command again or double-click:"
echo "      $TARGET/Start Print Station.command"
echo "  (it is created on this Mac, so macOS will not ask for approval)"
echo ""

if [ -n "$NO_START" ]; then
  exit 0
fi

exec bash "$TARGET/scripts/run-terminal.sh"
