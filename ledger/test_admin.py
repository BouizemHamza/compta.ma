from datetime import date

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.models import User
from core.tests import make_company

from .models import Account, Entry, FiscalYear, Journal
from .services import create_entry


class AdminTests(TestCase):
    def setUp(self):
        self.company = make_company()
        call_command("init_company_ledger", self.company.ice, verbosity=0)
        self.fy = FiscalYear.objects.create(company=self.company, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        self.ach = Journal.objects.get(company=self.company, code="ACH")
        self.admin = User.objects.create_superuser("root@x.ma", "Str0ng-pass-123")
        self.client.force_login(self.admin)

    def draft(self):
        return create_entry(self.company, self.ach, date(2026, 3, 1), "Achat",
                            [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "100"}])

    def test_validate_button_validates(self):
        e = self.draft()
        r = self.client.post(reverse("admin:ledger_entry_changelist"),
                             {"action": "validate_selected", "_selected_action": [str(e.pk)]}, follow=True)
        self.assertEqual(r.status_code, 200)
        e.refresh_from_db()
        self.assertEqual((e.status, e.number), ("VALIDATED", 1))
        self.assertEqual(e.validated_by, self.admin)

    def test_validate_button_reports_unbalanced_without_crashing(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "Bad",
                         [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "90"}])
        r = self.client.post(reverse("admin:ledger_entry_changelist"),
                             {"action": "validate_selected", "_selected_action": [str(e.pk)]}, follow=True)
        self.assertContains(r, "déséquilibrée")
        e.refresh_from_db()
        self.assertEqual(e.status, "DRAFT")

    def _form(self, lines, **over):
        data = {"company": self.company.pk, "fiscal_year": self.fy.pk, "journal": self.ach.pk,
                "entry_date": "2026-03-05", "description": "Saisie admin", "source_module": "MANUAL",
                "lines-TOTAL_FORMS": len(lines), "lines-INITIAL_FORMS": 0, "lines-MIN_NUM_FORMS": 0,
                "lines-MAX_NUM_FORMS": 1000}
        for i, (acc, d, c) in enumerate(lines):
            data.update({f"lines-{i}-account": acc.pk, f"lines-{i}-debit": d, f"lines-{i}-credit": c,
                         f"lines-{i}-label": "", f"lines-{i}-currency_code": "MAD", f"lines-{i}-exchange_rate": "1"})
        data.update(over)
        return self.client.post(reverse("admin:ledger_entry_add"), data)

    def acc(self, code, company=None):
        return Account.objects.get(company=company or self.company, code=code)

    def test_add_entry_sets_created_by_and_saves_lines(self):
        r = self._form([(self.acc("6111"), "50", "0"), (self.acc("4411"), "0", "50")])
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["adminform"].form.errors)
        e = Entry.objects.get(description="Saisie admin")
        self.assertEqual(e.created_by, self.admin)
        self.assertEqual(e.lines.count(), 2)

    def test_line_with_both_sides_is_rejected_in_form(self):
        r = self._form([(self.acc("6111"), "50", "50"), (self.acc("4411"), "0", "50")])
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "débit OU un crédit")
        self.assertFalse(Entry.objects.filter(description="Saisie admin").exists())

    def test_other_company_account_is_rejected_in_form(self):
        other = make_company("000000000000077", "Autre")
        call_command("init_company_ledger", other.ice, verbosity=0)
        r = self._form([(self.acc("6111", other), "50", "0"), (self.acc("4411"), "0", "50")])
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Entry.objects.filter(description="Saisie admin").exists())

    def test_entry_in_other_company_fiscal_year_rejected(self):
        other = make_company("000000000000078", "Autre")
        fy2 = FiscalYear.objects.create(company=other, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        r = self._form([(self.acc("6111"), "50", "0"), (self.acc("4411"), "0", "50")], fiscal_year=fy2.pk)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Entry.objects.filter(description="Saisie admin").exists())

    def test_validated_entry_cannot_be_deleted_from_admin(self):
        e = self.draft()
        from .services import validate_entry
        validate_entry(e)
        r = self.client.post(reverse("admin:ledger_entry_delete", args=[e.pk]), {"post": "yes"})
        self.assertIn(r.status_code, (403, 302))
        self.assertTrue(Entry.objects.filter(pk=e.pk).exists())

    def test_fiscal_year_actions_close_and_lock(self):
        from . import closing
        url = reverse("admin:ledger_fiscalyear_changelist")
        self.client.post(url, {"action": "act_close", "_selected_action": [str(self.fy.pk)]}, follow=True)
        self.fy.refresh_from_db()
        self.assertEqual(self.fy.status, "PROVISIONALLY_CLOSED")
        self.client.post(url, {"action": "act_create_next", "_selected_action": [str(self.fy.pk)]}, follow=True)
        self.client.post(url, {"action": "act_lock", "_selected_action": [str(self.fy.pk)]}, follow=True)
        self.fy.refresh_from_db()
        self.assertEqual(self.fy.status, "LOCKED")
