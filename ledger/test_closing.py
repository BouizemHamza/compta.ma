from datetime import date
from decimal import Decimal as D

from django.core.management import call_command
from django.test import TestCase

from core.models import CompanyMembership, Role, User
from core.tests import make_company

from . import closing
from .errors import LedgerError
from .models import Account, Entry, FiscalYear, Journal, LedgerSettings
from .services import create_entry, letter_lines, trial_balance, validate_entry


class ClosingBase(TestCase):
    def setUp(self):
        self.company = make_company()
        call_command("init_company_ledger", self.company.ice, verbosity=0)
        self.cfg = LedgerSettings.objects.get(company=self.company)  # seeded: 1191 / 1199
        self.fy = FiscalYear.objects.create(company=self.company, start_date=date(2026, 1, 1),
                                            end_date=date(2026, 12, 31))
        self.j = {c: Journal.objects.get(company=self.company, code=c) for c in ("ACH", "VEN", "BQ1")}
        self.expert = User.objects.create_user("exp@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=self.expert, company=self.company, role=Role.EXPERT_COMPTABLE)

    def post(self, journal, d, lines, **kw):
        return create_entry(self.company, self.j[journal], d, "op", lines, validate=True, user=self.expert, **kw)

    def scenario(self, sale_ht="3000.00"):
        """Profit scenario: capital 5000, purchase 1000+200 TVA paid, sale 3000+600 TVA unpaid."""
        self.post("BQ1", date(2026, 1, 5), [{"account": "5141", "debit": "5000"}, {"account": "1111", "credit": "5000"}])
        inv = self.post("ACH", date(2026, 2, 1), [{"account": "6111", "debit": "1000"}, {"account": "34552", "debit": "200"},
                                                  {"account": "4411", "credit": "1200"}])
        pay = self.post("BQ1", date(2026, 2, 20), [{"account": "4411", "debit": "1200"}, {"account": "5141", "credit": "1200"}])
        letter_lines([inv.lines.get(account__code="4411"), pay.lines.get(account__code="4411")], user=self.expert)
        ht = D(sale_ht)
        self.post("VEN", date(2026, 3, 1), [{"account": "3421", "debit": ht * D("1.2")}, {"account": "7111", "credit": ht},
                                            {"account": "4455", "credit": ht * D("0.2")}],
                  )


class CloseTests(ClosingBase):
    def test_year_result(self):
        self.scenario()
        self.assertEqual(closing.year_result(self.company, self.fy), D("2000.00"))

    def test_provisional_close_blocked_by_drafts(self):
        create_entry(self.company, self.j["ACH"], date(2026, 3, 1), "x", [{"account": "6111", "debit": "1"}])
        with self.assertRaisesMessage(LedgerError, "brouillon"):
            closing.provisional_close(self.fy, user=self.expert)

    def test_closed_year_refuses_new_entries(self):
        self.scenario()
        closing.provisional_close(self.fy, user=self.expert)
        with self.assertRaisesMessage(LedgerError, "pas ouvert"):
            create_entry(self.company, self.j["ACH"], date(2026, 12, 1), "x",
                         [{"account": "6111", "debit": "1"}, {"account": "4411", "credit": "1"}])

    def test_only_close_period_permission_can_close(self):
        col = User.objects.create_user("col@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=col, company=self.company, role=Role.COLLABORATEUR)
        with self.assertRaisesMessage(LedgerError, "Droit de clôture"):
            closing.provisional_close(self.fy, user=col)

    def test_cannot_lock_without_provisional_close_or_next_year(self):
        with self.assertRaises(LedgerError):
            closing.lock_fiscal_year(self.fy, user=self.expert)
        closing.provisional_close(self.fy, user=self.expert)
        with self.assertRaisesMessage(LedgerError, "exercice suivant"):
            closing.lock_fiscal_year(self.fy, user=self.expert)


class OpeningEntryTests(ClosingBase):
    def setUp(self):
        super().setUp()
        self.scenario()
        closing.provisional_close(self.fy, user=self.expert)
        self.next = closing.create_next_fiscal_year(self.fy)

    def test_next_year_dates(self):
        self.assertEqual((self.next.start_date, self.next.end_date), (date(2027, 1, 1), date(2027, 12, 31)))
        self.assertEqual(closing.create_next_fiscal_year(self.fy).pk, self.next.pk)  # idempotent

    def test_opening_entry_content_and_balance(self):
        e = closing.generate_opening_entry(self.fy, user=self.expert)
        self.assertEqual(e.status, Entry.Status.DRAFT)
        self.assertEqual(e.journal.code, "AN")
        self.assertEqual(e.entry_date, date(2027, 1, 1))
        by = {l.account.code: l for l in e.lines.select_related("account")}
        self.assertEqual(by["3421"].debit, D("3600.00"))     # open client invoice carried as an item
        self.assertEqual(by["34552"].debit, D("200.00"))
        self.assertEqual(by["4455"].credit, D("600.00"))
        self.assertEqual(by["5141"].debit, D("3800.00"))
        self.assertEqual(by["1111"].credit, D("5000.00"))
        self.assertEqual(by["1191"].credit, D("2000.00"))    # profit
        self.assertNotIn("4411", by)                          # lettered supplier invoice: not carried
        self.assertNotIn("6111", by)                          # class 6/7 never carried
        self.assertEqual(sum(l.debit for l in by.values()), sum(l.credit for l in by.values()))

    def test_regenerate_replaces_draft(self):
        closing.generate_opening_entry(self.fy, user=self.expert)
        closing.generate_opening_entry(self.fy, user=self.expert)
        self.assertEqual(Entry.objects.filter(source_module="OPENING").count(), 1)

    def test_loss_goes_to_loss_account(self):
        # fresh company with a loss
        self.fy.status = FiscalYear.Status.OPEN
        self.fy.save()
        self.post("ACH", date(2026, 6, 1), [{"account": "6111", "debit": "5000"}, {"account": "4411", "credit": "5000"}])
        closing.provisional_close(self.fy, user=self.expert)
        e = closing.generate_opening_entry(self.fy, user=self.expert)
        by = {l.account.code: l for l in e.lines.select_related("account")}
        self.assertEqual(closing.year_result(self.company, self.fy), D("-3000.00"))
        self.assertEqual(by["1199"].debit, D("3000.00"))
        self.assertNotIn("1191", by)

    def test_missing_result_account_is_refused(self):
        self.cfg.result_profit_account = None
        self.cfg.save()
        with self.assertRaisesMessage(LedgerError, "comptes de résultat"):
            closing.generate_opening_entry(self.fy, user=self.expert)

    def test_lock_validates_opening_and_freezes_year(self):
        closing.lock_fiscal_year(self.fy, user=self.expert)
        self.fy.refresh_from_db()
        self.assertEqual(self.fy.status, FiscalYear.Status.LOCKED)
        an = Entry.objects.get(source_module="OPENING")
        self.assertEqual((an.status, an.number), (Entry.Status.VALIDATED, 1))
        tb = {r["code"]: r for r in trial_balance(self.company, self.next)}
        self.assertEqual(tb["5141"]["debit"], D("3800.00"))
        self.assertEqual(sum(r["debit"] for r in tb.values()), sum(r["credit"] for r in tb.values()))
        with self.assertRaises(LedgerError):
            closing.reopen_fiscal_year(self.fy, user=self.expert)
        with self.assertRaises(LedgerError):
            closing.generate_opening_entry(self.fy, user=self.expert)

    def test_reopen_removes_draft_opening(self):
        closing.generate_opening_entry(self.fy, user=self.expert)
        closing.reopen_fiscal_year(self.fy, user=self.expert)
        self.fy.refresh_from_db()
        self.assertEqual(self.fy.status, FiscalYear.Status.OPEN)
        self.assertFalse(Entry.objects.filter(source_module="OPENING").exists())

    def test_carried_open_item_can_be_lettered_next_year(self):
        closing.lock_fiscal_year(self.fy, user=self.expert)
        an_line = Entry.objects.get(source_module="OPENING").lines.get(account__code="3421")
        pay = create_entry(self.company, self.j["BQ1"], date(2027, 2, 1), "Encaissement client",
                           [{"account": "5141", "debit": "3600"}, {"account": "3421", "credit": "3600"}],
                           validate=True, user=self.expert)
        group = letter_lines([an_line, pay.lines.get(account__code="3421")], user=self.expert)
        self.assertEqual(group.code, "AA")

    def test_year_with_nothing_to_carry_can_still_lock(self):
        c2 = make_company("000000000000042", "Vide")
        call_command("init_company_ledger", c2.ice, verbosity=0)
        fy = FiscalYear.objects.create(company=c2, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        closing.create_next_fiscal_year(fy)
        closing.provisional_close(fy)
        closing.lock_fiscal_year(fy)
        fy.refresh_from_db()
        self.assertEqual(fy.status, FiscalYear.Status.LOCKED)


class ClosingEntryTests(ClosingBase):
    def setUp(self):
        super().setUp()
        self.scenario()
        closing.provisional_close(self.fy, user=self.expert)
        closing.create_next_fiscal_year(self.fy)

    def test_closing_entry_content(self):
        e = closing.generate_closing_entry(self.fy, user=self.expert)
        self.assertEqual((e.status, e.journal.code, e.entry_date), (Entry.Status.DRAFT, "OD", date(2026, 12, 31)))
        by = {l.account.code: l for l in e.lines.select_related("account")}
        self.assertEqual(by["7111"].debit, D("3000.00"))   # class 7 debited
        self.assertEqual(by["6111"].credit, D("1000.00"))  # class 6 credited
        self.assertEqual(by["1191"].credit, D("2000.00"))  # balanced by profit account
        self.assertEqual(sum(l.debit for l in by.values()), sum(l.credit for l in by.values()))

    def test_closing_entry_for_loss_uses_loss_account(self):
        closing.reopen_fiscal_year(self.fy, user=self.expert)
        self.post("ACH", date(2026, 6, 1), [{"account": "6111", "debit": "5000"}, {"account": "4411", "credit": "5000"}])
        closing.provisional_close(self.fy, user=self.expert)
        e = closing.generate_closing_entry(self.fy, user=self.expert)
        by = {l.account.code: l for l in e.lines.select_related("account")}
        self.assertEqual(by["1199"].debit, D("3000.00"))
        self.assertNotIn("1191", by)

    def test_closing_entry_needs_provisional_close_and_result_account(self):
        closing.reopen_fiscal_year(self.fy, user=self.expert)
        with self.assertRaisesMessage(LedgerError, "provisoirement"):
            closing.generate_closing_entry(self.fy, user=self.expert)
        closing.provisional_close(self.fy, user=self.expert)
        self.cfg.result_profit_account = None
        self.cfg.save()
        with self.assertRaisesMessage(LedgerError, "comptes de résultat"):
            closing.generate_closing_entry(self.fy, user=self.expert)

    def test_lock_validates_closing_then_opening_without_duplicate_result_line(self):
        closing.lock_fiscal_year(self.fy, user=self.expert)
        ce = Entry.objects.get(source_module="CLOSING")
        self.assertEqual((ce.status, ce.number), (Entry.Status.VALIDATED, 1))
        an = Entry.objects.get(source_module="OPENING")
        res_lines = an.lines.filter(account__code="1191")
        self.assertEqual((res_lines.count(), res_lines.first().credit), (1, D("2000.00")))
        self.assertFalse(an.lines.filter(account__account_class__in=(6, 7)).exists())

    def test_reports_before_and_after_closing(self):
        closing.lock_fiscal_year(self.fy, user=self.expert)
        before = {r["code"]: r for r in trial_balance(self.company, self.fy)}            # default: closing excluded
        after = {r["code"]: r for r in trial_balance(self.company, self.fy, include_closing=True)}
        self.assertEqual(before["7111"]["solde_crediteur"], D("3000.00"))               # CPC still readable
        self.assertEqual(after["7111"]["solde_crediteur"], D("0.00"))                   # zeroed after closing
        self.assertEqual(after["6111"]["solde_debiteur"], D("0.00"))
        self.assertEqual(after["1191"]["solde_crediteur"], D("2000.00"))
        self.assertEqual(closing.year_result(self.company, self.fy), D("2000.00"))      # unaffected by closing

    def test_reopen_removes_closing_draft_too(self):
        closing.generate_closing_entry(self.fy, user=self.expert)
        closing.reopen_fiscal_year(self.fy, user=self.expert)
        self.assertFalse(Entry.objects.filter(source_module="CLOSING").exists())

    def test_closing_entries_cannot_be_created_in_open_or_locked_year_by_hand(self):
        closing.lock_fiscal_year(self.fy, user=self.expert)
        with self.assertRaises(LedgerError):
            create_entry(self.company, self.j["ACH"], date(2026, 12, 31), "x",
                         [{"account": "6111", "debit": "1"}, {"account": "4411", "credit": "1"}],
                         source_module="CLOSING", source_ref="other")


class SeedDefaultsTests(TestCase):
    def test_seed_sets_result_accounts_and_tva_accounts(self):
        c = make_company("000000000000055", "Seed")
        call_command("init_company_ledger", c.ice, verbosity=0)
        cfg = LedgerSettings.objects.get(company=c)
        self.assertEqual((cfg.result_profit_account.code, cfg.result_loss_account.code), ("1191", "1199"))
        from .models import TaxCode
        self.assertEqual(TaxCode.objects.get(company=c, code="DED20").account.code, "34552")
        self.assertEqual(TaxCode.objects.get(company=c, code="IMM20").account.code, "34551")
        self.assertEqual(TaxCode.objects.get(company=c, code="TVA20").account.code, "4455")
