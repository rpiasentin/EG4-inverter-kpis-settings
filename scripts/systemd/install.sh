#!/usr/bin/env bash
set -euo pipefail

# Install systemd service unit files for the inverter app (user-level copy)
# Usage: sudo ./scripts/systemd/install.sh

DEST=/etc/systemd/system

echo "Installing unit files to $DEST ..."
install -m 0644 scripts/systemd/inverter-collector.service "$DEST/"
install -m 0644 scripts/systemd/inverter-web.service "$DEST/"
install -m 0644 scripts/systemd/inverter-settings-sync.service "$DEST/"

echo "Reloading systemd daemon ..."
systemctl daemon-reload

echo "Enable services (web + collector). Settings sync is optional."
systemctl enable inverter-web.service
systemctl enable inverter-collector.service

echo "To enable settings sync: systemctl enable inverter-settings-sync.service"
echo "Start services: systemctl start inverter-web.service inverter-collector.service"
echo "Check status: systemctl status inverter-web.service inverter-collector.service"

