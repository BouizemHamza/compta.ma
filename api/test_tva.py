"""Step 6: TVA. Hand-computed golden examples.

A. Mixed rates, régime DEBIT, janvier 2026: vente 1000 HT @20% (TVA 200) + vente 500 HT @14% (TVA 70) +
   vente 300 HT exonérée (TVA 0, listée mais hors totaux) + achat 800 HT @10% charges (TVA 80) +
   achat immo 2000 HT @20% (TVA 400). collectée=270.00, déductible charges=80.00, déductible immos=400.00.
   net = 270 - 80 - 400 = -210 -> crédit à reporter 210.00, TVA due 0.
B. Facture partiellement payée, régime ENCAISSEMENT: vente 1000 HT @20% (TVA 200, TTC 1200) réglée 700 le
   20/01/2026 et 500 le 05/02/2026 (lettrées ensemble). Janvier : base 1000*700/1200=583.33, TVA 116.67.
   Février : base 416.67, TVA 83.33 (sommes = 1000.00 / 200.00).
C. Frontière de période : règlement exactement le dernier jour de janvier compte en janvier ; un second
   réglé le premier jour de février compte en février.
D. Crédit de TVA reporté sur 3 périodes consécutives (régime DEBIT) : janv. déductible seul 500 -> crédit 500 ;
   févr. collectée 300 -> crédit 200 ; mars collectée 250 -> TVA due 50."""
from datetime import date
from decimal import Decimal as D

from core.models import AuditLog
from ledger.errors import LedgerError
from ledger.master import create_account
from ledger.models import Entry, FiscalYear, Journal, TaxCode
from ledger.services import create_entry, letter_lines, validate_entry

from tva import services as svc
from tva.models import TvaDeclaration, TvaOnlyInvoice

from .tests import ApiBase

Z = D("0.00")


class TvaBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.ven = Journal.objects.get(company=self.company, code="VEN")
        self.bq1 = Journal.objects.get(company=self.company, code="BQ1")
        self.tc = {t.code: t for t in TaxCode.objects.filter(company=self.company)}
        self.immo = create_account(self.company, "2321", "PLACEHOLDER matériel (test)")

    def ent(self, j, d, lines, ref="", validate=True, **kw):
        return create_entry(self.company, j, d, "op", lines, document_ref=ref, validate=validate, user=self.expert, **kw)

    def sale(self, ht, code, d, ref="V1", client_account="3421"):
        tc = self.tc[code]
        tva = D(ht) * tc.rate / 100
        return self.ent(self.ven, d, [{"account": client_account, "debit": D(ht) + tva},
                                      {"account": "7111", "credit": ht, "tax_code": tc},
                                      {"account": tc.account.code, "credit": tva}], ref)

    def purchase(self, ht, code, d, ref="A1", expense="6111", supplier_account="4411"):
        tc = self.tc[code]
        tva = D(ht) * tc.rate / 100
        return self.ent(self.ach, d, [{"account": expense, "debit": ht, "tax_code": tc},
                                      {"account": tc.account.code, "debit": tva},
                                      {"account": supplier_account, "credit": D(ht) + tva}], ref)


class ComputeTests(TvaBase):
    def test_a_mixed_rates_debit_regime(self):
        self.company.tva_regime = self.company.TvaRegime.DEBIT
        self.company.save()
        self.sale("1000", "TVA20", date(2026, 1, 10), "V1")
        self.sale("500", "TVA14", date(2026, 1, 12), "V2")
        TaxCode.objects.create(company=self.company, code="EXO", label="Exonéré", rate=0, kind="EXONERE")
        self.tc["EXO"] = TaxCode.objects.get(company=self.company, code="EXO")
        self.ent(self.ven, date(2026, 1, 15), [{"account": "3421", "debit": "300.00"},
                                               {"account": "7111", "credit": "300.00", "tax_code": self.tc["EXO"]}], "V3")
        self.purchase("800", "DED10", date(2026, 1, 18), "A1")
        self.purchase("2000", "IMM20", date(2026, 1, 20), "A2", expense="2321")
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        self.assertEqual((d.collectee, d.deductible_charges, d.deductible_immos), (D("270.00"), D("80.00"), D("400.00")))
        self.assertEqual((d.credit_reported, d.tva_due, d.credit_carried), (Z, Z, D("210.00")))
        self.assertEqual(d.items.filter(kind="EXONERE").count(), 0)   # EXONERE isn't posted to the declaration
        self.assertEqual(d.items.count(), 4)

    def test_b_partial_payment_encaissement(self):
        inv = self.sale("1000", "TVA20", date(2026, 1, 5), "F1")
        p1 = self.ent(self.bq1, date(2026, 1, 20), [{"account": "5141", "debit": "700.00"},
                                                    {"account": "3421", "credit": "700.00"}], "P1")
        p2 = self.ent(self.bq1, date(2026, 2, 5), [{"account": "5141", "debit": "500.00"},
                                                   {"account": "3421", "credit": "500.00"}], "P2")
        letter_lines([inv.lines.get(account__code="3421"), p1.lines.get(account__code="3421"),
                     p2.lines.get(account__code="3421")], user=self.expert)
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        self.assertEqual((jan.collectee,), (D("116.67"),))
        self.assertEqual(jan.items.get().base, D("583.33"))
        feb = svc.compute_declaration(self.company, date(2026, 2, 1), date(2026, 2, 28), user=self.expert)
        self.assertEqual((feb.collectee,), (D("83.33"),))
        self.assertEqual(feb.items.get().base, D("416.67"))
        self.assertEqual(jan.collectee + feb.collectee, D("200.00"))

    def test_c_period_boundary_payment_dates(self):
        inv = self.sale("1000", "TVA20", date(2026, 1, 5), "F2")
        p1 = self.ent(self.bq1, date(2026, 1, 31), [{"account": "5141", "debit": "600.00"},
                                                    {"account": "3421", "credit": "600.00"}], "PB1")
        p2 = self.ent(self.bq1, date(2026, 2, 1), [{"account": "5141", "debit": "600.00"},
                                                   {"account": "3421", "credit": "600.00"}], "PB2")
        letter_lines([inv.lines.get(account__code="3421"), p1.lines.get(account__code="3421"),
                     p2.lines.get(account__code="3421")], user=self.expert)
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        feb = svc.compute_declaration(self.company, date(2026, 2, 1), date(2026, 2, 28), user=self.expert)
        self.assertEqual(jan.collectee, D("100.00"))   # 600/1200 * 200
        self.assertEqual(feb.collectee, D("100.00"))

    def test_unlettered_invoice_not_recognised(self):
        self.sale("1000", "TVA20", date(2026, 1, 5), "F3")
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        self.assertEqual(jan.collectee, Z)

    def test_cash_sale_recognised_immediately(self):
        self.sale("1000", "TVA20", date(2026, 1, 5), "F4", client_account="5141")
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        self.assertEqual(jan.collectee, D("200.00"))

    def test_overlapping_period_refused(self):
        svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        with self.assertRaises(LedgerError):
            svc.compute_declaration(self.company, date(2026, 1, 15), date(2026, 2, 15), user=self.expert)


class CreditCarryTests(TvaBase):
    def test_d_three_periods(self):
        self.company.tva_regime = self.company.TvaRegime.DEBIT
        self.company.save()
        self.purchase("5000", "DED10", date(2026, 1, 10))   # TVA 500
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        svc.validate_declaration(jan, user=self.expert)
        self.assertEqual((jan.tva_due, jan.credit_carried), (Z, D("500.00")))

        self.sale("1500", "TVA20", date(2026, 2, 10))        # TVA 300
        feb = svc.compute_declaration(self.company, date(2026, 2, 1), date(2026, 2, 28), user=self.expert)
        svc.validate_declaration(feb, user=self.expert)
        self.assertEqual((feb.credit_reported, feb.tva_due, feb.credit_carried), (D("500.00"), Z, D("200.00")))

        self.sale("1250", "TVA20", date(2026, 3, 10))        # TVA 250
        mar = svc.compute_declaration(self.company, date(2026, 3, 1), date(2026, 3, 31), user=self.expert)
        svc.validate_declaration(mar, user=self.expert)
        self.assertEqual((mar.credit_reported, mar.tva_due, mar.credit_carried), (D("200.00"), D("50.00"), Z))

    def test_validated_is_immutable_and_entry_idempotent(self):
        self.company.tva_regime = self.company.TvaRegime.DEBIT
        self.company.save()
        self.sale("1000", "TVA20", date(2026, 1, 10))
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        d = svc.validate_declaration(d, user=self.expert)
        with self.assertRaises(LedgerError):
            svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        with self.assertRaises(LedgerError):
            svc.validate_declaration(d, user=self.expert)
        self.assertEqual(Entry.objects.filter(company=self.company, source_module="TAX").count(), 1)
        e = Entry.objects.get(company=self.company, source_module="TAX")
        self.assertEqual(e.source_ref, str(d.id))
        got = sorted((l.account.code, l.debit, l.credit) for l in e.lines.all())
        self.assertEqual(got, [("4455", D("200.00"), Z), ("4456", Z, D("200.00"))])
        svc.file_declaration(d, user=self.expert)
        self.assertEqual(TvaDeclaration.objects.get(pk=d.pk).status, "FILED")


class TvaOnlyTests(TvaBase):
    def setUp(self):
        super().setUp()
        self.company.tva_only = True
        self.company.tva_regime = self.company.TvaRegime.DEBIT
        self.company.save()

    def test_g_matches_ledger_equivalent(self):
        svc.save_invoice(self.company, kind="VENTE", third_party_name="Client X", third_party_ice="001999999000011",
                         number="F001", invoice_date=date(2026, 1, 10), ht=D("1000"), tax_code=self.tc["TVA20"], user=self.expert)
        svc.save_invoice(self.company, kind="ACHAT", third_party_name="Fournisseur Y", number="A001",
                         invoice_date=date(2026, 1, 12), ht=D("400"), tax_code=self.tc["DED10"], user=self.expert)
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        self.assertEqual((d.collectee, d.deductible_charges), (D("200.00"), D("40.00")))

    def test_encaissement_uses_payment_date_single_instalment(self):
        self.company.tva_regime = self.company.TvaRegime.ENCAISSEMENT
        self.company.save()
        svc.save_invoice(self.company, kind="VENTE", third_party_name="Client X", number="F002",
                         invoice_date=date(2026, 1, 5), ht=D("1000"), tax_code=self.tc["TVA20"],
                         payment_date=date(2026, 2, 3), user=self.expert)
        jan = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        feb = svc.compute_declaration(self.company, date(2026, 2, 1), date(2026, 2, 28), user=self.expert)
        self.assertEqual((jan.collectee, feb.collectee), (Z, D("200.00")))

    def test_no_ledger_entry_created(self):
        svc.save_invoice(self.company, kind="VENTE", third_party_name="Client X", number="F003",
                         invoice_date=date(2026, 1, 5), ht=D("1000"), tax_code=self.tc["TVA20"], user=self.expert)
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        svc.validate_declaration(d, user=self.expert)
        self.assertIsNone(TvaDeclaration.objects.get(pk=d.pk).entry)
        self.assertFalse(Entry.objects.filter(company=self.company, source_module="TAX").exists())

    def test_crud_and_delete_protection(self):
        inv = svc.save_invoice(self.company, kind="ACHAT", third_party_name="Four Z", number="A010",
                               invoice_date=date(2026, 1, 1), ht=D("100"), tax_code=self.tc["DED20"], user=self.expert)
        svc.save_invoice(self.company, invoice=inv, fields={"ht"}, ht=D("150"), user=self.expert)
        self.assertEqual(TvaOnlyInvoice.objects.get(pk=inv.pk).tva_amount, D("30.00"))
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.expert)
        svc.validate_declaration(d, user=self.expert)
        with self.assertRaises(LedgerError):
            svc.delete_invoice(inv, user=self.expert)


class PermissionTests(TvaBase):
    def test_collab_can_compute_auditor_cannot_write(self):
        self.sale("1000", "TVA20", date(2026, 1, 10), client_account="5141")
        with self.assertRaises(LedgerError):
            svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.client_user)
        d = svc.compute_declaration(self.company, date(2026, 1, 1), date(2026, 1, 31), user=self.collab)
        with self.assertRaises(LedgerError):
            svc.validate_declaration(d, user=self.collab)
        svc.validate_declaration(d, user=self.expert)

    def test_api_isolation(self):
        other = type(self.company).objects.create(name="Autre", legal_form="SARL", ice="000000000000099",
                                                   identifiant_fiscal="X", registre_commerce="X", address="x", city="x")
        from django.core.management import call_command
        call_command("init_company_ledger", other.ice, verbosity=0)
        c = self.as_user(self.expert)
        r = self.post(c, f"/api/companies/{other.id}/tva/calculate/", {"period_start": "2026-01-01", "period_end": "2026-01-31"})
        self.assertEqual(r.status_code, 404)


class ApiTests(TvaBase):
    def test_flow(self):
        c = self.as_user(self.expert)
        self.sale("1000", "TVA20", date(2026, 1, 10), client_account="5141")
        p = c.get(f"{self.base}/tva/periods/?year=2026")
        self.assertEqual(p.status_code, 200)
        self.assertEqual(len(p.json()), 12)
        r = self.post(c, f"{self.base}/tva/calculate/", {"period_start": "2026-01-01", "period_end": "2026-01-31"})
        self.assertEqual(r.status_code, 200, r.content)
        did = r.json()["id"]
        self.assertEqual(r.json()["collectee"], "200.00")
        for fmt in ("csv", "xlsx", "pdf"):
            self.assertEqual(c.get(f"{self.base}/reports/tva-declaration/{did}/?format={fmt}").status_code, 200)
            self.assertEqual(c.get(f"{self.base}/reports/tva-detail-ice/{did}/?format={fmt}").status_code, 200)
        self.assertEqual(c.get(f"{self.base}/tva/declarations/{did}/export/").status_code, 501)
        v = self.post(c, f"{self.base}/tva/declarations/{did}/validate/", {})
        self.assertEqual(v.status_code, 200, v.content)
        self.assertEqual(v.json()["status"], "VALIDATED")
        aud = self.as_user(self.client_user)
        self.assertEqual(self.post(aud, f"{self.base}/tva/calculate/", {"period_start": "2026-02-01", "period_end": "2026-02-28"}).status_code, 403)

    def test_tva_only_invoice_api(self):
        self.company.tva_only = True
        self.company.save()
        c = self.as_user(self.expert)
        body = {"kind": "VENTE", "third_party_name": "Client API", "number": "FA1", "invoice_date": "2026-01-05",
               "ht": "1000.00", "tax_code": str(self.tc["TVA20"].id)}
        r = self.post(c, f"{self.base}/tva/invoices/", body)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["tva_amount"], "200.00")
        iid = r.json()["id"]
        r2 = self.post(c, f"{self.base}/tva/invoices/{iid}/", {"ht": "500.00"}, method="put")
        self.assertEqual(r2.json()["tva_amount"], "100.00")
        self.assertEqual(c.get(f"{self.base}/tva/invoices/").json()[0]["number"], "FA1")
        self.assertEqual(self.post(c, f"{self.base}/tva/invoices/{iid}/", {}, method="delete").status_code, 200)
