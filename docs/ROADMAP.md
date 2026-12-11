# Roadmap (next steps, in order)
0. See docs/FEATURE_MAP.md for the full backlog derived from the reference software.
1. **Phase 1b (COMPTA):** DONE: fiscal-year close + à-nouveaux, admin Validate button. NEXT: bank statement import + reconciliation, lettering tolerance + écarts, fixed assets, analytic axes, balance âgée / grand livre exports, CGNC full chart loader.
2. **UI:** React + TypeScript frontend (fast keyboard entry grid) over a REST API; Django admin stays as back-office.
3. **Phase 2 (PAIE):** dated legal parameters -> rubrics + safe formula engine -> payslips -> post to ledger -> Damancom BDS / Simpl-IR files.
4. **Phase 3 (TAX):** TVA from tax codes (encaissement/débit) -> délais de paiement -> RAS -> liasse + XML validated against DGI specs.
5. **Phase 4 (INEO):** client portal + reminders, then OCR.
6. **Platform:** RLS policies, per-company export/import, licensing for on-prem, e-invoicing.
