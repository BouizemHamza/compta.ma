# Compta MA — Developer Handoff & Implementation Log (Steps 7–10 + Hardening Items 1–7)

This document records everything implemented, verified, and left intentionally gated on official Moroccan accounting/fiscal/payroll confirmations so an expert developer can audit, test, and extend `compta-ma` immediately.

---

## 1. Environment & Quick Verification Commands

### Prerequisites
- Python virtualenv: `compta-ma/.venv` (Django 5.2, PostgreSQL driver, ReportLab, OpenPyXL, Playwright)
- Node/npm: `compta-ma/frontend` (React 18, TypeScript strict, Vite 5, Vitest 2)
- PostgreSQL 16 (Docker container `compta-pg` on `127.0.0.1:5433`, DB/user/password `compta`)

### Demo Accounts (`python manage.py demo_data`, idempotent)
All accounts share password **`demo-password-123`** on **`DEMO SARL (données fictives)`** (`Cabinet DEMO`):

| Email | Scope | Role | Key Permissions |
|---|---|---|---|
| `admin@demo.ma` | Cabinet | `SUPER_ADMIN` | All (`read`, `write`, `validate`, `close_period`, `manage_users`, `manage_master_data`, `payroll`, `upload`) |
| `expert@demo.ma` | Cabinet | `EXPERT_COMPTABLE` | `read`, `write`, `validate`, `close_period`, `manage_master_data`, `payroll`, `upload` (no `manage_users`) |
| `collab@demo.ma` | Cabinet | `COLLABORATEUR` | `read`, `write`, `upload` (no `validate`, no `payroll`, no `manage_users`) |
| `client@demo.ma` | Company | `AUDITEUR` | `read` only |
| `portail@demo.ma` | Company | `CLIENT_USER` | `upload` only (simplified INEO client portal, 403 on all accounting APIs) |

### Full Test Commands (Latest Verified Results)
```powershell
cd compta-ma

# 1. Verify no unmigrated model changes
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# 2. Apply migrations & verify idempotent demo seeding
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py demo_data
.\.venv\Scripts\python.exe manage.py demo_data

# 3. Full backend test suite on SQLite (plain single-process; --parallel requires optional `tblib` to pickle tracebacks on failure)
.\.venv\Scripts\python.exe manage.py test --noinput
# Verified on fresh venv (pip install -r requirements.txt): Ran 299 tests in 854.795s — OK (skipped=10 PG-trigger-only tests)

# 4. Full backend test suite on PostgreSQL 16 (runs all PG immutability triggers)
$env:DATABASE_URL="postgres://compta:compta@127.0.0.1:5433/compta"
.\.venv\Scripts\python.exe manage.py test --noinput
# Verified: Ran 299 tests — OK (0 skipped)

# 5. Production security audit (Django check --deploy)
$env:DEBUG="0"; $env:SECRET_KEY="<64+ char random key>"; $env:ALLOWED_HOSTS="compta.example.ma"; $env:SECURE_COOKIES="1"
.\.venv\Scripts\python.exe manage.py check --deploy
# Verified: System check identified no issues (0 silenced).

# 6. Backup & restore CLI (SQLite or PostgreSQL + private MEDIA_ROOT)
.\.venv\Scripts\python.exe manage.py backup_compta --output backups/test.tar.gz
.\.venv\Scripts\python.exe manage.py restore_compta backups/test.tar.gz --verify-only
.\.venv\Scripts\python.exe manage.py restore_compta backups/test.tar.gz --yes

# 7. Frontend unit tests, TypeScript check, and production build
cd frontend
npm run test        # Verified: 8 test files, 60 passed (60)
npm run build       # Verified: tsc --noEmit (0 errors) && vite build OK

# 8. End-to-end Playwright browser tests (run against a live runserver on http://127.0.0.1:8000)
cd ..
.\.venv\Scripts\python.exe e2e/run_step7_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_step8_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_step9_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_step10_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_hardening1_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_hardening2_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_hardening3_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_hardening4_test.py http://127.0.0.1:8000
.\.venv\Scripts\python.exe e2e/run_hardening6_test.py http://127.0.0.1:8000
```

---

## 2. Architecture Invariants (Verified Throughout)
1. **Exact decimal arithmetic**: `Decimal` / `NUMERIC(15,2)` in Python & PostgreSQL; integer cents / `BigInt` in TypeScript (`frontend/src/lib/money.ts`). No `float` anywhere in financial math.
2. **Immutability enforced in Python AND PostgreSQL triggers**:
   - Validated ledger entries & lines: `ledger/migrations/0002_*`
   - Analytic splits on validated lines: `ledger/migrations/0010_analytic_immutability_trigger.py`
   - Validated payslips & payslip lines: `payroll/migrations/0002_payslip_immutability_trigger.py`
   - Append-only audit log: `core/migrations/0002_auditlog_append_only.py`
3. **Single posting gateway**: All modules (`IMMO`, `TAX`, `REEVAL`, `PAIE`, `INEO`) create accounting entries exclusively via `ledger.services.create_entry(..., source_module=..., source_ref=...)` for idempotency and balance checks.
4. **No `eval` / no SQL injection**: Statement and payroll rubric formulas are evaluated by a safe hand-written recursive-descent parser (`statements/formula.py`).
5. **Tenant isolation & RBAC**: Every endpoint scopes to `companies_for(request.user)` (`404` on unknown/invisible company, `403` on missing permission, `401` on unauthenticated or deactivated user).
6. **No invented official data**: Official CGNC/DGI/CNSS schemas and legal rates are stored as dated/editable data (`CHECK` / `PLACEHOLDER` status) or behind explicit exporter interfaces that raise `"format officiel non fourni"`. See `docs/OPEN_QUESTIONS.md`.

---

## 3. Step-by-Step Summary of Completed Work

### Pre-Step 7 Fix — Migration Conflict Cleanup
- Removed a stray duplicate migration file (`core/migrations/0003_company_tva_only_company_tva_posting_mode.py`) that conflicted with `core/migrations/0003_company_tva_only.py`, restoring a clean migration graph across all apps.

---

### Step 7 — États financiers & Liasse fiscale (`statements` app)
**Goal**: Data-driven financial statements engine (Bilan, CPC, ESG, TFR) with N / N-1 comparatives, safe formula parser, consistency checks, editable versioned mappings, fiscal result capture, and Simpl-IS stub.

- **Backend**:
  - `statements/models.py` + `statements/migrations/0001_initial.py`: `StatementTemplate` (`kind`, `accounting_model` `NORMAL`/`SIMPLIFIE`, `valid_from`/`valid_to`), `StatementLine`, `FiscalResultAdjustment` (réintégrations / déductions).
  - `statements/formula.py`: Safe hand-written parser supporting `+ - * / ( )`, line references (`L("CODE")`), and ledger functions (`SOLDE_D`, `SOLDE_C`, `MVT_D`, `MVT_C`), with cycle detection, division-by-zero protection, and malicious-input rejection (no `eval`/`exec`).
  - `statements/services.py`: Computes statements from `trial_balance(..., include_closing=False)` for N and N-1, exposes line drill-down to accounts & entries, runs non-hidden consistency checks (`actif = passif`, `CPC = ledger result`, `ESG = CPC`, account coverage, balanced ledger, formula errors), and supports JSON/CSV template import/export.
  - `statements/data/placeholder_templates.json`: Clearly labelled `PLACEHOLDER` mapping used only by demo/tests (official templates ship empty).
  - `statements/exporter.py`: `SimplIsExporter` stub raising `"format officiel non fourni"`.
  - `api/statements_views.py` & `api/urls.py`: Template CRUD/import/export, statement computation, drill-down, PDF/XLSX/CSV export, fiscal result capture, annual ICE summary (reusing Step 6 TVA), Simpl-IS stub.
- **Frontend**:
  - `frontend/src/pages/EtatsFinanciers.tsx`, `ResultatFiscal.tsx`, `ModelesEtats.tsx`, `EtatIce.tsx`, `frontend/src/lib/statements.ts` + `statements.test.ts`.
  - Fixed stale line drill-down request when switching statement `kind` by keying `openLine` as `{kind, code}`.
- **Verification**:
  - Backend tests (`api/test_statements.py` + `statements/tests.py`): 248 total tests OK on SQLite & PostgreSQL 16.
  - Frontend: 48 Vitest passing.
  - Browser E2E: `e2e/run_step7_test.py` -> `STEP 7 BROWSER TEST OK`.
- **Open questions**: `Q22–Q25` in `docs/OPEN_QUESTIONS.md`.

---

### Step 8 — Analytic Accounting & Multi-Currency (`ledger` extension)
**Goal**: Analytic axes/sections/splits/keys with DB-level immutability + multi-currency with MAD accounting truth, dated rates, CSV/XLSX rate import, and year-end `REEVAL` (écarts de conversion).

- **Backend**:
  - `ledger/models.py` + migrations `ledger/migrations/0009_*` & `ledger/migrations/0010_analytic_immutability_trigger.py`:
    - `AnalyticAxis`, `AnalyticSection`, `AnalyticKey` / `AnalyticKeyLine`, `AnalyticSplit` (class 6/7 lines, sums to line amount to the cent; last split absorbs rounding; immutable once entry is validated in Python AND via PostgreSQL trigger).
    - `Currency`, `ExchangeRate` (dated rates to MAD), `LedgerSettings` FX revaluation accounts (`fx_conversion_asset_account` / `fx_conversion_liability_account`), `Account.default_analytic_section`.
  - `ledger/analytic.py`: Split validation/rounding, ventilation key application, analytic balance (reconciles with GL classes 6/7) and analytic grand livre + PDF/XLSX/CSV export.
  - `ledger/currency.py`: Dated rate lookup, all-or-nothing idempotent CSV/XLSX rate import, MAD rounding rule, year-end `REEVAL` draft proposal via `create_entry(..., source_module="REEVAL", ...)`, FX balances report by tiers.
  - `api/analytic_views.py`, `api/currency_views.py`, `api/urls.py`.
- **Frontend**:
  - Extended `frontend/src/pages/Saisie.tsx` (optional Analytique split dialog + Devises columns computing MAD in cents), `frontend/src/pages/Analytique.tsx`, `frontend/src/pages/Devises.tsx`, `frontend/src/lib/analyticCurrency.ts` + `analyticCurrency.test.ts`.
- **Verification**:
  - Backend tests (`api/test_analytic_currency.py` including PG trigger tests): 260 total tests OK on SQLite & PostgreSQL 16.
  - Frontend: 52 Vitest passing.
  - Browser E2E: `e2e/run_step8_test.py` -> `STEP 8 BROWSER TEST OK`.
- **Open questions**: `Q26`, `Q26b`, `Q27` in `docs/OPEN_QUESTIONS.md`.

---

### Step 9 — PAIE / Payroll (`payroll` app)
**Goal**: Complete Moroccan payroll engine with dated legal parameter tables (`CHECK` status until expert sign-off), dedicated `'payroll'` permission, audited payslip reads, immutable validated payslips, balanced `PAIE` accounting posting, and PDF/CSV/XLSX outputs.

- **Backend**:
  - `payroll/models.py` + `payroll/migrations/0001_initial.py` + `payroll/migrations/0002_payslip_immutability_trigger.py`: `Employee`, `SalaryElement` (supports safe formula rubrics via `statements/formula.py`), `Advance`, `PayrollParameterSet` (dated, versioned, `CHECK`/`CONFIRMED`), `PayrollAccountMapping`, `PayrollPeriod` (`OPEN` -> `CALCULATED` -> `VALIDATED` -> `POSTED`), `PayrollVariable`, `Payslip`, `PayslipLine` (immutable once validated in Python AND PostgreSQL trigger).
  - `payroll/engine.py`: Pure `Decimal` calculation engine (gross, ancienneté, overtime 25/50/100%, unpaid absence, mid-month proration, STC basics, CNSS with ceiling, AF, AMO, TFP, CIMR, two-tier frais professionnels + annual cap, IR brackets, family deduction, advances repayment, net-to-gross reverse simulation).
  - `payroll/seed.py`: Seeds 2026 parameters & account mappings explicitly tagged `CHECK` with source notes from `docs/REFERENCE_DATA_STATUS.md`.
  - `payroll/services.py` & `payroll/reports.py`: Period lifecycle, idempotent balanced DRAFT entry via `create_entry(..., source_module="PAIE", source_ref=str(period.id))`, Bulletin de paie PDF with YTD cumulatives, Journal de paie, État récapitulatif, Ordre de virement, État mensuel IR.
  - `payroll/exporters.py`: `CnssDamancomExporter` (BDS) and `SimplIrExporter` (État 9421) stubs raising `"format officiel non fourni"`.
  - `api/payroll_views.py`: Strictly enforces `'payroll'` permission (`403` for collaborateurs without it) and logs an `AuditLog` entry on every payslip read.
- **Frontend**:
  - `frontend/src/pages/PaieSalaries.tsx`, `PaieCalcul.tsx`, `PaieBulletins.tsx`, `PaieParametres.tsx` (with persistent warning banner while parameter set status is `CHECK`), `frontend/src/lib/payroll.ts` + `payroll.test.ts`.
- **Verification**:
  - Backend tests (`payroll/tests.py` with **15 hand-computed golden payslips** + `api/test_payroll.py` + PG trigger tests): 282 total tests OK on SQLite & PostgreSQL 16.
  - Frontend: 54 Vitest passing.
  - Browser E2E: `e2e/run_step9_test.py` -> `STEP 9 BROWSER TEST OK`.
- **Open questions**: `Q28–Q31` in `docs/OPEN_QUESTIONS.md`.

---

### Step 10 — INEO: Pre-Accounting, OCR & Client Portal (`ineo` app)
**Goal**: Private client document upload portal, accountant inbox with side-by-side preview & extraction, pluggable OCR, explainable account suggestions, idempotent DRAFT entry proposal, bank hand-off, and email notifications.

- **Backend**:
  - `core/models.py`: Tightened `Role.CLIENT_USER` to `{"upload"}` ONLY (blocks all accounting endpoints with `403`).
  - `ineo/models.py` + `ineo/migrations/0001_initial.py`: `IneoSettings`, `Document` (`uniq_ineo_doc_company_hash`), `DocumentComment`.
  - `ineo/storage.py`: Private storage under `MEDIA_ROOT/<company_id>/` (never served via static URL), path traversal guard, size limit (`INEO_MAX_UPLOAD_MB`), extension + magic-byte validation (`pdf`, `jpg/jpeg`, `png`, `xlsx`, `csv`), SHA-256 duplicate detection per company, pluggable `VirusScanner` (`NoOpVirusScanner` default).
  - `ineo/ocr.py`: `OcrEngine` interface, `ManualOcrEngine` (default), optional lazy `TesseractOcrEngine`, `parse_ocr_text` regex heuristics, disabled `EXTERNAL` provider guard.
  - `ineo/services.py`: Upload, comments, assign, reject (with mandatory reason), extraction validation (15-digit ICE, `HT + TVA = TTC`, open FY date, duplicate invoice number per supplier, active TVA rate), frequency-based explainable imputation suggestions, 1-click tiers creation, idempotent balanced DRAFT entry via `create_entry(..., source_module="INEO", source_ref=str(doc.id), validate=False)` (prioritizing `DEDUCTIBLE_CHARGES` on class 6 accounts), Step 4 bank statement preview hand-off, console email notifications on reject/post, cabinet-wide pending reminders.
  - `ineo/signals.py`: Audit trail + automatic status sync (`Entry` validated -> `Document.POSTED` + email; draft `Entry` deleted -> `Document.IN_TREATMENT`).
  - `api/ineo_views.py`: Authenticated download with `@xframe_options_sameorigin` for inline preview, strict `CLIENT_USER` isolation.
- **Frontend**:
  - `frontend/src/pages/ClientPortal.tsx` (portal-only layout when `isPortalOnly(permissions)`), `IneoInbox.tsx`, `IneoTraitement.tsx` (side-by-side preview + extraction + OCR + validation + suggestion + draft proposal), `IneoAttente.tsx`, `IneoParametres.tsx`, `frontend/src/lib/ineo.ts` + `ineo.test.ts`.
- **Verification**:
  - Backend tests (`api/test_ineo.py`): 286 total tests OK on SQLite & PostgreSQL 16.
  - Frontend: 57 Vitest passing.
  - Browser E2E: `e2e/run_step10_test.py` (client uploads & comments -> accountant treats & proposes draft -> validates -> client sees `Comptabilisée`) -> `STEP 10 BROWSER TEST OK`.
- **Open questions**: `Q32`, `Q33` in `docs/OPEN_QUESTIONS.md`.

---

### Hardening Item (1) — Users & Roles Administration (`manage_users`)
**Goal**: Full users/roles administration screen (invite, cabinet & company role management, extra permissions, deactivate/reactivate) protected by permission `manage_users`.

- **Backend**:
  - `core/models.py` + `core/migrations/0004_userinvitation.py`: Added `ALL_PERMISSIONS` constant and `UserInvitation` model (72h expiry, SHA-256 token hash only — raw token never stored in DB).
  - `core/user_admin.py`: Pure service layer enforcing tenant scoping (only users in the active company/cabinet), anti-escalation (non-superusers cannot edit superusers; company-only `manage_users` delegates cannot assign `CABINET` roles or `SUPER_ADMIN`), self-lockout prevention (admin cannot deactivate themselves or remove their own `manage_users` right), Django password validation on invite acceptance, email delivery via `send_mail`, and full `AuditLog` coverage (`INVITE_USER`, `RESEND_INVITE`, `UPDATE_ROLE`, `REMOVE_ROLE`, `DEACTIVATE_USER`, `ACTIVATE_USER`, `ACCEPT_INVITE`).
  - `api/http.py` & `api/views.py`: Instant session lockout — deactivating an already logged-in user immediately returns `401` on their next API call and logs them out of `/api/auth/session/`.
  - `api/user_admin_views.py` & `api/urls.py`:
    - `GET /api/companies/<company_id>/admin/users/`
    - `POST /api/companies/<company_id>/admin/users/invite/`
    - `PUT /api/companies/<company_id>/admin/users/<user_id>/membership/`
    - `POST /api/companies/<company_id>/admin/users/<user_id>/active/`
    - `POST /api/companies/<company_id>/admin/users/<user_id>/resend-invite/`
    - `POST /api/auth/accept-invite/` (public token activation)
  - `demo_data.py`: Added `admin@demo.ma` (`Role.SUPER_ADMIN` on `Cabinet DEMO`).
- **Frontend**:
  - `frontend/src/pages/Utilisateurs.tsx` (mounted at `/parametres/utilisateurs` in `nav.ts` & `App.tsx`): shows permission-denied guard without `manage_users`, invite form with scope/role/extra-permissions + copyable activation link, inline cabinet/company role editor & removal, resend invite, deactivate/reactivate.
  - `frontend/src/pages/AcceptInvite.tsx` (mounted at `/accepter-invitation` when unauthenticated): password activation screen.
- **Verification**:
  - Backend tests (`api/test_user_admin.py`): **289 total tests OK** on **SQLite** (`skipped=10`) AND **PostgreSQL 16** (`0 skipped`).
  - Frontend: **57/57 Vitest passing**, `tsc --noEmit` 0 errors, `vite build` OK (`dist/assets/index-gIswT7ya.js`).
  - Browser E2E: `e2e/run_hardening1_test.py` (`expert@demo.ma` blocked -> `admin@demo.ma` invites -> invitee activates & logs in -> admin changes role & deactivates -> deactivated user rejected on login) -> **`HARDENING 1 BROWSER TEST OK`**.

---

### Hardening Item (2) — Cabinet Dashboard Across All Client Companies
**Goal**: Consolidated multi-company operational cockpit showing pending INEO documents, unvalidated accounting drafts, upcoming/overdue TVA deadlines, and monthly payroll status with strict RBAC and O(1) grouped queries.

- **Backend**:
  - `core/cabinet_dashboard.py`: Pure aggregation service using O(1) grouped queries (`Document`, `Entry`, `TvaDeclaration`, `Employee`, `PayrollPeriod`) across all companies where the user holds `'read'` permission (no N+1). Computes monthly/quarterly TVA due dates (default 20th of the following month) and urgency (`OK` / `OVERDUE` / `SOON` / `UPCOMING`). Strictly hides employee counts and payroll status (`restricted: true`) for companies where the user lacks `'payroll'`.
  - `api/cabinet_views.py` & `api/urls.py`: `GET /api/cabinet/dashboard/?as_of=YYYY-MM-DD` (`403` for `CLIENT_USER` with `'upload'` only).
- **Frontend**:
  - `frontend/src/pages/CabinetDashboard.tsx` (mounted at `/cabinet`, nav `"Vue cabinet"` under `Accueil`): KPI summary cards, search + TVA urgency + "à traiter uniquement" filters, reference date selector, and 1-click deep-link buttons switching active company (`setCompanyId`) and navigating to `/ineo/boite`, `/compta/ecritures`, `/tva/declarations`, `/paie/calcul`, or `/`.
- **Verification**:
  - Backend tests (`api/test_cabinet_dashboard.py`): **292 total tests OK** on **SQLite** (`skipped=10`) AND **PostgreSQL 16** (`0 skipped`).
  - Frontend: **57/57 Vitest passing**, `tsc --noEmit` 0 errors, `vite build` OK (`dist/assets/index-CRVWpIRp.js`).
  - Browser E2E: `e2e/run_hardening2_test.py` (`expert@demo.ma` checks KPIs/row + quick-jumps to INEO & Drafts; `collab@demo.ma` sees `"Restreint"` for payroll) -> **`HARDENING 2 BROWSER TEST OK`**.

---

### Hardening Item (3) — Login Hardening, Optional TOTP 2FA & `check --deploy`
**Goal**: Production-grade authentication security (rate limiting, password complexity policy, idle & absolute session timeouts, optional RFC 6238 TOTP 2FA) and zero warnings from `python manage.py check --deploy`.

- **Backend**:
  - `core/models.py` + `core/migrations/0005_user_totp_confirmed_at_user_totp_enabled_and_more.py`: Added `totp_secret`, `totp_enabled`, `totp_confirmed_at` on `User`.
  - `core/password_validators.py`: `ComplexityPasswordValidator` (10+ chars, uppercase, lowercase, digit) added alongside `UserAttributeSimilarityValidator`, `CommonPasswordValidator`, `NumericPasswordValidator`.
  - `core/security.py`: Cache-backed login & 2FA rate limiter (`LOGIN_RATE_LIMIT_MAX_ATTEMPTS=5` per IP+email, `LOGIN_RATE_LIMIT_IP_MAX_ATTEMPTS=20` per IP, `429 Too Many Requests` + `Retry-After` header), pure-stdlib RFC 6238 TOTP (`generate_totp_secret`, `totp_code`, constant-time `verify_totp` with ±1 step tolerance and anti-replay cache guard, `provisioning_uri`), plus audited `change_user_password`, `enable_totp`, `disable_totp`.
  - `core/middleware.py`: Server-side session idle timeout (`SESSION_IDLE_TIMEOUT_SECONDS=1800`, 30 min default; logs `SESSION_TIMEOUT` and immediately logs out stale sessions).
  - `config/settings.py`: Production security hardening (`SESSION_COOKIE_AGE=28800`, `SESSION_EXPIRE_AT_BROWSER_CLOSE=True`, `SESSION_COOKIE_HTTPONLY=True`, `SameSite=Lax`, `SECURE_CONTENT_TYPE_NOSNIFF=True`, `SECURE_REFERRER_POLICY="same-origin"`, `X_FRAME_OPTIONS="DENY"`, and when deployed with `DEBUG=0` + `SECURE_COOKIES=1`: `SECURE_SSL_REDIRECT=True` with `SECURE_REDIRECT_EXEMPT=[r"^health/$"]`, `SECURE_HSTS_SECONDS=31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS=True`, `SECURE_HSTS_PRELOAD=True`). Fixed all 3 `check --deploy` warnings (`W004`, `W008`, `W009`).
  - `api/views.py`, `api/security_views.py`, `api/urls.py`: Two-step 2FA login (`POST /api/auth/login/` -> `POST /api/auth/login/verify-2fa/`), `GET /api/auth/security/`, `POST /api/auth/change-password/`, `POST /api/auth/2fa/setup/`, `POST /api/auth/2fa/confirm/`, `POST /api/auth/2fa/disable/`.
- **Frontend**:
  - Updated `frontend/src/AppContext.tsx` & `frontend/src/pages/Login.tsx`: Seamless 2FA verification step when `requires_2fa: true`.
  - Added `frontend/src/pages/Securite.tsx` (`/parametres/securite`, nav `"Sécurité & 2FA"`): Password change with live policy rules, optional TOTP 2FA enrollment wizard (Base32 secret + `otpauth://` URI + 6-digit confirmation), and 2FA disable form.
- **Verification**:
  - `manage.py check --deploy` (with `DEBUG=0`, strong 64-char `SECRET_KEY`, `ALLOWED_HOSTS=compta.example.ma`, `SECURE_COOKIES=1`) -> **`System check identified no issues (0 silenced).`**
  - Backend tests (`api/test_security_hardening.py` including RFC 6238 golden vector `287082` at `t=59`, anti-replay, 429 rate limit, password policy, idle timeout, full 2FA lifecycle): **297 total tests OK** on **SQLite** (`skipped=10`) AND **PostgreSQL 16** (`0 skipped`).
  - Frontend: **57/57 Vitest passing**, `tsc --noEmit` 0 errors, `vite build` OK (`dist/assets/index-C0p7zlYt.js`).
  - Browser E2E: `e2e/run_hardening3_test.py` (weak password rejection -> TOTP 2FA setup & confirm -> logout -> 2-step login rejecting bad code & accepting live RFC 6238 code) -> **`HARDENING 3 BROWSER TEST OK`**.

---

### Hardening Item (4) — Backup & Restore (CLI + UI + Actual Restore Proof)
**Goal**: Self-contained, SHA-256-verified backup & restore covering both the database (SQLite online backup / PostgreSQL `pg_dump -Fc`) and private INEO `MEDIA_ROOT` files, with admin UI download/verification and a real destructive restore proof.

- **Backend & CLI**:
  - `core/backup.py`: Creates `.tar.gz` bundles containing `manifest.json`, DB dump (`sqlite3.Connection.backup()` for SQLite; `pg_dump -Fc` for PostgreSQL — native or `--docker-pg-container`), and all private `MEDIA_ROOT` files with per-file SHA-256 checksums. `verify_backup()` enforces tar path-traversal & symlink bans and validates every SHA-256 hash; `restore_backup()` verifies first, requires `force=True`, atomically replaces DB & media cleanly.
  - `core/management/commands/backup_compta.py` & `restore_compta.py`: Documented CLI commands (`--output`, `--verify-only`, `--yes`, `--docker-pg-container`).
  - Updated `deploy/backup.sh` & `deploy/restore.sh` to bundle both PostgreSQL dump AND `/data/media` with `sha256sum` verification and mandatory `--yes` restore confirmation.
  - `api/backup_views.py` & `api/urls.py`: Cabinet `SUPER_ADMIN` / `manage_users` endpoints `GET /admin/backup/status/`, `POST /admin/backup/download/` (audited via `BACKUP_DOWNLOAD`, sets `X-Backup-SHA256`), and `POST /admin/backup/verify/` (read-only archive integrity check).
- **Frontend**:
  - `frontend/src/pages/Sauvegarde.tsx` (`/parametres/sauvegarde`, nav `"Sauvegarde & restauration"`) + `downloadPost()` in `frontend/src/api.ts`: live counts, 1-click `.tar.gz` download, upload-and-verify widget, audit history table, and documented CLI restore instructions.
- **Actual Destructive Restore Proof (PostgreSQL 16 + SQLite)**:
  - **PostgreSQL 16 (`compta-pg` Docker container, throwaway DB `compta_restore_proof`)**:
    - Seeded `demo_data`: `BEFORE: {'companies': 1, 'entries': 39, 'entry_lines': 91, 'documents': 1, 'payslips': 2, 'audit_logs': 317} PDF_SHA: 1eb2361133d540ea`.
    - Ran `manage.py backup_compta --docker-pg-container compta-pg` + `manage.py restore_compta --verify-only` -> `Archive VALIDE`.
    - Destroyed everything (`DROP SCHEMA public CASCADE; CREATE SCHEMA public;` — dropped all 68 tables & functions — and deleted all media files -> `AFTER WIPE: pg_tables=0 media_files=0`).
    - Ran `manage.py restore_compta ... --yes --docker-pg-container compta-pg` -> `AFTER: {'companies': 1, 'entries': 39, 'entry_lines': 91, 'documents': 1, 'payslips': 2, 'audit_logs': 317} PDF_SHA: 1eb2361133d540ea` AND verified PostgreSQL immutability trigger still fires (`PG_TRIGGER_OK: validated entry ... is immutable (UPDATE not allowed)`).
  - **SQLite (`api/test_backup_restore.py`)**: Automated destructive restore test deletes SQLite file & media PDF, restores bit-for-bit, removes stray files, and rejects 1-byte tampered archives.
- **Verification**:
  - Backend tests (`api/test_backup_restore.py`): **299 total tests OK** on **SQLite** (`skipped=10`) AND **PostgreSQL 16** (`0 skipped`).
  - Frontend: **57/57 Vitest passing**, `tsc --noEmit` 0 errors, `vite build` OK (`dist/assets/index-BAuxUiss.js`).
  - Browser E2E: `e2e/run_hardening4_test.py` (`expert@demo.ma` blocked; `admin@demo.ma` downloads 127 KB `.tar.gz` and verifies it back via UI) -> **`HARDENING 4 BROWSER TEST OK`**.

---

### Hardening Item (5) — 1M Entry-Line Performance Pass & Indexes
**Goal**: Generate a realistic 1,000,000 `EntryLine` dataset (500,000 balanced entries across 2 fiscal years, 80 tiers, ~95% lettered, ~500 drafts) on PostgreSQL 16, measure BEFORE timings & `EXPLAIN (ANALYZE, BUFFERS)` plans, add targeted indexes & query optimizations, and re-measure AFTER timings.

- **Benchmark script**: `scripts/perf_1m_benchmark.py` (`--seed`, `--run`, `--explain`; not part of normal test suite).
- **Indexes added** (`ledger/models.py` + `ledger/migrations/0011_perf_indexes.py`):
  - `Entry`: `idx_entry_co_draft` (partial `status='DRAFT'`), `idx_entry_co_fy_jnl_dt_num`, `idx_entry_valid_fy_dt` (partial `status='VALIDATED' AND source_module <> 'CLOSING'`).
  - `EntryLine`: `idx_line_entry_pos`, `idx_line_unlet_co_acc` (partial `lettering IS NULL`), `idx_line_unlet_co_tp` (partial `lettering IS NULL AND third_party IS NOT NULL`), `idx_line_unrec_bank` (partial `bank_match IS NULL`), `idx_line_co_tax` (partial `tax_code IS NOT NULL`), plus PostgreSQL-only covering index `idx_line_pg_tb_cover ON ledger_entryline (company_id, entry_id, account_id) INCLUDE (debit, credit)`.
- **Query optimization** (`ledger/reports.py`): Skip redundant `entry__entry_date__lt=df` opening-balance scans in `general_ledger()` and `balance()` when `df <= fy.start_date`.
- **Real BEFORE vs AFTER Timings (PostgreSQL 16, 500,000 entries / 1,000,000 lines)**:

| Operation | BEFORE | AFTER | Speedup |
|---|---:|---:|---:|
| 1. `trial_balance` (FY26, 500k lines) | 1,534.1 ms | **552.0 ms** | **2.8×** |
| 2. `balance` report (Q1 2026) | 1,452.2 ms | **431.9 ms** | **3.4×** |
| 3. `grand_livre` (1 client, Q1 2026) | 1,426.3 ms | **292.7 ms** | **4.9×** |
| 4. `aged_balance` CLIENT (as_of 2026-06-30) | 1,483.6 ms | **647.6 ms** | **2.3×** |
| 5. `justificatif` de solde (1 client) | 1,281.8 ms | **366.7 ms** | **3.5×** |
| 6. `entries` list page 1 (FY26, journal VEN) | 29.0 ms (DB 2.26 ms) | **11.4 ms (DB 0.20 ms)** | **2.5× (11× DB)** |
| 7. Cabinet/dashboard `DRAFT` count | 176.4 ms (DB 131.9 ms) | **4.7 ms (DB 0.24 ms)** | **37× (554× DB)** |
| 8. Lettrage unlettered lines (1 client) | 210.0 ms (DB 162.7 ms) | **157.3 ms (DB 104.1 ms)** | **1.3× (1.6× DB)** |

- **Verification**:
  - Throwaway `compta_perf_1m` DB dropped after benchmarking.
  - `manage.py makemigrations --check --dry-run` -> `No changes detected`.
  - Full backend tests: **299 total tests OK** on **SQLite** (`skipped=10`) AND **PostgreSQL 16** (`0 skipped`).

---

### Hardening Item (6) — Arabic/RTL Pass & Keyboard/Accessibility Pass
**Goal**: Full French / Arabic (`FR` / `العربية`) switching with automatic `dir="rtl"` & `lang="ar"`, CSS logical properties, numeric LTR isolation, and keyboard/accessibility polish across the shell and main screens.

- **Frontend i18n & RTL**:
  - `frontend/src/lib/i18n.ts` + `frontend/src/lib/i18n.test.ts`: Typed FR/AR dictionary (70+ navigation, login, portal, dashboard, cabinet, saisie, entries, and balance labels) + `dirFor`, `normalizeLang`, `applyDocumentLang`, persisted in `localStorage` via `AppContext.tsx` (defaults to `fr`).
  - `frontend/src/app.css`: Upgraded physical left/right rules to CSS logical properties (`text-align: start/end`, `border-inline-start`, `margin-inline-start/end`, `padding-inline-start`, `inset-inline-start`), isolated `.num`, `.kpi-value`, `input.num`, and `code` with `direction: ltr; unicode-bidi: isolate` so negative MAD amounts and account codes never scramble in RTL, added Arabic system font stack, `.skip-link`, high-contrast `:focus-visible` outlines, and `@media (prefers-reduced-motion: reduce)`.
  - Wired language switcher (`data-testid="lang-toggle"`), skip-to-content link (`#main-content`), semantic `<aside>`/`<nav>`/`<main tabIndex={-1}>` landmarks, `aria-live="polite"` status banners, and `Escape` dialog dismissal into `Layout.tsx`, `Login.tsx`, `ClientPortal.tsx`, `Home.tsx`, `CabinetDashboard.tsx`, `Saisie.tsx`, `Entries.tsx`, and `Balance.tsx`.
- **Verification**:
  - Frontend tests: **`8 passed (8)` / `60 passed (60)`** Vitest tests; `tsc --noEmit` 0 errors; `vite build` OK (`dist/assets/index-Bfa7RT2N.js`, `dist/assets/index-CvEWip7K.css`).
  - Browser E2E (`e2e/run_hardening6_test.py`): Verified FR -> AR toggle (`lang="ar"`, `dir="rtl"`), sidebar flips right in RTL & left in LTR, zero horizontal overflow across Login/Dashboard/Cabinet/Saisie/Entries/Balance, numeric columns keep `direction: ltr`, skip-link focuses into viewport, and keyboard `Enter` switches back to FR LTR -> **`HARDENING 6 BROWSER TEST OK`**.

---

### Hardening Item (7) — Docker Compose Build/Boot Test & On-Premise Install Guide
**Goal**: Verify full 3-container Docker Compose build & boot (`db` + `web` + `caddy`), hit `/health/` and `/api/auth/session/` over HTTPS, verify `check --deploy` inside the live container, and publish a complete on-premise install guide.

- **Changes**:
  - `.dockerignore`: Added `.venv`, `media`, `staticfiles`, `*.log` to keep build context lean.
  - `Dockerfile`: Added `sed -i 's/\r$//' /entrypoint.sh` so Windows checkouts never fail Linux `/bin/sh` execution.
  - `docker-compose.yml`: Added `web` `/health/` healthcheck (`caddy` waits for `web: condition: service_healthy`), configurable `HTTP_PORT`/`HTTPS_PORT` (default `80`/`443`), and passthrough for security/email/upload env vars.
  - `.env.example`: Documented all security, session, rate-limit, port, and email env vars.
  - `docs/ONPREM_INSTALL.md` + `README.md`: Complete step-by-step on-premise & cloud deployment, HTTPS modes (`tls internal` CA export vs Let's Encrypt), backup/restore cron, upgrades, and troubleshooting.
- **Real Docker Compose Build & Boot Verification** (`docker compose -p compta_boot_test up -d --build --wait`):
  - Multi-stage image built (`node:22-slim` -> `vite build` -> `python:3.12-slim` -> `collectstatic` 127 files copied, 381 post-processed).
  - All 3 containers booted and passed healthchecks (`db` healthy, `web` healthy, `caddy` Up).
  - Inside `web`: `http://127.0.0.1:8000/health/` -> **`200 {"status": "ok"}`**.
  - Through **Caddy HTTPS** (`https://localhost:18443`):
    - `/health/` -> **`200`**, `Strict-Transport-Security: max-age=31536000; includeSubDomains; preload`, `{"status": "ok"}`
    - `/api/auth/session/` -> **`200`**, `{"authenticated": false, "user": null, "csrf": "..."}`
    - `/` -> **`200`**, built React SPA `index.html`
  - Inside live `web`: `python manage.py check --deploy` -> **`System check identified no issues (0 silenced).`**
  - Clean teardown with `docker compose -p compta_boot_test down -v`.

---

### Post-Review Fix — `requirements.txt` (`pypdf>=4.0`)
- Added missing `pypdf>=4.0` dependency to `requirements.txt` (used by PDF report assertions in `api/test_reports.py` and `api/test_step4.py`).
- Audited all non-stdlib imports across the Django codebase (`PIL` and `pytesseract` remain intentionally optional/lazy in `ineo/ocr.py`).
- Verified on a brand-new temporary virtualenv (`pip install -r requirements.txt` -> `python manage.py test --noinput`): **`Ran 299 tests in 854.795s — OK (skipped=10)`**.

---

### Reference-Data Update (2026-12-13) — Primary-Source 2026 Payroll & CIMR Confirmation
- Updated `payroll/seed.py`, `docs/REFERENCE_DATA_STATUS.md`, and `docs/OPEN_QUESTIONS.md` with primary-source citations and granular confirmation statuses (keeping 2026 isolated from the 2027 reform):
  - **IR 2026 → `CONFIRMED`** (`CGI 2026, Articles 59-I, 73-I, 74 — JO n°7465 bis du 16/12/2025, Dahir n°1-25-67 du 10/12/2025`): Art. 73-I brackets (with auditable continuity derivation of `somme à déduire`), Art. 74 family deduction (600 MAD/yr per dependent, cap 3,600 MAD/yr / max 6, deducted from tax), Art. 59-I frais professionnels (35% ≤ 78,000 MAD annual gross taxable, 25% above, cap 35,000 MAD/yr).
  - **CNSS 2026**: Allocations familiales (`6.40% / 0%` uncapped), Prestations court terme (`1.05% / 0.52%` cap 6,000 MAD), and Prestations long terme (`7.93% / 3.96%` cap 6,000 MAD) → **`CONFIRMED`** (`Fiche synthétique CNSS, ACAPS`, Dahirs n°1-59-148 & n°1-72-184; combined capped prestations = `8.98% / 4.48%`). AMO (`4.11% / 2.26%`), IPE (`0.38% / 0.19%` cap 6,000 MAD), and Formation professionnelle / TFP (`1.60% / 0%`) remain **`CHECK`** (convergent secondary sources, no primary decree obtained), so the overall seeded `PayrollParameterSet` remains `CHECK`.
  - **CIMR exercice 2025 → `CONFIRMED` (dated 2025, board-revised annually)** (`Rapport d'Activité Annuel 2025, CIMR`): salaire de référence `32.22 DH` (Art. 15 RGR), valeur du point à la liquidation `19.33 DH` (Art. 25 RGR), valeur du point en service `13.54 DH` (Décision CA mars 2025), revalorisation Option Capital `3.00%` (Art. 21 RGR). Contribution rates (%) stay contract-level config on `Employee`.
- Added 6 unit tests in `payroll/tests.py` verifying the seeded 2026 IR continuity, frais-pro 78,000 MAD threshold, CNSS branch totals/statuses, CIMR 2025 constants, and full gross-to-net / employer-cost calculations at `10,000 MAD/month` and `50,000 MAD/month`.
- Verified on a fresh temporary virtualenv (`pip install -r requirements.txt` -> `python manage.py test --noinput`): **`Ran 305 tests in 765.594s — OK (skipped=10)`**.

---

## 4. Project Status
All **10 core steps** and all **7 cross-cutting hardening items** are complete and verified. Remaining items before live Moroccan production launch are strictly official external data/specs requiring expert-comptable sign-off (listed below).

---

## 5. Checklist for the Expert Developer / Expert-Comptable Review
1. **Run tests on PostgreSQL 16** (not SQLite alone) to verify all 10 database-level immutability triggers (`ledger`, `analytic`, `payroll`, `audit`).
2. **Review security boundaries**:
   - `CLIENT_USER` (`portail@demo.ma`) cannot reach any ledger/TVA/payroll/statements endpoint (`403`) or other company's INEO files (`404`).
   - `COLLABORATEUR` (`collab@demo.ma`) cannot access `/payroll/*` (`403`) unless explicitly granted `extra_permissions=["payroll"]` via `/parametres/utilisateurs`.
   - `EXPERT_COMPTABLE` (`expert@demo.ma`) cannot access `/admin/users/*` (`403`) unless granted `manage_users`.
   - Deactivating a logged-in user immediately invalidates API access (`401`).
3. **Supply official Moroccan data before production** (tracked in `docs/OPEN_QUESTIONS.md` & `docs/REFERENCE_DATA_STATUS.md`):
   - Official CGNC chart CSVs (Normal & Simplifié)
   - Official financial statement templates (`Bilan`, `CPC`, `ESG`, `TFR`, 18 liasse tables) & Simpl-IS XML spec
   - Remaining `CHECK` payroll items (primary decrees for AMO/IPE/TFP, SMIG, payroll account mapping, 2027 reform), CNSS Damancom BDS spec, Simpl-IR État 9421 spec (2026 IR Art. 59-I/73-I/74, CNSS AF/CT/LT, and CIMR 2025 are now `CONFIRMED`)
   - Official Simpl-TVA XML spec & FEC column layout
   - Production SMTP, external OCR provider (if desired), and ClamAV daemon (if desired)
