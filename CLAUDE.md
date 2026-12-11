# compta-ma — instructions for Claude Code

Unified Moroccan accounting platform (Compta + TVA + États financiers + Paie + INEO) in ONE web app. French UI, MAD.
Stack: Django 5.2 (apps `core`, `ledger`, `api`) + React/TypeScript/Vite in `frontend/`. PostgreSQL 16 in production, SQLite in dev.

ALWAYS read first: `AGENTS.md` (invariants and conventions), `README.md`, `docs/FEATURE_MAP.md`, `docs/OPEN_QUESTIONS.md`, `docs/REFERENCE_DATA_STATUS.md`.

## Hard rules (never weaken a test to pass)
1. Money = `Decimal`/NUMERIC(15,2) in Python, integer cents in the frontend. Never float. Decimals travel as strings in the API.
2. Every tenant table has `company`; scope every query by `companies_for(user)`. Not visible -> 404, missing right -> 403, rule violation -> 400 with a French message.
3. Only `ledger.services.create_entry()` creates entries (other modules post with `source_module` + `source_ref`, idempotent). Validated entries are immutable. Closing entries are excluded from CPC/ESG/liasse.
4. Legal parameters (rates, brackets, ceilings, depreciation tables, account mappings) are DATED DATA, never constants in code.
5. NEVER invent official data (CGNC lists, DGI/CNSS formats, liasse mappings, tax tables). If a value is not in a document given to you: record it in `docs/OPEN_QUESTIONS.md` + `docs/REFERENCE_DATA_STATUS.md`, build the feature to load it from a file, and use clearly labelled PLACEHOLDER data in tests.
6. Audit every business-data change (see `ledger/signals.py`). Never edit an applied migration.
7. Both test suites must pass: SQLite AND PostgreSQL (trigger tests are skipped on SQLite only).

## Commands (Windows, venv activated)
- Backend tests: `python manage.py test --noinput` (PostgreSQL: set `DATABASE_URL=postgres://compta:compta@127.0.0.1:5433/compta` first; start it with `docker run -d -p 5433:5432 -e POSTGRES_USER=compta -e POSTGRES_PASSWORD=compta -e POSTGRES_DB=compta postgres:16`).
- Migrations check: `python manage.py makemigrations --check --dry-run`
- Frontend: `cd frontend && npm run test && npx tsc --noEmit && npm run build`
- Demo data: `python manage.py demo_data` (users `expert@demo.ma`, `collab@demo.ma`, `client@demo.ma`, password `demo-password-123`). Extend it for every feature.
- Browser test: server running on demo data, then `python e2e/run_browser_test.py` (Playwright + Chrome; adapt the Chrome path on Windows). Extend it for every new screen.

## How to work
- Vertical slices: model+migration -> service (rules in `ledger/` modules, not in views) -> API (`api/`, `@api` decorator, `company_for`) -> UI (`frontend/src/pages`, nav in `src/nav.ts`) -> tests -> demo data -> docs.
- Tests together with code. Hand-computed golden examples (show the arithmetic in a comment) until real samples exist.
- Every endpoint: tests for 401, 404 (other company), 403 (role), 400 (validation), exact Decimal results.
- UI: French, keyboard friendly, loading/error/empty states, pure logic unit-tested with vitest. Async handlers read the latest state (see `linesRef` in Saisie.tsx).
- At the end of a step: update README, AGENTS.md, FEATURE_MAP (mark DONE + what is missing), OPEN_QUESTIONS, REFERENCE_DATA_STATUS; commit in small logical commits.
- Final report of a step: what was built, the exact commands run with REAL output (test counts SQLite + PostgreSQL, vitest, tsc, build, browser test), open questions, known gaps. Never claim something works unless you ran it. Then STOP and wait.
