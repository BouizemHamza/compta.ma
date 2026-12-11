"""Step 7: états financiers. Hand-computed golden example through the PLACEHOLDER mapping (statements/data).

Company, exercice 2026 (all amounts MAD):
  1. Capital:        Dr 5141 100,000.00 / Cr 1111 100,000.00
  2. Achat:          Dr 6111  30,000.00 / Cr 4411  30,000.00
  3. Matériel:       Dr 2321  20,000.00 / Cr 5141  20,000.00
  4. Vente:          Dr 3421  60,000.00 / Cr 7111  60,000.00
  5. Règlement:      Dr 5141  40,000.00 / Cr 3421  40,000.00
Account balances: 1111 C100000 | 2321 D20000 | 3421 D60000-C40000 = D20000 | 4411 C30000 |
                  5141 D(100000+40000)-C20000 = D120000 | 6111 D30000 | 7111 C60000
PLACEHOLDER bilan: A_IMMO = 20000 ; A_FIN = 0 ; A_CIRC = 20000 (3421) + 0 ; A_TRESO = 120000
   TOTAL ACTIF = 20000 + 0 + 20000 + 120000 = 160000
   P_FIN = 100000 ; P_CIRC = 30000 ; P_TRESO = 0 ; P_RESULT = -SOLDE(6,7) = -(30000 - 60000) = 30000
   TOTAL PASSIF = 100000 + 30000 + 0 + 30000 = 160000  -> equal.
CPC: PROD = 60000 ; CHARGES = 30000 ; RESULT = 30000.
Exercice 2025 (N-1): Dr 5141 8,000 / Cr 1111 8,000 ; Dr 3421 5,000 / Cr 7111 5,000
   Bilan N-1: actif = A_CIRC 5000 + A_TRESO 8000 = 13000 ; passif = 8000 + result 5000 = 13000. CPC N-1 result = 5000.
Résultat fiscal: 30000.00 + réintégration 2500.50 - déduction 1000.00 = 31500.50."""
import csv
import io
import json
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.test import Client

from core.models import AuditLog, Company
from core.tests import make_company
from ledger import closing
from ledger.models import FiscalYear, Journal
from ledger.services import create_entry, validate_entry

from statements import engine, mapping
from statements.models import FiscalResultItem, StatementLine, StatementTemplate
from statements.placeholders import load_placeholder_templates

from .tests import ApiBase


class StmtBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.bq1 = Journal.objects.get(company=self.company, code="BQ1")
        self.ven = Journal.objects.get(company=self.company, code="VEN")
        self.url = f"{self.base}/statements"
        self.fy25 = FiscalYear.objects.create(company=self.company, start_date=date(2025, 1, 1), end_date=date(2025, 12, 31))
        load_placeholder_templates(self.company)
        from ledger.master import create_account
        create_account(self.company, "2321", "PLACEHOLDER matériel (test)")
        e = lambda j, d, a, b, amt: create_entry(self.company, j, d, "op", [{"account": a, "debit": D(amt)}, {"account": b, "credit": D(amt)}],
                                                 validate=True, user=self.expert)
        e(self.bq1, date(2026, 1, 2), "5141", "1111", "100000.00")
        e(self.ach, date(2026, 2, 1), "6111", "4411", "30000.00")
        e(self.bq1, date(2026, 3, 1), "2321", "5141", "20000.00")
        e(self.ven, date(2026, 4, 1), "3421", "7111", "60000.00")
        e(self.bq1, date(2026, 5, 1), "5141", "3421", "40000.00")
        e(self.bq1, date(2025, 3, 1), "5141", "1111", "8000.00")
        e(self.ven, date(2025, 4, 1), "3421", "7111", "5000.00")

    def compute(self, kind, user=None, **extra):
        c = self.as_user(user or self.expert)
        params = "&".join(f"{k}={v}" for k, v in {"kind": kind, "fiscal_year": self.fy.id, **extra}.items())
        return c.get(f"{self.url}/compute/?{params}")

    def values(self, resp):
        return {l["code"]: (l["n"], l["n1"]) for l in resp.json()["lines"]}


class GoldenStatementTests(StmtBase):
    def test_bilan_golden_with_comparative(self):
        r = self.compute("BILAN")
        self.assertEqual(r.status_code, 200)
        v = self.values(r)
        self.assertEqual(v["A_IMMO"], ("20000.00", "0.00"))
        self.assertEqual(v["A_CIRC"], ("20000.00", "5000.00"))
        self.assertEqual(v["A_TRESO"], ("120000.00", "8000.00"))
        self.assertEqual(v["T_ACTIF"], ("160000.00", "13000.00"))
        self.assertEqual(v["P_FIN"], ("100000.00", "8000.00"))
        self.assertEqual(v["P_CIRC"], ("30000.00", "0.00"))
        self.assertEqual(v["P_RESULT"], ("30000.00", "5000.00"))
        self.assertEqual(v["T_PASSIF"], ("160000.00", "13000.00"))
        self.assertEqual(v["H_ACTIF"], (None, None))   # title line
        data = r.json()
        self.assertTrue(data["ok"], data["checks"])
        self.assertEqual({c["code"] for c in data["checks"]}, {"FORMULAS", "LEDGER_BALANCED", "BALANCE_SHEET", "COVERAGE"})
        self.assertTrue(data["template"]["is_placeholder"])
        self.assertEqual(data["previous_year"]["end_date"], "2025-12-31")

    def test_cpc_esg_tfr_golden_and_result_checks(self):
        cpc = self.compute("CPC").json()
        v = {l["code"]: (l["n"], l["n1"]) for l in cpc["lines"]}
        self.assertEqual(v["PROD"], ("60000.00", "5000.00"))
        self.assertEqual(v["CHARGES"], ("30000.00", "0.00"))
        self.assertEqual(v["RESULT"], ("30000.00", "5000.00"))
        self.assertTrue(cpc["ok"], cpc["checks"])
        esg = self.compute("ESG").json()
        self.assertTrue(esg["ok"], esg["checks"])
        self.assertIn("ESG_CPC", {c["code"] for c in esg["checks"]})
        tfr = self.values(self.compute("TFR"))
        self.assertEqual(tfr["F_CAF"], ("30000.00", "5000.00"))     # 30000 + 0 dotations

    def test_no_previous_year_gives_empty_comparative(self):
        v = self.values(self.compute("CPC", fiscal_year=self.fy25.id))
        self.assertEqual(v["RESULT"], ("5000.00", None))

    def test_after_closing_balance_does_not_change_statements(self):
        before = {k: self.compute(k).json()["lines"] for k in ("BILAN", "CPC", "ESG")}
        closing.provisional_close(self.fy, user=self.expert)
        entry = closing.generate_closing_entry(self.fy, user=self.expert)
        self.assertIsNotNone(entry)
        validate_entry(entry, user=self.expert)
        self.assertTrue(entry.lines.exists())
        after = {k: self.compute(k).json()["lines"] for k in ("BILAN", "CPC", "ESG")}
        self.assertEqual(before, after)
        self.assertEqual(self.values(self.compute("CPC"))["RESULT"][0], "30000.00")

    def test_drafts_are_ignored(self):
        create_entry(self.company, self.ven, date(2026, 6, 1), "brouillon",
                     [{"account": "3421", "debit": D("999")}, {"account": "7111", "credit": D("999")}], validate=False, user=self.expert)
        self.assertEqual(self.values(self.compute("CPC"))["PROD"][0], "60000.00")

    def test_no_template_returns_message_not_error(self):
        StatementTemplate.objects.filter(company=self.company, kind="ESG").delete()
        d = self.compute("ESG").json()
        self.assertIsNone(d["template"])
        self.assertIsNone(d["ok"])
        self.assertIn("Aucun modèle", d["message"])
        self.assertEqual(self.compute("ESG", format="csv").status_code, 404)

    def test_invalid_kind_is_400(self):
        self.assertEqual(self.compute("NOPE").status_code, 400)


class CheckFailureTests(StmtBase):
    """A failing check must be reported, never hidden."""

    def edit_bilan(self, drop=None, **formulas):
        t = StatementTemplate.objects.get(company=self.company, kind="BILAN")
        lines = [l for l in mapping.template_to_dict(t)["lines"] if l["code"] not in (drop or ())]
        for l in lines:
            if l["code"] in formulas:
                l["formula"] = formulas[l["code"]]
        mapping.replace_lines(t, lines)

    def check(self, data, code):
        return next(c for c in data["checks"] if c["code"] == code)

    def test_mapping_that_omits_an_account_is_flagged(self):
        # treasury (class 5: 5141, D120000) is dropped from both sides of the template
        self.edit_bilan(drop=("A_TRESO", "P_TRESO"), T_ACTIF="A_IMMO + A_FIN + A_CIRC", T_PASSIF="P_FIN + P_CIRC + P_RESULT")
        d = self.compute("BILAN").json()
        self.assertFalse(d["ok"])
        cov = self.check(d, "COVERAGE")
        self.assertFalse(cov["ok"])
        self.assertIn("5141", cov["detail"])
        bs = self.check(d, "BALANCE_SHEET")
        self.assertFalse(bs["ok"])
        self.assertEqual((bs["expected"], bs["actual"]), ("40000.00", "160000.00"))   # actif 20000+0+20000 vs passif 100000+30000+30000

    def test_result_check_fails_when_cpc_mapping_ignores_a_class(self):
        t = StatementTemplate.objects.get(company=self.company, kind="CPC")
        lines = mapping.template_to_dict(t)["lines"]
        for l in lines:
            if l["code"] == "CHARGES":
                l["formula"] = "MVT_D(61) - MVT_C(61)"        # charges of the demo are 6111 -> 30000, still equal...
            if l["code"] == "PROD":
                l["formula"] = "MVT_C(71) - MVT_D(71) - 1"    # ...but produits are off by 1.00
        mapping.replace_lines(t, lines)
        d = self.compute("CPC").json()
        res = self.check(d, "RESULT")
        self.assertFalse(res["ok"])
        self.assertEqual((res["expected"], res["actual"]), ("30000.00", "29999.00"))
        self.assertFalse(d["ok"])

    def test_ledger_unbalanced_at_line_level_is_flagged(self):
        with mock.patch.object(engine.Balances, "total", return_value=(D("160000.00"), D("159999.99"))):
            d = self.compute("BILAN").json()
        chk = self.check(d, "LEDGER_BALANCED")
        self.assertFalse(chk["ok"])
        self.assertIn("0.01", chk["detail"])
        self.assertFalse(d["ok"])

    def test_formula_error_division_by_zero_marks_line_and_check(self):
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        lines = mapping.template_to_dict(t)["lines"]
        lines.append({"code": "RATIO", "label": "Ratio", "order": 99, "parent": "", "side": "", "role": "",
                      "formula": "E_PROD / (E_CHARGES - 30000)"})
        mapping.replace_lines(t, lines)
        d = self.compute("ESG").json()
        ratio = next(l for l in d["lines"] if l["code"] == "RATIO")
        self.assertIsNone(ratio["n"])
        self.assertIn("Division par zéro", ratio["error"])
        self.assertFalse(self.check(d, "FORMULAS")["ok"])
        self.assertFalse(d["ok"])

    def test_circular_references_stored_directly_do_not_crash_the_engine(self):
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        a = StatementLine.objects.create(company=self.company, template=t, code="CYC_A", label="A", order=90, formula="CYC_B + 1")
        StatementLine.objects.create(company=self.company, template=t, code="CYC_B", label="B", order=91, formula="CYC_A + 1")
        d = self.compute("ESG").json()
        errs = {l["code"]: l["error"] for l in d["lines"] if l["error"]}
        self.assertIn("CYC_A", errs)
        self.assertIn("CYC_B", errs)
        self.assertFalse(d["ok"])

    def test_bilan_without_total_roles_fails_the_check(self):
        StatementLine.objects.filter(template__kind="BILAN", template__company=self.company).update(role="")
        d = self.compute("BILAN").json()
        self.assertFalse(self.check(d, "BALANCE_SHEET")["ok"])


class MappingTests(StmtBase):
    def test_template_versioning_by_date(self):
        old = StatementTemplate.objects.get(company=self.company, kind="CPC")
        mapping.update_template(old, {"valid_to": "2025-12-31", "name": "CPC v2025"})
        new = mapping.create_template(self.company, {"kind": "CPC", "accounting_model": "NORMAL", "name": "CPC v2026",
                                                     "valid_from": "2026-01-01"},
                                      [{"code": "R", "label": "Résultat", "formula": "MVT_C(7) - MVT_D(7) - MVT_D(6) + MVT_C(6)", "role": "RESULT"}])
        self.assertEqual(mapping.active_template(self.company, "CPC", date(2025, 12, 31)).pk, old.pk)
        self.assertEqual(mapping.active_template(self.company, "CPC", date(2026, 1, 1)).pk, new.pk)
        self.assertEqual(mapping.active_template(self.company, "CPC", date(2026, 12, 31)).pk, new.pk)
        d = self.compute("CPC").json()           # fiscal year 2026 uses the 2026 version
        self.assertEqual(d["template"]["name"], "CPC v2026")
        self.assertEqual([l["code"] for l in d["lines"]], ["R"])
        self.assertEqual(d["lines"][0]["n"], "30000.00")

    def test_overlapping_versions_are_rejected(self):
        from ledger.errors import LedgerError
        with self.assertRaisesMessage(LedgerError, "chevauchent"):
            mapping.create_template(self.company, {"kind": "CPC", "accounting_model": "NORMAL", "name": "x", "valid_from": "2026-01-01"}, [])
        # a different accounting model does not collide
        mapping.create_template(self.company, {"kind": "CPC", "accounting_model": "SIMPLIFIE", "name": "s", "valid_from": "2026-01-01"}, [])

    def test_active_template_uses_company_accounting_model(self):
        self.assertIsNotNone(mapping.active_template(self.company, "CPC", date(2026, 6, 1)))
        self.company.accounting_model = Company.AccountingModel.SIMPLIFIE
        self.assertIsNone(mapping.active_template(self.company, "CPC", date(2026, 6, 1)))

    def test_json_roundtrip(self):
        t = StatementTemplate.objects.get(company=self.company, kind="BILAN")
        text = mapping.template_to_json(t)
        t.delete()
        t2 = mapping.import_template(self.company, text, fmt="json")
        self.assertEqual(json.loads(mapping.template_to_json(t2)), json.loads(text))
        self.assertTrue(self.compute("BILAN").json()["ok"])

    def test_csv_roundtrip_with_metadata(self):
        t = StatementTemplate.objects.get(company=self.company, kind="CPC")
        text = mapping.lines_to_csv(t)
        self.assertTrue(text.startswith("\ufeffcode;label;order;parent;side;role;formula"))
        before = mapping.template_to_dict(t)["lines"]
        t.delete()
        t2 = mapping.import_template(self.company, text, fmt="csv", meta={"kind": "CPC", "accounting_model": "NORMAL", "name": "CPC csv",
                                                                           "valid_from": "2000-01-01"})
        self.assertEqual(mapping.template_to_dict(t2)["lines"], before)

    def test_import_is_all_or_nothing(self):
        from ledger.errors import LedgerError
        bad = json.dumps({"format": mapping.FORMAT_ID, "kind": "ESG", "name": "bad", "valid_from": "2030-01-01",
                          "lines": [{"code": "A", "label": "A", "formula": "1"}, {"code": "B", "label": "B", "formula": "A / "}]})
        n = StatementTemplate.objects.count()
        with self.assertRaises(LedgerError):
            mapping.import_template(self.company, bad)
        self.assertEqual(StatementTemplate.objects.count(), n)
        self.assertFalse(StatementTemplate.objects.filter(name="bad").exists())
        with self.assertRaises(LedgerError):
            mapping.import_template(self.company, "{not json")
        with self.assertRaises(LedgerError):
            mapping.import_template(self.company, json.dumps({"kind": "ESG"}))

    def test_mapping_changes_are_audited(self):
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        lines = mapping.template_to_dict(t)["lines"]
        n = AuditLog.objects.filter(company=self.company, model="StatementLine").count()
        mapping.replace_lines(t, lines)
        self.assertGreater(AuditLog.objects.filter(company=self.company, model="StatementLine").count(), n)
        mapping.update_template(t, {"name": "renommé"})
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="StatementTemplate", action="UPDATE").exists())


class ExportTests(StmtBase):
    def test_csv_xlsx_pdf_exports(self):
        r = self.compute("CPC", format="csv")
        self.assertEqual(r.status_code, 200)
        text = r.content.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        res = next(x for x in rows if "RÉSULTAT NET" in " ".join(x))
        self.assertIn("30000.00", res)
        self.assertIn("5000.00", res)
        self.assertTrue(any("CONTRÔLE" in x[0] and "OK" in " ".join(x) for x in rows))
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(self.compute("CPC", format="xlsx").content))
        vals = [[c.value for c in row] for row in wb.active.iter_rows()]
        self.assertTrue(any(30000 in row or D("30000") in row for row in vals))
        pdf = self.compute("BILAN", format="pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertGreater(len(pdf.content), 1000)
        self.assertEqual(self.compute("BILAN", format="doc").status_code, 400)

    def test_failed_check_appears_in_exports(self):
        with mock.patch.object(engine.Balances, "total", return_value=(D("1.00"), D("0.00"))):
            text = self.compute("BILAN", format="csv").content.decode("utf-8-sig")
        self.assertIn("ÉCHEC", text)

    def test_template_export_endpoints(self):
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        c = self.as_user(self.expert)
        j = c.get(f"{self.url}/templates/{t.id}/export/?format=json")
        self.assertEqual(json.loads(j.content)["kind"], "ESG")
        self.assertIn("E_RESULT", c.get(f"{self.url}/templates/{t.id}/export/?format=csv").content.decode("utf-8-sig"))
        self.assertEqual(c.get(f"{self.url}/templates/{t.id}/export/?format=xml").status_code, 400)


class DrillDownTests(StmtBase):
    def test_line_drill_down_lists_accounts(self):
        c = self.as_user(self.expert)
        r = c.get(f"{self.url}/line/?kind=BILAN&fiscal_year={self.fy.id}&code=A_TRESO")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual([(a["code"], a["debit"], a["credit"], a["net"]) for a in d["accounts"]],
                         [("5141", "140000.00", "20000.00", "120000.00")])
        t = c.get(f"{self.url}/line/?kind=BILAN&fiscal_year={self.fy.id}&code=T_ACTIF").json()
        self.assertEqual(t["refs"], ["A_CIRC", "A_FIN", "A_IMMO", "A_TRESO"])
        self.assertEqual(c.get(f"{self.url}/line/?kind=BILAN&fiscal_year={self.fy.id}&code=NOPE").status_code, 404)


class FiscalResultTests(StmtBase):
    def add(self, c, kind, label, amount, **kw):
        return self.post(c, f"{self.url}/fiscal-result/?fiscal_year={self.fy.id}", {"kind": kind, "label": label, "amount": amount, **kw})

    def test_golden_fiscal_result(self):
        c = self.as_user(self.collab)
        self.assertEqual(self.add(c, "REINTEGRATION", "Amendes", "2500.50").status_code, 200)
        r = self.add(c, "DEDUCTION", "Dividendes", "1000.00")
        d = r.json()
        # 30000.00 + 2500.50 - 1000.00 = 31500.50
        self.assertEqual((d["accounting_result"], d["reintegrations"], d["deductions"], d["fiscal_result"]),
                         ("30000.00", "2500.50", "1000.00", "31500.50"))
        self.assertFalse(d["is_deficit"])
        item = next(i["id"] for i in d["items"] if i["kind"] == "REINTEGRATION")
        d2 = self.post(c, f"{self.url}/fiscal-result/items/{item}/", {"amount": "3000.00"}, method="patch").json()
        self.assertEqual(d2["fiscal_result"], "32000.00")
        d3 = self.post(c, f"{self.url}/fiscal-result/items/{item}/", {}, method="delete").json()
        self.assertEqual(d3["fiscal_result"], "29000.00")        # 30000 - 1000

    def test_deficit_flag_and_validation(self):
        c = self.as_user(self.expert)
        d = self.add(c, "DEDUCTION", "Gros report", "40000.00").json()
        self.assertEqual(d["fiscal_result"], "-10000.00")
        self.assertTrue(d["is_deficit"])
        for bad in ("0", "-5", "abc", "1.234", "", None):
            with self.subTest(amount=bad):
                self.assertEqual(self.add(c, "DEDUCTION", "x", bad).status_code, 400)
        self.assertEqual(self.add(c, "AUTRE", "x", "5").status_code, 400)
        self.assertEqual(self.add(c, "DEDUCTION", "  ", "5").status_code, 400)

    def test_locked_year_refuses_changes(self):
        c = self.as_user(self.expert)
        self.add(c, "REINTEGRATION", "Amendes", "100.00")
        FiscalYear.objects.filter(pk=self.fy.pk).update(status=FiscalYear.Status.LOCKED)
        r = self.add(c, "REINTEGRATION", "Autre", "10.00")
        self.assertEqual(r.status_code, 400)
        self.assertIn("verrouillé", r.json()["error"])
        item = FiscalResultItem.objects.get(company=self.company)
        self.assertEqual(self.post(c, f"{self.url}/fiscal-result/items/{item.id}/", {}, method="delete").status_code, 400)
        self.assertEqual(c.get(f"{self.url}/fiscal-result/?fiscal_year={self.fy.id}").json()["locked"], True)

    def test_report_export_and_audit(self):
        c = self.as_user(self.expert)
        self.add(c, "REINTEGRATION", "Amendes", "2500.50")
        text = c.get(f"{self.url}/fiscal-result/report/?fiscal_year={self.fy.id}&format=csv").content.decode("utf-8-sig")
        self.assertIn("Résultat fiscal", text)
        self.assertIn("32500.50", text)     # 30000 + 2500.50
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="FiscalResultItem", action="CREATE").exists())

    def test_simpl_is_stub_says_format_not_provided(self):
        r = self.post(self.as_user(self.expert), f"{self.url}/simpl-is/export/?fiscal_year={self.fy.id}", {})
        self.assertEqual(r.status_code, 501)
        self.assertIn("format officiel non fourni", r.json()["error"])
        self.assertEqual(self.post(self.as_user(self.collab), f"{self.url}/simpl-is/export/", {}).status_code, 403)

    def test_ice_summary_reuses_tva_data(self):
        from ledger.master import create_third_party
        from ledger.models import TaxCode
        self.company.tva_regime = Company.TvaRegime.DEBIT
        self.company.save()
        cli = create_third_party(self.company, "CLIENT", "Client ICE SA", ice="001234567000099")
        tc20 = TaxCode.objects.get(company=self.company, code="TVA20")
        create_entry(self.company, self.ven, date(2026, 6, 1), "Vente ICE",
                     [{"account": cli.account.code, "debit": D("1200.00"), "third_party": cli},
                      {"account": "7111", "credit": D("1000.00"), "tax_code": tc20, "third_party": cli},
                      {"account": tc20.account.code, "credit": D("200.00")}], validate=True, user=self.expert)
        c = self.as_user(self.expert)
        r = c.get(f"{self.url}/ice-summary/?fiscal_year={self.fy.id}&kind=VENTES")
        self.assertEqual(r.status_code, 200)
        rows = r.json()["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["tiers"], rows[0]["ice"], rows[0]["ht"], rows[0]["tva"], rows[0]["ttc"]),
                         ("Client ICE SA", "001234567000099", "1000.00", "200.00", "1200.00"))
        csv_r = c.get(f"{self.url}/ice-summary/?fiscal_year={self.fy.id}&kind=VENTES&format=csv")
        self.assertEqual(csv_r.status_code, 200)
        self.assertIn("001234567000099", csv_r.content.decode("utf-8-sig"))
        self.assertEqual(c.get(f"{self.url}/ice-summary/?fiscal_year={self.fy.id}&kind=BAD").status_code, 400)
        self.assertEqual(self.as_user(self.outsider).get(f"{self.url}/ice-summary/?fiscal_year={self.fy.id}").status_code, 404)


class PermissionTests(StmtBase):
    def test_anonymous_is_401(self):
        self.assertEqual(Client().get(f"{self.url}/compute/?kind=BILAN").status_code, 401)
        self.assertEqual(Client().get(f"{self.url}/templates/").status_code, 401)

    def test_other_company_is_404(self):
        c = self.as_user(self.outsider)
        self.assertEqual(c.get(f"{self.url}/compute/?kind=BILAN").status_code, 404)
        self.assertEqual(c.get(f"{self.url}/templates/").status_code, 404)
        self.assertEqual(c.get(f"{self.url}/fiscal-result/").status_code, 404)

    def test_template_of_another_company_is_404(self):
        other = make_company(ice="009999999000011", name="Autre")
        t = load_placeholder_templates(other, kinds=["CPC"])[0]
        c = self.as_user(self.expert)
        self.assertEqual(c.get(f"{self.url}/templates/{t.id}/").status_code, 404)
        self.assertEqual(c.get(f"{self.url}/templates/{t.id}/export/").status_code, 404)
        self.assertEqual(self.post(c, f"{self.url}/templates/{t.id}/lines/", {"lines": []}, method="put").status_code, 404)
        self.assertEqual(c.get(f"{self.url}/compute/?kind=CPC&fiscal_year={self.fy.id}&template={t.id}").status_code, 404)

    def test_read_roles_can_view_but_not_edit_mapping(self):
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        for user in (self.collab, self.client_user):          # collaborateur (read+write) and auditeur (read)
            c = self.as_user(user)
            self.assertEqual(c.get(f"{self.url}/templates/").status_code, 200)
            self.assertEqual(self.compute("BILAN", user=user).status_code, 200)
            self.assertEqual(self.post(c, f"{self.url}/templates/", {"kind": "ESG"}).status_code, 403)
            self.assertEqual(self.post(c, f"{self.url}/templates/{t.id}/lines/", {"lines": []}, method="put").status_code, 403)
            self.assertEqual(self.post(c, f"{self.url}/templates/{t.id}/", {"name": "x"}, method="patch").status_code, 403)
            self.assertEqual(self.post(c, f"{self.url}/templates/{t.id}/", {}, method="delete").status_code, 403)
        self.assertEqual(StatementTemplate.objects.get(pk=t.pk).lines.count(), 3)

    def test_auditeur_cannot_write_fiscal_result_but_collaborateur_can(self):
        url = f"{self.url}/fiscal-result/?fiscal_year={self.fy.id}"
        body = {"kind": "DEDUCTION", "label": "x", "amount": "1.00"}
        self.assertEqual(self.post(self.as_user(self.client_user), url, body).status_code, 403)
        self.assertEqual(self.post(self.as_user(self.collab), url, body).status_code, 200)

    def test_expert_edits_mapping_through_the_api(self):
        c = self.as_user(self.expert)
        t = StatementTemplate.objects.get(company=self.company, kind="ESG")
        lines = [{"code": "ONLY", "label": "Seul", "formula": "MVT_C(7)", "role": "RESULT"}]
        r = self.post(c, f"{self.url}/templates/{t.id}/lines/", {"lines": lines}, method="put")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([l["code"] for l in r.json()["lines"]], ["ONLY"])
        bad = self.post(c, f"{self.url}/templates/{t.id}/lines/", {"lines": [{"code": "A", "label": "a", "formula": "B"}, {"code": "B", "label": "b", "formula": "A"}]}, method="put")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("circulaire", bad.json()["error"])
        self.assertEqual(StatementTemplate.objects.get(pk=t.pk).lines.count(), 1)     # rejected update changed nothing
        up = self.post(c, f"{self.url}/templates/{t.id}/", {"valid_to": "2026-12-31"}, method="patch")
        self.assertEqual(up.status_code, 200)

    def test_import_endpoint_json_and_csv(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        c = self.as_user(self.expert)
        t = StatementTemplate.objects.get(company=self.company, kind="TFR")
        payload = mapping.template_to_json(t)
        t.delete()
        r = c.post(f"{self.url}/templates/import/", {"file": SimpleUploadedFile("t.json", payload.encode())}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["kind"], "TFR")
        csv_text = "code;label;order;parent;side;role;formula\r\nZ;Zéro;1;;;;1 + 1\r\n"
        r2 = c.post(f"{self.url}/templates/import/", {"file": SimpleUploadedFile("t.csv", csv_text.encode()), "kind": "ETIC",
                                                       "name": "ETIC csv", "valid_from": "2026-01-01"}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertEqual(r2.json()["lines"][0]["formula"], "1 + 1")
        col = self.as_user(self.collab)
        r3 = col.post(f"{self.url}/templates/import/", {"file": SimpleUploadedFile("t.json", payload.encode())}, HTTP_X_CSRFTOKEN=col.token)
        self.assertEqual(r3.status_code, 403)
