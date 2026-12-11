# Questions for the expert-comptable (answers needed before the related code is written)

1. Official CGNC chart (normal + simplified) as a file we can load. Which sub-account depth (4/6/8 digits)?
2. Payroll account mapping: which accounts for remunerations, employer charges, CNSS, AMO, CIMR, IR, net to pay?
3. TVA accounts: collected, recoverable on charges vs on immobilisations (exact CGNC numbers).
4. Which DGI/CNSS file specs and test environments can we get access to (Simpl-IS/TVA/IR/DDP, Damancom BDS)?
5. 2026/2027 payroll parameters: IR brackets, professional-expense rates/caps, family deduction, CNSS/AMO rates and ceilings. (Public sources disagree: confirm from the Finance Law.)
6. Real, anonymised samples: 20-30 payslips, a year of ledger, one TVA return, one liasse. These become our golden tests.
7. Lettering: what tolerance defines an "écart de règlement" and which account receives it?
8. What does GénéraFi do that cabinets rely on daily and would refuse to lose? (priority list)
9. Year close: which accounts hold the net result (profit / loss) in the CGNC? Today the expert chooses them in "Ledger settings" (nothing is defaulted).
10. À-nouveaux: we carry unlettered lines of client/supplier accounts one by one (keeps due dates for the balance âgée), other accounts as one balance. Is that how your cabinet wants it? Any accounts that must be carried differently (e.g. 3455/4455 TVA accounts, 5141 bank)?
11. Do you also want closing entries for classes 6/7 (solde des comptes de gestion) or is the result-only carry-forward enough?

12. TVA under the encaissements regime: does the cabinet post TVA at invoice date into 3455/4455 and let the declaration pick payments (by lettering), or use transitory accounts (3458/4458) cleared on payment? Same question for TVA on advances. (Drives the whole TVA module.)
13. Frais professionnels and the family-deduction maximum (6 or 7 persons?) for 2026, and the FINAL 2027 IR rules (60,000 exemption, 45% frais pro) once the Loi de Finances 2027 is published.
14. Allocations familiales 6.40%: confirm employer rate and that it is uncapped; confirm the CNSS/CIMR/AMO account numbers (4441? 4443? 44410000?).
15. TVA récupérable sur charges: 34552 or 34558? Which official CGNC edition should be the default chart?

16. Step 2 shipped with a 16-account starter chart. Please supply (or validate the public copy of) the official CGNC normal and simplifié as CSV (code, label, type, lettrable) so they become the default charts per `accounting_model`.
17. Tiers numbering: is `3421` + 4 digits (34210001) the cabinet's convention? Prefix and width are settings per company.

## Status after the 2026-12-06 second document (see docs/REFERENCE_DATA_STATUS.md, "Update 2")
- Monthly IR table: now OK for 2026. IR 2027 reform: not in the document, still open.
- Frais professionnels flat 35%: WRONG for 2026 (35% up to 78,000, then 25%, cap 35,000).
- TVA/payroll account numbers: still CHECK; one conflict (34552 vs 34558).
- Official CGNC chart: a public copy exists, to be validated by the expert before use as default.
- Q4: an official DGI EDI cahier des charges (Simpl-IS, 2010) is public; the rest of the specs are still needed.

## Status after the 2026-12-05 web answers (see docs/REFERENCE_DATA_STATUS.md)
- Q9/Q10/Q11 (result accounts, à-nouveaux, closing entries): implemented, still to be CONFIRMED by the expert.
- Q5 (payroll parameters): the monthly IR table received is wrong; PLF 2027 may change IR from January 2027. The expert must confirm the 2026 values and tell us the final 2027 rules when the Loi de Finances is published.
- Q2/Q3: payroll and TVA accounts received but only partly corroborated: expert to confirm.
- Q4: official DGI/CNSS specs and test access are still needed (the names in the received text could not be verified).
- Q1, Q6, Q8: still need the real chart file, real anonymised samples, and the friend's own priorities.

## Step 3 (reports)
- Q18: official Moroccan "fichier des écritures comptables" column list (the DGI export for audits). `ledger/data/fec_columns.json` is a French-FEC-style PLACEHOLDER marked UNVERIFIED; do not send it to the administration. Needed: the official layout (columns, order, date/decimal format, encoding).
- Q18b: aged balance age is counted from the due date (entry date when there is no due date) and open items = unlettered lines; confirm this is how the cabinet reads a "balance âgée" (some use invoice date). Bucket edges are configurable per request (default 30/60/90).
- Q18c: PDF layouts (header, columns) are generic; ask the friend for one printed GénéraFi report per type to match the expected look.

## Step 4 (lettrage and bank reconciliation)
- Q19: accounts for lettering differences. The documents disagree (7386/6386 escomptes, 7588/6588 other income/expense, 7311/6311 exchange). They are SETTINGS (Paramètres comptables); the demo uses 7588/6588 labelled PLACEHOLDER. Ask the expert which accounts a cabinet uses for small rounding/settlement differences and for exchange differences.
- Q19b: tolerance amount: documents mention 5 to 50 MAD as an example. Default is 0 (off). Confirm a sensible cap and whether it differs per company. A lettering with a difference needs the 'validate' right (write-off decision): confirm.
- Q19c: partial lettering (one invoice settled by several payments with a remainder). Only exact or tolerance lettering is implemented. Ask how the cabinet wants partial payments handled (lettrage partiel with a different code, or a split of the line).
- Q19d: a lettering across two fiscal years requires an explicit confirmation; confirm that this is allowed in practice and how the à-nouveaux should treat it.
- Q20: bank statement formats. No bank is hard-coded: the column mapping is stored per bank account. Ask for one real statement file (CSV or Excel) from each bank the cabinets use, to ship ready-made mappings (date format, debit/credit columns, encoding).
- Q20b: ledger balance of the bank account in the reconciliation report is the balance of the fiscal year containing the date (à-nouveaux included); unreconciled items of earlier years are listed individually. Confirm this matches the usual "état de rapprochement" layout and wording (chèques en circulation, virements en cours).

## Step 5 (fixed assets)
- Q21: first-year prorata convention. Implemented as a company SETTING (Immobilisations > Familles et paramètres): FULL_YEAR (no prorata), MONTHS_12 (whole months from the in-service month, DEFAULT, PROVISIONAL), DAYS_365. Ask the expert which convention Moroccan practice / the cabinet uses (month of in-service counted whole or not; prorata temporis in days).
- Q21b: families, usual durations/rates and their accounts (2332, 2833, 6193... used in tests and demo are PLACEHOLDERS). The application ships NO family: the expert creates them. Ask for the cabinet's usual table (family, duration or rate, asset/depreciation/expense accounts).
- Q21c: dégressif (declining balance) is REFUSED, not guessed: the legal coefficients and switch rules were not provided. Needed: coefficients by duration and the rule for switching to linear.
- Q21d: disposal accounts (VNA des immobilisations cédées 6513, produits des cessions 7513, créances sur cessions 3481) are settings, PLACEHOLDERS. The disposal posts ONE draft entry: complementary dotation (prorata in days to the disposal date), exit of gross value and accumulated depreciation, VNA, and the receivable/proceeds. Confirm the expected entries and whether the complementary dotation is booked in the same entry.
- Q21e: TVA on immobilisations (34551) and non-deductible VAT included in the acquisition value: not handled; the value is entered by the user. Confirm with the TVA step.
- Q21f: irregular fiscal years (first year shorter/longer than 12 months): the first period ends at the end of the fiscal year containing the in-service date and later periods are 12 months; the posting year is found by the period end date. Confirm the expected handling.
- Q21g: the demo/test amounts are hand-computed examples, not official golden files. Ask for one real fixed-asset register and depreciation table to compare.

## Step 6 (TVA)
- Q12: régime encaissement. Implemented as: an invoice is recognised in the period of its PAYMENT date(s) - the date(s) of the other lines in its lettering group, pro rata when paid in instalments; unlettered invoices are not recognised; an invoice with no reconcilable tiers line (cash sale) is recognised on its own entry date. Confirm this matches how the cabinet reads "encaissement" and how it handles a cheque remis but not encore crédité.
- Q12b: mode TVA seule carries only ONE payment_date per invoice (no instalments) - a deliberate simplification since there is no ledger to letter against. Confirm this is acceptable for clients without bookkeeping, or whether partial payments must be entered as several lines.
- Q12c: DGI export (Simpl-TVA XML or equivalent). NOT implemented: `tva/exporters.py:TvaExporter` raises an explicit error. We need the official Simpl-TVA specification (current version), a real filed declaration (anonymised) to check our numbers against, and confirmation of the current deposit channel (portal upload vs EDI).
- Q12d: the clearing entry on validation debits the collectée accounts and credits the déductible accounts bucketed by the ACCOUNT CONFIGURED ON EACH TAX CODE (so 4455/34552/34551 by default, but a cabinet using separate accounts per rate works the same way); the old credit is cleared and the new one re-booked into one configurable "compte de crédit de TVA" (3456 by default), and the amount due into one configurable "compte de TVA due" (4456 by default). Ask the expert to confirm this entry shape (some cabinets keep 4455 etc. open across periods instead of clearing them every time).
- Q12e: prorata de déduction is captured as a dated annual percentage and applied to the DEDUCTIBLE totals only (not per line, not split between charges/immobilisations) - confirm this matches practice, and whether charges and immobilisations should use different prorata treatment.
- Q12f: the TVA-only `payment_mode` field is free text (no fixed list) - ask if a fixed list (espèces, chèque, virement, effet...) is expected for any report.

## Step 7 (états financiers / liasse fiscale)
- Q22: official CGNC financial statement layouts and cell mappings for both `NORMAL` and `SIMPLIFIE` models: Bilan (actif / passif, including brut / amortissements & provisions / net columns if expected separately), CPC, ESG (TFR + CAF), Tableau de financement, and ETIC, plus the 18 tables of the DGI liasse fiscale. Nothing was invented: template tables ship EMPTY and only clearly labelled PLACEHOLDER templates (`statements/data/placeholder_templates.json`) exist for tests/demo. Supply the official mappings as JSON/CSV to import into Paramètres / Modèles d'états.
- Q23: official DGI Simpl-IS EDI XML specification (current version, exact schema, table/cell codes, and a real anonymised liasse to verify against). `statements/exporter.py:SimplIsExporter` is a stub that raises "format officiel non fourni".
- Q24: Bilan brut / amortissements / net presentation: today each line holds one net formula (e.g. `SOLDE_D(2) - SOLDE_C(2)`). Confirm whether the cabinet wants three columns on the Actif side (Brut, Amortissements & provisions, Net) or separate formula columns in the template.
- Q25: Résultat fiscal: deficit carry-forward tracking across years (amortissements réputés différés vs déficit ordinaire, 4-year limit) and cotisation minimale / IS computation are not coded because the rates/rules are legal parameters to confirm. Confirm whether the expert wants simple capture (implemented) or full IS calculation tables.

## Step 8 (analytic accounting and multi-currency)
- Q26: CGNC accounts for year-end currency revaluation (**écarts de conversion**): implemented as company settings (`LedgerSettings.fx_conversion_asset_account` / `fx_conversion_liability_account`); demo/tests use `3701` / `4701` labelled PLACEHOLDER. Ask the expert which exact CGNC accounts the cabinet uses (current receivables/payables 3701/3702 & 4701/4702 vs fixed 2710/2720 & 1710/1720) and whether a provision for latent exchange loss (6393 / 4506) should also be proposed automatically.
- Q26b: Reversal of `REEVAL` entries at the opening of N+1 (contre-passation des écarts de conversion au 01/01/N+1): confirm whether the cabinet wants an automatic draft reversal in N+1 on year-end closing/revaluation.
- Q27: Analytic accounting conventions: confirm whether analytic ventilation is restricted strictly to classes 6 and 7 (implemented) or if certain cabinets also ventilate class 2 (immobilisations) or require mandatory ventilation on specific accounts.

## Step 9 (PAIE / payroll)
- Q28: Official **CNSS Damancom (BDS)** declaration file format (EDI specification, column layout, encoding, and an anonymised sample file). `payroll/exporters.py:CnssDamancomExporter` raises `"format officiel non fourni"`.
- Q29: Official **Simpl-IR (État 9421)** annual declaration XML specification (current version, schema, field codes, and an anonymised sample). `payroll/exporters.py:SimplIrExporter` raises `"format officiel non fourni"`.
- Q30: Confirm ALL 2026 legal payroll parameters currently seeded at status `CHECK` (`payroll/seed.py` from `docs/REFERENCE_DATA_STATUS.md`):
  - Annual 2026 IR brackets (0-40k 0%, 40-60k 10%, 60-80k 20%, 80-100k 30%, 100-180k 34%, >180k 37%) and whether IR is computed via annualized `net_imposable * 12` or direct monthly brackets;
  - Frais professionnels 2026 rule (35% up to 78,000 MAD/yr, 25% above, annual cap 35,000 MAD vs 30,000 MAD; confirm exact base: gross taxable minus CNSS/AMO/CIMR) and FINAL 2027 Loi de Finances changes (do NOT assume PLF 2027 45% / 60k exemption until enacted);
  - Family deduction amount (50 MAD/month = 600 MAD/year vs 500 MAD/year) and maximum number of dependents (6 persons vs spouse + 6 children = 7);
  - Social rates & ceilings: CNSS 4.48% sal / 8.98% pat capped at 6,000 MAD, AF 6.40% pat uncapped, AMO 2.26% sal / 4.11% pat (2.26% + 1.85% solidarité), TFP 1.60% pat, SMIG monthly amount, ancienneté scale (2/5/12/20/25 yrs -> 5/10/15/20/25%), overtime multipliers (25/50/100%), working days (26) & hours (191).
- Q31: Confirm the payroll accounting mapping (`PayrollAccountMapping`, currently `CHECK`): `6171x` remunerations, `6174x` employer charges (single account or separate CNSS/AF/AMO/TFP/CIMR sub-accounts?), `4432` net payable, `4441` CNSS/AMO/TFP (or separate `4448` for AMO?), `4443` CIMR, `4452x` IR, `3431` advances. Also confirm whether CIMR is computed on gross taxable or base+ancienneté.

## Step 10 (INEO — pre-accounting, OCR, client portal)
- Q32: External OCR provider choice (if higher accuracy than manual / local Tesseract is desired for scanned Moroccan invoices): no external paid API is called without explicit selection; `IneoSettings.external_ocr_provider` and `ineo/ocr.py:OcrEngine` are ready for whichever provider the cabinet chooses.
- Q33: Antivirus scanning in production: `ineo/storage.py:VirusScanner` ships with `NoOpVirusScanner` by default (configurable via `settings.INEO_VIRUS_SCANNER`). Confirm whether on-premise/cloud deployments will run ClamAV (`clamd`) in Docker.
