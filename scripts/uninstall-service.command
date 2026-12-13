#!/bin/bash
# Remove the login service (the app and its data stay in place).
set -euo pipefail
LABEL="com.printstation.server"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
rm -f "$PLIST"
echo "  Print Station background service removed."
read -r -p "  Press Return to close..." _
