# Compta MA — On-Premise & Cloud Install Guide (Docker Compose)

One Docker Compose stack deploys **three containers**:
- **`db`**: PostgreSQL 16 (`pgdata` volume — holds all accounting, payroll, TVA, audit, and database-level immutability triggers)
- **`web`**: Django 5.2 + Gunicorn + built React SPA (`media` volume at `/data/media` — holds private INEO client uploads)
- **`caddy`**: Caddy 2 HTTPS reverse proxy (`caddy_data` volume — automatic TLS certificates + gzip)

---

## 1. Prerequisites
- Linux server/VM (Ubuntu 22.04/24.04 LTS or Debian 12 recommended; 2 vCPU, 4 GB RAM, 40+ GB SSD)
- **Docker Engine 24+** and **Docker Compose v2** (`docker compose version`)
- Ports **80** and **443** open on the cabinet LAN (or override via `HTTP_PORT` / `HTTPS_PORT` in `.env`)

---

## 2. First-Time Installation

```bash
git clone https://github.com/BouizemHamza/compta.ma.git compta-ma
cd compta-ma

# 1. Create production environment file (never commit .env)
cp .env.example .env

# 2. Generate a strong 64-char SECRET_KEY and strong POSTGRES_PASSWORD
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))"
```

Edit `.env` and set:
- `SECRET_KEY` (at least 50 random characters)
- `POSTGRES_PASSWORD` (strong unique password)
- `DEPLOY_MODE=onprem` (or `cloud` for multi-cabinet SaaS)
- `SITE_ADDRESS=compta.cabinet.local` (or your public domain, e.g. `compta.moncabinet.ma`)
- `ALLOWED_HOSTS=compta.cabinet.local,localhost,127.0.0.1`
- `CSRF_TRUSTED_ORIGINS=https://compta.cabinet.local`
- Optional SMTP settings if you want real invitation/INEO emails instead of console logs.

### Start the stack (builds frontend + backend, runs migrations automatically)
```bash
docker compose up -d --build --wait
docker compose ps
```
All three services (`db`, `web`, `caddy`) should show `Up (healthy)` / `Up`.

### Verify health and security settings
```bash
# Check /health/ through Caddy HTTPS (use -k for internal LAN self-signed cert)
curl -sk https://localhost/health/
# Expected: {"status": "ok"}

# Verify Django production security checks inside the container
docker compose exec web python manage.py check --deploy
# Expected: System check identified no issues (0 silenced).
```

### Create the initial administrator & first company
```bash
docker compose exec web python manage.py createsuperuser
```
Then open `https://<SITE_ADDRESS>/admin/` to create the `Cabinet` and first `Company`, and initialize its chart/journals/TVA codes:
```bash
docker compose exec web python manage.py init_company_ledger <15-DIGIT-ICE>
```
Afterward, invite collaborators and client portal users directly from the web UI under **Paramètres › Utilisateurs & rôles** (permission `manage_users`) and enable optional TOTP 2FA under **Paramètres › Sécurité & 2FA**.

---

## 3. HTTPS Modes (Caddy)
- **Cabinet intranet / VPN (default)**: `deploy/Caddyfile` contains `tls internal`. Caddy generates a local root CA automatically. Export the root CA once to trust it on office PCs:
  ```bash
  docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./compta-ma-ca.crt
  ```
- **Public domain (VPS / Cloud)**: Remove the `tls internal` line in `deploy/Caddyfile`, point DNS A/AAAA records to the server, and restart `docker compose restart caddy`. Caddy obtains and renews Let's Encrypt certificates automatically.
- **Plain HTTP on an isolated LAN (not recommended)**: Set `SECURE_COOKIES=0` in `.env` so browsers accept session/CSRF cookies without HTTPS.

---

## 4. Backups & Disaster Recovery

### Automated nightly backup (database + private INEO media + SHA-256 checksums)
Schedule in `crontab -e` (e.g. every night at 02:00):
```cron
0 2 * * * /opt/compta-ma/deploy/backup.sh >> /var/log/compta-backup.log 2>&1
```
- Backups are written to `backups/compta_YYYY-MM-DD_HHMM.tar.gz` (30-day local retention).
- **Always replicate `backups/` off the server** (NAS, encrypted external drive, or off-site S3/SFTP).

### Verify or restore a backup
```bash
# Restore PostgreSQL + /data/media (verifies SHA-256 first; requires --yes)
./deploy/restore.sh backups/compta_2026-12-12_0200.tar.gz --yes
```
Cabinet administrators can also verify archives or download snapshots (for SQLite or hosts with `pg_dump`) from **Paramètres › Sauvegarde & restauration**.

---

## 5. Upgrading an Existing Install
```bash
./deploy/backup.sh               # ALWAYS take a backup before upgrading
git pull
docker compose up -d --build --wait
```
`deploy/entrypoint.sh` runs `python manage.py migrate --noinput` automatically on startup before starting Gunicorn.

---

## 6. Troubleshooting
- **View logs**: `docker compose logs -f web` (or `db`, `caddy`)
- **Port 80/443 already in use**: Set `HTTP_PORT=8080` and `HTTPS_PORT=8443` in `.env` and update `CSRF_TRUSTED_ORIGINS`.
- **Login returns 429 Too Many Requests**: Login rate limiting (`LOGIN_RATE_LIMIT_MAX_ATTEMPTS=5` per 15 min) triggered; wait for `Retry-After` or adjust env vars if behind a shared NAT IP.
