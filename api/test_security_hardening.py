"""Hardening item (3) tests: login rate limiting, password complexity policy,
server-side session idle timeout, RFC 6238 TOTP 2FA + anti-replay, and audit logging."""
import json
import time

from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from core import security as sec
from core.models import AuditLog, CompanyMembership, Role, User
from core.tests import make_company

PW = "StrongPass!2026"
NEW_PW = "AnotherStrong!2026"


class SecurityHardeningTests(TestCase):
    def setUp(self):
        cache.clear()
        self.company = make_company("001234567000301", "Sec SARL")
        self.user = User.objects.create_user("sec@demo.ma", PW, full_name="Sec User")
        CompanyMembership.objects.create(user=self.user, company=self.company, role=Role.EXPERT_COMPTABLE)

    def tearDown(self):
        cache.clear()

    def _post(self, client, url, payload):
        return client.post(url, data=json.dumps(payload), content_type="application/json")

    def test_rfc6238_totp_golden_vector_and_replay_guard(self):
        # Official RFC 6238 SHA-1 test vector: key = "12345678901234567890" (Base32: GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ)
        # At t=59 (step 1), 8-digit TOTP = 94287082 -> 6-digit TOTP = 287082
        rfc_secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(sec.totp_code(rfc_secret, for_time=59), "287082")
        self.assertTrue(sec.verify_totp(rfc_secret, "287082", for_time=59, replay_key="rfc-test"))
        # Same code replayed within same step is rejected!
        self.assertFalse(sec.verify_totp(rfc_secret, "287082", for_time=59, replay_key="rfc-test"))

    @override_settings(LOGIN_RATE_LIMIT_MAX_ATTEMPTS=3, LOGIN_RATE_LIMIT_WINDOW_SECONDS=300)
    def test_login_rate_limiting_returns_429_with_retry_after(self):
        c = Client()
        for _ in range(3):
            r = self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": "WrongPassword1"})
            self.assertEqual(r.status_code, 401)
        # 4th attempt is throttled (429) even with the CORRECT password!
        r4 = self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": PW})
        self.assertEqual(r4.status_code, 429)
        self.assertIn("Retry-After", r4)
        self.assertGreater(int(r4["Retry-After"]), 0)

    def test_password_policy_and_change_password(self):
        c = Client()
        self.assertEqual(self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": PW}).status_code, 200)
        # Weak passwords rejected (short, missing uppercase, missing digit, numeric-only)
        for bad in ("Short1A", "alllowercase123", "NoDigitsHere!!", "123456789012"):
            r = self._post(c, "/api/auth/change-password/", {"current_password": PW, "new_password": bad})
            self.assertEqual(r.status_code, 400, f"Should reject weak password {bad!r}")
        # Wrong current password rejected
        r_wrong = self._post(c, "/api/auth/change-password/", {"current_password": "BadCurrent1!", "new_password": NEW_PW})
        self.assertEqual(r_wrong.status_code, 400)
        # Strong password accepted and keeps session active
        r_ok = self._post(c, "/api/auth/change-password/", {"current_password": PW, "new_password": NEW_PW})
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(c.get("/api/companies/").status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action="CHANGE_PASSWORD", object_id=str(self.user.id)).exists())

    @override_settings(SESSION_IDLE_TIMEOUT_SECONDS=60)
    def test_session_idle_timeout_logs_out_stale_session(self):
        c = Client()
        self.assertEqual(self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": PW}).status_code, 200)
        self.assertEqual(c.get("/api/companies/").status_code, 200)
        # Backdate _last_activity beyond 60s timeout
        sess = c.session
        sess["_last_activity"] = int(time.time()) - 120
        sess.save()
        # Protected endpoint immediately returns 401 and logs SESSION_TIMEOUT
        self.assertEqual(c.get("/api/companies/").status_code, 401)
        self.assertFalse(c.get("/api/auth/session/").json()["authenticated"])
        self.assertTrue(AuditLog.objects.filter(action="SESSION_TIMEOUT", object_id=str(self.user.id)).exists())

    def test_totp_2fa_enrollment_two_step_login_and_disable(self):
        c = Client()
        self.assertEqual(self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": PW}).status_code, 200)

        # 1. Start setup
        setup = self._post(c, "/api/auth/2fa/setup/", {}).json()
        secret = setup["secret"]
        self.assertIn("otpauth://totp/", setup["otpauth_uri"])

        # 2. Bad confirmation code fails
        self.assertEqual(self._post(c, "/api/auth/2fa/confirm/", {"code": "000000"}).status_code, 400)
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)

        # 3. Valid confirmation code activates 2FA
        code = sec.totp_code(secret)
        self.assertEqual(self._post(c, "/api/auth/2fa/confirm/", {"code": code}).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)

        # 4. Logout -> new login stops at requires_2fa=True (NOT authenticated yet!)
        self._post(c, "/api/auth/logout/", {})
        r1 = self._post(c, "/api/auth/login/", {"email": "sec@demo.ma", "password": PW})
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.json()["requires_2fa"])
        self.assertFalse(r1.json()["authenticated"])
        self.assertEqual(c.get("/api/companies/").status_code, 401)

        # 5. Bad 2FA code fails; valid code completes login
        self.assertEqual(self._post(c, "/api/auth/login/verify-2fa/", {"code": "999999"}).status_code, 401)
        r2 = self._post(c, "/api/auth/login/verify-2fa/", {"code": sec.totp_code(secret)})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["authenticated"])
        self.assertEqual(c.get("/api/companies/").status_code, 200)

        # 6. Disable requires both valid password and fresh TOTP code (clear replay cache to simulate next step)
        cache.delete(f"totp_used:user:{self.user.id}")
        self.assertEqual(self._post(c, "/api/auth/2fa/disable/", {"password": "Wrong1!", "code": sec.totp_code(secret)}).status_code, 400)
        self.assertEqual(self._post(c, "/api/auth/2fa/disable/", {"password": PW, "code": sec.totp_code(secret)}).status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)

        actions = set(AuditLog.objects.filter(object_id=str(self.user.id)).values_list("action", flat=True))
        self.assertTrue({"ENABLE_2FA", "LOGIN_2FA", "DISABLE_2FA"}.issubset(actions))
