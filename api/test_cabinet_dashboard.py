"""Hardening item (2) tests: cabinet dashboard across all client companies
(pending INEO docs, draft entries, monthly/quarterly TVA deadlines, payroll status + RBAC & tenant isolation)."""
from datetime import date
from decimal import Decimal as D

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
import tempfile

from core.cabinet_dashboard import current_tva_deadline
from core.models import Cabinet, CabinetMembership, Company, CompanyMembership, Role, User
from core.tests import make_company
from ineo import services as ineo_svc
from ineo.models import Document
from ledger.models import FiscalYear, Journal
from ledger.services import create_entry
from payroll.models import Employee, PayrollPeriod
from tva.models import TvaDeclaration

PW = "StrongPass!2026"
MIN_PDF = (
    b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
    b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
    b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>endobj\n"
    b"trailer<< /Root 1 0 R >>\n%%EOF\n"
)


class CabinetDashboardTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cab = Cabinet.objects.create(name="Fidu Atlas", contact_email="atlas@fidu.ma")
        self.other_cab = Cabinet.objects.create(name="Autre Fidu", contact_email="other@fidu.ma")

        self.c1 = make_company("001234567000201", "Alpha SARL", cabinet=self.cab)
        self.c1.tva_periodicity = Company.TvaPeriodicity.MENSUEL
        self.c1.save()
        self.c2 = make_company("001234567000202", "Beta SA", cabinet=self.cab)
        self.c2.tva_periodicity = Company.TvaPeriodicity.TRIMESTRIEL
        self.c2.save()
        self.other = make_company("001234567000203", "Secret SARL", cabinet=self.other_cab)

        for co in (self.c1, self.c2, self.other):
            call_command("init_company_ledger", co.ice, verbosity=0)
            FiscalYear.objects.get_or_create(company=co, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))

        self.expert = User.objects.create_user("exp@atlas.ma", PW)
        CabinetMembership.objects.create(user=self.expert, cabinet=self.cab, role=Role.EXPERT_COMPTABLE)

        self.collab = User.objects.create_user("col@atlas.ma", PW)
        CabinetMembership.objects.create(user=self.collab, cabinet=self.cab, role=Role.COLLABORATEUR)

        self.portal = User.objects.create_user("portail@alpha.ma", PW)
        CompanyMembership.objects.create(user=self.portal, company=self.c1, role=Role.CLIENT_USER)

        # Populate Alpha SARL: 2 pending docs (1 RECEIVED, 1 IN_TREATMENT) + 1 REJECTED, 1 draft + 1 validated entry,
        # TVA for 03/2026 NOT_STARTED, 1 active employee + CALCULATED period for 04/2026
        with override_settings(MEDIA_ROOT=self.tmp.name):
            ineo_svc.upload_document(self.c1, filename="a.pdf", data=MIN_PDF + b"%1", user=self.portal)
            d2 = ineo_svc.upload_document(self.c1, filename="b.pdf", data=MIN_PDF + b"%2", user=self.portal)
            d2.status = Document.Status.IN_TREATMENT
            d2.save(update_fields=["status"])
            d3 = ineo_svc.upload_document(self.c1, filename="c.pdf", data=MIN_PDF + b"%3", user=self.portal)
            ineo_svc.reject_document(d3, "Doublon papier")

        j_od = Journal.objects.get(company=self.c1, code="OD")
        create_entry(self.c1, j_od, date(2026, 4, 5), "Draft 1",
                     [{"account": "6111", "debit": D("100.00")}, {"account": "4411", "credit": D("100.00")}],
                     validate=False, user=self.expert)
        create_entry(self.c1, j_od, date(2026, 4, 6), "Val 1",
                     [{"account": "6111", "debit": D("200.00")}, {"account": "4411", "credit": D("200.00")}],
                     validate=True, user=self.expert)

        Employee.objects.create(
            company=self.c1, matricule="E01", first_name="Amina", last_name="Test",
            cin="AB12345", hire_date=date(2025, 1, 1), base_salary=D("8000.00"),
        )
        PayrollPeriod.objects.create(
            company=self.c1, year=2026, month=4, start_date=date(2026, 4, 1), end_date=date(2026, 4, 30),
            status=PayrollPeriod.Status.CALCULATED,
        )

        # Populate Beta SA: quarterly TVA T1 2026 already FILED, no employees, no drafts
        TvaDeclaration.objects.create(
            company=self.c2, period_start=date(2026, 1, 1), period_end=date(2026, 3, 31),
            regime=Company.TvaRegime.ENCAISSEMENT, status=TvaDeclaration.Status.FILED,
        )

    def _client(self, user):
        c = Client()
        c.force_login(user)
        return c

    def test_tva_deadline_arithmetic(self):
        # Monthly on 2026-04-15 -> period 03/2026, due 2026-04-20, 5 days left
        m = current_tva_deadline(Company.TvaPeriodicity.MENSUEL, date(2026, 4, 15))
        self.assertEqual((m["period_label"], m["due_date"], m["days_remaining"]), ("03/2026", date(2026, 4, 20), 5))
        # January boundary -> previous December, due Jan 20
        m_jan = current_tva_deadline(Company.TvaPeriodicity.MENSUEL, date(2026, 1, 25))
        self.assertEqual((m_jan["period_label"], m_jan["due_date"], m_jan["days_remaining"]), ("12/2025", date(2026, 1, 20), -5))
        # Quarterly in April -> T1 2026, due 2026-04-20
        q = current_tva_deadline(Company.TvaPeriodicity.TRIMESTRIEL, date(2026, 4, 15))
        self.assertEqual((q["period_label"], q["period_start"], q["due_date"]), ("T1 2026", date(2026, 1, 1), date(2026, 4, 20)))

    def test_cabinet_dashboard_aggregation_and_isolation(self):
        # Unauthenticated -> 401; CLIENT_USER (upload only) -> 403
        self.assertEqual(Client().get("/api/cabinet/dashboard/").status_code, 401)
        self.assertEqual(self._client(self.portal).get("/api/cabinet/dashboard/").status_code, 403)

        # Expert sees Alpha and Beta ONLY (never Secret SARL from Autre Fidu)
        res = self._client(self.expert).get("/api/cabinet/dashboard/?as_of=2026-04-22")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        by_ice = {r["ice"]: r for r in data["companies"]}
        self.assertEqual(set(by_ice.keys()), {"001234567000201", "001234567000202"})

        alpha = by_ice["001234567000201"]
        self.assertEqual(alpha["pending_docs"], {"received": 1, "in_treatment": 1, "total": 2})
        self.assertEqual(alpha["drafts"], 1)
        self.assertEqual((alpha["tva"]["period_label"], alpha["tva"]["status"], alpha["tva"]["urgency"]),
                         ("03/2026", "NOT_STARTED", "OVERDUE"))
        self.assertEqual((alpha["payroll"]["restricted"], alpha["payroll"]["active_employees"], alpha["payroll"]["status"]),
                         (False, 1, "CALCULATED"))
        self.assertTrue(alpha["needs_attention"])

        beta = by_ice["001234567000202"]
        self.assertEqual((beta["pending_docs"]["total"], beta["drafts"]), (0, 0))
        self.assertEqual((beta["tva"]["period_label"], beta["tva"]["status"], beta["tva"]["urgency"]),
                         ("T1 2026", "FILED", "OK"))
        self.assertEqual(beta["payroll"]["status"], "NO_EMPLOYEES")
        self.assertFalse(beta["needs_attention"])

        self.assertEqual(data["summary"], {
            "companies_count": 2,
            "total_pending_docs": 2,
            "total_drafts": 1,
            "tva_overdue": 1,
            "tva_due_soon": 0,
            "tva_pending": 1,
            "payroll_pending": 1,
        })

    def test_collaborateur_without_payroll_permission_sees_restricted_payroll(self):
        res = self._client(self.collab).get("/api/cabinet/dashboard/?as_of=2026-04-15")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        alpha = next(r for r in data["companies"] if r["ice"] == "001234567000201")
        self.assertTrue(alpha["payroll"]["restricted"])
        self.assertIsNone(alpha["payroll"]["active_employees"])
        self.assertEqual(alpha["payroll"]["status"], "RESTRICTED")
        self.assertEqual(data["summary"]["payroll_pending"], 0)
