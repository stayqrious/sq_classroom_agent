#!/bin/sh
# Installs the agent as a LaunchDaemon (root, starts at boot, restarted if it stops).
#   sudo ./install.sh            install, next to the built sq-classroom binary
#   sudo ./install.sh uninstall  remove it and the Chrome policy it wrote
set -eu
LABEL=com.stayqrious.classroom
DIR=/Library/StayQrious/Classroom
PLIST=/Library/LaunchDaemons/$LABEL.plist
HERE=$(cd "$(dirname "$0")" && pwd)

if [ "${1:-}" = "uninstall" ]; then
  launchctl bootout system "$PLIST" 2>/dev/null || true
  [ -x "$DIR/sq-classroom" ] && "$DIR/sq-classroom" cleanup || true
  rm -rf "$DIR" "$PLIST" "/Library/Application Support/StayQrious/Classroom"
  echo "Uninstalled."
  exit 0
fi

mkdir -p "$DIR" "/Library/Application Support/StayQrious/Classroom"
install -m 755 -o root -g wheel "$HERE/sq-classroom" "$DIR/sq-classroom"
install -m 644 -o root -g wheel "$HERE/$LABEL.plist" "$PLIST"
launchctl bootout system "$PLIST" 2>/dev/null || true
launchctl bootstrap system "$PLIST"
echo "Installed and started $LABEL."
