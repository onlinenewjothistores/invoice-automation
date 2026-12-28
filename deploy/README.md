# Deploy on a Hostinger VPS (Ubuntu) with Supabase

Architecture: Browser -> HTTPS (Caddy) -> App (FastAPI, 127.0.0.1:8000) -> Supabase Postgres, plus the server disk for
PDFs and the DayBook (`input/ output/ instance/`).

## Before you start
1. Buy a Hostinger **VPS** (Ubuntu 22.04/24.04, 1-2 GB RAM). Business web hosting cannot run this app.
2. Point a domain/subdomain A record at the VPS IP (e.g. invoices.yourdomain.com).
3. In Supabase, make a **separate project for production** (not your test project). Copy its connection string
   (Project Settings -> Database -> Session pooler). Keep it private.
4. Turn on Hostinger weekly backups/snapshots.

## One-time setup (Hostinger "Browser terminal", as root)
    apt-get update && apt-get install -y git
    git clone https://github.com/onlinenewjothistores/invoice-automation.git /opt/invoice   # private: use a read-only deploy key or token
    bash /opt/invoice/deploy/setup.sh https://github.com/onlinenewjothistores/invoice-automation.git
    nano /opt/invoice/.env          # fill values from deploy/.env.production.example (APP_COOKIE_SECURE=1!)
    sudo -u invoice /opt/invoice/.venv/bin/python -m backend.manage init-db
    sudo -u invoice /opt/invoice/.venv/bin/python -m backend.manage create-admin <username>
    cp /opt/invoice/deploy/Caddyfile /etc/caddy/Caddyfile && nano /etc/caddy/Caddyfile   # put your domain
    systemctl start invoice && systemctl reload caddy
    curl http://127.0.0.1:8000/api/health

## Every update
1. In the app: Settings -> Backup -> **Backup now**; save the zip. Take a Hostinger snapshot.
2. `sudo bash /opt/invoice/deploy/update.sh`
3. Open the site, check login and one invoice.

## Rules
- `.env`, `instance/`, `output/`, `input/`, `logs/` are never in GitHub and are never touched by updates.
- Test changes on a second copy (another folder/port) before the live one.
- If something fails: `journalctl -u invoice -n 100 --no-pager` and `systemctl status invoice`.
- Tally: later, a small connector on the office PC; the server never reaches into the office network.
