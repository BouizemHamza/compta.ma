"""Reports: hand-computed golden examples. Scenario (all MAD, 2026):

  E1 01-10 VEN  client Alpha  D 1200 (due 02-09) / 7111 C 1000 / 4455 C 200   piece F001
  E2 02-15 VEN  client Alpha  D  600 (due 03-17) / 7111 C  500 / 4455 C 100   piece F002
  E3 03-01 BQ1  5141 D 1200 / client Alpha C 1200                            (payment of F001, lettered with E1)
  E4 03-05 ACH  6111 D 800 / 34552 D 160 / supplier Zeta C 960 (due 04-04)
  E5 04-01 VEN  client Beta   D  120 (due 05-01) / 7111 C 100 / 4455 C 20
"""
import csv
import io
from datetime import date
from decimal import Decimal as D

from django.core.management import call_command
from openpyxl import load_workbook

from core.models import Role
from ledger import closing, reports
from ledger.errors import LedgerError
from ledger.master import create_third_party
from ledger.models import Entry, FiscalYear, Journal
from ledger.services import create_entry, letter_lines, trial_balance, validate_entry

from .tests import ApiBase


class ReportBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.j = {c: Journal.objects.get(company=self.company, code=c) for c in ("ACH", "VEN", "BQ1", "OD")}
        self.alpha = create_third_party(self.company, "CLIENT", "Client Alpha")
        self.beta = create_third_party(self.company, "CLIENT", "Client Beta")
        self.zeta = create_third_party(self.company, "FOURNISSEUR", "Fournisseur Zeta")
        self.a, self.b, self.z = self.alpha.account.code, self.beta.account.code, self.zeta.account.code

    def post(self, j, d, lines, ref="", **kw):
        return create_entry(self.company, self.j[j], d, "op", lines, document_ref=ref, validate=kw.pop("validate", True),
                            user=self.expert, **kw)

    def scenario(self):
        e1 = self.post("VEN", date(2026, 1, 10), [
            {"account": self.a, "third_party": self.alpha, "debit": "1200", "due_date": date(2026, 2, 9)},
            {"account": "7111", "credit": "1000"}, {"account": "4455", "credit": "200"}], "F001")
        e2 = self.post("VEN", date(2026, 2, 15), [
            {"account": self.a, "third_party": self.alpha, "debit": "600", "due_date": date(2026, 3, 17)},
            {"account": "7111", "credit": "500"}, {"account": "4455", "credit": "100"}], "F002")
        e3 = self.post("BQ1", date(2026, 3, 1), [
            {"account": "5141", "debit": "1200"}, {"account": self.a, "third_party": self.alpha, "credit": "1200"}], "VIR1")
        letter_lines([e1.lines.get(account__code=self.a), e3.lines.get(account__code=self.a)], user=self.expert)
        self.post("ACH", date(2026, 3, 5), [
            {"account": "6111", "debit": "800"}, {"account": "34552", "debit": "160"},
            {"account": self.z, "third_party": self.zeta, "credit": "960", "due_date": date(2026, 4, 4)}], "A001")
        self.post("VEN", date(2026, 4, 1), [
            {"account": self.b, "third_party": self.beta, "debit": "120", "due_date": date(2026, 5, 1)},
            {"account": "7111", "credit": "100"}, {"account": "4455", "credit": "20"}], "F003")
        return e1, e2, e3


class GeneralLedgerTests(ReportBase):
    def test_opening_running_balance_and_totals(self):
        self.scenario()
        r = reports.general_ledger(self.company, self.fy, date_from=date(2026, 2, 1), account_from=self.a, account_to=self.a)
        kinds = [x.get("_kind") for x in r["rows"]]
        self.assertEqual(kinds, ["group", "opening", None, None, "total"])
        opening, l2, l3, total = r["rows"][1], r["rows"][2], r["rows"][3], r["rows"][4]
        # opening: E1 only (January) -> 1200 D. Then +600 -> 1800 D, then -1200 -> 600 D.
        self.assertEqual((opening["solde"], opening["sens"]), (D("1200.00"), "D"))
        self.assertEqual((l2["debit"], l2["solde"], l2["sens"]), (D("600.00"), D("1800.00"), "D"))
        self.assertEqual((l3["credit"], l3["solde"], l3["sens"]), (D("1200.00"), D("600.00"), "D"))
        self.assertEqual((total["debit"], total["credit"], total["solde"]), (D("600.00"), D("1200.00"), D("600.00")))

    def test_credit_balance_side_and_period_filter(self):
        self.scenario()
        r = reports.general_ledger(self.company, self.fy, date_from=date(2026, 1, 1), date_to=date(2026, 3, 31),
                                   account_from="7111", account_to="7111")
        self.assertEqual(r["totals"], {"debit": D("0.00"), "credit": D("1500.00")})  # 1000 + 500 (E5 is in April)
        self.assertEqual(r["rows"][-1]["solde"], D("1500.00"))
        self.assertEqual(r["rows"][-1]["sens"], "C")

    def test_auxiliary_ledger_by_third_party(self):
        self.scenario()
        r = reports.general_ledger(self.company, self.fy, group="third_party", kind="CLIENT")
        groups = [x["label"] for x in r["rows"] if x.get("_kind") == "group"]
        self.assertEqual(groups, ["Client Alpha", "Client Beta"])
        alpha_total = [x for x in r["rows"] if x.get("_kind") == "total"][0]
        # Alpha: 1200 + 600 debit, 1200 credit -> 600 D
        self.assertEqual((alpha_total["debit"], alpha_total["credit"], alpha_total["solde"]),
                         (D("1800.00"), D("1200.00"), D("600.00")))
        one = reports.general_ledger(self.company, self.fy, group="third_party", third_party=self.beta.pk)
        self.assertEqual(one["totals"]["debit"], D("120.00"))

    def test_drafts_excluded_unless_requested(self):
        self.scenario()
        self.post("ACH", date(2026, 5, 1), [{"account": "6111", "debit": "50"}, {"account": "4411", "credit": "50"}],
                  validate=False)
        base = reports.general_ledger(self.company, self.fy, account_from="6111", account_to="6111")
        self.assertEqual(base["totals"]["debit"], D("800.00"))
        withd = reports.general_ledger(self.company, self.fy, account_from="6111", account_to="6111", include_drafts=True)
        self.assertEqual(withd["totals"]["debit"], D("850.00"))
        self.assertEqual(withd["rows"][-2]["number"], "brouillon")

    def test_bad_period(self):
        with self.assertRaises(LedgerError):
            reports.general_ledger(self.company, self.fy, date_from=date(2026, 5, 1), date_to=date(2026, 4, 1))


class JournalTests(ReportBase):
    def test_journal_and_centralisateur(self):
        self.scenario()
        r = reports.journal_report(self.company, self.fy, journal_id=self.j["VEN"].pk)
        # VEN: E1 1200, E2 600, E5 120 -> 1920 each side
        self.assertEqual(r["totals"], {"debit": D("1920.00"), "credit": D("1920.00")})
        self.assertEqual(len(r["rows"]), 9)
        c = reports.journal_centralisateur(self.company, self.fy)
        ven = [(x["month"], x["debit"], x["credit"], x["entries"]) for x in c["rows"] if x["journal"] == "VEN"]
        self.assertEqual(ven, [("2026-01", D("1200.00"), D("1200.00"), 1), ("2026-02", D("600.00"), D("600.00"), 1),
                               ("2026-04", D("120.00"), D("120.00"), 1)])
        self.assertEqual(c["totals"]["debit"], c["totals"]["credit"])
        with self.assertRaises(LedgerError):
            reports.journal_report(self.company, self.fy, journal_id="00000000-0000-0000-0000-000000000000")


class BalanceTests(ReportBase):
    def test_reconciles_with_service_trial_balance(self):
        self.scenario()
        r = reports.balance(self.company, self.fy)
        tb = {x["code"]: x for x in trial_balance(self.company, self.fy)}
        self.assertEqual({x["code"] for x in r["rows"]}, set(tb))
        for x in r["rows"]:
            self.assertEqual((x["debit"], x["credit"], x["close_d"], x["close_c"]),
                             (tb[x["code"]]["debit"], tb[x["code"]]["credit"], tb[x["code"]]["solde_debiteur"],
                              tb[x["code"]]["solde_crediteur"]))
        t = r["totals"]
        self.assertEqual(t["debit"], t["credit"])
        self.assertEqual(t["close_d"], t["close_c"])

    def test_opening_movements_closing_columns(self):
        self.scenario()
        r = reports.balance(self.company, self.fy, date_from=date(2026, 3, 1), date_to=date(2026, 3, 31))
        by = {x["code"]: x for x in r["rows"]}
        # client Alpha: before March = 1200 + 600 = 1800 D; March: credit 1200 -> closing 600 D
        al = by[self.a]
        self.assertEqual((al["open_d"], al["debit"], al["credit"], al["close_d"], al["close_c"]),
                         (D("1800.00"), D("0.00"), D("1200.00"), D("600.00"), D("0.00")))
        self.assertIn("6111", by)
        self.assertNotIn(self.b, by)  # Beta has no balance before nor movement in March

    def test_only_moved_and_class_filter(self):
        self.scenario()
        r = reports.balance(self.company, self.fy, date_from=date(2026, 3, 1), date_to=date(2026, 3, 31), only_moved=True)
        self.assertEqual({x["code"] for x in r["rows"]}, {self.a, "5141", "6111", "34552", self.z})
        r7 = reports.balance(self.company, self.fy, classes=["7"])
        self.assertEqual({x["code"] for x in r7["rows"]}, {"7111"})
        self.assertEqual(r7["rows"][0]["close_c"], D("1600.00"))

    def test_balance_des_tiers(self):
        self.scenario()
        r = reports.balance(self.company, self.fy, group="third_party", kind="FOURNISSEUR")
        self.assertEqual([(x["label"], x["close_c"]) for x in r["rows"]], [("Fournisseur Zeta", D("960.00"))])

    def test_closing_entry_excluded_by_default(self):
        self.scenario()
        closing.provisional_close(self.fy, user=self.expert)
        ce = closing.generate_closing_entry(self.fy, user=self.expert)
        validate_entry(ce, self.expert)
        by = {x["code"]: x for x in reports.balance(self.company, self.fy)["rows"]}
        self.assertEqual(by["7111"]["close_c"], D("1600.00"))
        after = {x["code"]: x for x in reports.balance(self.company, self.fy, include_closing=True)["rows"]}
        self.assertEqual((after["7111"]["close_c"], after["7111"]["close_d"]), (D("0.00"), D("0.00")))
        gl = reports.general_ledger(self.company, self.fy, account_from="7111", account_to="7111")
        self.assertEqual(gl["totals"]["debit"], D("0.00"))


class AgedBalanceTests(ReportBase):
    def test_buckets(self):
        self.scenario()
        r = reports.aged_balance(self.company, kind="CLIENT", as_of=date(2026, 6, 30))
        self.assertEqual(r["meta"]["buckets"], ["Non échu", "0-30 j", "31-60 j", "61-90 j", "> 90 j"])
        by = {x["name"]: x for x in r["rows"]}
        # Alpha F002 600 due 03-17 -> 105 days overdue -> "> 90"; F001 is lettered (excluded).
        self.assertEqual((by["Client Alpha"]["b4"], by["Client Alpha"]["total"]), (D("600.00"), D("600.00")))
        # Beta 120 due 05-01 -> 60 days -> "31-60" (60 <= 60)
        self.assertEqual((by["Client Beta"]["b2"], by["Client Beta"]["total"]), (D("120.00"), D("120.00")))
        self.assertEqual(r["totals"]["total"], D("720.00"))

    def test_boundary_days(self):
        self.scenario()

        def bucket(as_of):
            r = reports.aged_balance(self.company, kind="CLIENT", as_of=as_of)
            beta = [x for x in r["rows"] if x["name"] == "Client Beta"][0]
            return [i for i in range(5) if beta[f"b{i}"] != 0][0]
        self.assertEqual(bucket(date(2026, 4, 30)), 0)  # day before due date: not due
        self.assertEqual(bucket(date(2026, 5, 1)), 1)   # due today: 0 days overdue
        self.assertEqual(bucket(date(2026, 5, 31)), 1)  # 30 days
        self.assertEqual(bucket(date(2026, 6, 1)), 2)   # 31 days
        self.assertEqual(bucket(date(2026, 6, 30)), 2)  # 60 days
        self.assertEqual(bucket(date(2026, 7, 1)), 3)   # 61 days
        self.assertEqual(bucket(date(2026, 7, 30)), 3)  # 90 days
        self.assertEqual(bucket(date(2026, 7, 31)), 4)  # 91 days

    def test_suppliers_sign_and_custom_edges(self):
        self.scenario()
        r = reports.aged_balance(self.company, kind="FOURNISSEUR", as_of=date(2026, 4, 20), edges=[10, 20])
        self.assertEqual(r["meta"]["buckets"], ["Non échu", "0-10 j", "11-20 j", "> 20 j"])
        self.assertEqual(r["rows"][0]["total"], D("960.00"))  # credit balance shown positive for payables
        self.assertEqual(r["rows"][0]["b2"], D("960.00"))      # 04-04 -> 16 days overdue
        for bad in ([], [0, 5], [30, 30], [60, 30], [1, 2, 3, 4, 5, 6]):
            with self.assertRaises(LedgerError):
                reports.aged_balance(self.company, kind="CLIENT", as_of=date(2026, 6, 30), edges=bad)
        with self.assertRaises(LedgerError):
            reports.aged_balance(self.company, kind="AUTRE", as_of=date(2026, 6, 30))

    def test_unallocated_payment_is_negative_and_as_of_filters_future(self):
        self.scenario()
        self.post("BQ1", date(2026, 6, 20), [{"account": "5141", "debit": "50"},
                                             {"account": self.b, "third_party": self.beta, "credit": "50"}])
        r = reports.aged_balance(self.company, kind="CLIENT", as_of=date(2026, 6, 30))
        beta = [x for x in r["rows"] if x["name"] == "Client Beta"][0]
        self.assertEqual(beta["total"], D("70.00"))      # 120 - 50
        self.assertEqual(beta["b2"], D("120.00"))   # invoice: 60 days overdue
        self.assertEqual(beta["b1"], D("-50.00"))   # payment of 06-20: 10 days old, negative amount
        early = reports.aged_balance(self.company, kind="CLIENT", as_of=date(2026, 2, 28))
        self.assertEqual([x["name"] for x in early["rows"]], ["Client Alpha"])  # Beta not yet invoiced

    def test_no_double_count_after_carry_over(self):
        self.scenario()
        closing.provisional_close(self.fy, user=self.expert)
        validate_entry(closing.generate_closing_entry(self.fy, user=self.expert), self.expert)
        nxt = closing.create_next_fiscal_year(self.fy)
        an = closing.generate_opening_entry(self.fy, user=self.expert)
        validate_entry(an, self.expert)
        self.assertEqual(an.source_module, Entry.Source.OPENING)
        r = reports.aged_balance(self.company, kind="CLIENT", as_of=date(2027, 1, 31))
        self.assertEqual(r["totals"]["total"], D("720.00"))  # not 1440
        # before the à-nouveaux date, the original lines of 2026 are used
        r2 = reports.aged_balance(self.company, kind="CLIENT", as_of=date(2026, 12, 31))
        self.assertEqual(r2["totals"]["total"], D("720.00"))


class JustificatifTests(ReportBase):
    def test_unlettered_lines_equal_account_balance(self):
        self.scenario()
        r = reports.justificatif(self.company, as_of=date(2026, 6, 30), account_code=self.a)
        self.assertEqual([x["piece"] for x in r["rows"]], ["F002"])
        self.assertEqual((r["meta"]["solde"], r["meta"]["sens"]), (D("600.00"), "D"))
        ledger = reports.balance(self.company, self.fy)
        al = [x for x in ledger["rows"] if x["code"] == self.a][0]
        self.assertEqual(al["close_d"], r["meta"]["solde"])  # lettered lines net to zero
        by_tiers = reports.justificatif(self.company, as_of=date(2026, 6, 30), third_party=self.alpha.pk)
        self.assertEqual(by_tiers["meta"]["solde"], D("600.00"))
        with self.assertRaises(LedgerError):
            reports.justificatif(self.company, as_of=date(2026, 6, 30))


class FecTests(ReportBase):
    def test_columns_flagged_unverified(self):
        self.scenario()
        r = reports.fec_export(self.company, self.fy)
        self.assertEqual(r["meta"]["status"], "UNVERIFIED")
        self.assertEqual(len(r["rows"]), 14)  # 3+3+2+3+3 lines


class ApiAndExportTests(ReportBase):
    def url(self, name, **q):
        from urllib.parse import urlencode
        return f"{self.base}/reports/{name}/" + ("?" + urlencode(q) if q else "")

    def test_json_pagination_and_totals(self):
        self.scenario()
        c = self.as_user(self.expert)
        r = c.get(self.url("balance"))
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["totals"]["debit"], d["totals"]["credit"])
        self.assertEqual(d["columns"][0]["key"], "code")
        self.assertEqual(c.get(self.url("balance", page="x")).status_code, 400)
        self.assertEqual(c.get(self.url("balance", format="doc")).status_code, 400)
        self.assertEqual(c.get(self.url("balance", date_from="bad")).status_code, 400)

    def test_large_report_is_paginated(self):
        from api import report_views
        self.scenario()
        old, report_views.PAGE_SIZE = report_views.PAGE_SIZE, 3
        try:
            d = self.as_user(self.expert).get(self.url("journal", journal=str(self.j["VEN"].pk), page="2")).json()
        finally:
            report_views.PAGE_SIZE = old
        self.assertEqual((d["count"], d["pages"], d["page"], len(d["rows"])), (9, 3, 2, 3))

    def test_permissions_and_isolation(self):
        self.scenario()
        self.assertEqual(self.client.get(self.url("balance")).status_code, 401)
        # auditeur role can read
        self.assertEqual(self.as_user(self.client_user).get(self.url("balance")).status_code, 200)
        out = self.as_user(self.outsider)
        for name in ("general-ledger", "auxiliary-ledger", "journal-centralisateur", "balance", "aged-balance", "fec"):
            self.assertEqual(out.get(self.url(name)).status_code, 404, name)
            self.assertEqual(out.get(self.url(name, format="csv")).status_code, 404, name)
        # a company the user cannot see must not leak through the journal / tiers ids either
        from core.tests import make_company
        other = make_company(ice="000000000000019", name="Autre SARL")
        call_command("init_company_ledger", other.ice, verbosity=0)
        oj = Journal.objects.get(company=other, code="ACH")
        r = self.as_user(self.expert).get(self.url("journal", journal=str(oj.pk)))
        self.assertEqual(r.status_code, 400)  # not found in THIS company

    def test_csv_export_parses_back(self):
        self.scenario()
        r = self.as_user(self.expert).get(self.url("balance", format="csv", decimal_comma="1"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        raw = r.content
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
        self.assertEqual(rows[0][0], "Compte")
        by = {x[0]: x for x in rows[1:-1]}
        self.assertEqual(by["7111"][5], "1600,00")  # Mouvements C, decimal comma
        self.assertEqual(rows[-1][0], "TOTAL")
        plain = self.as_user(self.expert).get(self.url("balance", format="csv")).content.decode("utf-8-sig")
        self.assertIn("1600.00", plain)

    def test_xlsx_numbers_stay_numbers(self):
        self.scenario()
        r = self.as_user(self.expert).get(self.url("general-ledger", format="xlsx", account_from="7111", account_to="7111"))
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.content)).active
        header = [c.value for c in ws[1]]
        self.assertEqual(header[1:4], ["Date", "Jnl", "N°"])
        self.assertEqual(ws.freeze_panes, "A2")
        ci = header.index("Crédit") + 1
        vals = [ws.cell(row=i, column=ci).value for i in range(2, ws.max_row + 1)]
        nums = [v for v in vals if isinstance(v, (int, float, D))]
        self.assertTrue(nums)
        self.assertEqual(sum(D(str(v)) for v in nums[:-2]), D("1600.00"))  # lines; then group total + grand total
        self.assertEqual(header[0], "Compte / Tiers")  # flat export carries the group in a column
        self.assertEqual(ws.cell(row=2, column=1).value, "7111 Ventes de marchandises")

    def test_pdf_has_company_header_and_figures(self):
        import pypdf
        self.scenario()
        r = self.as_user(self.expert).get(self.url("balance", format="pdf"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        reader = pypdf.PdfReader(io.BytesIO(r.content))
        text = "\n".join(p.extract_text() for p in reader.pages)
        self.assertIn(self.company.name, text)
        self.assertIn(self.company.ice, text)
        self.assertIn("Balance générale", text)
        self.assertIn("1 600,00", text)
        self.assertIn("Page 1", text)
        self.assertGreater(float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height))  # landscape

    def test_aged_and_justificatif_and_fec_endpoints(self):
        self.scenario()
        c = self.as_user(self.expert)
        d = c.get(self.url("aged-balance", kind="CLIENT", as_of="2026-06-30")).json()
        self.assertEqual(d["totals"]["total"], "720.00")
        self.assertEqual(c.get(self.url("aged-balance", edges="a,b")).status_code, 400)
        self.assertEqual(c.get(self.url("aged-balance", edges="60,30")).status_code, 400)
        j = c.get(self.url("justificatif", account=self.a, as_of="2026-06-30")).json()
        self.assertEqual(j["meta"]["solde"], "600.00")
        self.assertEqual(c.get(self.url("justificatif")).status_code, 400)
        f = c.get(self.url("fec", format="csv"))
        self.assertEqual(f.status_code, 200)
        self.assertIn("JournalCode", f.content.decode("utf-8-sig"))
        self.assertEqual(c.get(self.url("fec", format="pdf")).status_code, 400)
        self.assertIn("UNVERIFIED", c.get(self.url("fec")).json()["meta"]["status"])

    def test_drill_down_ids_point_to_real_entries(self):
        self.scenario()
        d = self.as_user(self.expert).get(self.url("general-ledger", account_from=self.a, account_to=self.a)).json()
        ids = [r["entry_id"] for r in d["rows"] if "entry_id" in r]
        self.assertTrue(ids)
        self.assertEqual(self.as_user(self.expert).get(f"{self.base}/entries/{ids[0]}/").status_code, 200)
