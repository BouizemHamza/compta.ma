"""Step 9: payroll integration, immutability (Python + PG trigger), dated parameter versioning,
balanced/idempotent accounting posting, bulletin PDF, audit on payslip reads, and 'payroll' permission."""
import uuid
from datetime import date
from decimal import Decimal as D

from django.db import DatabaseError, connection, transaction
from django.test import Client, skipUnlessDBFeature

from core.models import AuditLog, CompanyMembership, Role, User
from core.tests import make_company
from ledger.errors import LedgerError
from ledger.models import Entry, FiscalYear
from ledger.services import entry_totals, validate_entry

from payroll import reports, seed, services as svc
from payroll.models import PayrollParameterSet, PayrollPeriod, Payslip, PayslipLine

from .tests import ApiBase


class PayrollBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.ps = seed.seed_parameter_set(self.company, status=PayrollParameterSet.Status.PLACEHOLDER,
                                          valid_from=date(2026, 1, 1), name="PLACEHOLDER 2026 (test)")
        seed.seed_account_mappings(self.company, status=PayrollParameterSet.Status.PLACEHOLDER)
        self.e1 = svc.save_employee(self.company, {
            "matricule": "EMP01", "first_name": "Amina", "last_name": "Bennani", "cin": "AB123456",
            "cnss_number": "123456789", "hire_date": "2020-01-01", "dependents_count": 2,
            "base_salary": "10000.00", "cimr_rate_employee": "3.00", "cimr_rate_employer": "3.00",
            "bank_name": "Banque Démo", "rib": "000111222333444555666777",
        })
        self.e2 = svc.save_employee(self.company, {
            "matricule": "EMP02", "first_name": "Youssef", "last_name": "El Amrani", "cin": "CD654321",
            "hire_date": "2026-01-01", "dependents_count": 0, "base_salary": "4500.00",
        })
        self.adv = svc.create_advance(self.company, self.e2, {
            "label": "Avance janvier", "grant_date": "2026-01-05",
            "total_amount": "1000.00", "monthly_installment": "500.00",
        })
        self.url = f"{self.base}/payroll"


class PayrollFlowTests(PayrollBase):
    def test_dated_parameter_change_only_affects_later_periods(self):
        jan = svc.get_or_create_period(self.company, 2026, 1)
        svc.calculate_period(self.company, jan, user=self.expert)
        svc.validate_period(self.company, jan, user=self.expert)
        jan_slip = Payslip.objects.get(period=jan, employee=self.e1)
        jan_ir_before = jan_slip.ir_net

        # Close old parameter set on 2026-01-31 and introduce a new rate on 2026-02-01 (e.g. 0% IR everywhere)
        svc.save_parameter_set(self.company, {"valid_to": "2026-01-31"}, instance=self.ps)
        svc.save_parameter_set(self.company, {
            "name": "PLACEHOLDER Feb 2026 (zero IR)", "valid_from": "2026-02-01", "status": "PLACEHOLDER",
            "ir_method": "ANNUAL", "ir_brackets": [{"up_to": None, "rate": "0.00", "deduction": "0.00"}],
            "anciennete_scale": self.ps.anciennete_scale,
        })
        feb = svc.get_or_create_period(self.company, 2026, 2)
        svc.calculate_period(self.company, feb, user=self.expert)
        feb_slip = Payslip.objects.get(period=feb, employee=self.e1)
        self.assertGreater(jan_ir_before, D("0.00"))
        self.assertEqual(feb_slip.ir_net, D("0.00"))
        # January validated payslip completely unchanged
        self.assertEqual(Payslip.objects.get(pk=jan_slip.pk).ir_net, jan_ir_before)

    def test_validate_immutability_advance_decrement_and_balanced_idempotent_posting(self):
        p = svc.get_or_create_period(self.company, 2026, 1)
        slips = svc.calculate_period(self.company, p, user=self.expert)
        self.assertEqual(len(slips), 2)
        s2 = Payslip.objects.get(period=p, employee=self.e2)
        self.assertEqual(s2.advances_deducted, D("500.00"))

        svc.validate_period(self.company, p, user=self.expert)
        self.adv.refresh_from_db()
        self.assertEqual(self.adv.remaining_amount, D("500.00"))

        # Validated payslip & lines immutable in Python
        s2.refresh_from_db()
        with self.assertRaises(LedgerError):
            s2.net_to_pay = D("1.00")
            s2.save()
        with self.assertRaises(LedgerError):
            s2.delete()
        with self.assertRaises(LedgerError):
            Payslip.objects.filter(pk=s2.pk).update(net_to_pay=D("1.00"))
        ln = s2.lines.first()
        with self.assertRaises(LedgerError):
            ln.employee_amount = D("99.00")
            ln.save()
        with self.assertRaises(LedgerError):
            ln.delete()
        with self.assertRaises(LedgerError):
            svc.calculate_period(self.company, p, user=self.expert)

        # Accounting posting: DRAFT, journal PAI, source PAIE, balanced (including CIMR + advances), idempotent
        e1 = svc.post_period(self.company, p, user=self.expert)
        self.assertEqual((e1.status, e1.journal.code, e1.source_module),
                         (Entry.Status.DRAFT, "PAI", Entry.Source.PAIE))
        d, c = entry_totals(e1)
        self.assertEqual(d, c)
        self.assertGreater(d, D("0.00"))
        # Re-posting is idempotent
        e2 = svc.post_period(self.company, p, user=self.expert)
        self.assertEqual(e1.pk, e2.pk)
        # Entry can be validated by user cleanly
        validate_entry(e1, user=self.expert)
        self.assertEqual(Entry.objects.get(pk=e1.pk).status, Entry.Status.VALIDATED)

    def test_bulletin_pdf_reports_stubs_and_read_audit(self):
        p = svc.get_or_create_period(self.company, 2026, 1)
        svc.calculate_period(self.company, p, user=self.expert)
        slip = Payslip.objects.get(period=p, employee=self.e1)
        c = self.as_user(self.expert)

        reads_before = AuditLog.objects.filter(company=self.company, model="Payslip", action="READ").count()
        r_det = c.get(f"{self.url}/payslips/{slip.id}/")
        self.assertEqual(r_det.status_code, 200)
        self.assertEqual(r_det.json()["matricule"], "EMP01")
        self.assertIn("ytd", r_det.json())
        r_pdf = c.get(f"{self.url}/payslips/{slip.id}/pdf/")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b"%PDF"))
        reads_after = AuditLog.objects.filter(company=self.company, model="Payslip", action="READ").count()
        self.assertEqual(reads_after, reads_before + 2)

        # Reports
        for kind, fmt in (("journal", "pdf"), ("recap", "xlsx"), ("virement", "csv"), ("ir", "pdf")):
            rr = c.get(f"{self.url}/periods/{p.id}/reports/{kind}/?format={fmt}")
            self.assertEqual(rr.status_code, 200, (kind, fmt))
            self.assertGreater(len(rr.content), 50)

        # Official stubs raise 501 with explicit message
        r_cnss = self.post(c, f"{self.url}/periods/{p.id}/export/cnss/", {})
        self.assertEqual(r_cnss.status_code, 501)
        self.assertIn("format officiel non fourni", r_cnss.json()["error"])
        r_ir = self.post(c, f"{self.url}/export/simpl-ir/", {"year": 2026})
        self.assertEqual(r_ir.status_code, 501)
        self.assertIn("format officiel non fourni", r_ir.json()["error"])

        # Reverse simulation API
        sim = self.post(c, f"{self.url}/simulate/net-to-gross/", {"target_net": "8000.00", "date": "2026-01-15"})
        self.assertEqual(sim.status_code, 200)
        self.assertTrue(sim.json()["within_tolerance"])


@skipUnlessDBFeature("has_select_for_update")
class PayrollPostgresTriggerTests(PayrollBase):
    """Raw SQL bypassing Python ORM: PostgreSQL trigger 0002 must block UPDATE/DELETE on validated payslips."""

    def _raw(self, sql, params=()):
        with connection.cursor() as cur:
            cur.execute(sql, params)

    def test_pg_trigger_blocks_raw_sql_on_validated_payslip_and_lines(self):
        p = svc.get_or_create_period(self.company, 2026, 1)
        svc.calculate_period(self.company, p, user=self.expert)
        svc.validate_period(self.company, p, user=self.expert)
        slip = Payslip.objects.get(period=p, employee=self.e1)
        ln = slip.lines.first()

        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("UPDATE payroll_payslip SET net_to_pay = 1 WHERE id = %s", [str(slip.id)])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("DELETE FROM payroll_payslip WHERE id = %s", [str(slip.id)])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("UPDATE payroll_payslipline SET employee_amount = 1 WHERE id = %s", [str(ln.id)])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                self._raw("DELETE FROM payroll_payslipline WHERE id = %s", [str(ln.id)])


class PayrollPermissionIsolationTests(PayrollBase):
    def test_payroll_permission_enforced_everywhere_and_explicit_grant_works(self):
        p = svc.get_or_create_period(self.company, 2026, 1)
        svc.calculate_period(self.company, p, user=self.expert)
        slip = Payslip.objects.get(period=p, employee=self.e1)

        # Anonymous -> 401
        self.assertEqual(Client().get(f"{self.url}/employees/").status_code, 401)
        # Outsider -> 404 (no existence leak)
        out = self.as_user(self.outsider)
        self.assertEqual(out.get(f"{self.url}/employees/").status_code, 404)
        self.assertEqual(out.get(f"{self.url}/payslips/{slip.id}/").status_code, 404)

        # Collaborateur WITHOUT 'payroll' gets 403 on EVERY payroll endpoint (even read-only!)
        col = self.as_user(self.collab)
        for path in (
            f"{self.url}/employees/",
            f"{self.url}/parameters/",
            f"{self.url}/mappings/",
            f"{self.url}/periods/",
            f"{self.url}/periods/{p.id}/payslips/",
            f"{self.url}/payslips/{slip.id}/",
            f"{self.url}/payslips/{slip.id}/pdf/",
            f"{self.url}/periods/{p.id}/reports/journal/",
        ):
            with self.subTest(path=path):
                self.assertEqual(col.get(path).status_code, 403)
        self.assertEqual(self.post(col, f"{self.url}/periods/{p.id}/calculate/", {}).status_code, 403)
        self.assertEqual(self.post(col, f"{self.url}/simulate/net-to-gross/", {"target_net": "5000"}).status_code, 403)

        # Explicitly granting 'payroll' in extra_permissions allows access
        mem = CompanyMembership.objects.get(user=self.collab, company=self.company)
        mem.extra_permissions = ["payroll"]
        mem.save()
        self.assertEqual(col.get(f"{self.url}/employees/").status_code, 200)
        self.assertEqual(col.get(f"{self.url}/payslips/{slip.id}/").status_code, 200)

        # Cross-company payslip isolation -> 404
        other = make_company(ice="007777777000011", name="Autre Paie")
        CompanyMembership.objects.create(user=self.expert, company=other, role=Role.EXPERT_COMPTABLE)
        self.assertEqual(self.as_user(self.expert).get(f"/api/companies/{other.id}/payroll/payslips/{slip.id}/").status_code, 404)
