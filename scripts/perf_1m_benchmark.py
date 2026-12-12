"""Performance benchmark on 1,000,000 EntryLine rows (PostgreSQL 16).

Usage:
  DATABASE_URL=postgres://compta:compta@127.0.0.1:5433/compta_perf_1m python scripts/perf_1m_benchmark.py --seed
  DATABASE_URL=postgres://compta:compta@127.0.0.1:5433/compta_perf_1m python scripts/perf_1m_benchmark.py --run
  DATABASE_URL=postgres://compta:compta@127.0.0.1:5433/compta_perf_1m python scripts/perf_1m_benchmark.py --run --explain

Not part of the normal Django test suite. Generates 500,000 balanced 2-line entries
(= 1,000,000 EntryLine rows) across 2 fiscal years (2025 & 2026) with realistic journals,
accounts, third parties, lettering (~95% lettered, ~5% open), and ~500 drafts."""
import argparse
from datetime import date
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

from core.models import Cabinet, CabinetMembership, Company, Role, User  # noqa: E402
from ledger import reports, services  # noqa: E402
from ledger.master import create_third_party  # noqa: E402
from ledger.models import Account, Entry, EntryLine, FiscalYear, Journal, LetteringGroup, TaxCode, ThirdParty  # noqa: E402

PERF_ICE = "009999999000099"
N_ENTRIES = 500_000  # 2 lines each => 1,000,000 EntryLine rows


def seed_1m():
    t0 = time.perf_counter()
    cab, _ = Cabinet.objects.get_or_create(name="Cabinet Perf", defaults={"contact_email": "perf@demo.ma"})
    co, created = Company.objects.get_or_create(
        ice=PERF_ICE,
        defaults=dict(
            name="PERF 1M SARL", legal_form="SARL", identifiant_fiscal="99999999",
            registre_commerce="RC PERF", address="1 Bd Perf", city="Casablanca", cabinet=cab,
        ),
    )
    if created:
        call_command("init_company_ledger", co.ice, verbosity=0)

    user, _ = User.objects.get_or_create(email="perf@demo.ma")
    user.set_password("PerfPass!2026")
    user.save()
    CabinetMembership.objects.get_or_create(user=user, cabinet=cab, defaults={"role": Role.EXPERT_COMPTABLE})

    fy25, _ = FiscalYear.objects.get_or_create(company=co, start_date=date(2025, 1, 1), end_date=date(2025, 12, 31))
    fy26, _ = FiscalYear.objects.get_or_create(company=co, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))

    # Create 40 clients & 40 suppliers (auxiliary accounts 34210001..40, 44110001..40)
    if ThirdParty.objects.filter(company=co).count() < 80:
        for i in range(1, 41):
            create_third_party(co, "CLIENT", f"Client Perf {i:02d}", ice=f"00100000000{i:04d}")
            create_third_party(co, "FOURNISSEUR", f"Fournisseur Perf {i:02d}", ice=f"00200000000{i:04d}")

    existing_lines = EntryLine.objects.filter(company=co).count()
    if existing_lines >= N_ENTRIES * 2:
        print(f"Already seeded: {existing_lines:,} lines.")
        return

    journals = {j.code: str(j.id) for j in Journal.objects.filter(company=co)}
    acc_6111 = str(Account.objects.get(company=co, code="6111").id)
    acc_7111 = str(Account.objects.get(company=co, code="7111").id)
    acc_5141 = str(Account.objects.get(company=co, code="5141").id)
    tc_tva20 = str(TaxCode.objects.get(company=co, code="TVA20").id)
    tc_ded20 = str(TaxCode.objects.get(company=co, code="DED20").id)
    clients = list(ThirdParty.objects.filter(company=co, kind="CLIENT").values_list("id", "account_id"))
    suppliers = list(ThirdParty.objects.filter(company=co, kind="FOURNISSEUR").values_list("id", "account_id"))

    # Create one LetteringGroup per tiers account to mark ~95% of older lines as lettered
    lg_by_acc = {}
    for _, acc_id in clients + suppliers:
        lg, _ = LetteringGroup.objects.get_or_create(company=co, account_id=acc_id, code="AA", defaults={"created_by": user})
        lg_by_acc[str(acc_id)] = str(lg.id)

    cid = str(co.id)
    uid = str(user.id)
    fy25_id, fy26_id = str(fy25.id), str(fy26.id)
    j_ven, j_ach, j_bq = journals["VEN"], journals["ACH"], journals["BQ1"]

    client_ids = [str(x[0]) for x in clients]
    client_accs = [str(x[1]) for x in clients]
    client_lgs = [lg_by_acc[str(x[1])] for x in clients]
    supp_ids = [str(x[0]) for x in suppliers]
    supp_accs = [str(x[1]) for x in suppliers]
    supp_lgs = [lg_by_acc[str(x[1])] for x in suppliers]

    print(f"Seeding {N_ENTRIES:,} entries ({N_ENTRIES * 2:,} lines) into PostgreSQL...")
    with connection.cursor() as cur:
        # Temporarily disable user immutability triggers ONLY for bulk benchmark seeding
        cur.execute("ALTER TABLE ledger_entry DISABLE TRIGGER USER;")
        cur.execute("ALTER TABLE ledger_entryline DISABLE TRIGGER USER;")
        try:
            # Insert 500,000 entries via generate_series (250k in 2025, 250k in 2026)
            # Journals: i%3==0 -> VEN, i%3==1 -> ACH, i%3==2 -> BQ1
            # Last 500 entries of 2026 are DRAFT, rest VALIDATED
            cur.execute(
                """
                INSERT INTO ledger_entry (
                    id, company_id, fiscal_year_id, journal_id, number, entry_date,
                    document_ref, description, source_module, source_ref, status,
                    validated_at, validated_by_id, created_by_id, created_at
                )
                SELECT
                    md5('entry-' || g::text)::uuid,
                    %s::uuid,
                    CASE WHEN g <= 250000 THEN %s::uuid ELSE %s::uuid END,
                    CASE (g %% 3) WHEN 0 THEN %s::uuid WHEN 1 THEN %s::uuid ELSE %s::uuid END,
                    CASE WHEN g > 499500 THEN NULL ELSE g END,
                    CASE WHEN g <= 250000
                         THEN DATE '2025-01-01' + ((g - 1) %% 365)
                         ELSE DATE '2026-01-01' + ((g - 250001) %% 365) END,
                    'DOC-' || g::text,
                    'Écriture perf #' || g::text,
                    'IMPORT',
                    '',
                    CASE WHEN g > 499500 THEN 'DRAFT' ELSE 'VALIDATED' END,
                    CASE WHEN g > 499500 THEN NULL ELSE NOW() END,
                    CASE WHEN g > 499500 THEN NULL ELSE %s::uuid END,
                    %s::uuid,
                    NOW()
                FROM generate_series(1, %s) AS g;
                """,
                [cid, fy25_id, fy26_id, j_ven, j_ach, j_bq, uid, uid, N_ENTRIES],
            )

            # Debit lines (500,000 rows)
            cur.execute(
                """
                WITH c_arr AS (SELECT %s::uuid[] AS tp, %s::uuid[] AS acc, %s::uuid[] AS lg),
                     s_arr AS (SELECT %s::uuid[] AS tp, %s::uuid[] AS acc, %s::uuid[] AS lg)
                INSERT INTO ledger_entryline (
                    id, entry_id, company_id, account_id, third_party_id, position,
                    debit, credit, label, due_date, tax_code_id,
                    currency_code, exchange_rate, foreign_amount, lettering_id, lettered_at, bank_match_id
                )
                SELECT
                    md5('line-d-' || g::text)::uuid,
                    md5('entry-' || g::text)::uuid,
                    %s::uuid,
                    CASE (g %% 3)
                        WHEN 0 THEN c_arr.acc[1 + (g %% 40)]
                        WHEN 1 THEN %s::uuid
                        ELSE %s::uuid
                    END,
                    CASE (g %% 3) WHEN 0 THEN c_arr.tp[1 + (g %% 40)] ELSE NULL END,
                    0,
                    ((100 + (g %% 900))::numeric(15,2)),
                    0.00,
                    'Ligne débit #' || g::text,
                    CASE WHEN (g %% 3) = 0 THEN
                        (CASE WHEN g <= 250000 THEN DATE '2025-01-01' + ((g - 1) %% 365)
                              ELSE DATE '2026-01-01' + ((g - 250001) %% 365) END) + 30
                    ELSE NULL END,
                    CASE WHEN (g %% 3) = 1 THEN %s::uuid ELSE NULL END,
                    'MAD', 1.000000, NULL,
                    CASE WHEN (g %% 3) = 0 AND (g %% 20) <> 0 THEN c_arr.lg[1 + (g %% 40)] ELSE NULL END,
                    CASE WHEN (g %% 3) = 0 AND (g %% 20) <> 0 THEN NOW() ELSE NULL END,
                    NULL
                FROM generate_series(1, %s) AS g, c_arr, s_arr;
                """,
                [client_ids, client_accs, client_lgs, supp_ids, supp_accs, supp_lgs,
                 cid, acc_6111, acc_5141, tc_ded20, N_ENTRIES],
            )

            # Credit lines (500,000 rows)
            cur.execute(
                """
                WITH c_arr AS (SELECT %s::uuid[] AS tp, %s::uuid[] AS acc, %s::uuid[] AS lg),
                     s_arr AS (SELECT %s::uuid[] AS tp, %s::uuid[] AS acc, %s::uuid[] AS lg)
                INSERT INTO ledger_entryline (
                    id, entry_id, company_id, account_id, third_party_id, position,
                    debit, credit, label, due_date, tax_code_id,
                    currency_code, exchange_rate, foreign_amount, lettering_id, lettered_at, bank_match_id
                )
                SELECT
                    md5('line-c-' || g::text)::uuid,
                    md5('entry-' || g::text)::uuid,
                    %s::uuid,
                    CASE (g %% 3)
                        WHEN 0 THEN %s::uuid
                        WHEN 1 THEN s_arr.acc[1 + (g %% 40)]
                        ELSE c_arr.acc[1 + (g %% 40)]
                    END,
                    CASE (g %% 3)
                        WHEN 1 THEN s_arr.tp[1 + (g %% 40)]
                        WHEN 2 THEN c_arr.tp[1 + (g %% 40)]
                        ELSE NULL
                    END,
                    1,
                    0.00,
                    ((100 + (g %% 900))::numeric(15,2)),
                    'Ligne crédit #' || g::text,
                    CASE WHEN (g %% 3) = 1 THEN
                        (CASE WHEN g <= 250000 THEN DATE '2025-01-01' + ((g - 1) %% 365)
                              ELSE DATE '2026-01-01' + ((g - 250001) %% 365) END) + 45
                    ELSE NULL END,
                    CASE WHEN (g %% 3) = 0 THEN %s::uuid ELSE NULL END,
                    'MAD', 1.000000, NULL,
                    CASE WHEN (g %% 3) = 1 AND (g %% 20) <> 0 THEN s_arr.lg[1 + (g %% 40)]
                         WHEN (g %% 3) = 2 AND (g %% 20) <> 0 THEN c_arr.lg[1 + (g %% 40)]
                         ELSE NULL END,
                    CASE WHEN ((g %% 3) IN (1, 2)) AND (g %% 20) <> 0 THEN NOW() ELSE NULL END,
                    NULL
                FROM generate_series(1, %s) AS g, c_arr, s_arr;
                """,
                [client_ids, client_accs, client_lgs, supp_ids, supp_accs, supp_lgs,
                 cid, acc_7111, tc_tva20, N_ENTRIES],
            )
        finally:
            cur.execute("ALTER TABLE ledger_entry ENABLE TRIGGER USER;")
            cur.execute("ALTER TABLE ledger_entryline ENABLE TRIGGER USER;")
        cur.execute("ANALYZE ledger_entry; ANALYZE ledger_entryline;")

    dt = time.perf_counter() - t0
    print(f"Seeded {Entry.objects.filter(company=co).count():,} entries and {EntryLine.objects.filter(company=co).count():,} lines in {dt:.2f}s.")


def _time(label, fn):
    t0 = time.perf_counter()
    res = fn()
    ms = (time.perf_counter() - t0) * 1000
    print(f"  {label:<44} {ms:8.1f} ms")
    return ms, res


def run_benchmark(explain=False):
    co = Company.objects.get(ice=PERF_ICE)
    fy26 = FiscalYear.objects.get(company=co, start_date=date(2026, 1, 1))
    j_ven = Journal.objects.get(company=co, code="VEN")
    sample_client = ThirdParty.objects.filter(company=co, kind="CLIENT").order_by("name").first()

    with connection.cursor() as cur:
        cur.execute("ANALYZE ledger_entry; ANALYZE ledger_entryline;")

    n_entries = Entry.objects.filter(company=co).count()
    n_lines = EntryLine.objects.filter(company=co).count()
    print(f"=== BENCHMARK ({connection.vendor}): {n_entries:,} entries / {n_lines:,} lines ===")

    results = {}
    results["trial_balance_fy26"], _ = _time(
        "1. trial_balance (FY26, 500k lines)",
        lambda: services.trial_balance(co, fy26),
    )
    results["balance_report_q1"], _ = _time(
        "2. balance report (Q1 2026, open+mvt+close)",
        lambda: reports.balance(co, fy26, date_from=date(2026, 1, 1), date_to=date(2026, 3, 31)),
    )
    results["grand_livre_1_client_q1"], _ = _time(
        "3. grand_livre (1 client account, Q1 2026)",
        lambda: reports.general_ledger(
            co, fy26, date_from=date(2026, 1, 1), date_to=date(2026, 3, 31),
            account_from=sample_client.account.code, account_to=sample_client.account.code,
        ),
    )
    results["aged_balance_clients"], _ = _time(
        "4. aged_balance CLIENT (as_of 2026-06-30)",
        lambda: reports.aged_balance(co, kind="CLIENT", as_of=date(2026, 6, 30)),
    )
    results["justificatif_1_client"], _ = _time(
        "5. justificatif de solde (1 client account)",
        lambda: reports.justificatif(co, as_of=date(2026, 6, 30), account_code=sample_client.account.code),
    )
    results["entries_page1_ven"], _ = _time(
        "6. entries list page 1 (FY26, journal VEN)",
        lambda: list(
            Entry.objects.filter(company=co, fiscal_year=fy26, journal=j_ven)
            .order_by("-entry_date", "-number")[:50]
        ),
    )
    results["draft_count"], _ = _time(
        "7. cabinet/dashboard draft count",
        lambda: Entry.objects.filter(company=co, status=Entry.Status.DRAFT).count(),
    )
    results["unlettered_count_client"], _ = _time(
        "8. lettrage unlettered lines (1 client)",
        lambda: list(
            EntryLine.objects.filter(
                company=co, account=sample_client.account, lettering__isnull=True,
                entry__status=Entry.Status.VALIDATED,
            ).select_related("entry", "entry__journal").order_by("entry__entry_date")[:200]
        ),
    )

    if explain and connection.vendor == "postgresql":
        print("\n--- EXPLAIN (ANALYZE, BUFFERS) key plans ---")
        plans = [
            (
                "aged_balance open items",
                """
                SELECT el.third_party_id, el.debit, el.credit, el.due_date, e.entry_date
                FROM ledger_entryline el
                JOIN ledger_entry e ON e.id = el.entry_id
                JOIN ledger_account a ON a.id = el.account_id
                WHERE el.company_id = %s AND el.lettering_id IS NULL
                  AND e.status = 'VALIDATED' AND e.source_module <> 'CLOSING'
                  AND e.entry_date <= DATE '2026-06-30'
                  AND a.account_type = 'TIERS_CLIENT'
                """,
                [str(co.id)],
            ),
            (
                "draft count",
                "SELECT COUNT(*) FROM ledger_entry WHERE company_id = %s AND status = 'DRAFT'",
                [str(co.id)],
            ),
            (
                "entries list VEN page 1",
                """
                SELECT id, entry_date, number FROM ledger_entry
                WHERE company_id = %s AND fiscal_year_id = %s AND journal_id = %s
                ORDER BY entry_date DESC, number DESC LIMIT 50
                """,
                [str(co.id), str(fy26.id), str(j_ven.id)],
            ),
            (
                "unlettered lines for 1 client",
                """
                SELECT el.id, el.debit, el.credit, e.entry_date
                FROM ledger_entryline el
                JOIN ledger_entry e ON e.id = el.entry_id
                WHERE el.company_id = %s AND el.account_id = %s AND el.lettering_id IS NULL
                  AND e.status = 'VALIDATED'
                ORDER BY e.entry_date LIMIT 200
                """,
                [str(co.id), str(sample_client.account_id)],
            ),
        ]
        with connection.cursor() as cur:
            for title, sql, params in plans:
                print(f"\n[{title}]")
                cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
                for (line,) in cur.fetchall():
                    if any(k in line for k in ("Scan", "Index", "Sort", "Execution Time", "Planning Time", "Rows Removed")):
                        print("  ", line)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--explain", action="store_true")
    args = ap.parse_args()
    if args.seed:
        seed_1m()
    if args.run:
        run_benchmark(explain=args.explain)
