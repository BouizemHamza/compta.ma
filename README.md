# compta-ma — unified Moroccan accounting platform (COMPTA + PAIE + TAX + INEO)

One Django modular monolith, one PostgreSQL database, installable on a client's local server
or in the cloud from the same Docker files.

**Status: steps 1 to 10 + hardening items 1 to 7 done — complete unified web application.** Covers accounting core ("saisie au kilomètre" with analytic ventilation & multi-currency), master data & year-end closing, reports with PDF/Excel/CSV export, lettrage & bank reconciliation, fixed assets, TVA (including TVA-only mode), financial statements (Bilan, CPC, ESG, TFR, Résultat fiscal, État ICE, editable versioned templates), payroll (PAIE with dated CHECK parameter tables, Bulletin PDF, net-to-gross simulator, balanced `PAI` posting), INEO (private document inbox, client portal for `CLIENT_USER`, pluggable OCR, explainable account suggestions, and DRAFT entry proposals), users/roles administration (`manage_users`), consolidated cabinet dashboard, login hardening (rate limiting, password policy, idle timeout, optional RFC 6238 TOTP 2FA), SHA-256 verified backup/restore, 1M-line performance indexes, Arabic/RTL & keyboard accessibility, and verified Docker Compose deployment. See `docs/IMPLEMENTATION_LOG.md`, `docs/ONPREM_INSTALL.md`, `docs/FEATURE_MAP.md`, and `docs/OPEN_QUESTIONS.md`.

## Run it on your computer (Windows, step by step)
Install once: **Python 3.12+** (tick "Add python.exe to PATH") and **Node.js 22 LTS**. Then open a terminal
(Windows key, type `cmd`, Enter) in the project folder and run these lines one by one:
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py demo_data
cd frontend
npm install
npm run build
cd ..
python manage.py runserver
```
Open **http://127.0.0.1:8000** and log in with `expert@demo.ma` / `demo-password-123` (demo data, fictional company).
Next times only: `.venv\Scripts\activate` then `python manage.py runserver`.
**After every update of the project files, run `python manage.py migrate` again, and `npm run build` in `frontend`**
(error "no such table" = you forgot `migrate`).
On Linux/macOS use `source .venv/bin/activate` instead of the `activate` line and `export DEBUG=1` if you want debug mode.
Real data: `python manage.py createsuperuser`, create a Company in `/admin/`, then `python manage.py init_company_ledger <ICE>`.
If you serve it over plain http on a LAN (not localhost), set `SECURE_COOKIES=0` or the browser will refuse the login cookie.

### Working on the interface (hot reload)
Terminal 1: `python manage.py runserver`. Terminal 2: `cd frontend && npm run dev`, open http://localhost:5173.

## Daily use in the admin
- **Entries -> select drafts -> action "Valider les écritures sélectionnées"** (numbers them, locks them).
- **Closing a year (Fiscal years -> actions, in this order):**
  1. *Clôturer provisoirement* (needs: no draft entries)
  2. *Créer l'exercice suivant (12 mois)*
  3. *2a. Générer l'écriture de clôture classes 6/7* and *2b. Générer les à-nouveaux* (drafts, can be repeated; *Rouvrir* undoes step 1 while they are drafts)
  4. *Verrouiller définitivement* - validates the closing entry, then the à-nouveaux; the year becomes read-only forever
- The seed command sets the result accounts to 1191 (profit) / 1199 (loss); change them in **Ledger settings** if the expert says otherwise.

## Tests
```bash
cd frontend && npm run test                              # interface logic (money, entry grid)
python manage.py test                                   # SQLite: Python-level rules + API
DATABASE_URL=postgres://user:pw@host:5432/db python manage.py test --noinput   # + database triggers
```
**Always run the PostgreSQL run before a release**: the trigger tests are skipped on SQLite.
Real-browser check (needs Playwright + Chrome, server running on demo data): `python e2e/run_browser_test.py`.

## Install at a client (local server or VPS)
Full step-by-step guide: **[docs/ONPREM_INSTALL.md](docs/ONPREM_INSTALL.md)**. Quick start (Docker + Docker Compose v2):
```bash
cp .env.example .env     # edit SECRET_KEY, POSTGRES_PASSWORD, SITE_ADDRESS...
docker compose up -d --build --wait
curl -sk https://localhost/health/
docker compose exec web python manage.py createsuperuser
```
- HTTPS: Caddy. Default is `tls internal` (own certificate, for intranet/VPN). For a public domain, remove that line in `deploy/Caddyfile`.
- Backups: schedule `./deploy/backup.sh` in cron (nightly) or run `python manage.py backup_compta`, **and copy `backups/` off the server**. Verify: `python manage.py restore_compta <file.tar.gz> --verify-only`. Restore: `./deploy/restore.sh <file.tar.gz> --yes` (Docker) or `python manage.py restore_compta <file.tar.gz> --yes`. Cabinet admins can also download & verify archives from **Paramètres › Sauvegarde & restauration**.
- Update: `git pull && docker compose up -d --build` (migrations run automatically).
- `DEPLOY_MODE=onprem` (single client) or `cloud` (multi-tenant).

## Layout
```
config/     settings, urls          core/    users, cabinets, companies, roles, audit log
ledger/     accounting core         assets/  fixed assets & depreciation
tva/        TVA engine & TVA-only   statements/ financial statements & safe formula engine
payroll/    PAIE engine & PDFs      ineo/    pre-accounting, OCR interface & client portal
api/        JSON API (session+CSRF) frontend/ React + TypeScript UI
deploy/     Caddyfile, scripts      docs/    spec, roadmap, backlog, open questions
e2e/        real-browser tests
```
## Not production-ready yet
Only a 16-account STARTER chart, clearly labelled PLACEHOLDER statement templates (demo/tests only), and CHECK-status 2026 payroll tables ship; official CGNC charts, DGI Simpl-TVA/Simpl-IS/Simpl-IR specs, CNSS Damancom BDS spec, official liasse mappings, production SMTP/OCR/ClamAV configuration, and PostgreSQL row-level security policies are still pending expert-comptable sign-off. See `docs/OPEN_QUESTIONS.md` and `docs/FEATURE_MAP.md`.
