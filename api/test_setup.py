import json

from django.test import Client, TestCase

from core.models import Company, CompanyMembership, Role, User
from ledger.models import Account, FiscalYear, Journal


class FirstRunAdminSetupTests(TestCase):
    def setUp(self):
        self.client = Client()

    def _post(self, url, payload):
        return self.client.post(url, data=json.dumps(payload), content_type="application/json")

    def test_session_reports_needs_setup_when_zero_users(self):
        self.assertEqual(User.objects.count(), 0)
        r = self.client.get("/api/auth/session/")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertFalse(data["authenticated"])
        self.assertTrue(data["needs_setup"])

    def test_setup_creates_company_super_admin_and_locks_out_second_call(self):
        r = self._post(
            "/api/auth/setup/",
            {
                "company_name": "Cabinet Atlas SARL",
                "email": "admin@atlas.ma",
                "password": "StrongPassword!2026",
            },
        )
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertTrue(body["created"])
        self.assertEqual(body["email"], "admin@atlas.ma")
        self.assertEqual(body["company"]["name"], "Cabinet Atlas SARL")

        # Database state: 1 super admin, 1 company, starter ledger + open fiscal year
        user = User.objects.get(email="admin@atlas.ma")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        company = Company.objects.get(name="Cabinet Atlas SARL")
        membership = CompanyMembership.objects.get(user=user, company=company)
        self.assertEqual(membership.role, Role.SUPER_ADMIN)
        self.assertTrue(Account.objects.filter(company=company).exists())
        self.assertTrue(Journal.objects.filter(company=company).exists())
        self.assertTrue(FiscalYear.objects.filter(company=company).exists())

        # Session now reports needs_setup=False
        s = self.client.get("/api/auth/session/").json()
        self.assertFalse(s["needs_setup"])

        # One-time guard: second setup call is rejected with 403
        r2 = self._post(
            "/api/auth/setup/",
            {
                "company_name": "Autre Société",
                "email": "hacker@example.com",
                "password": "AnotherPassword!2026",
            },
        )
        self.assertEqual(r2.status_code, 403)
        self.assertEqual(User.objects.count(), 1)

        # The created admin can log in immediately
        r_login = self._post(
            "/api/auth/login/",
            {"email": "admin@atlas.ma", "password": "StrongPassword!2026"},
        )
        self.assertEqual(r_login.status_code, 200)
        self.assertTrue(r_login.json()["authenticated"])

    def test_setup_validates_fields_and_password_policy(self):
        r_missing = self._post("/api/auth/setup/", {"company_name": "", "email": "a@b.ma", "password": "StrongPassword!2026"})
        self.assertEqual(r_missing.status_code, 400)

        r_email = self._post("/api/auth/setup/", {"company_name": "Test SARL", "email": "not-an-email", "password": "StrongPassword!2026"})
        self.assertEqual(r_email.status_code, 400)

        r_weak = self._post("/api/auth/setup/", {"company_name": "Test SARL", "email": "a@b.ma", "password": "123"})
        self.assertEqual(r_weak.status_code, 400)
        self.assertEqual(User.objects.count(), 0)
