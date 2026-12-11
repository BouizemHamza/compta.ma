"""Step 5: fixed assets. Hand-computed examples (MONTHS_12 is the provisional default convention).

A. 100 000, 5 years, in service 2026-03-15, calendar year, MONTHS_12: Mar..Dec = 10 months -> 10/12.
   annual 20 000 -> 2026: 16 666.67 | 2027..2030: 20 000 x4 | 2031 (remainder): 3 333.33  (sum 100 000.00)
B. 10 000, 3 years, FULL_YEAR: 3 333.33 | 3 333.33 | 3 333.34 (last absorbs the cent).
C. 36 500, 5 years, in service 2026-07-01, DAYS_365: 184/365 x 7 300 = 3 680.00 first period.
D. 100 000, 5 years from 2026-01-01 (20 000 a year); 2026 and 2027 posted and validated; sold 2028-07-01 for 60 000:
   2028 has 366 days, 183 elapsed -> complementary dotation 10 000; accumulated 50 000; VNA 50 000; gain 10 000.
   Dr 6193 10 000 / Cr 2833 10 000; Dr 2833 50 000; Dr 6513 50 000; Cr 2332 100 000; Dr 3481 60 000; Cr 7513 60 000."""
from datetime import date
from decimal import Decimal as D

from assets import reports as areports
from assets import services as svc
from assets.models import Asset, AssetFamily, AssetSettings, DepreciationLine
from core.models import AuditLog
from ledger.errors import LedgerError
from ledger.master import create_account
from ledger.models import Entry, FiscalYear, Journal
from ledger.services import create_entry, validate_entry

from .tests import ApiBase

Z = D("0.00")


class AssetBase(ApiBase):
    def setUp(self):
        super().setUp()
        for code, label in (("2332", "PLACEHOLDER matériel"), ("2833", "PLACEHOLDER amort. matériel"),
                            ("6193", "PLACEHOLDER dotation"), ("6513", "PLACEHOLDER VNA cédées"),
                            ("7513", "PLACEHOLDER produits cessions"), ("3481", "PLACEHOLDER créances cessions")):
            create_account(self.company, code, label)
        self.fam = svc.save_family(self.company, code="MAT", label="Matériel", default_duration_years=5,
                                   asset_account="2332", depreciation_account="2833", expense_account="6193",
                                   valid_from=date(2020, 1, 1), fields={"asset_account", "depreciation_account", "expense_account",
                                                                        "default_duration_years"})
        svc.update_settings(self.company, proceeds="7513", nbv="6513", receivable="3481",
                            fields={"disposal_proceeds_account", "disposal_nbv_account", "disposal_receivable_account"})

    def conv(self, c):
        svc.update_settings(self.company, prorata_convention=c)

    def asset(self, code="A1", value="100000", d=date(2026, 3, 15), years=5, **kw):
        return svc.create_asset(self.company, code=code, label="Machine " + code, family=self.fam, acquisition_date=d,
                                in_service_date=kw.pop("in_service", d), acquisition_value=D(value), duration_years=years,
                                user=self.expert, **kw)

    def amounts(self, a):
        return [l.amount for l in a.plan.order_by("year_index")]


class PlanTests(AssetBase):
    def test_a_prorata_months(self):
        a = self.asset()
        self.assertEqual(self.amounts(a), [D("16666.67"), D("20000.00"), D("20000.00"), D("20000.00"), D("20000.00"), D("3333.33")])
        self.assertEqual(sum(self.amounts(a)), D("100000.00"))
        self.assertEqual([l.period_end for l in a.plan.order_by("year_index")][:2], [date(2026, 12, 31), date(2027, 12, 31)])
        self.assertEqual(a.plan.order_by("-year_index").first().cumulative, D("100000.00"))

    def test_b_last_year_absorbs_rounding(self):
        self.conv("FULL_YEAR")
        a = self.asset("B", "10000", date(2026, 5, 2), 3)
        self.assertEqual(self.amounts(a), [D("3333.33"), D("3333.33"), D("3333.34")])

    def test_c_days_365(self):
        self.conv("DAYS_365")
        a = self.asset("C", "36500", date(2026, 7, 1), 5)
        self.assertEqual(self.amounts(a)[0], D("3680.00"))
        self.assertEqual(sum(self.amounts(a)), D("36500.00"))
        self.assertEqual(len(self.amounts(a)), 6)

    def test_residual_value(self):
        self.conv("FULL_YEAR")
        a = self.asset("R", "10000", date(2026, 1, 1), 4, residual_value=D("2000"))
        self.assertEqual(self.amounts(a), [D("2000.00")] * 4)

    def test_sum_property_many_cases(self):
        for i, (v, y, m) in enumerate((("12345.67", 7, 4), ("999.99", 3, 11), ("1.00", 3, 1), ("77777.77", 10, 8))):
            for c in ("FULL_YEAR", "MONTHS_12", "DAYS_365"):
                self.conv(c)
                a = self.asset(f"P{i}{c[:2]}", v, date(2026, m, 9), y)
                self.assertEqual(sum(self.amounts(a)), D(v))
                self.assertTrue(all(x >= 0 for x in self.amounts(a)))

    def test_dégressif_refused(self):
        with self.assertRaises(LedgerError):
            self.asset("D", method="DEGRESSIF")

    def test_requires_fiscal_year(self):
        with self.assertRaises(LedgerError):
            self.asset("X", d=date(2031, 1, 1))

    def test_class_validation_and_duplicate_code(self):
        with self.assertRaises(Exception):
            self.asset("K", expense_account="2332")
        self.asset("K")
        with self.assertRaises(LedgerError):
            self.asset("K")

    def test_add_year_month_end(self):
        self.assertEqual(svc.add_year(date(2028, 2, 29)), date(2029, 2, 28))
        self.assertEqual(svc.add_year(date(2027, 2, 28)), date(2028, 2, 29))
        self.assertEqual(svc.add_year(date(2026, 12, 31)), date(2027, 12, 31))


class PostingTests(AssetBase):
    def test_idempotent_draft_dotation(self):
        a = self.asset()
        r1 = svc.generate_year_dotations(self.company, self.fy, user=self.expert)
        r2 = svc.generate_year_dotations(self.company, self.fy, user=self.expert)
        self.assertEqual((r1["created"], r2["created"], r2["reused"]), (1, 0, 1))
        e = Entry.objects.get(company=self.company, source_module="IMMO")
        self.assertEqual(e.status, "DRAFT")
        self.assertEqual(e.source_ref, f"{a.id}:{self.fy.id}")
        self.assertEqual(e.journal.code, "OD")
        self.assertEqual(sorted((l.account.code, l.debit, l.credit) for l in e.lines.all()),
                         [("2833", Z, D("16666.67")), ("6193", D("16666.67"), Z)])

    def test_plan_regeneration_rules(self):
        a = self.asset()
        svc.generate_year_dotations(self.company, self.fy, user=self.expert)
        a = svc.update_asset(a, user=self.expert, duration_years=4)   # draft only: allowed, draft replaced
        self.assertFalse(Entry.objects.filter(source_module="IMMO").exists())
        svc.generate_year_dotations(self.company, self.fy, user=self.expert)
        validate_entry(Entry.objects.get(source_module="IMMO"), user=self.expert)
        with self.assertRaises(LedgerError):
            svc.update_asset(a, user=self.expert, duration_years=3)
        with self.assertRaises(LedgerError):
            svc.regenerate_plan(a, user=self.expert)
        svc.update_asset(a, user=self.expert, label="Nouveau libellé")  # still allowed
        self.assertEqual(Asset.objects.get(pk=a.pk).label, "Nouveau libellé")

    def test_locked_year_refuses_posting(self):
        self.asset()
        self.fy.status = FiscalYear.Status.LOCKED
        self.fy.save()
        with self.assertRaises(LedgerError):
            svc.generate_year_dotations(self.company, self.fy, user=self.expert)

    def test_delete_rules(self):
        a = self.asset()
        svc.generate_year_dotations(self.company, self.fy, user=self.expert)
        with self.assertRaises(LedgerError):
            svc.delete_asset(a, user=self.expert)
        b = self.asset("B2")
        svc.delete_asset(b, user=self.expert)
        self.assertFalse(Asset.objects.filter(code="B2").exists())

    def test_collaborator_can_post_auditor_cannot(self):
        self.asset()
        with self.assertRaises(LedgerError):
            svc.generate_year_dotations(self.company, self.fy, user=self.client_user)
        svc.generate_year_dotations(self.company, self.fy, user=self.collab)

    def test_audit_trail(self):
        self.asset()
        self.assertTrue(AuditLog.objects.filter(company=self.company, action="PLAN_GENERATE").exists())


class DisposalTests(AssetBase):
    def setUp(self):
        super().setUp()
        self.conv("FULL_YEAR")
        self.fy27 = FiscalYear.objects.create(company=self.company, start_date=date(2027, 1, 1), end_date=date(2027, 12, 31))
        self.fy28 = FiscalYear.objects.create(company=self.company, start_date=date(2028, 1, 1), end_date=date(2028, 12, 31))
        self.a = self.asset("D", "100000", date(2026, 1, 1), 5)
        for fy in (self.fy, self.fy27):
            svc.generate_year_dotations(self.company, fy, user=self.expert)
        for e in Entry.objects.filter(source_module="IMMO"):
            validate_entry(e, user=self.expert)

    def test_d_sale_with_gain(self):
        e = svc.dispose_asset(self.a, disposal_date=date(2028, 7, 1), price=D("60000"), user=self.expert)
        got = sorted((l.account.code, l.debit, l.credit) for l in e.lines.all())
        self.assertEqual(got, sorted([("6193", D("10000.00"), Z), ("2833", Z, D("10000.00")), ("2833", D("50000.00"), Z),
                                      ("6513", D("50000.00"), Z), ("2332", Z, D("100000.00")),
                                      ("3481", D("60000.00"), Z), ("7513", Z, D("60000.00"))]))
        a = Asset.objects.get(pk=self.a.pk)
        self.assertEqual((a.status, a.disposal_date, a.disposal_price), ("CEDE", date(2028, 7, 1), D("60000.00")))
        self.assertEqual(a.plan.count(), 3)
        self.assertEqual(a.plan.order_by("-year_index").first().amount, D("10000.00"))
        self.assertEqual(e.status, "DRAFT")

    def test_scrap_without_price_is_a_loss(self):
        e = svc.dispose_asset(self.a, disposal_date=date(2028, 12, 31), kind="REBUT", user=self.expert)
        by = {l.account.code: (l.debit, l.credit) for l in e.lines.all() if l.account.code in ("6513", "7513", "3481")}
        self.assertEqual(by, {"6513": (D("40000.00"), Z)})   # 100 000 - (20 000 x 3) accumulated = 40 000 loss
        self.assertEqual(sum(l.debit for l in e.lines.all()), sum(l.credit for l in e.lines.all()))
        self.assertEqual(Asset.objects.get(pk=self.a.pk).status, "REFORME")

    def test_cannot_dispose_twice_nor_rebut_with_price(self):
        with self.assertRaises(LedgerError):
            svc.dispose_asset(self.a, disposal_date=date(2028, 7, 1), price=D("5"), kind="REBUT", user=self.expert)
        svc.dispose_asset(self.a, disposal_date=date(2028, 7, 1), user=self.expert)
        with self.assertRaises(LedgerError):
            svc.dispose_asset(self.a, disposal_date=date(2028, 8, 1), user=self.expert)

    def test_previous_dotations_must_be_validated(self):
        b = self.asset("D2", "10000", date(2026, 1, 1), 5)
        with self.assertRaises(LedgerError):
            svc.dispose_asset(b, disposal_date=date(2027, 6, 30), user=self.expert)

    def test_no_dotation_after_disposal(self):
        svc.dispose_asset(self.a, disposal_date=date(2028, 7, 1), price=D("60000"), user=self.expert)
        rows = svc.dotation_rows(self.company, self.fy28)
        self.assertEqual([r["asset"].code for r in rows if r["status"] == "TODO"], [])


class ReportTests(AssetBase):
    def test_etat_and_tableau(self):
        self.conv("FULL_YEAR")
        self.asset("E1", "100000", date(2026, 1, 1), 5)
        fy27 = FiscalYear.objects.create(company=self.company, start_date=date(2027, 1, 1), end_date=date(2027, 12, 31))
        r = areports.etat_immobilisations(self.company, self.fy)
        t = r["totals"]
        self.assertEqual((t["gross_open"], t["acquisitions"], t["gross_close"], t["dotation"], t["dep_close"], t["nbv"]),
                         (Z, D("100000.00"), D("100000.00"), D("20000.00"), D("20000.00"), D("80000.00")))
        r2 = areports.etat_immobilisations(self.company, fy27)["totals"]
        self.assertEqual((r2["gross_open"], r2["dep_open"], r2["dotation"], r2["nbv"]),
                         (D("100000.00"), D("20000.00"), D("20000.00"), D("60000.00")))
        tb = areports.tableau_amortissements(self.company, [self.fy, fy27])
        self.assertEqual((tb["totals"]["y0"], tb["totals"]["y1"], tb["totals"]["later"]),
                         (D("20000.00"), D("20000.00"), D("60000.00")))


class ApiTests(AssetBase):
    def test_flow_and_permissions(self):
        c = self.as_user(self.expert)
        body = {"code": "API1", "label": "Imprimante", "family": str(self.fam.id), "acquisition_date": "2026-02-01",
                "in_service_date": "2026-02-01", "acquisition_value": "6000.00", "duration_years": 5}
        r = self.post(c, f"{self.base}/assets/", body)
        self.assertEqual(r.status_code, 200, r.content)
        aid = r.json()["id"]
        self.assertEqual(len(r.json()["plan"]), 6)
        pr = c.get(f"{self.base}/assets/dotations/?fiscal_year={self.fy.id}").json()
        self.assertEqual(pr["rows"][0]["status"], "TODO")
        g = self.post(c, f"{self.base}/assets/dotations/", {"fiscal_year": str(self.fy.id)})
        self.assertEqual(g.json()["created"], 1)
        self.assertEqual(g.json()["rows"][0]["status"], "DRAFT")
        for fmt in ("csv", "xlsx", "pdf"):
            self.assertEqual(c.get(f"{self.base}/reports/assets-register/?fiscal_year={self.fy.id}&format={fmt}").status_code, 200)
        self.assertEqual(c.get(f"{self.base}/reports/depreciation-table/?fiscal_year={self.fy.id}").json()["count"], 1)
        aud = self.as_user(self.client_user)
        self.assertEqual(aud.get(f"{self.base}/assets/").status_code, 200)
        self.assertEqual(self.post(aud, f"{self.base}/assets/", body).status_code, 403)
        col = self.as_user(self.collab)
        self.assertEqual(self.post(col, f"{self.base}/assets/families/", {"code": "Z", "label": "z", "valid_from": "2026-01-01"}).status_code, 403)
        d = self.post(c, f"{self.base}/assets/{aid}/dispose/", {"date": "2026-06-30", "price": "0", "kind": "REBUT"})
        self.assertEqual(d.status_code, 400)  # a dotation draft exists for the disposal period
        self.assertEqual(self.as_user(self.outsider).get(f"{self.base}/assets/").status_code, 404)

    def test_from_purchase_line(self):
        e = create_entry(self.company, Journal.objects.get(company=self.company, code="ACH"), date(2026, 2, 1), "Achat",
                         [{"account": "2332", "debit": "6000"}, {"account": "5141", "credit": "6000"}],
                         validate=True, user=self.expert)
        line = e.lines.get(account__code="2332")
        a = svc.create_asset(self.company, code="L1", label="Achat", family=self.fam, acquisition_date=date(2026, 2, 1),
                             in_service_date=date(2026, 2, 1), acquisition_value=D("6000"), purchase_line=line, user=self.expert)
        self.assertEqual(a.purchase_entry_id, e.id)
        with self.assertRaises(LedgerError):
            svc.create_asset(self.company, code="L2", label="Doublon", family=self.fam, acquisition_date=date(2026, 2, 1),
                             in_service_date=date(2026, 2, 1), acquisition_value=D("6000"), purchase_line=line, user=self.expert)
        credit = e.lines.get(account__code="5141")
        with self.assertRaises(LedgerError):
            svc.create_asset(self.company, code="L3", label="x", family=self.fam, acquisition_date=date(2026, 2, 1),
                             in_service_date=date(2026, 2, 1), acquisition_value=D("6000"), purchase_line=credit, user=self.expert)
