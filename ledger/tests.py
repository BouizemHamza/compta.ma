from datetime import date
from decimal import Decimal as D

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, skipUnlessDBFeature

from core.models import AuditLog, Company, CompanyMembership, Role, User
from core.tests import make_company

from .errors import LedgerError
from .models import Account, Entry, EntryLine, FiscalYear, Journal, TaxCode, ThirdParty
from .services import create_entry, fiscal_year_for, letter_lines, trial_balance, validate_entry

IS_PG = connection.vendor == "postgresql"


class LedgerBase(TestCase):
    def setUp(self):
        self.company = make_company()
        call_command("init_company_ledger", self.company.ice, verbosity=0)
        self.fy = FiscalYear.objects.create(company=self.company, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        self.ach = Journal.objects.get(company=self.company, code="ACH")
        self.bq = Journal.objects.get(company=self.company, code="BQ1")
        self.user = User.objects.create_user("exp@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=self.user, company=self.company, role=Role.EXPERT_COMPTABLE)

    def purchase(self, amount_ht="1000.00", validate=True, d=date(2026, 3, 10), ref=""):
        ht = D(amount_ht)
        tva = (ht * D("0.20")).quantize(D("0.01"))
        return create_entry(
            self.company, self.ach, d, "Facture fournisseur",
            [{"account": "6111", "debit": ht, "tax_code": TaxCode.objects.get(company=self.company, code="DED20")},
             {"account": "34552", "debit": tva},
             {"account": "4411", "credit": ht + tva, "due_date": date(2026, 5, 9)}],
            validate=validate, user=self.user, source_ref=ref, source_module="INEO" if ref else "MANUAL")


class ValidationTests(LedgerBase):
    def test_balanced_entry_validates_and_is_numbered(self):
        e = self.purchase()
        self.assertEqual(e.status, Entry.Status.VALIDATED)
        self.assertEqual(e.number, 1)
        self.assertIsNotNone(e.validated_at)

    def test_unbalanced_entry_rejected(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                         [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "99.99"}])
        with self.assertRaisesMessage(LedgerError, "déséquilibrée"):
            validate_entry(e, user=self.user)
        e.refresh_from_db()
        self.assertEqual(e.status, Entry.Status.DRAFT)

    def test_single_line_rejected(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x", [{"account": "6111", "debit": "100"}])
        with self.assertRaises(LedgerError):
            validate_entry(e, user=self.user)

    def test_numbering_is_gapless_per_journal(self):
        n = [self.purchase(ref=f"r{i}").number for i in range(3)]
        self.assertEqual(n, [1, 2, 3])
        bank = create_entry(self.company, self.bq, date(2026, 3, 11), "x",
                            [{"account": "4411", "debit": "10"}, {"account": "5141", "credit": "10"}],
                            validate=True, user=self.user)
        self.assertEqual(bank.number, 1)  # separate sequence per journal

    def test_failed_validation_does_not_burn_a_number(self):
        bad = create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                           [{"account": "6111", "debit": "5"}, {"account": "4411", "credit": "4"}])
        with self.assertRaises(LedgerError):
            validate_entry(bad, user=self.user)
        self.assertEqual(self.purchase().number, 1)

    def test_closed_or_locked_year_rejected(self):
        e = self.purchase(validate=False)
        self.fy.status = FiscalYear.Status.LOCKED
        self.fy.save()
        with self.assertRaisesMessage(LedgerError, "pas ouvert"):
            validate_entry(e, user=self.user)

    def test_no_fiscal_year_for_date(self):
        with self.assertRaises(LedgerError):
            fiscal_year_for(self.company, date(2030, 1, 1))

    def test_fiscal_years_cannot_overlap(self):
        from django.core.exceptions import ValidationError
        fy2 = FiscalYear(company=self.company, start_date=date(2026, 6, 1), end_date=date(2027, 5, 31))
        with self.assertRaises(ValidationError):
            fy2.full_clean()

    def test_non_calendar_first_year_allowed(self):
        c2 = make_company("000000000000009", "Neuve")
        fy = FiscalYear(company=c2, start_date=date(2026, 4, 15), end_date=date(2027, 12, 31))
        fy.full_clean()

    def test_role_without_validate_right_cannot_validate(self):
        col = User.objects.create_user("col@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=col, company=self.company, role=Role.COLLABORATEUR)
        e = self.purchase(validate=False)
        with self.assertRaisesMessage(LedgerError, "Droit de validation"):
            validate_entry(e, user=col)

    def test_idempotent_by_source_ref(self):
        a = self.purchase(ref="OCR-42")
        b = self.purchase(ref="OCR-42")
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(Entry.objects.filter(company=self.company).count(), 1)


class ImmutabilityTests(LedgerBase):
    def test_validated_entry_and_lines_cannot_change(self):
        e = self.purchase()
        e.description = "tampered"
        with self.assertRaises(LedgerError):
            e.save()
        with self.assertRaises(LedgerError):
            e.delete()
        line = e.lines.first()
        line.debit = D("1")
        with self.assertRaises(LedgerError):
            line.save()
        with self.assertRaises(LedgerError):
            line.delete()
        with self.assertRaises(LedgerError):
            EntryLine(entry=e, account=line.account, debit=D("1")).save()
        with self.assertRaises(LedgerError):
            Entry.objects.filter(pk=e.pk).delete()
        with self.assertRaises(LedgerError):
            Entry.objects.filter(pk=e.pk).update(description="x")
        with self.assertRaises(LedgerError):
            EntryLine.objects.filter(entry=e).update(debit=0)

    def test_draft_can_be_edited_and_deleted(self):
        e = self.purchase(validate=False)
        e.description = "edited"
        e.save()
        e.delete()
        self.assertFalse(Entry.objects.filter(pk=e.pk).exists())


class LineRuleTests(LedgerBase):
    def test_line_cannot_have_both_sides_or_zero(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x", [])
        acc = Account.objects.get(company=self.company, code="6111")
        for d, c in (("5", "5"), ("0", "0")):
            with self.assertRaises(IntegrityError), transaction.atomic():
                EntryLine.objects.create(entry=e, account=acc, debit=D(d), credit=D(c))

    def test_cannot_use_other_company_account(self):
        other = make_company("000000000000007", "Autre")
        call_command("init_company_ledger", other.ice, verbosity=0)
        foreign = Account.objects.get(company=other, code="6111")
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x", [])
        with self.assertRaises(LedgerError):
            EntryLine.objects.create(entry=e, account=foreign, debit=D("5"))

    def test_account_class_derived_from_code(self):
        self.assertEqual(Account.objects.get(company=self.company, code="6111").account_class, 6)
        self.assertEqual(Account.objects.get(company=self.company, code="3421").account_class, 3)

    def test_third_party_account_must_belong_to_company(self):
        other = make_company("000000000000008", "Autre")
        call_command("init_company_ledger", other.ice, verbosity=0)
        tp = ThirdParty(company=self.company, kind="FOURNISSEUR", name="F", ice="123456789012345",
                        account=Account.objects.get(company=other, code="4411"))
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            tp.full_clean()


class LetteringAndReportTests(LedgerBase):
    def test_lettering_invoice_with_payment(self):
        inv = self.purchase()
        pay = create_entry(self.company, self.bq, date(2026, 4, 1), "Règlement",
                           [{"account": "4411", "debit": "1200.00"}, {"account": "5141", "credit": "1200.00"}],
                           validate=True, user=self.user)
        l1 = inv.lines.get(account__code="4411")
        l2 = pay.lines.get(account__code="4411")
        group = letter_lines([l1, l2], user=self.user)
        self.assertEqual(group.code, "AA")
        l1.refresh_from_db()
        self.assertEqual(l1.lettering_id, group.id)

    def test_unbalanced_lettering_rejected(self):
        inv = self.purchase()
        pay = create_entry(self.company, self.bq, date(2026, 4, 1), "Partiel",
                           [{"account": "4411", "debit": "500.00"}, {"account": "5141", "credit": "500.00"}],
                           validate=True, user=self.user)
        with self.assertRaisesMessage(LedgerError, "non soldé"):
            letter_lines([inv.lines.get(account__code="4411"), pay.lines.get(account__code="4411")])

    def test_draft_lines_not_lettrable_and_no_double_lettering(self):
        inv = self.purchase()
        pay = create_entry(self.company, self.bq, date(2026, 4, 1), "x",
                           [{"account": "4411", "debit": "1200.00"}, {"account": "5141", "credit": "1200.00"}],
                           validate=True, user=self.user)
        pair = [inv.lines.get(account__code="4411"), pay.lines.get(account__code="4411")]
        letter_lines(pair)
        with self.assertRaisesMessage(LedgerError, "déjà lettrée"):
            letter_lines([EntryLine.objects.get(pk=p.pk) for p in pair])

    def test_trial_balance_only_validated_and_balanced(self):
        self.purchase()
        self.purchase(validate=False)  # draft must not appear
        tb = trial_balance(self.company, self.fy)
        self.assertEqual(sum(r["debit"] for r in tb), sum(r["credit"] for r in tb))
        self.assertEqual(sum(r["debit"] for r in tb), D("1200.00"))  # 1000 + 200 TVA, draft excluded
        by = {r["code"]: r for r in tb}
        self.assertEqual(by["6111"]["debit"], D("1000.00"))
        self.assertEqual(by["4411"]["credit"], D("1200.00"))


class AuditTests(LedgerBase):
    def test_changes_are_audited(self):
        e = self.purchase()
        actions = set(AuditLog.objects.filter(model="Entry", object_id=str(e.pk)).values_list("action", flat=True))
        self.assertEqual(actions, {"CREATE", "VALIDATE"})
        acc = Account.objects.get(company=self.company, code="6111")
        acc.label = "Renamed"
        acc.save()
        row = AuditLog.objects.filter(model="Account", object_id=str(acc.pk), action="UPDATE").latest("id")
        self.assertEqual(row.after["label"], "Renamed")
        self.assertNotEqual(row.before["label"], "Renamed")


class SeedTests(LedgerBase):
    def test_seed_is_idempotent(self):
        call_command("init_company_ledger", self.company.ice, verbosity=0)
        self.assertEqual(Journal.objects.filter(company=self.company).count(), 7)
        self.assertEqual(TaxCode.objects.filter(company=self.company, code="TVA20").count(), 1)


@skipUnlessDBFeature("has_select_for_update")
class PostgresTriggerTests(LedgerBase):
    """Bypass the Python layer with raw SQL: the database itself must refuse."""

    def _raw(self, sql, params=()):
        with connection.cursor() as cur:
            cur.execute(sql, params)

    def test_raw_update_of_validated_entry_refused(self):
        e = self.purchase()
        with self.assertRaisesMessage(Exception, "immutable"), transaction.atomic():
            self._raw("UPDATE ledger_entry SET description = 'x' WHERE id = %s", [e.pk])

    def test_raw_delete_of_validated_entry_refused(self):
        e = self.purchase()
        with self.assertRaisesMessage(Exception, "immutable"), transaction.atomic():
            self._raw("DELETE FROM ledger_entry WHERE id = %s", [e.pk])

    def test_raw_change_of_validated_line_amount_refused(self):
        e = self.purchase()
        with self.assertRaisesMessage(Exception, "immutable"), transaction.atomic():
            self._raw("UPDATE ledger_entryline SET debit = debit + 1 WHERE entry_id = %s AND debit > 0", [e.pk])

    def test_raw_insert_line_into_validated_entry_refused(self):
        e = self.purchase()
        line = e.lines.first()
        with self.assertRaisesMessage(Exception, "immutable"), transaction.atomic():
            self._raw(
                "INSERT INTO ledger_entryline (id, entry_id, company_id, account_id, debit, credit, label, "
                "currency_code, exchange_rate) VALUES (gen_random_uuid(), %s, %s, %s, 5, 0, '', 'MAD', 1)",
                [e.pk, self.company.pk, line.account_id])

    def test_lettering_columns_may_change_on_validated_line(self):
        inv = self.purchase()
        pay = create_entry(self.company, self.bq, date(2026, 4, 1), "x",
                           [{"account": "4411", "debit": "1200.00"}, {"account": "5141", "credit": "1200.00"}],
                           validate=True, user=self.user)
        letter_lines([inv.lines.get(account__code="4411"), pay.lines.get(account__code="4411")])

    def test_raw_validation_of_unbalanced_entry_refused_at_commit(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                         [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "90"}])
        with self.assertRaisesMessage(Exception, "cannot be validated"), transaction.atomic():
            self._raw("UPDATE ledger_entry SET status='VALIDATED', number=1, validated_at=now() WHERE id=%s", [e.pk])
            self._raw("SET CONSTRAINTS ALL IMMEDIATE")

    def test_raw_validation_of_balanced_entry_allowed(self):
        e = create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                         [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "100"}])
        with transaction.atomic():
            self._raw("UPDATE ledger_entry SET status='VALIDATED', number=1, validated_at=now() WHERE id=%s", [e.pk])
            self._raw("SET CONSTRAINTS ALL IMMEDIATE")

    def test_raw_audit_log_update_and_delete_refused(self):
        self.purchase()
        with self.assertRaisesMessage(Exception, "append-only"), transaction.atomic():
            self._raw("UPDATE core_auditlog SET action = 'X'")
        with self.assertRaisesMessage(Exception, "append-only"), transaction.atomic():
            self._raw("DELETE FROM core_auditlog")
