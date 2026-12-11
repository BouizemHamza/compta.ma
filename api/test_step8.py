"""Step 8: analytic accounting and multi-currency. Hand-computed golden examples.

A. Analytic split rounding:
   - 10.00 MAD split 33.3333% / 33.3333% / 33.3334% -> 3.33 + 3.33 + 3.34 = 10.00 MAD (last split absorbs remainder).
   - Analytic balance on axis PROJ: ventilated 6111 (1000.00 = 600.00 P1 + 400.00 P2) + unventilated 6171 (500.00)
     + ventilated 7111 (2000.00 = 2000.00 P1) -> P1 (D600, C2000), P2 (D400, C0), Non ventilé (D500, C0)
     -> Totals D 1500.00 / C 2000.00 == general ledger class 6/7 totals exactly.

B. Multi-currency conversion & MAD rounding line:
   - Rate 10.004000 MAD/EUR:
     Line 1: Dr 6111 1.00 EUR -> 10.004 -> 10.00 MAD
     Line 2: Dr 6171 1.00 EUR -> 10.004 -> 10.00 MAD
     Line 3: Cr 4411 2.00 EUR -> 20.008 -> 20.01 MAD
     Foreign Dr 2.00 EUR == Cr 2.00 EUR; MAD gap = -0.01 -> explicit rounding line Dr loss_account 0.01 MAD -> 20.01 == 20.01.

C. Realised exchange difference at lettering:
   - Invoice: Dr 3421 1000.00 EUR @ 10.80 = 10,800.00 MAD
   - Payment: Cr 3421 1000.00 EUR @ 11.00 = 11,000.00 MAD
   - Foreign balanced (1000 EUR == 1000 EUR), MAD diff = -200.00 (gain) -> LETTRAGE OD posts Dr 3421 200.00 / Cr gain 200.00.

D. Year-end revaluation (écarts de conversion):
   - Open receivable: Dr 3421 1000.00 EUR @ 10.80 = 10,800.00 MAD; closing rate 11.00 -> 11,000.00 MAD => latent GAIN 200.00.
   - Open payable:    Cr 4411 1000.00 USD @  9.80 =  9,800.00 MAD; closing rate 10.10 -> 10,100.00 MAD => latent LOSS 300.00.
   - REEVAL draft entry: Dr 3421 200.00 / Cr 4701 200.00 ; Dr 3701 300.00 / Cr 4411 300.00 (balanced: 500.00 == 500.00)."""
import csv
import io
import uuid
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import Client, skipUnlessDBFeature

from core.models import AuditLog
from core.tests import make_company
from ledger import analytic, currency, lettering, master, services
from ledger.errors import LedgerError
from ledger.models import (Account, AnalyticAxis, AnalyticSection, AnalyticSplit, Currency, Entry, ExchangeRate,
                           FiscalYear, Journal, LedgerSettings, VentilationKey)

from .tests import ApiBase


class Step8Base(ApiBase):
    def setUp(self):
        super().setUp()
        self.ven = Journal.objects.get(company=self.company, code="VEN")
        self.bq1 = Journal.objects.get(company=self.company, code="BQ1")
        self.od = Journal.objects.get(company=self.company, code="OD")
        # PLACEHOLDER accounts for tests only (see docs/OPEN_QUESTIONS Q19, Q26)
        self.gain_acc = master.create_account(self.company, "7588", "PLACEHOLDER gain change/arrondi")
        self.loss_acc = master.create_account(self.company, "6588", "PLACEHOLDER perte change/arrondi")
        self.conv_asset = master.create_account(self.company, "3701", "PLACEHOLDER écart conversion actif")
        self.conv_liab = master.create_account(self.company, "4701", "PLACEHOLDER écart conversion passif")
        master.update_settings(
            self.company,
            lettering_gain_account="7588", lettering_loss_account="6588",
            fx_conversion_asset_account="3701", fx_conversion_liability_account="4701",
            fields=("lettering_gain_account", "lettering_loss_account",
                    "fx_conversion_asset_account", "fx_conversion_liability_account"),
        )
        self.ax = analytic.save_axis(self.company, code="PROJ", label="Projets")
        self.p1 = analytic.save_section(self.company, axis=self.ax, code="P1", label="Projet Alpha")
        self.p2 = analytic.save_section(self.company, axis=self.ax, code="P2", label="Projet Beta")
        self.p3 = analytic.save_section(self.company, axis=self.ax, code="P3", label="Projet Gamma")
        self.eur = currency.save_currency(self.company, code="EUR", label="Euro")
        self.usd = currency.save_currency(self.company, code="USD", label="Dollar US")
        currency.save_rate(self.company, currency=self.eur, rate_date=date(2026, 1, 1), rate="10.800000", source="Test")
        currency.save_rate(self.company, currency=self.usd, rate_date=date(2026, 1, 1), rate="9.800000", source="Test")


class AnalyticTests(Step8Base):
    def test_percentage_split_rounding_last_absorbs_remainder(self):
        # 10.00 MAD split 33.3333 / 33.3333 / 33.3334 -> 3.33 + 3.33 + 3.34 = 10.00
        e = services.create_entry(
            self.company, self.ach, date(2026, 2, 1), "Achat 3 projets",
            [{"account": "6111", "debit": D("10.00"), "analytic_splits": [
                {"section": self.p1, "percentage": "33.3333"},
                {"section": self.p2, "percentage": "33.3333"},
                {"section": self.p3, "percentage": "33.3334"},
            ]}, {"account": "4411", "credit": D("10.00")}],
            validate=True, user=self.expert,
        )
        line = e.lines.get(account__code="6111")
        splits = list(line.analytic_splits.order_by("section__code"))
        self.assertEqual([(s.section.code, s.amount) for s in splits],
                         [("P1", D("3.33")), ("P2", D("3.33")), ("P3", D("3.34"))])
        self.assertEqual(sum((s.amount for s in splits), D("0.00")), D("10.00"))

    def test_invalid_splits_are_rejected(self):
        # wrong sum
        with self.assertRaises(LedgerError):
            services.create_entry(
                self.company, self.ach, date(2026, 2, 1), "bad",
                [{"account": "6111", "debit": D("100.00"), "analytic_splits": [
                    {"section": self.p1, "amount": "60.00"}, {"section": self.p2, "amount": "30.00"},
                ]}, {"account": "4411", "credit": D("100.00")}], user=self.expert)
        # non class 6/7
        with self.assertRaises(LedgerError):
            services.create_entry(
                self.company, self.ach, date(2026, 2, 1), "bad class",
                [{"account": "6111", "debit": D("100.00")},
                 {"account": "4411", "credit": D("100.00"), "analytic_splits": [{"section": self.p1, "amount": "100.00"}]}],
                user=self.expert)
        # percentages != 100
        with self.assertRaises(LedgerError):
            services.create_entry(
                self.company, self.ach, date(2026, 2, 1), "bad pct",
                [{"account": "6111", "debit": D("100.00"), "analytic_splits": [
                    {"section": self.p1, "percentage": "50"}, {"section": self.p2, "percentage": "40"},
                ]}, {"account": "4411", "credit": D("100.00")}], user=self.expert)

    def test_ventilation_key_and_default_account_section(self):
        vk = analytic.save_ventilation_key(
            self.company, axis=self.ax, code="K6040", label="60/40",
            lines=[{"section": self.p1, "percentage": "60"}, {"section": self.p2, "percentage": "40"}])
        self.assertEqual(vk.lines.count(), 2)
        with self.assertRaises(LedgerError):
            analytic.save_ventilation_key(
                self.company, axis=self.ax, code="BAD", label="Bad",
                lines=[{"section": self.p1, "percentage": "60"}, {"section": self.p2, "percentage": "30"}])
        # default section on class 6 account auto-applied when analytic_splits omitted
        acc = Account.objects.get(company=self.company, code="6111")
        master.update_account(acc, default_analytic_section_id=self.p1.id, set_default_section=True)
        e = services.create_entry(
            self.company, self.ach, date(2026, 2, 5), "Auto default",
            [{"account": "6111", "debit": D("250.00")}, {"account": "4411", "credit": D("250.00")}],
            validate=True, user=self.expert)
        sp = e.lines.get(account__code="6111").analytic_splits.get()
        self.assertEqual((sp.section_id, sp.amount), (self.p1.id, D("250.00")))
        # explicit empty list opts out of default section
        e2 = services.create_entry(
            self.company, self.ach, date(2026, 2, 6), "Opt out",
            [{"account": "6111", "debit": D("100.00"), "analytic_splits": []},
             {"account": "4411", "credit": D("100.00")}], validate=True, user=self.expert)
        self.assertEqual(e2.lines.get(account__code="6111").analytic_splits.count(), 0)
        # default section rejected on non-class 6/7 account
        acc4 = Account.objects.get(company=self.company, code="4411")
        with self.assertRaises(Exception):
            master.update_account(acc4, default_analytic_section_id=self.p1.id, set_default_section=True)

    def test_python_immutability_on_validated_entry(self):
        e = services.create_entry(
            self.company, self.ach, date(2026, 2, 10), "Immut",
            [{"account": "6111", "debit": D("100.00"), "analytic_splits": [{"section": self.p1, "amount": "100.00"}]},
             {"account": "4411", "credit": D("100.00")}], validate=True, user=self.expert)
        line = e.lines.get(account__code="6111")
        sp = line.analytic_splits.get()
        with self.assertRaises(LedgerError):
            sp.amount = D("99.00")
            sp.save()
        with self.assertRaises(LedgerError):
            sp.delete()
        with self.assertRaises(LedgerError):
            AnalyticSplit.objects.filter(pk=sp.pk).update(amount=D("50.00"))
        with self.assertRaises(LedgerError):
            AnalyticSplit.objects.filter(pk=sp.pk).delete()
        with self.assertRaises(LedgerError):
            AnalyticSplit.objects.create(entry_line=line, section=self.p2, amount=D("10.00"))

    def test_analytic_balance_reconciles_with_gl_class_67_and_exports(self):
        services.create_entry(
            self.company, self.ach, date(2026, 3, 1), "Achat ventilé",
            [{"account": "6111", "debit": D("1000.00"), "analytic_splits": [
                {"section": self.p1, "amount": "600.00"}, {"section": self.p2, "amount": "400.00"},
            ]}, {"account": "4411", "credit": D("1000.00")}], validate=True, user=self.expert)
        services.create_entry(
            self.company, self.od, date(2026, 3, 2), "Salaire non ventilé",
            [{"account": "6171", "debit": D("500.00")}, {"account": "4432", "credit": D("500.00")}],
            validate=True, user=self.expert)
        services.create_entry(
            self.company, self.ven, date(2026, 3, 3), "Vente ventilée",
            [{"account": "3421", "debit": D("2000.00")},
             {"account": "7111", "credit": D("2000.00"), "analytic_splits": [{"section": self.p1, "amount": "2000.00"}]}],
            validate=True, user=self.expert)

        rep = analytic.analytic_balance(self.company, self.fy, axis_id=self.ax.id)
        by_code = {r["code"]: r for r in rep["rows"]}
        self.assertEqual((by_code["P1"]["debit"], by_code["P1"]["credit"]), (D("600.00"), D("2000.00")))
        self.assertEqual((by_code["P2"]["debit"], by_code["P2"]["credit"]), (D("400.00"), D("0.00")))
        self.assertEqual((by_code["(NON VENTILÉ)"]["debit"], by_code["(NON VENTILÉ)"]["credit"]), (D("500.00"), D("0.00")))
        # Reconciles with GL trial_balance for class 6/7
        tb = [r for r in services.trial_balance(self.company, self.fy) if r["code"][0] in ("6", "7")]
        gl_d = sum((r["debit"] for r in tb), D("0.00"))
        gl_c = sum((r["credit"] for r in tb), D("0.00"))
        self.assertEqual((rep["totals"]["debit"], rep["totals"]["credit"]), (gl_d, gl_c))
        self.assertEqual((gl_d, gl_c), (D("1500.00"), D("2000.00")))

        # API + exports + entries flag
        c = self.as_user(self.expert)
        r_csv = c.get(f"{self.base}/reports/analytic-balance/?fiscal_year={self.fy.id}&axis={self.ax.id}&format=csv")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("Projet Alpha", r_csv.content.decode("utf-8-sig"))
        r_pdf = c.get(f"{self.base}/reports/analytic-ledger/?fiscal_year={self.fy.id}&axis={self.ax.id}&format=pdf")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b"%PDF"))
        entries = c.get(f"{self.base}/entries/?fiscal_year={self.fy.id}").json()["results"]
        flags = {e["description"]: e["has_analytic"] for e in entries}
        self.assertTrue(flags["Achat ventilé"])
        self.assertFalse(flags["Salaire non ventilé"])


@skipUnlessDBFeature("has_select_for_update")
class AnalyticPostgresTriggerTests(Step8Base):
    """Raw SQL bypassing Python ORM: PostgreSQL trigger 0010 must block INSERT/UPDATE/DELETE on validated entries."""

    def _raw(self, sql, params=()):
        with connection.cursor() as cur:
            cur.execute(sql, params)

    def test_pg_trigger_blocks_raw_sql_mutations_on_validated_splits(self):
        e = services.create_entry(
            self.company, self.ach, date(2026, 4, 1), "PG trigger",
            [{"account": "6111", "debit": D("100.00"), "analytic_splits": [{"section": self.p1, "amount": "100.00"}]},
             {"account": "4411", "credit": D("100.00")}], validate=True, user=self.expert)
        line = e.lines.get(account__code="6111")
        sp = line.analytic_splits.get()

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("UPDATE ledger_analyticsplit SET amount = 50 WHERE id = %s", [str(sp.id)])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("DELETE FROM ledger_analyticsplit WHERE id = %s", [str(sp.id)])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw(
                    "INSERT INTO ledger_analyticsplit (id, company_id, entry_line_id, section_id, amount, percentage) "
                    "VALUES (%s, %s, %s, %s, 10, 10)",
                    [str(uuid.uuid4()), str(self.company.id), str(line.id), str(self.p2.id)],
                )


class MultiCurrencyTests(Step8Base):
    def test_conversion_golden_and_rounding_imbalance_absorbed(self):
        # 1000.00 EUR @ 10.855000 = 10,855.00 MAD
        self.assertEqual(currency.convert_to_mad("1000.00", "10.855000"), D("10855.00"))
        # 1.00 EUR @ 10.005 = 10.005 -> half-up to 10.01 MAD
        self.assertEqual(currency.convert_to_mad("1.00", "10.005000"), D("10.01"))

        # Rounding gap absorbed by explicit rounding line:
        # Dr 6111 1.00 EUR @ 10.004 = 10.00 ; Dr 6171 1.00 EUR @ 10.004 = 10.00 ; Cr 4411 2.00 EUR @ 10.004 = 20.01
        e = services.create_entry(
            self.company, self.ach, date(2026, 3, 10), "Achat EUR arrondi",
            [{"account": "6111", "debit": D("10.00"), "currency_code": "EUR", "exchange_rate": D("10.004000"), "foreign_amount": D("1.00")},
             {"account": "6171", "debit": D("10.00"), "currency_code": "EUR", "exchange_rate": D("10.004000"), "foreign_amount": D("1.00")},
             {"account": "4411", "credit": D("20.01"), "currency_code": "EUR", "exchange_rate": D("10.004000"), "foreign_amount": D("2.00")}],
            validate=True, user=self.expert)
        self.assertEqual(e.lines.count(), 4)
        rd = e.lines.get(account__code="6588")
        self.assertEqual((rd.debit, rd.credit), (D("0.01"), D("0.00")))
        d, c = services.entry_totals(e)
        self.assertEqual((d, c), (D("20.01"), D("20.01")))

    def test_tampered_mad_amount_is_rejected_by_server(self):
        with self.assertRaisesMessage(LedgerError, "montant MAD"):
            services.create_entry(
                self.company, self.ach, date(2026, 3, 11), "Tampered",
                [{"account": "6111", "debit": D("100.00"), "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("10.00")},
                 {"account": "4411", "credit": D("100.00")}], user=self.expert)

    def test_rates_csv_import_preview_all_or_nothing_and_idempotent(self):
        c = self.as_user(self.expert)
        bad_csv = b"currency;date;rate;source\nEUR;2026-06-01;10.90;BAM\nXXX;2026-06-01;1.00;BAM\n"
        p = c.post(f"{self.base}/exchange-rates/import/preview/",
                   {"file": SimpleUploadedFile("r.csv", bad_csv)}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(p.status_code, 200)
        self.assertEqual(p.json()["summary"]["error"], 1)
        r_bad = c.post(f"{self.base}/exchange-rates/import/",
                       {"file": SimpleUploadedFile("r.csv", bad_csv)}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(r_bad.status_code, 400)
        self.assertFalse(ExchangeRate.objects.filter(company=self.company, rate_date=date(2026, 6, 1)).exists())

        good_csv = b"currency;date;rate;source\nEUR;2026-06-01;10.900000;BAM\nUSD;2026-06-01;9.950000;BAM\n"
        r_ok = c.post(f"{self.base}/exchange-rates/import/",
                      {"file": SimpleUploadedFile("r.csv", good_csv)}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["summary"]["create"], 2)
        # second run: idempotent
        r_ok2 = c.post(f"{self.base}/exchange-rates/import/",
                       {"file": SimpleUploadedFile("r.csv", good_csv)}, HTTP_X_CSRFTOKEN=c.token)
        self.assertEqual(r_ok2.json()["summary"]["unchanged"], 2)
        # lookup proposes rate of entry date
        lk = c.get(f"{self.base}/exchange-rates/lookup/?currency=EUR&date=2026-06-15").json()
        self.assertEqual(lk["rate"], "10.900000")

    def test_realised_exchange_difference_at_lettering_uses_step4_accounts(self):
        # tolerance stays 0 (off) — exact foreign settlement still allowed as realised FX difference
        inv = services.create_entry(
            self.company, self.ven, date(2026, 4, 1), "Vente EUR",
            [{"account": "3421", "debit": D("10800.00"), "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")},
             {"account": "7111", "credit": D("10800.00"), "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")}],
            document_ref="FV-EUR1", validate=True, user=self.expert)
        pay = services.create_entry(
            self.company, self.bq1, date(2026, 4, 20), "Encaissement EUR",
            [{"account": "5141", "debit": D("11000.00"), "currency_code": "EUR", "exchange_rate": D("11.000000"), "foreign_amount": D("1000.00")},
             {"account": "3421", "credit": D("11000.00"), "currency_code": "EUR", "exchange_rate": D("11.000000"), "foreign_amount": D("1000.00")}],
            document_ref="RB-EUR1", validate=True, user=self.expert)
        l1 = inv.lines.get(account__code="3421")
        l2 = pay.lines.get(account__code="3421")
        props = lettering.propose_lettering(self.company)
        self.assertTrue(any(p["kind"] == "FX_AMOUNT" for p in props))
        grp = lettering.letter_with_tolerance([l1, l2], user=self.expert)
        self.assertEqual(grp.lines.count(), 3)
        fx_entry = Entry.objects.get(company=self.company, source_module=Entry.Source.LETTRAGE)
        self.assertEqual(fx_entry.lines.get(account__code="7588").credit, D("200.00"))
        self.assertEqual(fx_entry.lines.get(account__code="3421").debit, D("200.00"))

    def test_revaluation_golden_idempotent_locked_year_and_fx_report(self):
        cli = master.create_third_party(self.company, "CLIENT", "Client Export EU")
        sup = master.create_third_party(self.company, "FOURNISSEUR", "Supplier US Inc")
        services.create_entry(
            self.company, self.ven, date(2026, 10, 1), "Facture client EUR",
            [{"account": cli.account, "third_party": cli, "debit": D("10800.00"), "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")},
             {"account": "7111", "credit": D("10800.00"), "currency_code": "EUR", "exchange_rate": D("10.800000"), "foreign_amount": D("1000.00")}],
            document_ref="EXP-1", validate=True, user=self.expert)
        services.create_entry(
            self.company, self.ach, date(2026, 10, 5), "Facture fourn USD",
            [{"account": "6111", "debit": D("9800.00"), "currency_code": "USD", "exchange_rate": D("9.800000"), "foreign_amount": D("1000.00")},
             {"account": sup.account, "third_party": sup, "credit": D("9800.00"), "currency_code": "USD", "exchange_rate": D("9.800000"), "foreign_amount": D("1000.00")}],
            document_ref="IMP-1", validate=True, user=self.expert)
        currency.save_rate(self.company, currency=self.eur, rate_date=date(2026, 12, 31), rate="11.000000", source="Clôture")
        currency.save_rate(self.company, currency=self.usd, rate_date=date(2026, 12, 31), rate="10.100000", source="Clôture")

        prev = currency.preview_revaluation(self.company, self.fy)
        self.assertEqual((prev["total_gain"], prev["total_loss"]), (D("200.00"), D("300.00")))

        e1 = currency.post_revaluation(self.company, self.fy, user=self.expert)
        self.assertEqual((e1.status, e1.source_module, e1.entry_date), (Entry.Status.DRAFT, Entry.Source.REEVAL, date(2026, 12, 31)))
        self.assertEqual(services.entry_totals(e1), (D("500.00"), D("500.00")))
        self.assertEqual(e1.lines.get(account__code="4701").credit, D("200.00"))
        self.assertEqual(e1.lines.get(account__code="3701").debit, D("300.00"))
        # idempotent
        e2 = currency.post_revaluation(self.company, self.fy, user=self.expert)
        self.assertEqual(e1.pk, e2.pk)

        # FX balances report
        rep = currency.fx_balances_report(self.company, self.fy)
        by_t = {r["tiers"]: r for r in rep["rows"]}
        self.assertEqual((by_t["Client Export EU"]["foreign_bal"], by_t["Client Export EU"]["mad_equiv"], by_t["Client Export EU"]["diff"]),
                         (D("1000.00"), D("11000.00"), D("200.00")))
        self.assertEqual((by_t["Supplier US Inc"]["foreign_bal"], by_t["Supplier US Inc"]["mad_equiv"], by_t["Supplier US Inc"]["diff"]),
                         (D("1000.00"), D("10100.00"), D("-300.00")))
        c = self.as_user(self.expert)
        self.assertEqual(c.get(f"{self.base}/reports/fx-balances/?fiscal_year={self.fy.id}&format=csv").status_code, 200)
        self.assertTrue(c.get(f"{self.base}/reports/fx-balances/?fiscal_year={self.fy.id}&format=pdf").content.startswith(b"%PDF"))

        # locked year refuses revaluation
        e1.delete()
        FiscalYear.objects.filter(pk=self.fy.pk).update(status=FiscalYear.Status.LOCKED)
        with self.assertRaisesMessage(LedgerError, "pas ouvert"):
            currency.post_revaluation(self.company, self.fy, user=self.expert)


class Step8PermissionIsolationTests(Step8Base):
    def test_permissions_and_company_isolation(self):
        self.assertEqual(Client().get(f"{self.base}/analytic/axes/").status_code, 401)
        self.assertEqual(Client().get(f"{self.base}/currencies/").status_code, 401)

        out = self.as_user(self.outsider)
        self.assertEqual(out.get(f"{self.base}/analytic/axes/").status_code, 404)
        self.assertEqual(out.get(f"{self.base}/currencies/").status_code, 404)
        self.assertEqual(out.get(f"{self.base}/reports/analytic-balance/?fiscal_year={self.fy.id}").status_code, 404)
        self.assertEqual(out.get(f"{self.base}/reports/fx-balances/?fiscal_year={self.fy.id}").status_code, 404)

        col = self.as_user(self.collab)
        aud = self.as_user(self.client_user)
        # read allowed, master writes forbidden for collab and auditeur
        for cli in (col, aud):
            self.assertEqual(cli.get(f"{self.base}/analytic/axes/").status_code, 200)
            self.assertEqual(cli.get(f"{self.base}/currencies/").status_code, 200)
            self.assertEqual(self.post(cli, f"{self.base}/analytic/axes/", {"code": "X", "label": "X"}).status_code, 403)
            self.assertEqual(self.post(cli, f"{self.base}/currencies/", {"code": "GBP", "label": "Livre"}).status_code, 403)
            self.assertEqual(self.post(cli, f"{self.base}/exchange-rates/", {"currency": "EUR", "rate_date": "2026-05-01", "rate": "11"}).status_code, 403)
        # revaluation write: auditeur -> 403
        self.assertEqual(self.post(aud, f"{self.base}/currency/revaluation/?fiscal_year={self.fy.id}", {}).status_code, 403)

        # cross-company section cannot be used on our entry
        other = make_company(ice="008888888000011", name="Autre Co")
        other_ax = analytic.save_axis(other, code="O", label="Other")
        other_sec = analytic.save_section(other, axis=other_ax, code="OS", label="Other Sec")
        with self.assertRaises(LedgerError):
            services.create_entry(
                self.company, self.ach, date(2026, 2, 1), "Cross",
                [{"account": "6111", "debit": D("10.00"), "analytic_splits": [{"section": other_sec, "amount": "10.00"}]},
                 {"account": "4411", "credit": D("10.00")}], user=self.expert)

        # audit trail recorded for analytic & currency master data
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="AnalyticAxis").exists())
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="ExchangeRate").exists())
