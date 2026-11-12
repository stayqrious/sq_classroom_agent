#!/bin/sh
# Installs the agent as a systemd service (root, starts at boot, restarted if it stops).
#   sudo ./install.sh            install, next to the built sq-classroom binary
#   sudo ./install.sh uninstall  remove it and the Chrome policy it wrote
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
UNIT=/etc/systemd/system/sq-classroom.service

if [ "${1:-}" = "uninstall" ]; then
  systemctl disable --now sq-classroom.service 2>/dev/null || true
  [ -x /opt/sq-classroom/sq-classroom ] && /opt/sq-classroom/sq-classroom cleanup || true
  rm -rf /opt/sq-classroom "$UNIT" /var/lib/sq-classroom
  systemctl daemon-reload
  echo "Uninstalled."
  exit 0
fi

install -d -m 755 /opt/sq-classroom
install -m 755 "$HERE/sq-classroom" /opt/sq-classroom/sq-classroom
install -m 644 "$HERE/sq-classroom.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now sq-classroom.service
echo "Installed and started sq-classroom.service."
