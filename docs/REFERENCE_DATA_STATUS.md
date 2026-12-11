# Reference data received 2026-12-05 (web-search answers, NOT from the expert-comptable)

Status legend: OK = matches several independent sources / standard practice. CHECK = plausible, expert must confirm.
WRONG = contradicts better sources. UNVERIFIED = could not be confirmed, do not rely on it.

| Item | Status | Note |
|---|---|---|
| 8-digit account codes, 4/6-digit roll-ups | CHECK | Matches common practice. Code accepts 4-10 digits. Chart import (CSV/JSON/XLSX) still to build. |
| TVA accounts 4455, 34551, 34552, 3456, 4456 | CHECK | Used in the starter chart + TVA codes. 3458/4458 "TVA en attente": confirm usage under the encaissements regime. |
| Result accounts 1191 (profit) / 1199 (loss) | CHECK | Pre-configured by the seed command; editable in Ledger settings. |
| Closing entry for classes 6/7 (RAZ) + à-nouveaux without 6/7 | OK (standard) | Implemented. Closing entry is excluded from CPC/ESG/trial balance by default. |
| À-nouveaux: tiers line by line, other accounts by balance | OK | Implemented. Bank (5141) outstanding items detail: to build with bank reconciliation. |
| Payroll accounts 61711, 61741, 61742, 61743, 61771, 4441, 4443, 44525... | CHECK | Only 617/6171 and 4432 were corroborated. Will live in a configurable mapping table, not in code. |
| CNSS 4.48% / 8.98% (cap 6,000), AMO 2.26% / 2.26%, AMO solidarité 1.85%, TFP 1.60%, AF 6.40% | OK | Match several 2026 sources. Still stored as dated data. |
| Frais professionnels: 35% up to 78,000/yr, 25% above, cap 35,000/yr | CHECK | Sources disagree on the cap (30,000 vs 35,000). |
| Family deduction 50 DH/month (600/yr), max 6 persons | CHECK | One 2026 source says 600/yr, another says 500/yr. Confirm in the Finance Law text. |
| ~~Monthly IR bracket table in the FIRST document~~ | WRONG (superseded) | The first document mixed old thresholds and the old 38% rate. The 2nd document (2026-12-06) corrected it: see update 2 below. |
| Annual IR 2026: 0-40k 0%; 40-60k 10%; 60-80k 20%; 80-100k 30%; 100-180k 34%; >180k 37% | OK | Several sources. Monthly equivalent below is derived (annual / 12). |
| IR for 2027+ | OPEN | The 2027 Finance Bill (PLF) proposes a new reform (salaries under 10,000 DH/month exempt from Jan 2027, lower top rate later). Not final: wait for the published Loi de Finances 2027. |
| "TVA_Declaration.xsd", "preprod.damancom.ma", "DGI gives no XSD" | UNVERIFIED | Could not confirm any of these. Get the real specs/access from DGI and CNSS. |
| Golden-test descriptions (item 6) and feature priorities (item 8) | NOT DATA | These are generic lists, not real samples or your friend's real priorities. |
| Tolerance 1-10 DH; écart accounts 7588/6588 (or 7386/6386) | CHECK | To implement with lettering tolerance; choice between "écart" and "escompte" accounts needs the expert. |

## Monthly IR scale derived from the annual 2026 table (for the expert to confirm)
| Monthly net taxable | Rate | Deduction |
|---|---|---|
| 0 - 3,333.33 | 0% | 0 |
| 3,333.34 - 5,000.00 | 10% | 333.33 |
| 5,000.01 - 6,666.67 | 20% | 833.33 |
| 6,666.68 - 8,333.33 | 30% | 1,500.00 |
| 8,333.34 - 15,000.00 | 34% | 1,833.33 |
| over 15,000.00 | 37% | 2,283.33 |

Rule for the payroll phase: all of this goes into dated parameter tables. Nothing above is hard-coded.


---
# Update 2 — second document received 2026-12-06 ("Questions 1 to 11" report)
Still NOT from the expert-comptable (it reads like a generated report, with "$" noise in numbers). Checked against web sources where possible.

| Item | Status | Note |
|---|---|---|
| Monthly IR table (0-3,333.33 0% / 10% ded 333.33 / 20% ded 833.33 / 30% ded 1,500 / 34% ded 1,833.33 / 37% ded 2,283.33) | OK for 2026 | Now matches the annual 2026 table and the deductions were recomputed by hand (each = previous deduction + threshold x rate step). Stored as dated data. |
| **IR from 1 Jan 2027** | OPEN | Finance Bill 2027 (published Oct 2026): exempt threshold 40,000 -> 60,000 and new brackets up to 2030/2031, max rate 30%. The document ignores it although its title says "2026/2027". Confirm the FINAL Loi de Finances 2027 before coding 2027. |
| Frais professionnels "35% flat, cap 35,000/yr" | **WRONG for 2026** | 2026 rule (CGI art. 59, several sources): 35% if annual gross taxable <= 78,000, else 25%, cap 35,000/yr. Base = gross minus CNSS/AMO. PLF 2027 proposes 45% for everyone, same cap. Two-tier rule must be data (threshold, rates, cap, dates). |
| Family deduction 50 MAD/month per dependent, max 300/month | CHECK | Consistent with 600/yr, max 6 persons (3,600/yr). But the text says "spouse + up to 6 children" = 7 people: contradiction. Expert to confirm the maximum number of persons. |
| CNSS employee 4.48%, employer 8.98% (ceiling 6,000/month) | OK | |
| **Allocations familiales employer 6.40% (uncapped)** | MISSING in the document | The document forgot it; the first document listed it. Must be a parameter. The document's sample payslip entry (employer CNSS 12,500 on 100,000) ignores the 6,000 ceiling: illustration only. |
| AMO employee 2.26% / employer 2.26% + 1.85% solidarity (4.11%), uncapped; TFP 1.60% | OK | |
| Payroll accounts (8 digits): 61710000, 61741000 CNSS, 61742000 CIMR, 61743000 AMO, 44320000, 44410000, 44430000, 44525000, 34310000 | CHECK | Net payable 4432 is corroborated; others are plausible but not verified against the official CGNC. Account numbers differ from the first document (e.g. 4443 vs 44430000 meaning, 61743 AMO). Goes into the configurable mapping table. The example entry balances (123,000 = 123,000) and is a good TEMPLATE, but its numbers are illustrative, not a golden test. |
| TVA accounts: 34551 immobilisations, **34558 charges**, 3456 credit, 3458 TVA en attente, 4455, 4456, 4458 TVA facturée en attente | CHECK / CONFLICT | The starter chart uses **34552** for TVA récupérable sur charges; this document says 34558. Needs the official CGNC to settle. A web search returned only French PCG pages (useless). |
| TVA rates 20/14/10/7 and the list of what each applies to | CHECK | Rates stay dated data; the product lists are not exhaustive. Check against CGI. |
| Encaissements regime handled with transitory accounts 3458/4458 | **DESIGN QUESTION** | Decides how the TVA module works: (a) post TVA at invoice into 3455/4455 and compute the declaration by payment date from lettering, or (b) post into transitory accounts and clear on payment. Ask what GénéraFi/the cabinet does. See OPEN_QUESTIONS Q12. |
| CGNC digits: 4-digit minimum, 6/8-digit sub-accounts, 8 default | OK | Account code already accepts 4-10 digits. |
| Modèle normal >= 10M MAD / simplifié < 10M MAD | CHECK | Law 44-03 (art. 21 of law 9-88): companies with turnover <= 10M MAD MAY adopt the simplified model. Boundary (exactly 10M) and optionality differ from the document: keep it a per-company setting, not computed. |
| Official CGNC chart is publicly available | NEW | A site publishes the full normal + simplified plan copied from the ministry PDF (finances.gov.ma). Candidate source for the importer test fixtures; the expert must validate it before it becomes the default chart. |
| DGI EDI specification | PARTLY AVAILABLE | An official DGI "cahier des charges" for the Simpl-IS EDI XML exists on finances.gov.ma (2010 version, may be outdated). Simpl-IR / Simpl-TVA specs, current versions and "Simpl-DDP" naming: still UNVERIFIED; get them from DGI/the cabinet's SIMPL account. CNSS "Damancom BDS" format: still unverified. |
| Lettrage tolerance 5-50 MAD with accounts 7386/6386, 6311/7311, 6588/7588 | CHECK | Different from the first document (tolerance 1-10, accounts 7588/6588). Configurable per company; the expert decides which accounts. |
| Closing / à-nouveaux rules (sections 9-11), VAT accounts and bank items carried line by line | OK in principle | Matches what is implemented, EXCEPT: VAT encaissement accounts and bank outstanding items should keep line detail (to build with TVA and bank reconciliation). Result accounts 1191/1199 with 8-digit sub-accounts allowed: already supported. |
| Golden test list (section 6), priorities (section 8) | NOT DATA | Generic. Real anonymised files and the friend's own priorities are still needed. Note rank 1 in this list is EDI compliance, which depends on specs we do not have. |
| Fixed-asset families, durations, prorata convention, disposal accounts | NOT PROVIDED | Everything is data/settings; placeholders in demo only. See OPEN_QUESTIONS Q21-Q21g. |

## Step 6 (TVA)
| Item | Status | Notes |
|---|---|---|
| TVA accounts 4455/34551/34552/3456/4456 | OK (starter chart) | Already in `ledger/data/cgnc_starter.csv`; still CHECK per the conflict noted above (34552 vs 34558). |
| Régime encaissement computation rule (payment date via lettering, pro rata on instalments) | NOT CONFIRMED | Our own design, documented in `tva/services.py` and OPEN_QUESTIONS Q12/Q12a. Needs expert sign-off. |
| DGI Simpl-TVA export format | NOT PROVIDED | `tva/exporters.py` raises an explicit "format non fourni" error; nothing is guessed. See Q12c. |
| Prorata de déduction treatment | NOT PROVIDED | Captured as data (`TvaProrataRate`), applied to deductible totals only; see Q12e. |

## Step 7 (états financiers / liasse fiscale)
| Item | Status | Notes |
|---|---|---|
| Official CGNC layouts (Bilan, CPC, ESG, TFR, Tableau de financement, ETIC) for NORMAL and SIMPLIFIE | NOT PROVIDED | Tables ship EMPTY. Editable mapping engine + JSON/CSV import/export built. `statements/data/placeholder_templates.json` is clearly labelled PLACEHOLDER for tests/demo only. See Q22. |
| 18 DGI liasse fiscale tables & cell mappings | NOT PROVIDED | Not invented; wait for official specification from the expert. See Q22. |
| DGI Simpl-IS XML specification (current version) | NOT PROVIDED | `statements/exporter.py:SimplIsExporter` raises "format officiel non fourni". See Q23. |
| IS rates, cotisation minimale, deficit carry-forward rules | NOT PROVIDED | Résultat fiscal screen captures user-entered réintégrations/déductions only. See Q25. |

## Step 8 (analytic accounting and multi-currency)
| Item | Status | Notes |
|---|---|---|
| CGNC accounts for écarts de conversion Actif / Passif (e.g. 3701/4701) | NOT PROVIDED | Stored as per-company settings (`LedgerSettings`); `3701`/`4701` in demo/tests are clearly labelled PLACEHOLDER. See Q26. |
| Exchange rates (EUR, USD, etc.) | DATA | Stored as dated `ExchangeRate` rows per company (manual or CSV/XLSX import); demo rates are fictional. |
| Realised exchange gain/loss accounts at lettering | CHECK (step 4) | Reuses `LedgerSettings.lettering_gain_account` / `lettering_loss_account` configured by the expert (see Q19). |

## Step 9 (PAIE / payroll)
| Item | Status | Notes |
|---|---|---|
| Seeded 2026 parameter set (`payroll/seed.py`: IR 2026 annual, frais pro 35%/25% cap 35k, CNSS/AF/AMO/TFP, family ded 50 MAD max 6, SMIG, ancienneté, overtime) | CHECK | Seeded from web sources above at status `CHECK` with explicit warning banner in UI; expert must confirm every value against official texts (Q30). Never reuses the old WRONG monthly IR table. |
| PLF 2027 IR / frais pro reform (60k exemption, 45%) | OPEN / NOT CODED | Engine supports dated parameter sets so 2027 can be added cleanly once the final Loi de Finances 2027 is published. |
| Payroll accounting mapping (`6171`, `6174`, `4432`, `4441`, `4443`, `4452`, `3431`) | CHECK | Editable per-company `PayrollAccountMapping` table, seeded at status `CHECK` (Q31). |
| CNSS Damancom BDS & Simpl-IR État 9421 export formats | NOT PROVIDED | `payroll/exporters.py` stubs raise `"format officiel non fourni"` (Q28/Q29). |
