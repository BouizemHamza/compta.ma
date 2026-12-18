"""Tests for the `licensing` app (Part A + Part C).

Covers:
- Ed25519 keypair generation (`generate_licensing_keypair`)
- Issuing a signed license via management command (`issue_license`) and admin endpoint
- Public-key signature verification, expiration detection, and 1-byte tampering detection
- Public rate-limited renewal (`POST /api/licensing/renew/`): happy path, suspended/cancelled
  error message, hard cutoff, wrong secret, and rate-limit 429
- Public diagnostic status endpoint (`GET /api/licensing/status/<license_id>/`)
- Cloud-mode middleware (`CloudLicenseMiddleware`, HTTP 402 when invalid in DEPLOY_MODE=cloud)
"""
import copy
import io
import json
import os
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from core.models import CompanyMembership, Role, User
from core.tests import make_company
from licensing import crypto
from licensing.models import DEFAULT_VALIDITY_DAYS, License


class LicensingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="compta_lic_test_"))
        self.priv_path = self.tmp / "private.pem"
        _, self.pub_b64 = crypto.generate_keypair_files(self.priv_path)
        self.company = make_company(name="Atelier Démo SARL", ice="000111222333444")
        self.admin = User.objects.create_superuser(email="root@compta.ma", password="AdminPassword!2026")
        self.normal = User.objects.create_user(email="user@compta.ma", password="UserPassword!2026")
        CompanyMembership.objects.create(user=self.normal, company=self.company, role=Role.EXPERT_COMPTABLE)

    def tearDown(self):
        for p in self.tmp.glob("*"):
            p.unlink(missing_ok=True)
        self.tmp.rmdir()

    def test_generate_licensing_keypair_command_and_no_overwrite_guard(self):
        out_key = self.tmp / "cmd_private.pem"
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(out_key)}):
            call_command("generate_licensing_keypair", stdout=buf)
        self.assertTrue(out_key.is_file())
        self.assertIn("LICENSING_PUBLIC_KEY_B64=", buf.getvalue())

        # Refuses to overwrite without --force
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(out_key)}):
            with self.assertRaises(CommandError):
                call_command("generate_licensing_keypair", stdout=io.StringIO())
            call_command("generate_licensing_keypair", "--force", stdout=io.StringIO())

    def test_issue_license_command_verify_and_tamper_detection(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            call_command(
                "issue_license",
                "--company", self.company.ice,
                "--plan", "placeholder_pro",
                "--modules", "core,tva,payroll",
                "--max-users", "10",
                "--days", "35",
                stdout=buf,
            )

        token = json.loads(buf.getvalue())
        self.assertEqual(token["payload"]["company_name"], "Atelier Démo SARL")
        self.assertEqual(token["payload"]["plan"], "placeholder_pro")
        self.assertEqual(token["payload"]["modules"], ["core", "tva", "payroll"])
        self.assertEqual(token["payload"]["max_users"], 10)
        self.assertTrue(License.objects.filter(license_id=token["payload"]["license_id"]).exists())

        # Valid verification with matching public key
        res = crypto.verify_license_token(token, public_key_b64=self.pub_b64)
        self.assertEqual(res["status"], "valid")
        self.assertGreaterEqual(res["days_remaining"], 34)

        # Mutate 1 byte of the payload -> signature verification MUST fail
        tampered = copy.deepcopy(token)
        tampered["payload"]["plan"] = "placeholder_pr0"  # 1 character changed
        bad = crypto.verify_license_token(tampered, public_key_b64=self.pub_b64)
        self.assertEqual(bad["status"], "invalid_signature")

        # Expired check (40 days in the future)
        future = timezone.now() + timedelta(days=40)
        exp = crypto.verify_license_token(token, public_key_b64=self.pub_b64, now=future)
        self.assertEqual(exp["status"], "expired")

    def test_issue_license_lookup_by_exact_company_name(self):
        """Regression test: --company accepts exact company name (non-ICE, non-UUID) without ValidationError."""
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            call_command(
                "issue_license",
                "--company", self.company.name,
                "--plan", "placeholder_pro",
                "--modules", "core,tva,statements,payroll,ineo",
                "--max-users", "10",
                "--days", "35",
                stdout=buf,
            )

        token = json.loads(buf.getvalue())
        self.assertEqual(token["payload"]["company_name"], self.company.name)
        res = crypto.verify_license_token(token, public_key_b64=self.pub_b64)
        self.assertEqual(res["status"], "valid")

    def test_admin_issue_endpoint_permissions(self):
        c = Client()
        # Anonymous -> 403
        r0 = c.post("/api/licensing/issue/", data=json.dumps({"company_id": str(self.company.id)}), content_type="application/json")
        self.assertEqual(r0.status_code, 403)

        # Non-superuser -> 403
        c.force_login(self.normal)
        r1 = c.post("/api/licensing/issue/", data=json.dumps({"company_id": str(self.company.id)}), content_type="application/json")
        self.assertEqual(r1.status_code, 403)

        # Superuser -> 201 + valid signed token
        c.force_login(self.admin)
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            r2 = c.post(
                "/api/licensing/issue/",
                data=json.dumps({"company_id": str(self.company.id), "plan": "placeholder_enterprise", "max_users": 25}),
                content_type="application/json",
            )
        self.assertEqual(r2.status_code, 201)
        body = r2.json()
        res = crypto.verify_license_token(body["token"], public_key_b64=self.pub_b64)
        self.assertEqual(res["status"], "valid")
        self.assertEqual(res["payload"]["plan"], "placeholder_enterprise")

    def test_renew_happy_path_and_suspended_failure(self):
        now = timezone.now()
        lic = License.objects.create(
            company=self.company,
            plan="placeholder_pro",
            modules=["core", "tva"],
            max_users=5,
            issued_at=now - timedelta(days=30),
            valid_until=now + timedelta(days=5),
            status=License.Status.ACTIVE,
        )
        c = Client()

        # Public status check
        st = c.get(f"/api/licensing/status/{lic.license_id}/")
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json(), {"license_id": str(lic.license_id), "status": "active"})
        self.assertEqual(c.get(f"/api/licensing/status/{uuid.uuid4()}/").status_code, 404)

        # Renewal happy path
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            r = c.post(
                "/api/licensing/renew/",
                data=json.dumps({"license_id": str(lic.license_id), "renewal_secret": lic.renewal_secret}),
                content_type="application/json",
            )
        self.assertEqual(r.status_code, 200)
        fresh = r.json()
        ver = crypto.verify_license_token(fresh, public_key_b64=self.pub_b64)
        self.assertEqual(ver["status"], "valid")
        self.assertGreaterEqual(ver["days_remaining"], DEFAULT_VALIDITY_DAYS - 1)

        # Wrong secret -> 403
        r_bad = c.post(
            "/api/licensing/renew/",
            data=json.dumps({"license_id": str(lic.license_id), "renewal_secret": "wrong-secret"}),
            content_type="application/json",
        )
        self.assertEqual(r_bad.status_code, 403)

        # Suspended license -> explicit French message
        lic.status = License.Status.SUSPENDED
        lic.save(update_fields=["status"])
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            r_susp = c.post(
                "/api/licensing/renew/",
                data=json.dumps({"license_id": str(lic.license_id), "renewal_secret": lic.renewal_secret}),
                content_type="application/json",
            )
        self.assertEqual(r_susp.status_code, 403)
        self.assertEqual(r_susp.json()["error"], "Abonnement suspendu — contactez-nous")

        # Hard cutoff exceeded -> 403
        lic.status = License.Status.ACTIVE
        lic.valid_until = now - timedelta(days=crypto.RENEWAL_HARD_CUTOFF_DAYS + 5)
        lic.save(update_fields=["status", "valid_until"])
        with mock.patch.dict(os.environ, {"LICENSING_PRIVATE_KEY_PATH": str(self.priv_path)}):
            r_old = c.post(
                "/api/licensing/renew/",
                data=json.dumps({"license_id": str(lic.license_id), "renewal_secret": lic.renewal_secret}),
                content_type="application/json",
            )
        self.assertEqual(r_old.status_code, 403)

    @override_settings(LICENSING_RENEW_RL_LICENSE=2, LICENSING_RENEW_RL_IP=5)
    def test_renew_rate_limit(self):
        lic = License.objects.create(company=self.company, plan="placeholder_pro", modules=["core"])
        c = Client()
        payload = json.dumps({"license_id": str(lic.license_id), "renewal_secret": "bad"})
        self.assertEqual(c.post("/api/licensing/renew/", data=payload, content_type="application/json").status_code, 403)
        self.assertEqual(c.post("/api/licensing/renew/", data=payload, content_type="application/json").status_code, 403)
        r3 = c.post("/api/licensing/renew/", data=payload, content_type="application/json")
        self.assertEqual(r3.status_code, 429)

    def test_cloud_middleware_enforces_only_in_cloud_mode(self):
        c = Client()
        c.force_login(self.normal)
        url = f"/api/companies/{self.company.id}/fiscal-years/"

        # In onprem mode (default), missing license does NOT block
        with override_settings(DEPLOY_MODE="onprem"):
            self.assertEqual(c.get(url).status_code, 200)

        # In cloud mode: missing -> 402; health & auth remain open
        with override_settings(DEPLOY_MODE="cloud"):
            self.assertEqual(c.get("/health/").status_code, 200)
            self.assertEqual(c.get("/api/auth/session/").status_code, 200)
            r_missing = c.get(url)
            self.assertEqual(r_missing.status_code, 402)
            self.assertEqual(r_missing.json()["code"], "license_missing")

            # Expired license -> 402
            lic = License.objects.create(
                company=self.company,
                plan="placeholder_pro",
                modules=["core"],
                valid_until=timezone.now() - timedelta(days=1),
                status=License.Status.ACTIVE,
            )
            self.assertEqual(c.get(url).status_code, 402)

            # Suspended license -> 402
            lic.valid_until = timezone.now() + timedelta(days=30)
            lic.status = License.Status.SUSPENDED
            lic.save(update_fields=["valid_until", "status"])
            self.assertEqual(c.get(url).status_code, 402)

            # Active + valid -> 200
            lic.status = License.Status.ACTIVE
            lic.save(update_fields=["status"])
            self.assertEqual(c.get(url).status_code, 200)
