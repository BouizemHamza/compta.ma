# Rules for AI coding agents (read before changing anything)

This is accounting software for Moroccan companies. A wrong number is a legal problem, not a bug.

## Non-negotiable invariants
1. **Money is `Decimal` / `NUMERIC(15,2)`. Never `float`.**
2. **Validated entries are immutable.** Never edit or delete them: reverse them with a new entry.
   Python guards (`ledger/models.py`, `payroll/models.py`) AND PostgreSQL triggers (`ledger/migrations/0002_*`, `0010_*`, `payroll/migrations/0002_*`) enforce this. Do not weaken either.
3. **An entry can only be validated if debit = credit and it has >= 2 lines.** Only `ledger.services.validate_entry()` may validate.
4. **Other modules post only through `ledger.services.create_entry()`** (use `source_module` + `source_ref` for idempotency). They never write `Entry`/`EntryLine` directly.
5. **Every tenant-owned table has `company`.** Every query must be scoped to a company the user may access (`core.models.companies_for`). Never fetch by id alone.
6. **The audit log is append-only.** No update/delete, ever.
7. **Legal rates and thresholds (IR brackets, CNSS/AMO rates, ceilings, SMIG, TVA rates) are DATA with effective dates, never constants in code.** Do not guess values: ask the expert-comptable.
8. **No user-supplied text is ever executed** (no SQL or `eval` formulas). Statement formulas (`statements/formula.py`) and future payroll formulas use a safe hand-written parser.
9. **Closing entries (source `CLOSING`) must be excluded** when computing CPC, ESG, liasse and any "charges/produits" report. Use `trial_balance(..., include_closing=False)` (default) and `closing.year_result()`.
10. **Do not invent official data**: CGNC accounts, DGI/CNSS file formats, liasse cell mappings must come from official documents and be validated by the expert.
11. **INEO documents live in private storage (`MEDIA_ROOT/<company_id>/`), never served via a static URL.** Downloads check company access; `CLIENT_USER` holds ONLY `upload` (no ledger access, simplified portal only); INEO entries are always created as DRAFT and never auto-validated.

## API and frontend rules
- API = plain Django JSON views in `api/` (no DRF). Every view uses the `@api` decorator and `company_for(request, company_id, perm)`:
  not visible -> 404, visible but missing right -> 403, rule violation (`LedgerError`) -> 400 with a French message.
  Decimals travel as strings (`"1234.50"`), never floats. Entries are only created/edited through `ledger.services`.
- Frontend (`frontend/`, React + TS strict): all money math in integer cents (`src/lib/money.ts`); grid logic is pure and unit-tested
  (`src/lib/entryGrid.ts`). Async handlers must read the latest state (`linesRef`) and must not trust a lookup computed for older input.
- One app: every module (Compta, TVA, États financiers, Paie, INEO) is a section of `src/nav.ts`, same company/year switcher.
- After UI changes: `npm run test && npm run build`, then `python e2e/run_browser_test.py` against `demo_data`.

## Master data rules (step 2)
- Business rules for accounts, chart import, tiers, journals, TVA codes and settings live in `ledger/master.py`; views only check permissions and map errors.
- Permission `manage_master_data` (expert, super admin) for accounts/journals/TVA codes/settings/company; tiers need `write`; year-close actions need `close_period`.
- A master record that is USED is frozen where it matters: account code/type, journal code/type, TVA code rate/nature. Never delete used records; deactivate (accounts with a non-zero balance cannot be deactivated). Changing a TVA rate = close the old code (`valid_to`) and create a new one.
- Imports (chart, tiers) are previewed first, all-or-nothing (any error imports nothing) and idempotent. Never ship an invented official chart: `ledger/data/cgnc_starter.csv` is a starter only.
- Tiers get their auxiliary account automatically from `LedgerSettings` prefix + width (default 3421/4411 + 4 digits).

## Workflow
- Write the test first for any calculation. Golden cases come from real (anonymised) documents.
- Run the tests on SQLite AND PostgreSQL before saying "done" (see README). A change that only passes on SQLite is not done.
- Small vertical slices. One migration per change; never edit an applied migration.
- UI strings in French (translatable); Arabic/RTL must keep working.
- `docs/FEATURE_MAP.md` is the backlog (what to build, status, order).
- `docs/REFERENCE_DATA_STATUS.md` says which numbers are confirmed. Treat anything marked CHECK/WRONG/UNVERIFIED as not usable.
- If a legal rule is unclear, stop and list the question in `docs/OPEN_QUESTIONS.md` instead of guessing.
