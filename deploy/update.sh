#!/usr/bin/env bash
# Safe update:  sudo bash /opt/invoice/deploy/update.sh
# Pulls new CODE only. instance/, output/, input/, logs/ and .env are git-ignored, so they are never touched.
set -euo pipefail
cd /opt/invoice
echo "Take a Hostinger snapshot and press 'Backup now' in the app BEFORE updating."
if [ -d .git ]; then
  sudo -u invoice git pull --ff-only
else
  echo "ZIP install: first unzip the new package over /opt/invoice (unzip -o new.zip -d /opt/invoice; chown -R invoice:invoice /opt/invoice), then run this again."
fi
sudo -u invoice .venv/bin/pip install -r requirements.txt
systemctl restart invoice
sleep 4
curl -fsS http://127.0.0.1:8000/api/health && echo " <- healthy" || { echo "HEALTH CHECK FAILED: journalctl -u invoice -n 50"; exit 1; }
