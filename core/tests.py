from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import (AppendOnlyError, AuditLog, Cabinet, CabinetMembership, Company, CompanyMembership, Role, User,
                     companies_for, permissions_for)


def make_company(ice="001234567000089", name="Société Test", cabinet=None):
    return Company.objects.create(
        name=name, legal_form="SARL", ice=ice, identifiant_fiscal="12345678", registre_commerce="RC 1234 Casablanca",
        address="1 rue Test", city="Casablanca", cabinet=cabinet)


class IceTests(TestCase):
    def test_ice_must_be_15_digits(self):
        c = Company(name="X", legal_form="SARL", ice="123", identifiant_fiscal="1", registre_commerce="1",
                    address="a", city="b")
        with self.assertRaises(ValidationError):
            c.full_clean()

    def test_ice_unique(self):
        make_company()
        with self.assertRaises(Exception):
            make_company(name="Autre")


class TenantAccessTests(TestCase):
    def setUp(self):
        self.cab = Cabinet.objects.create(name="Fidu", contact_email="a@b.ma")
        self.c1 = make_company("000000000000001", "C1", self.cab)
        self.c2 = make_company("000000000000002", "C2", self.cab)
        self.other = make_company("000000000000003", "Autre", None)

    def test_cabinet_member_sees_all_cabinet_companies_only(self):
        u = User.objects.create_user("exp@x.ma", "pw-long-enough-1")
        CabinetMembership.objects.create(user=u, cabinet=self.cab, role=Role.EXPERT_COMPTABLE)
        self.assertEqual(set(companies_for(u)), {self.c1, self.c2})
        self.assertIn("validate", permissions_for(u, self.c1))
        self.assertEqual(permissions_for(u, self.other), set())

    def test_direct_membership_overrides_cabinet_role(self):
        u = User.objects.create_user("col@x.ma", "pw-long-enough-1")
        CabinetMembership.objects.create(user=u, cabinet=self.cab, role=Role.EXPERT_COMPTABLE)
        CompanyMembership.objects.create(user=u, company=self.c1, role=Role.AUDITEUR)
        self.assertEqual(permissions_for(u, self.c1), {"read"})
        self.assertIn("validate", permissions_for(u, self.c2))

    def test_client_user_sees_only_own_company(self):
        u = User.objects.create_user("cli@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=u, company=self.other, role=Role.CLIENT_USER)
        self.assertEqual(set(companies_for(u)), {self.other})
        self.assertNotIn("write", permissions_for(u, self.other))

    def test_anonymous_sees_nothing(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertEqual(companies_for(AnonymousUser()).count(), 0)


class AuditAppendOnlyTests(TestCase):
    def test_cannot_update_or_delete(self):
        c = make_company()
        row = AuditLog.objects.create(company=c, action="CREATE", model="X", object_id="1")
        row.action = "UPDATE"
        with self.assertRaises(AppendOnlyError):
            row.save()
        with self.assertRaises(AppendOnlyError):
            row.delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().update(action="Z")
