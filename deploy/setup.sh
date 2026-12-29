#!/usr/bin/env bash
# One-time server setup (Ubuntu 22.04/24.04). Run as root, either:
#   from a ZIP package:  unzip it to /opt/invoice, then   bash /opt/invoice/deploy/setup.sh
#   from GitHub:         bash deploy/setup.sh https://github.com/OWNER/REPO.git
set -euo pipefail
REPO="${1:-}"
APP=/opt/invoice

apt-get update
apt-get install -y python3 python3-venv python3-pip git unzip ufw tesseract-ocr debian-keyring debian-archive-keyring apt-transport-https curl gpg
# Caddy (HTTPS reverse proxy)
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list
  apt-get update && apt-get install -y caddy
fi

id invoice >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin invoice
if [ ! -d "$APP/backend" ]; then            # code is not there yet: clone it (a ZIP package is unzipped here beforehand)
  [ -n "$REPO" ] || { echo "No code in $APP. Unzip the package into $APP, or pass the git URL."; exit 1; }
  git clone "$REPO" "$APP"
fi
cd "$APP"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
mkdir -p instance input/invoices output/gst_pdf output/excel output/reports logs
[ -f .env ] || { cp .env.example .env; echo ">>> EDIT /opt/invoice/.env now (database URL, secret key, APP_COOKIE_SECURE=1)"; }
chown -R invoice:invoice "$APP"; chmod 600 .env

cp deploy/invoice.service /etc/systemd/system/invoice.service
systemctl daemon-reload
systemctl enable invoice

# firewall: SSH + web only (the app itself listens on 127.0.0.1 only)
ufw allow OpenSSH; ufw allow 80/tcp; ufw allow 443/tcp; ufw --force enable
echo "Next: 1) edit .env  2) sudo -u invoice .venv/bin/python -m backend.manage init-db  3) ... create-admin  4) edit /etc/caddy/Caddyfile (see deploy/Caddyfile)  5) systemctl start invoice && systemctl reload caddy"
