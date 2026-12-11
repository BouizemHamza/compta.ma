"""Hardening item (1) tests: users & roles administration (manage_users), invite lifecycle,
cabinet/company role scoping, anti-escalation, self-lockout guard, instant session lockout on deactivate, and audit."""
import json
from datetime import timedelta

from django.core import mail
from django.test import Client, TestCase
from django.utils import timezone

from core.models import AuditLog, Cabinet, CabinetMembership, CompanyMembership, Role, User, UserInvitation, permissions_for
from core.tests import make_company

PW = "StrongPass!2026"


class UserAdminApiTests(TestCase):
    def setUp(self):
        self.cab = Cabinet.objects.create(name="Cabinet A", contact_email="a@cab.ma")
        self.company = make_company("001234567000101", "Société A", cabinet=self.cab)
        self.company2 = make_company("001234567000102", "Société A2", cabinet=self.cab)
        self.other_cab = Cabinet.objects.create(name="Cabinet B", contact_email="b@cab.ma")
        self.other_company = make_company("001234567000103", "Société B", cabinet=self.other_cab)

        self.admin = User.objects.create_user("admin@a.ma", PW, full_name="Admin Cab A")
        CabinetMembership.objects.create(user=self.admin, cabinet=self.cab, role=Role.SUPER_ADMIN)

        self.expert = User.objects.create_user("expert@a.ma", PW)
        CabinetMembership.objects.create(user=self.expert, cabinet=self.cab, role=Role.EXPERT_COMPTABLE)

        self.collab = User.objects.create_user("collab@a.ma", PW)
        CabinetMembership.objects.create(user=self.collab, cabinet=self.cab, role=Role.COLLABORATEUR)

        self.portal = User.objects.create_user("portail@a.ma", PW)
        CompanyMembership.objects.create(user=self.portal, company=self.company, role=Role.CLIENT_USER)

        self.outsider = User.objects.create_user("admin@b.ma", PW)
        CabinetMembership.objects.create(user=self.outsider, cabinet=self.other_cab, role=Role.SUPER_ADMIN)

        self.superu = User.objects.create_superuser("root@sys.ma", PW)

    def _client(self, user):
        c = Client()
        c.force_login(user)
        return c

    def _json(self, client, method, url, payload=None):
        fn = getattr(client, method)
        return fn(url, data=json.dumps(payload or {}), content_type="application/json")

    def test_manage_users_permission_and_tenant_isolation(self):
        url = f"/api/companies/{self.company.id}/admin/users/"
        # Unauthenticated -> 401
        self.assertEqual(Client().get(url).status_code, 401)
        # Roles without manage_users -> 403
        for u in (self.expert, self.collab, self.portal):
            self.assertEqual(self._client(u).get(url).status_code, 403)
        # Admin from another cabinet -> 404 (no existence leak)
        self.assertEqual(self._client(self.outsider).get(url).status_code, 404)
        # Cabinet SUPER_ADMIN -> 200 and only sees Cabinet A / Company A users (never outsider)
        res = self._client(self.admin).get(url)
        self.assertEqual(res.status_code, 200)
        emails = {row["email"] for row in res.json()["users"]}
        self.assertEqual(emails, {"admin@a.ma", "expert@a.ma", "collab@a.ma", "portail@a.ma"})
        self.assertNotIn("admin@b.ma", emails)

    def test_invite_accept_login_expiry_and_reuse_protection(self):
        adm = self._client(self.admin)
        mail.outbox.clear()
        res = self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/invite/", {
            "email": "nouveau@a.ma",
            "full_name": "Nouveau Collaborateur",
            "scope": "COMPANY",
            "role": Role.COLLABORATEUR,
            "extra_permissions": ["payroll"],
        })
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["created"])
        self.assertTrue(body["needs_activation"])
        raw_token = body["invite_path"].split("token=")[1]
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(raw_token, mail.outbox[0].body)

        # Raw token is NOT stored in DB (only SHA-256 hash)
        inv = UserInvitation.objects.get(user__email="nouveau@a.ma")
        self.assertNotEqual(inv.token_hash, raw_token)
        self.assertEqual(len(inv.token_hash), 64)

        # Weak password refused by Django password validators
        anon = Client()
        r_weak = self._json(anon, "post", "/api/auth/accept-invite/", {"token": raw_token, "password": "123"})
        self.assertEqual(r_weak.status_code, 400)

        # Expired token refused
        inv.expires_at = timezone.now() - timedelta(minutes=1)
        inv.save(update_fields=["expires_at"])
        r_exp = self._json(anon, "post", "/api/auth/accept-invite/", {"token": raw_token, "password": PW})
        self.assertEqual(r_exp.status_code, 400)
        inv.expires_at = timezone.now() + timedelta(hours=24)
        inv.save(update_fields=["expires_at"])

        # Valid acceptance succeeds and grants exact permissions (COLLABORATEUR + payroll)
        r_ok = self._json(anon, "post", "/api/auth/accept-invite/", {
            "token": raw_token, "password": PW, "full_name": "Nouveau Nom",
        })
        self.assertEqual(r_ok.status_code, 200)
        u = User.objects.get(email="nouveau@a.ma")
        self.assertEqual(u.full_name, "Nouveau Nom")
        self.assertEqual(permissions_for(u, self.company), {"read", "write", "upload", "payroll"})
        self.assertEqual(permissions_for(u, self.company2), set())  # company-scoped only

        # Replay of used token refused
        r_reuse = self._json(anon, "post", "/api/auth/accept-invite/", {"token": raw_token, "password": PW})
        self.assertEqual(r_reuse.status_code, 400)

        # Invited user can now log in via /api/auth/login/
        r_login = self._json(anon, "post", "/api/auth/login/", {"email": "nouveau@a.ma", "password": PW})
        self.assertEqual(r_login.status_code, 200)

    def test_roles_anti_escalation_self_lockout_and_instant_deactivate(self):
        adm = self._client(self.admin)
        # Update collab to EXPERT_COMPTABLE at cabinet level -> applies to both company and company2
        r = self._json(adm, "put", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/membership/", {
            "scope": "CABINET", "role": Role.EXPERT_COMPTABLE,
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn("validate", permissions_for(self.collab, self.company2))

        # Direct company override restricts collab on company1 to AUDITEUR
        r = self._json(adm, "put", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/membership/", {
            "scope": "COMPANY", "role": Role.AUDITEUR, "extra_permissions": [],
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(permissions_for(self.collab, self.company), {"read"})
        self.assertIn("validate", permissions_for(self.collab, self.company2))

        # Self-lockout guards: admin cannot deactivate self or strip own manage_users
        self.assertEqual(
            self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/{self.admin.id}/active/", {"is_active": False}).status_code,
            400,
        )
        self.assertEqual(
            self._json(adm, "put", f"/api/companies/{self.company.id}/admin/users/{self.admin.id}/membership/", {"scope": "CABINET", "remove": True}).status_code,
            400,
        )

        # Cross-tenant & superuser protection: admin cannot modify outsider or superuser
        self.assertEqual(
            self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/{self.outsider.id}/active/", {"is_active": False}).status_code,
            400,
        )
        self.assertEqual(
            self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/{self.superu.id}/active/", {"is_active": False}).status_code,
            400,
        )

        # Delegated company-only manage_users CANNOT assign CABINET roles or SUPER_ADMIN
        self._json(adm, "put", f"/api/companies/{self.company.id}/admin/users/{self.expert.id}/membership/", {
            "scope": "COMPANY", "role": Role.EXPERT_COMPTABLE, "extra_permissions": ["manage_users"],
        })
        exp = self._client(self.expert)
        self.assertEqual(
            self._json(exp, "put", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/membership/", {
                "scope": "CABINET", "role": Role.EXPERT_COMPTABLE,
            }).status_code,
            400,
        )
        self.assertEqual(
            self._json(exp, "put", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/membership/", {
                "scope": "COMPANY", "role": Role.SUPER_ADMIN,
            }).status_code,
            400,
        )

        # Instant lockout on deactivation: active session of collab is immediately rejected with 401
        col_client = self._client(self.collab)
        self.assertEqual(col_client.get("/api/companies/").status_code, 200)
        r_deact = self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/active/", {"is_active": False})
        self.assertEqual(r_deact.status_code, 200)
        self.assertEqual(col_client.get("/api/companies/").status_code, 401)
        self.assertFalse(col_client.get("/api/auth/session/").json()["authenticated"])

        # Reactivation restores login
        r_react = self._json(adm, "post", f"/api/companies/{self.company.id}/admin/users/{self.collab.id}/active/", {"is_active": True})
        self.assertEqual(r_react.status_code, 200)
        self.assertEqual(self._json(Client(), "post", "/api/auth/login/", {"email": "collab@a.ma", "password": PW}).status_code, 200)

        # Audit trail recorded mutations
        actions = set(AuditLog.objects.filter(company=self.company).values_list("action", flat=True))
        self.assertTrue({"UPDATE_ROLE", "DEACTIVATE_USER", "ACTIVATE_USER"}.issubset(actions))
