import json
from datetime import date
from decimal import Decimal as D

from django.core.management import call_command
from django.test import Client, TestCase

from core.models import CompanyMembership, Role, User
from core.tests import make_company
from ledger.models import Entry, FiscalYear, Journal, TaxCode


def lines(a="6111", b="4411", amt="100.00"):
    return [{"account": a, "debit": amt}, {"account": b, "credit": amt}]


class ApiBase(TestCase):
    def setUp(self):
        self.company = make_company()
        call_command("init_company_ledger", self.company.ice, verbosity=0)
        self.fy = FiscalYear.objects.create(company=self.company, start_date=date(2026, 1, 1),
                                            end_date=date(2026, 12, 31))
        self.ach = Journal.objects.get(company=self.company, code="ACH")
        self.expert = User.objects.create_user("exp@x.ma", "pw-long-enough-1")
        self.collab = User.objects.create_user("col@x.ma", "pw-long-enough-1")
        self.client_user = User.objects.create_user("cli@x.ma", "pw-long-enough-1")
        self.outsider = User.objects.create_user("out@x.ma", "pw-long-enough-1")
        for u, r in ((self.expert, Role.EXPERT_COMPTABLE), (self.collab, Role.COLLABORATEUR),
                     (self.client_user, Role.AUDITEUR)):
            CompanyMembership.objects.create(user=u, company=self.company, role=r)
        self.base = f"/api/companies/{self.company.id}"

    def as_user(self, user, csrf=True):
        c = Client(enforce_csrf_checks=True)
        c.force_login(user)
        c.get("/api/auth/session/")  # sets the csrf cookie
        c.token = c.cookies["csrftoken"].value if csrf else ""
        self.token = c.token
        return c

    def post(self, c, url, data, method="post"):
        return getattr(c, method)(url, json.dumps(data), content_type="application/json",
                                  HTTP_X_CSRFTOKEN=getattr(c, "token", self.token))

    def payload(self, **kw):
        p = {"journal": str(self.ach.id), "entry_date": "2026-03-10", "description": "Facture",
             "lines": lines()}
        p.update(kw)
        return p


class AuthTests(ApiBase):
    def test_anonymous_is_401(self):
        self.assertEqual(Client().get("/api/companies/").status_code, 401)

    def test_login_flow_and_wrong_password(self):
        c = Client(enforce_csrf_checks=True)
        c.get("/api/auth/session/")
        tok = c.cookies["csrftoken"].value
        bad = c.post("/api/auth/login/", json.dumps({"email": "exp@x.ma", "password": "nope"}),
                     content_type="application/json", HTTP_X_CSRFTOKEN=tok)
        self.assertEqual(bad.status_code, 401)
        ok = c.post("/api/auth/login/", json.dumps({"email": "exp@x.ma", "password": "pw-long-enough-1"}),
                    content_type="application/json", HTTP_X_CSRFTOKEN=tok)
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(c.get("/api/auth/session/").json()["authenticated"])

    def test_post_without_csrf_is_403(self):
        c = self.as_user(self.expert)
        r = c.post(f"{self.base}/entries/", json.dumps(self.payload()), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_outsider_sees_no_company_and_gets_404(self):
        c = self.as_user(self.outsider)
        self.assertEqual(c.get("/api/companies/").json(), [])
        self.assertEqual(c.get(f"{self.base}/entries/").status_code, 404)


class EntryApiTests(ApiBase):
    def test_create_draft_edit_validate_delete(self):
        c = self.as_user(self.expert)
        r = self.post(c, f"{self.base}/entries/", self.payload())
        self.assertEqual(r.status_code, 200, r.content)
        e = r.json()
        self.assertEqual(e["status"], "DRAFT")
        self.assertEqual([l["account"] for l in e["lines"]], ["6111", "4411"])
        r = self.post(c, f"{self.base}/entries/{e['id']}/", {"description": "Modif", "lines": lines(amt="250.00")}, "put")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["total_debit"], "250.00")
        r = self.post(c, f"{self.base}/entries/{e['id']}/validate/", {})
        self.assertEqual(r.json()["number"], 1)
        # validated: cannot edit or delete
        self.assertEqual(self.post(c, f"{self.base}/entries/{e['id']}/", {"description": "x"}, "put").status_code, 400)
        self.assertEqual(self.post(c, f"{self.base}/entries/{e['id']}/", {}, "delete").status_code, 400)
        r = self.post(c, f"{self.base}/entries/", self.payload())
        self.assertEqual(self.post(c, f"{self.base}/entries/{r.json()['id']}/", {}, "delete").status_code, 200)

    def test_unbalanced_validate_is_400(self):
        c = self.as_user(self.expert)
        bad = [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "90"}]
        r = self.post(c, f"{self.base}/entries/", self.payload(lines=bad, validate=True))
        self.assertEqual(r.status_code, 400)
        self.assertIn("déséquilibrée", r.json()["error"])
        self.assertEqual(Entry.objects.count(), 0)  # atomic: nothing left behind

    def test_line_with_both_sides_or_none_is_400(self):
        c = self.as_user(self.expert)
        both = [{"account": "6111", "debit": "5", "credit": "5"}, {"account": "4411", "credit": "5"}]
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(lines=both)).status_code, 400)
        none = [{"account": "6111"}, {"account": "4411", "credit": "5"}]
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(lines=none)).status_code, 400)

    def test_unknown_account_bad_date_bad_amount(self):
        c = self.as_user(self.expert)
        r = self.post(c, f"{self.base}/entries/", self.payload(lines=lines(a="9999999")))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["field"], "lines.1.account")
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(entry_date="31/12/2026")).status_code, 400)
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(lines=lines(amt="abc"))).status_code, 400)
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(entry_date="2030-01-01")).status_code, 400)

    def test_closed_year_blocks_creation(self):
        self.fy.status = FiscalYear.Status.LOCKED
        self.fy.save()
        c = self.as_user(self.expert)
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload()).status_code, 400)

    def test_roles(self):
        col = self.as_user(self.collab)
        r = self.post(col, f"{self.base}/entries/", self.payload())
        self.assertEqual(r.status_code, 200)  # collaborateur may write
        self.assertEqual(self.post(col, f"{self.base}/entries/{r.json()['id']}/validate/", {}).status_code, 403)
        self.assertEqual(self.post(col, f"{self.base}/entries/", self.payload(validate=True)).status_code, 403)
        ro = self.as_user(self.client_user)
        self.assertEqual(self.post(ro, f"{self.base}/entries/", self.payload()).status_code, 403)
        self.assertEqual(ro.get(f"{self.base}/entries/").status_code, 200)

    def test_cross_company_ids_rejected(self):
        other = make_company(ice="009999999000011", name="Autre")
        call_command("init_company_ledger", other.ice, verbosity=0)
        CompanyMembership.objects.create(user=self.expert, company=other, role=Role.EXPERT_COMPTABLE)
        foreign_j = Journal.objects.get(company=other, code="ACH")
        foreign_tc = TaxCode.objects.get(company=other, code="TVA20")
        c = self.as_user(self.expert)
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(journal=str(foreign_j.id))).status_code, 400)
        ln = lines()
        ln[0]["tax_code"] = str(foreign_tc.id)
        self.assertEqual(self.post(c, f"{self.base}/entries/", self.payload(lines=ln)).status_code, 400)
        e = self.post(self.as_user(self.expert), f"{self.base}/entries/", self.payload()).json()
        c2 = self.as_user(self.expert)
        # the entry id exists, but not in the other company's URL
        self.assertEqual(c2.get(f"/api/companies/{other.id}/entries/{e['id']}/").status_code, 404)

    def test_bulk_validate_partial_and_gapless(self):
        c = self.as_user(self.expert)
        ids = [self.post(c, f"{self.base}/entries/", self.payload()).json()["id"] for _ in range(2)]
        bad = self.post(c, f"{self.base}/entries/", self.payload()).json()["id"]
        # make `bad` unbalanced at DB level is impossible via API: use a missing id instead
        r = self.post(c, f"{self.base}/entries/validate/", {"ids": [ids[0], "not-a-uuid", ids[1]]}).json()
        self.assertEqual([x["ok"] for x in r["results"]], [True, False, True])
        self.assertEqual([x.get("number") for x in r["results"] if x["ok"]], [1, 2])
        self.assertTrue(Entry.objects.filter(pk=bad, status="DRAFT").exists())

    def test_list_filters_and_pagination(self):
        c = self.as_user(self.expert)
        for i in range(3):
            self.post(c, f"{self.base}/entries/", self.payload(description=f"Facture {i}", entry_date=f"2026-0{i+1}-05"))
        j = c.get(f"{self.base}/entries/?page_size=2").json()
        self.assertEqual((j["count"], j["pages"], len(j["results"])), (3, 2, 2))
        self.assertEqual(c.get(f"{self.base}/entries/?q=Facture 1").json()["count"], 1)
        self.assertEqual(c.get(f"{self.base}/entries/?date_from=2026-02-01&date_to=2026-02-28").json()["count"], 1)
        self.assertEqual(c.get(f"{self.base}/entries/?status=VALIDATED").json()["count"], 0)
        self.assertEqual(c.get(f"{self.base}/entries/?date_from=bad").status_code, 400)

    def test_source_ref_idempotency_unchanged(self):
        from ledger.services import create_entry
        kw = dict(source_module="INEO", source_ref="DOC-1")
        a = create_entry(self.company, self.ach, date(2026, 3, 1), "x", lines(), **kw)
        b = create_entry(self.company, self.ach, date(2026, 3, 1), "x", lines(), **kw)
        self.assertEqual(a.pk, b.pk)


class ReportTests(ApiBase):
    def test_trial_balance_and_dashboard_exact(self):
        c = self.as_user(self.expert)
        for amt in ("0.10", "0.20", "1000.00"):
            self.post(c, f"{self.base}/entries/", self.payload(lines=lines(amt=amt), validate=True))
        # a sale: 3421 debit / 7111 credit 500
        sale = [{"account": "3421", "debit": "500.00"}, {"account": "7111", "credit": "500.00"}]
        self.post(c, f"{self.base}/entries/", self.payload(lines=sale, validate=True))
        # a bank movement: 5141 debit 200 / 3421 credit
        bank = [{"account": "5141", "debit": "200.00"}, {"account": "3421", "credit": "200.00"}]
        self.post(c, f"{self.base}/entries/", self.payload(lines=bank, validate=True))
        self.post(c, f"{self.base}/entries/", self.payload())  # draft: ignored by reports
        tb = c.get(f"{self.base}/trial-balance/?fiscal_year={self.fy.id}").json()
        row = {r["code"]: r for r in tb["rows"]}
        self.assertEqual(row["6111"]["debit"], "1000.30")
        self.assertEqual(row["4411"]["credit"], "1000.30")
        self.assertEqual(tb["totals"]["debit"], tb["totals"]["credit"])
        self.assertEqual(tb["totals"]["debit"], "1700.30")
        d = c.get(f"{self.base}/dashboard/?fiscal_year={self.fy.id}").json()
        self.assertEqual((d["treasury"], d["charges"], d["produits"], d["result"]),
                         ("200.00", "1000.30", "500.00", "-500.30"))
        self.assertEqual((d["validated"], d["drafts"]), (5, 1))

    def test_reference_endpoints(self):
        c = self.as_user(self.expert)
        self.assertEqual(c.get(f"{self.base}/accounts/?q=611").json()[0]["code"], "6111")
        self.assertTrue(any(j["code"] == "ACH" for j in c.get(f"{self.base}/journals/").json()))
        self.assertEqual(len(c.get(f"{self.base}/fiscal-years/").json()), 1)
        self.assertTrue(c.get(f"{self.base}/tax-codes/").json())
        me = c.get("/api/companies/").json()[0]
        self.assertIn("validate", me["permissions"])
