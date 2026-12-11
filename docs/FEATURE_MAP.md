# Feature map: what the reference software does vs. what we have

Sources: photos of the reference desktop software (États Financiers v15.2, TVA, Compta v4.0 with its INEO link) and its
website feature lists. Used ONLY as a functional inventory. Do not copy their screens, texts, icons, names or branding.
Do not commit the photos (they show a real client's name, balances and a license number).

Status: ✅ done (backend, admin screen only) · 🟡 partial · ⬜ not started · ❓ meaning unclear, ask the expert.
Phase: C = COMPTA, T = TAX (TVA + états financiers), P = PAIE, I = INEO, U = UI/platform.

## A. Settings ("Paramètres")
| Function | Status | Phase | Note |
|---|---|---|---|
| Société (identity, ICE/IF/RC, TVA regime + periodicity, model normal/simplifié) | ✅ | C | `Company` |
| Établissements secondaires | ⬜ | C | New `Establishment` model (patente, CNSS and TVA may differ per establishment) |
| Périodes (create, close, reopen, lock) | ✅ | C | `FiscalYear` + `closing.py` |
| Modèles | ❓ | C | Probably entry templates (recurring entries). Ask. |
| Paramètres divers | 🟡 | C | `LedgerSettings` (result accounts) |
| Immobilisation settings (categories, rates, methods) | ⬜ | C | With fixed assets |
| TVA settings (codes, rates, OD config: accounts used when generating the TVA entry) | 🟡 | T | `TaxCode` exists; no OD-TVA config |
| Racines (account roots: prefix + auto-numbering of auxiliary accounts, e.g. 3421 + 0001) | ⬜ | C | Needed before third-party creation feels right |
| Plan comptable (import, edit, normal/simplifié model) | 🟡 | C | Model OK, starter list only, **no import yet** |
| Journaux | ✅ | C | |
| Comptes de trésorerie (banks, cash: RIB, journal link) | ⬜ | C | New `TreasuryAccount`; needed by bank reconciliation |
| Comptes auxiliaires (clients / fournisseurs) | 🟡 | C | `ThirdParty` OK; auto account creation from racines missing |
| Plan analytique + comptes analytiques | ✅ | C | Axes, sections, ventilation keys, default section per account, immutable splits (Python + PG trigger) |
| Gestion des devises (currencies, rates) | ✅ | C | Currencies, dated rates + CSV/XLSX import, MAD rounding rule, realised FX lettering, year-end `REEVAL` |
| Security: admin and access passwords per file | ✅ | U | Users/roles, login rate limiting (429), password complexity policy, idle/absolute session timeouts, optional RFC 6238 TOTP 2FA (`/parametres/securite`), `check --deploy` clean |
| Backup / restore | ✅ | U | Verified `.tar.gz` bundles (DB + private INEO `MEDIA_ROOT` + SHA-256 manifest): CLI `backup_compta`/`restore_compta`, Docker `deploy/backup.sh`/`restore.sh`, admin UI download & verify (`/parametres/sauvegarde`); proved with destructive PG 16 & SQLite restore tests |
| Users, rights per company | ✅ | U | Cabinet + company roles, admin UI (`/parametres/utilisateurs`), invitations, extra permissions, instant deactivate (`manage_users`) |

## B. Data entry ("Saisie")
| Function | Status | Phase | Note |
|---|---|---|---|
| Standard entry with balance check | ✅ | C | Admin form only |
| **Saisie "au kilomètre"** (fast continuous keyboard entry) | ⬜ | U | The daily-use screen. Needs the real UI. |
| Traitement de documents (documents -> entries) | ✅ | I | INEO inbox, side-by-side preview + extraction, explainable suggestions, DRAFT entry proposal |
| Tiers: fournisseurs, clients | 🟡 | C | Model OK; no screens beyond admin |
| Immobilisations: register | ⬜ | C | |
| Immobilisations: sorties (disposals) | ⬜ | C | Needs plus/moins-value entry |
| Génération des amortissements (annual entries) | ⬜ | C | Linear + declining |
| État des amortissements | ⬜ | C | |

## C. Operations ("Opérations")
| Function | Status | Phase | Note |
|---|---|---|---|
| Lettrage (manual) | 🟡 | C | Service exists, no screen |
| Lettrage automatique / multi-critères, tolerance + écarts de règlement | ⬜ | C | Accounts 7588/6588 to confirm |
| Rapprochement bancaire: pointage manuel | ⬜ | C | |
| Rapprochement bancaire: pointage assisté | ⬜ | C | Needs bank statement import (sample files needed) |
| TVA entries per month (Jan–Dec) | ⬜ | T | Generates the TVA settlement entry |
| Délais de paiement per quarter + annual | ⬜ | T | Loi 69-21 |
| Écritures de clôture / à-nouveaux | ✅ | C | `closing.py` |

## D. Consultation and reports
| Function | Status | Phase | Note |
|---|---|---|---|
| Balance générale | 🟡 | C | Service; no screen, no PDF/Excel |
| Balance auxiliaire: clients / fournisseurs / autres | ⬜ | C | |
| Balance âgée: clients / fournisseurs | ⬜ | C | Uses due dates (already stored on lines) |
| Grand livre + grand livre auxiliaire | ⬜ | C | |
| Fichier des écritures comptables (accounting entries export, "FEC") | ⬜ | C | Check the official Moroccan format with the expert |
| Justificatif de solde (balance justification of an account) | ⬜ | C | |
| Journaux: journal centralisateur, écritures par journal | ⬜ | C | |
| Comptabilité analytique: balance + situation analytique | ✅ | C | Analytic balance (reconciles with GL class 6/7) + analytic grand livre, PDF/Excel/CSV |
| Immobilisation reports: liste simplifiée, dotations avec situation nette, acquisitions, cessions, plus/moins-values, état des dotations | ⬜ | C | |
| Dashboard: trésorerie (banks/cash) + evolution, analyse résultat (charges/produits/résultat per month), chiffre d'affaires, entries per month per journal, vue cabinet multi-dossiers | ✅ | U | Per-company dashboard (`/`) + consolidated cabinet dashboard (`/cabinet`: INEO pending, drafts, TVA deadlines, payroll status) |
| Exchange menu: import/export entries (Excel/CSV), custom report generator, multi-format export | ⬜ | C | |
| Audit trail screen | 🟡 | U | Log is recorded; no interactive screen |

## E. TVA application
| Function | Status | Phase | Note |
|---|---|---|---|
| TVA collectée: clients, encaissements (add / import / export), retenues à la source | ⬜ | T | Import xlsx/xls/txt/csv + drag and drop |
| TVA récupérable (purchases, payments) | ⬜ | T | |
| Remboursement de TVA | ⬜ | T | |
| RAS fournisseurs | ⬜ | T | |
| Déclaration TVA (+ Simpl-TVA export) | ⬜ | T | Needs the official DGI spec |
| Link HT / TVA, invoice modules (purchase / sales invoices) | ⬜ | T | |
| TVA tableaux de bord | ⬜ | T | |
| Link to accounting (generate OD TVA entry, plan comptable source) | ⬜ | T | We read the ledger directly via `TaxCode` |
| **TVA-only mode**: companies whose books are NOT kept here (invoices typed/imported) | ⬜ | T | Key insight below |
| Print, télé-déclaration | ⬜ | T | |

## F. États financiers application
| Function | Status | Phase | Note |
|---|---|---|---|
| Balance import (from any accounting software) | ⬜ | T | |
| Liasse fiscale (versioned per year, "nouvelle version") | 🟡 | T | Editable versioned templates (`StatementTemplate` + JSON/CSV import/export); official CGNC/DGI mappings not provided (Q22) |
| États de synthèse (bilan, CPC, ESG, ...) | ✅ | T | Data-driven engine using `include_closing=False`, N and N-1, drill-down, PDF/Excel/CSV, check panel |
| Déclaration du résultat fiscal | ✅ | T | Capture of réintégrations/déductions from accounting result + exports; Simpl-IS stub |
| État des ventes | ✅ | T | Annual sales/purchases summary by ICE reusing step 6 TVA engine |
| Taxe professionnelle | ⬜ | T | Not in the original spec |
| Rémunérations (annual salaries statement) | ⬜ | T/P | Fed by PAIE |
| Délais de paiement (annual declaration) | ⬜ | T | |
| Contrôles (consistency checks) + télé-déclaration | 🟡 | T | Consistency checks done (actif=passif, CPC/ESG=ledger, ESG=CPC, coverage, balanced ledger, formulas); Simpl-IS XML stub (Q23) |
| Modèle normal / simplifié | ✅ | T | Field on `Company` + `StatementTemplate` filtered by `accounting_model` and validity dates |

## G. PAIE
Done in step 9 (`payroll` app): employee files & recurring salary elements (including safe formula rubrics via `statements/formula.py`), dated versioned legal parameter sets with `CHECK`/`CONFIRMED` status & warning banner, monthly variables (overtime 25/50/100%, unpaid absences, bonuses, advances/loans schedule, STC basics), pure Decimal engine (CNSS ceiling, AF, AMO, TFP, CIMR, two-tier frais professionnels + cap, annual/monthly IR brackets, family deduction, ancienneté, net-to-gross reverse simulator), immutable validated payslips (Python + PG trigger), audited payslip reads, balanced/idempotent `PAIE` draft posting via configurable `PayrollAccountMapping`, Bulletin de paie PDF with YTD cumulatives, Journal de paie, État récapitulatif, Ordre de virement, État mensuel IR, and CNSS Damancom BDS / Simpl-IR État 9421 exporter stubs. **All seeded parameters and account mappings stay `CHECK` until confirmed by the expert-comptable** (see `docs/OPEN_QUESTIONS.md` Q28-Q31 and `docs/REFERENCE_DATA_STATUS.md`).

## H. INEO
| Function | Status | Phase | Note |
|---|---|---|---|
| Client portal, document exchange, reminders | ✅ | I | Private storage (`MEDIA_ROOT/<company_id>/`), `CLIENT_USER` portal-only layout & API lock, comments, rejection reasons, cabinet "Pièces en attente" |
| OCR + AI imputation suggestions | ✅ | I | Pluggable `OcrEngine` (`ManualOcrEngine` default + optional `TesseractOcrEngine`, no paid external API called), frequency-based explainable suggestions |
| Link COMPTA <-> INEO | ✅ | I | Idempotent DRAFT `INEO` entries via `create_entry`, lifecycle sync (validate -> `POSTED` + email, delete -> `IN_TREATMENT`), bank statement preview hand-off |

## Insights from the screenshots
1. **Their deployment model:** the Compta screen shows a SQL Server address on the office LAN (one database per company).
   Desktop client + server in the client's office. Our web + PostgreSQL install covers the same case.
   Decision to take later: keep one shared database (simple) or one database per company (easy per-company backup/restore).
2. **Three separate programs** (Compta, TVA, États financiers) exchanging files. Cabinets use them separately: some clients
   get only TVA or only liasse, **without books**. A unified product must support "declarative-only" companies.
3. **Business model visible:** license number + licensee + "maintenance active until" date. Plan license keys with
   a maintenance expiry (updates stop, data stays readable).
4. **Missing from our spec:** établissements secondaires, racines, comptes de trésorerie, justificatif de solde, état des ventes,
   taxe professionnelle, déclaration du résultat fiscal, plus/moins-values, entry templates (?), dashboards.
5. **Everything above is useless without a real UI.** The admin is not sellable. "Saisie au kilomètre" and the reports are the product.

## Recommended build order (for a cabinet doing COMPTA + TVA + liasse; confirm with the expert)
1. **DONE** — UI foundation (React + API): login, company/year switch, saisie au kilomètre, entries list (filters, bulk validate, edit/delete drafts), balance générale (CSV), dashboard, unified navigation with placeholders. Still missing from step 1 polish: Excel/PDF export, keyboard shortcut help, Arabic/RTL pass.
2. **DONE** — Chart import (CSV/XLSX, preview, idempotent), account management with protections, tiers with automatic auxiliary accounts + import, journaux, codes TVA with validity dates, paramètres comptables (result accounts, tiers numbering), société settings, fiscal-year screen with the full close cycle. Missing: the OFFICIAL CGNC files (normal/simplifié) to load, "racines" roll-up rules, bank/treasury account helpers, merge of duplicate tiers, Saisie auto-selecting the tiers' account by TVA kind.
3. DONE - Reports with PDF/Excel/CSV export: grand livre (général + auxiliaire), journaux + centralisateur, balance (période, classes, tiers), balance âgée, justificatif, FEC-style export (columns UNVERIFIED, see Q18). Drill-down balance -> grand livre -> écriture. Not done: grand-livre export of "comptes racines" roll-ups; reports are computed in Python (fine to ~200k lines, re-measure before 1M).
4. DONE - Lettrage: proposals (same reference, same amount, within tolerance; never applied silently), manual lettering with live balance, tolerance entry (source LETTRAGE, OD journal, idempotent), cross-year consent, audited délettrage (right "validate"), locked years untouchable. Bank reconciliation: per-bank column mapping, CSV/XLSX import with preview, duplicate detection, idempotent re-import, match proposals, N-to-M pointing, draft entry from a statement line, état de rapprochement (PDF/Excel/CSV), unreconciled items carried across years. NOT done: partial lettering (Q19c), bank-specific presets (Q20), automatic bank fees rules.
5. DONE - Fixed assets: families as dated data, asset sheets (from a class-2 purchase line or manual), linear plan with first-year prorata convention per company (FULL_YEAR / MONTHS_12 default / DAYS_365; PROVISIONAL, see Q21), plan sum equals the depreciable base to the cent (last period absorbs rounding), regeneration only while no dotation is validated, yearly dotation entries (journal OD, source IMMO, one DRAFT entry per asset and year, idempotent), cession / mise au rebut (complementary dotation by days, VNA, plus/minus value, one draft entry), locked-year protection, état des immobilisations and tableau des amortissements (PDF/Excel/CSV), new dashboard with monthly chart and to-do list. NOT done: dégressif (coefficients not provided, Q21c), TVA on immobilisations, partial disposals, revaluation, irregular fiscal years (Q21f).
6. DONE - TVA: computation engine from entry lines' tax codes (never from constants), régime DEBIT (invoice date) and ENCAISSEMENT (payment date via lettering, pro rata on partial/instalment payments, cash sales recognised immediately), monthly/quarterly periods, crédit de TVA carried forward period to period, prorata de déduction (dated %, applied to totals only), clearing entry proposal on validation (DRAFT, journal OD, source TAX, idempotent), détail par ICE with missing-ICE warning, PDF/Excel/CSV exports, mode "TVA seule" (own invoice table, no ledger entries) for clients without full bookkeeping. NOT done: the DGI Simpl-TVA export (class TvaExporter raises "format officiel non fourni" - no spec was provided), délais de paiement, RAS (retenue à la source).
7. DONE - États financiers / liasse fiscale: `statements` app with versioned editable templates (`StatementTemplate`/`StatementLine` by kind, `accounting_model` NORMAL/SIMPLIFIE, validity dates), hand-written SAFE formula parser (no `eval`/`exec`/SQL; supports `+ - * / ()`, line refs, `SOLDE_D/SOLDE_C/SOLDE/MVT_D/MVT_C/MAX/MIN/ABS`, cycle & div-by-zero detection), JSON/CSV template import/export, ledger computation before closing entries with comparative N-1, explicit check panel (formulas, balanced ledger, actif=passif, CPC/ESG=ledger, ESG=CPC, unmapped account coverage — never hides failures), Bilan (actif/passif), CPC, ESG, Tableau de financement screens with line drill-down and PDF/Excel/CSV exports, Résultat fiscal capture (réintégrations/déductions, locked-year protection, exports), annual État des ventes/achats par ICE reusing step 6 TVA engine, Simpl-IS stub (`SimplIsExporter` raises "format officiel non fourni"). Tables ship EMPTY; clearly labelled PLACEHOLDER templates live in `statements/data/placeholder_templates.json` for tests/demo only. NOT done: official CGNC layouts / 18 liasse tables mappings (Q22), Simpl-IS XML export (Q23), balance import from external software, taxe professionnelle.
8. DONE - Analytic accounting & multi-currency: `AnalyticAxis`, `AnalyticSection`, `VentilationKey`, optional default section per class 6/7 account, `AnalyticSplit` (last split absorbs rounding to the cent; immutable once validated in Python AND PostgreSQL trigger `0010`), Saisie analytic split dialog & Entries badge, analytic balance (reconciles with GL class 6/7 via "Non ventilé") and analytic grand livre (PDF/Excel/CSV). Multi-currency: `Currency`, dated `ExchangeRate` + CSV/XLSX import, exact Decimal/BigInt conversion (rate up to 6 decimals, MAD rounded half-up to the cent, rounding imbalance absorbed by explicit rounding line), Saisie currency/rate lookup & conversion, realised FX differences at lettering using step 4 accounts, year-end revaluation (`REEVAL` draft entry, idempotent, locked-year guard, conversion accounts in settings — see Q26), foreign-currency balances by tiers report (PDF/Excel/CSV). NOT done: automatic reversal of `REEVAL` entries at start of N+1 (confirm with Q26b).
9. DONE - PAIE (payroll): dedicated `'payroll'` permission (`EXPERT_COMPTABLE`, `SUPER_ADMIN`, or explicit grant) enforced on every endpoint + explicit `READ` audit entry on every payslip read/PDF; dated/versioned `PayrollParameterSet` (status `CHECK` with warning banner until confirmed), `Employee`, `SalaryElement` (safe formula parser, no eval), `EmployeeAdvance` repayment schedules, `PayrollPeriod` / `PayrollVariable`, immutable `Payslip` + `PayslipLine` (Python + PG trigger `0002`), pure Decimal engine (CNSS/AF/AMO/TFP/CIMR, two-tier frais pro + cap, IR brackets, family deductions, ancienneté, overtime 25/50/100%, mid-month prorata, unpaid absence, STC basics, net-to-gross reverse simulation), configurable `PayrollAccountMapping` posting balanced DRAFT entries in `PAI` (idempotent), Bulletin de paie PDF (with YTD), Journal de paie, État récapitulatif, Ordre de virement, État IR, and stubs for CNSS Damancom BDS & Simpl-IR État 9421 (`format officiel non fourni`). NOT done: official Damancom BDS / Simpl-IR 9421 files (Q28/Q29), PLF 2027 IR reform (wait for published Loi de Finances 2027), HR letters/leave accrual ledger.
10. DONE - INEO (pre-accounting, OCR, client portal): `ineo` app with private file storage under `MEDIA_ROOT/<company_id>/` (never served statically; authenticated download view with company check and `X-Content-Type-Options: nosniff`), extension + magic-byte sniffing (`pdf/jpg/png/xlsx/csv`), configurable max size, pluggable `VirusScanner` hook (`NoOpVirusScanner` default), SHA-256 duplicate detection per company, strict `CLIENT_USER` portal-only permission (`{"upload"}` — blocked 403 on all ledger/accounting APIs, simplified portal layout hiding all accounting nav), pluggable `OcrEngine` (`ManualOcrEngine` default + optional `TesseractOcrEngine`, external paid API disabled by design), extraction validation (ICE 15 digits, HT+TVA=TTC within tolerance, open FY date, active TVA rate, duplicate invoice per supplier), frequency-based explainable account/TVA suggestions + 1-click tiers creation, idempotent DRAFT entry proposal (`source_module="INEO"`, never auto-validated, lifecycle sync on validate/delete), bank statement preview hand-off to Step 4, console email notification hook on reject/post, cabinet "Pièces en attente" reminders, and full audit trail. NOT done: external cloud OCR provider (awaiting user choice), ClamAV daemon wiring (hook documented).
