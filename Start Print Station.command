#!/bin/bash
# Starts the site in this Terminal tab. Closing the tab (or Ctrl-C) stops it
# and deletes the PDFs downloaded for printing.
cd "$(dirname "$0")"
exec bash "$PWD/scripts/run-terminal.sh"
