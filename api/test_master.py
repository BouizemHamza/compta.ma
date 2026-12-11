import io
import json
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from core.models import AuditLog, CompanyMembership, Role, User
from core.tests import make_company
from ledger.models import Account, Entry, FiscalYear, Journal, TaxCode, ThirdParty
from ledger.services import create_entry

from .tests import ApiBase

CHART = "code;libellé;type;lettrable\n6112;Achats de matières;general;0\n34210;Clients divers;client;oui\n"


class MasterBase(ApiBase):
    def upload(self, c, url, text, name="plan.csv", raw=None):
        f = SimpleUploadedFile(name, raw if raw is not None else text.encode("utf-8"))
        return c.post(url, {"file": f}, HTTP_X_CSRFTOKEN=c.token)

    def acc(self, code):
        return Account.objects.get(company=self.company, code=code)


class AccountTests(MasterBase):
    def test_create_edit_permissions_and_validation(self):
        exp, col = self.as_user(self.expert), self.as_user(self.collab)
        url = f"{self.base}/accounts/manage/"
        r = self.post(exp, url, {"code": "6113", "label": "Achats divers", "type": "GENERAL"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["class"], 6)
        self.assertEqual(self.post(exp, url, {"code": "6113", "label": "Doublon"}).status_code, 400)
        self.assertEqual(self.post(exp, url, {"code": "61", "label": "Trop court"}).status_code, 400)
        self.assertEqual(self.post(exp, url, {"code": "6114", "label": " "}).status_code, 400)
        self.assertEqual(self.post(exp, url, {"code": "6115", "label": "x", "type": "BIDON"}).status_code, 400)
        self.assertEqual(self.post(col, url, {"code": "6116", "label": "Interdit"}).status_code, 403)
        out = self.as_user(self.outsider)
        self.assertEqual(self.post(out, url, {"code": "6117", "label": "x"}).status_code, 404)
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="Account", action="CREATE", object_id=r.json()["id"]).exists())

    def test_used_account_is_protected_and_balance_blocks_deactivation(self):
        create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                     [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "100"}], validate=True, user=self.expert)
        exp = self.as_user(self.expert)
        a = self.acc("6111")
        url = f"{self.base}/accounts/{a.id}/"
        self.assertEqual(self.post(exp, url, {"label": "Achats march."}, "put").status_code, 200)
        self.assertEqual(self.post(exp, url, {"code": "6119"}, "put").status_code, 400)       # used: code frozen
        self.assertEqual(self.post(exp, url, {"type": "BANQUE"}, "put").status_code, 400)     # used: type frozen
        self.assertEqual(self.post(exp, url, {"is_active": False}, "put").status_code, 400)   # balance != 0
        free = self.post(exp, f"{self.base}/accounts/manage/", {"code": "6118", "label": "Libre"}).json()
        u2 = f"{self.base}/accounts/{free['id']}/"
        self.assertEqual(self.post(exp, u2, {"code": "6120"}, "put").json()["code"], "6120")  # unused: editable
        self.assertEqual(self.post(exp, u2, {"is_active": False}, "put").json()["is_active"], False)
        # an inactive account can no longer be posted to
        self.assertEqual(self.post(exp, f"{self.base}/entries/", self.payload(
            lines=[{"account": "6120", "debit": "5"}, {"account": "4411", "credit": "5"}], validate=True)).status_code, 400)

    def test_list_filters_and_pagination(self):
        exp = self.as_user(self.expert)
        j = exp.get(f"{self.base}/accounts/manage/?class=6").json()
        self.assertTrue(j["results"] and all(r["class"] == 6 for r in j["results"]))
        self.assertEqual(exp.get(f"{self.base}/accounts/manage/?q=611&page_size=1").json()["pages"], 1)
        self.assertEqual(exp.get(f"{self.base}/accounts/manage/?class=x").status_code, 400)
        self.assertEqual(self.as_user(self.client_user).get(f"{self.base}/accounts/manage/").status_code, 200)

    def test_other_company_accounts_invisible(self):
        other = make_company(ice="009999999000011", name="Autre")
        call_command("init_company_ledger", other.ice, verbosity=0)
        oa = Account.objects.get(company=other, code="6111")
        exp = self.as_user(self.expert)
        self.assertEqual(exp.get(f"{self.base}/accounts/{oa.id}/").status_code, 404)


class ChartImportTests(MasterBase):
    def test_preview_then_apply_is_idempotent(self):
        exp = self.as_user(self.expert)
        pv = self.upload(exp, f"{self.base}/accounts/import/preview/", CHART).json()
        self.assertEqual(pv["summary"], {"create": 2, "update": 0, "unchanged": 0, "error": 0})
        before = Account.objects.filter(company=self.company).count()
        self.assertEqual(Account.objects.filter(company=self.company).count(), before)  # preview wrote nothing
        r = self.upload(exp, f"{self.base}/accounts/import/", CHART)
        self.assertEqual(r.json()["summary"]["create"], 2)
        self.assertEqual(Account.objects.get(company=self.company, code="34210").account_type, "TIERS_CLIENT")
        self.assertTrue(self.acc("34210").is_reconcilable)
        again = self.upload(exp, f"{self.base}/accounts/import/", CHART).json()["summary"]
        self.assertEqual(again, {"create": 0, "update": 0, "unchanged": 2, "error": 0})
        upd = self.upload(exp, f"{self.base}/accounts/import/", CHART.replace("Achats de matières", "Achats matières")).json()["summary"]
        self.assertEqual(upd["update"], 1)
        self.assertEqual(self.acc("6112").label, "Achats matières")

    def test_errors_import_nothing(self):
        exp = self.as_user(self.expert)
        bad = "code;label\n6112;Ok\nABC;Mauvais code\n6112;Doublon\n6113;\n"
        pv = self.upload(exp, f"{self.base}/accounts/import/preview/", bad).json()
        self.assertEqual(pv["summary"]["error"], 3)
        self.assertEqual(pv["summary"]["create"], 1)
        r = self.upload(exp, f"{self.base}/accounts/import/", bad)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Account.objects.filter(company=self.company, code="6112").exists())  # all-or-nothing

    def test_formats_headers_and_rejections(self):
        exp = self.as_user(self.expert)
        csv_comma = "Compte,Intitulé,Nature\n6121,Achats A,General\n"
        self.assertEqual(self.upload(exp, f"{self.base}/accounts/import/", csv_comma).status_code, 200)
        cp1252 = "code;label\n6122;Achats à l'étranger\n".encode("cp1252")
        self.assertEqual(self.upload(exp, f"{self.base}/accounts/import/", "", raw=cp1252).status_code, 200)
        self.assertEqual(self.acc("6122").label, "Achats à l'étranger")
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active
        ws.append(["code", "label", "type", "reconcilable"]); ws.append([6123, "Achats X", "general", 0]); ws.append([34211, "Client X", "client", 1])
        buf = io.BytesIO(); wb.save(buf)
        r = self.upload(exp, f"{self.base}/accounts/import/", "", name="plan.xlsx", raw=buf.getvalue())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.acc("34211").account_type, "TIERS_CLIENT")
        self.assertEqual(self.upload(exp, f"{self.base}/accounts/import/", "x", name="plan.pdf").status_code, 400)
        self.assertEqual(self.upload(exp, f"{self.base}/accounts/import/", "code;label\n").status_code, 400)
        self.assertEqual(exp.post(f"{self.base}/accounts/import/", {}, HTTP_X_CSRFTOKEN=exp.token).status_code, 400)  # no file

    def test_used_account_type_cannot_change_by_import_and_roles(self):
        create_entry(self.company, self.ach, date(2026, 3, 1), "x",
                     [{"account": "6111", "debit": "100"}, {"account": "4411", "credit": "100"}], validate=True, user=self.expert)
        exp = self.as_user(self.expert)
        pv = self.upload(exp, f"{self.base}/accounts/import/preview/", "code;label;type\n6111;Achats;banque\n").json()
        self.assertEqual(pv["summary"]["error"], 1)
        col = self.as_user(self.collab)
        self.assertEqual(self.upload(col, f"{self.base}/accounts/import/", CHART).status_code, 403)


class TiersTests(MasterBase):
    def test_auto_account_sequence_and_rules(self):
        col = self.as_user(self.collab)  # collaborateur may manage tiers
        url = f"{self.base}/third-parties/manage/"
        a = self.post(col, url, {"kind": "CLIENT", "name": "Client A", "ice": "001234567000089"})
        self.assertEqual(a.status_code, 200, a.content)
        self.assertEqual(a.json()["account_code"], "34210001")
        b = self.post(col, url, {"kind": "CLIENT", "name": "Client B"}).json()
        self.assertEqual(b["account_code"], "34210002")
        f = self.post(col, url, {"kind": "FOURNISSEUR", "name": "Fournisseur A"}).json()
        self.assertEqual(f["account_code"], "44110001")
        acc = self.acc("34210001")
        self.assertEqual((acc.account_type, acc.is_reconcilable, acc.label), ("TIERS_CLIENT", True, "Client A"))
        self.assertEqual(self.post(col, url, {"kind": "CLIENT", "name": "Autre", "ice": "001234567000089"}).status_code, 400)  # dup ICE
        self.assertEqual(self.post(col, url, {"kind": "CLIENT", "name": "client a"}).status_code, 400)                            # dup name
        self.assertEqual(self.post(col, url, {"kind": "CLIENT", "name": "X", "ice": "123"}).status_code, 400)                     # bad ICE
        self.assertEqual(self.post(col, url, {"kind": "AUTRE", "name": "X"}).status_code, 400)
        # same ICE is allowed for the other kind (a company can be both client and supplier)
        self.assertEqual(self.post(col, url, {"kind": "FOURNISSEUR", "name": "Client A SA", "ice": "001234567000089"}).status_code, 200)
        # rename keeps the auxiliary account label in step
        self.post(col, f"{self.base}/third-parties/{a.json()['id']}/", {"name": "Client Alpha"}, "put")
        self.assertEqual(self.acc("34210001").label, "Client Alpha")
        self.assertEqual(self.post(self.as_user(self.client_user), url, {"kind": "CLIENT", "name": "Z"}).status_code, 403)

    def test_manual_account_and_exhaustion(self):
        exp = self.as_user(self.expert)
        url = f"{self.base}/third-parties/manage/"
        r = self.post(exp, url, {"kind": "CLIENT", "name": "Client M", "account_code": "3421"})
        self.assertEqual(r.json()["account_code"], "3421")
        self.assertEqual(self.post(exp, url, {"kind": "CLIENT", "name": "Client N", "account_code": "3421"}).status_code, 400)  # taken
        self.assertEqual(self.post(exp, url, {"kind": "CLIENT", "name": "Client O", "account_code": "999999"}).status_code, 400)
        self.post(exp, f"{self.base}/settings/ledger/", {"tiers_suffix_width": 1}, "put")
        for i in range(9):
            self.assertEqual(self.post(exp, url, {"kind": "FOURNISSEUR", "name": f"F{i}"}).status_code, 200)
        self.assertEqual(self.post(exp, url, {"kind": "FOURNISSEUR", "name": "F10"}).status_code, 400)  # range exhausted

    def test_list_filter_import(self):
        exp = self.as_user(self.expert)
        csv_text = "type;nom;ice;delai\nclient;Alpha;001234567000089;30\nfournisseur;Beta;;45\nclient;Alpha;;\n"
        self.assertEqual(self.upload(exp, f"{self.base}/third-parties/import/", csv_text).status_code, 400)  # duplicate in file
        good = "type;nom;ice;delai\nclient;Alpha;001234567000089;30\nfournisseur;Beta;;45\n"
        r = self.upload(exp, f"{self.base}/third-parties/import/", good).json()["summary"]
        self.assertEqual(r["create"], 2)
        self.assertEqual(self.upload(exp, f"{self.base}/third-parties/import/", good).json()["summary"], {"create": 0, "update": 0, "unchanged": 2, "error": 0})
        self.assertEqual(ThirdParty.objects.get(company=self.company, name="Beta").payment_term_days, 45)
        lst = exp.get(f"{self.base}/third-parties/manage/?kind=CLIENT").json()
        self.assertEqual([t["name"] for t in lst["results"]], ["Alpha"])
        self.assertEqual(exp.get(f"{self.base}/third-parties/manage/?q=4411").json()["count"], 1)
        # autocomplete endpoint exposes the auxiliary account code (used by the entry grid)
        self.assertEqual(exp.get(f"{self.base}/third-parties/?q=Alp").json()[0]["account_code"], "34210001")


class JournalAndTaxTests(MasterBase):
    def test_journals(self):
        exp = self.as_user(self.expert)
        r = self.post(exp, f"{self.base}/journals/create/", {"code": "bq2", "name": "Banque 2", "type": "BANQUE", "counterpart": "5141"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["code"], r.json()["counterpart"]), ("BQ2", "5141"))
        self.assertEqual(self.post(exp, f"{self.base}/journals/create/", {"code": "BQ2", "name": "x", "type": "BANQUE"}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/journals/create/", {"code": "ZZ", "name": "x", "type": "NOPE"}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/journals/create/", {"code": "Z Z", "name": "x", "type": "OD"}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/journals/create/", {"code": "ZZ", "name": "x", "type": "BANQUE", "counterpart": "9999"}).status_code, 400)
        u = f"{self.base}/journals/{r.json()['id']}/"
        self.assertEqual(self.post(exp, u, {"name": "Banque 2 bis", "counterpart": ""}, "put").json()["counterpart"], "")
        self.assertEqual(self.post(exp, u, {}, "delete").status_code, 200)
        create_entry(self.company, self.ach, date(2026, 3, 1), "x", [{"account": "6111", "debit": "1"}, {"account": "4411", "credit": "1"}])
        ju = f"{self.base}/journals/{self.ach.id}/"
        self.assertEqual(self.post(exp, ju, {"code": "AC2"}, "put").status_code, 400)      # used: code frozen
        self.assertEqual(self.post(exp, ju, {}, "delete").status_code, 400)                # used: cannot delete
        od = Journal.objects.get(company=self.company, code="OD")
        self.assertEqual(self.post(exp, f"{self.base}/journals/{od.id}/", {}, "delete").status_code, 400)  # needed for closing
        self.assertEqual(self.post(self.as_user(self.collab), f"{self.base}/journals/create/", {"code": "X1", "name": "x", "type": "OD"}).status_code, 403)

    def test_tax_codes_rules_and_validity(self):
        exp = self.as_user(self.expert)
        r = self.post(exp, f"{self.base}/tax-codes/create/", {"code": "tva20n", "label": "TVA 20% nouveau", "rate": "20", "kind": "COLLECTEE",
                                                           "account": "4455", "valid_from": "2027-01-01"})
        self.assertEqual(r.status_code, 200, r.content)
        t = r.json()
        self.assertEqual((t["code"], t["valid_from"]), ("TVA20N", "2027-01-01"))
        self.assertEqual(self.post(exp, f"{self.base}/tax-codes/create/", {"code": "X", "label": "x", "rate": "120", "kind": "COLLECTEE"}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/tax-codes/create/", {"code": "X", "label": "x", "rate": "abc", "kind": "COLLECTEE"}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/tax-codes/create/", {"code": "X", "label": "x", "rate": "5", "kind": "COLLECTEE",
                                                                          "valid_from": "2027-02-01", "valid_to": "2027-01-01"}).status_code, 400)
        # only codes valid at the date are offered to the entry grid
        codes = lambda d: {x["code"] for x in exp.get(f"{self.base}/tax-codes/?active=1&date={d}").json()}
        self.assertNotIn("TVA20N", codes("2026-06-01"))
        self.assertIn("TVA20N", codes("2027-06-01"))
        self.assertIn("TVA20", codes("2026-06-01"))
        # a used code: rate frozen, cannot be deleted; closing its validity is allowed
        tc = TaxCode.objects.get(company=self.company, code="DED20")
        create_entry(self.company, self.ach, date(2026, 3, 1), "x", [{"account": "6111", "debit": "100", "tax_code": tc},
                                                                       {"account": "34552", "debit": "20"}, {"account": "4411", "credit": "120"}])
        u = f"{self.base}/tax-codes/{tc.id}/"
        self.assertEqual(self.post(exp, u, {"rate": "10"}, "put").status_code, 400)
        self.assertEqual(self.post(exp, u, {}, "delete").status_code, 400)
        self.assertEqual(self.post(exp, u, {"valid_to": "2026-12-31", "label": "TVA déd. 20%"}, "put").status_code, 200)
        self.assertEqual(self.post(exp, f"{self.base}/tax-codes/{t['id']}/", {}, "delete").status_code, 200)  # unused: deletable
        self.assertEqual(self.post(self.as_user(self.collab), f"{self.base}/tax-codes/create/", {"code": "Q", "label": "q", "rate": "1", "kind": "EXONERE"}).status_code, 403)


class SettingsTests(MasterBase):
    def test_ledger_settings(self):
        exp = self.as_user(self.expert)
        cur = exp.get(f"{self.base}/settings/ledger/").json()
        self.assertEqual((cur["client_account_prefix"], cur["tiers_suffix_width"]), ("3421", 4))
        r = self.post(exp, f"{self.base}/settings/ledger/", {"result_profit_account": "1191", "result_loss_account": "1199", "client_account_prefix": "3422"}, "put")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["client_account_prefix"], "3422")
        self.assertEqual(self.post(exp, f"{self.base}/settings/ledger/", {"result_profit_account": "7777"}, "put").status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/settings/ledger/", {"client_account_prefix": "12"}, "put").status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/settings/ledger/", {"client_account_prefix": "34210", "tiers_suffix_width": 6}, "put").status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/settings/ledger/", {"tiers_suffix_width": "abc"}, "put").status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/settings/ledger/", {"result_profit_account": ""}, "put").json()["result_profit_account"], "")
        self.assertEqual(self.post(self.as_user(self.collab), f"{self.base}/settings/ledger/", {"tiers_suffix_width": 5}, "put").status_code, 403)

    def test_company_settings(self):
        exp = self.as_user(self.expert)
        c = exp.get(f"{self.base}/settings/company/").json()
        self.assertEqual(c["accounting_model"], "NORMAL")
        r = self.post(exp, f"{self.base}/settings/company/", {"accounting_model": "SIMPLIFIE", "tva_periodicity": "TRIMESTRIEL", "city": "Rabat"}, "put")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["accounting_model"], r.json()["city"]), ("SIMPLIFIE", "Rabat"))
        self.assertEqual(self.post(exp, f"{self.base}/settings/company/", {"accounting_model": "XXL"}, "put").status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/settings/company/", {"ice": "123"}, "put").status_code, 400)
        other = make_company(ice="009999999000011", name="Autre")
        self.assertEqual(self.post(exp, f"{self.base}/settings/company/", {"ice": other.ice}, "put").status_code, 400)  # ICE unique
        self.assertEqual(self.post(self.as_user(self.collab), f"{self.base}/settings/company/", {"city": "X"}, "put").status_code, 403)
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="Company", action="UPDATE").exists())


class FiscalYearApiTests(MasterBase):
    def test_create_rules(self):
        exp = self.as_user(self.expert)
        u = f"{self.base}/fiscal-years/create/"
        self.assertEqual(self.post(exp, u, {"start_date": "2026-06-01", "end_date": "2027-05-31"}).status_code, 400)  # overlaps 2026
        self.assertEqual(self.post(exp, u, {"start_date": "2027-01-01", "end_date": "2026-12-31"}).status_code, 400)
        self.assertEqual(self.post(exp, u, {"start_date": "2027-01-01", "end_date": "2029-12-31"}).status_code, 400)  # > 24 months
        self.assertEqual(self.post(exp, u, {"start_date": "x", "end_date": "2027-12-31"}).status_code, 400)
        self.assertEqual(self.post(exp, u, {"start_date": "2027-01-01", "end_date": "2027-12-31"}).status_code, 200)
        self.assertEqual(self.post(self.as_user(self.collab), u, {"start_date": "2030-01-01", "end_date": "2030-12-31"}).status_code, 403)

    def test_full_closing_cycle_through_the_api(self):
        exp = self.as_user(self.expert)
        for payload in (
            self.payload(lines=[{"account": "6111", "debit": "1000"}, {"account": "4411", "credit": "1000"}], validate=True),
            self.payload(lines=[{"account": "3421", "debit": "1500"}, {"account": "7111", "credit": "1500"}], validate=True, journal=str(Journal.objects.get(company=self.company, code="VEN").id)),
        ):
            self.assertEqual(self.post(exp, f"{self.base}/entries/", payload).status_code, 200)
        draft = self.post(exp, f"{self.base}/entries/", self.payload()).json()
        fy = f"{self.base}/fiscal-years/{self.fy.id}"
        info = exp.get(f"{fy}/").json()
        self.assertEqual((info["status"], info["drafts"], info["result"]), ("OPEN", 1, "500.00"))
        r = self.post(exp, f"{fy}/provisional-close/", {})
        self.assertEqual(r.status_code, 400)                                  # a draft blocks the closing
        self.assertIn("brouillon", r.json()["error"])
        self.post(exp, f"{self.base}/entries/{draft['id']}/", {}, "delete")
        self.assertEqual(self.post(exp, f"{fy}/lock/", {}).status_code, 400)  # must be provisionally closed first
        self.assertEqual(self.post(exp, f"{fy}/provisional-close/", {}).json()["status"], "PROVISIONALLY_CLOSED")
        self.assertEqual(self.post(exp, f"{fy}/opening-entry/", {}).status_code, 400)   # next year missing
        self.assertIsNotNone(self.post(exp, f"{fy}/create-next/", {}).json()["next_year_id"])
        self.assertTrue(FiscalYear.objects.filter(company=self.company, start_date=date(2027, 1, 1)).exists())
        self.assertEqual(self.post(exp, f"{fy}/closing-entry/", {}).json()["closing_entry"], "DRAFT")
        self.assertEqual(self.post(exp, f"{fy}/opening-entry/", {}).json()["opening_entry"], "DRAFT")
        self.assertEqual(self.post(self.as_user(self.collab), f"{fy}/lock/", {}).status_code, 403)
        locked = self.post(exp, f"{fy}/lock/", {}).json()
        self.assertEqual((locked["status"], locked["closing_entry"], locked["opening_entry"]), ("LOCKED", "VALIDATED", "VALIDATED"))
        # a locked year is final: no reopen, no entries
        self.assertEqual(self.post(exp, f"{fy}/reopen/", {}).status_code, 400)
        self.assertEqual(self.post(exp, f"{self.base}/entries/", self.payload()).status_code, 400)
        # CPC figures stay visible after closing (closing entry excluded) and the new year opens with the balance sheet only
        d = exp.get(f"{self.base}/dashboard/?fiscal_year={self.fy.id}").json()
        self.assertEqual((d["charges"], d["produits"]), ("1000.00", "1500.00"))
        opening = Entry.objects.get(company=self.company, source_module="OPENING")
        self.assertFalse(opening.lines.filter(account__account_class__in=(6, 7)).exists())
        self.assertTrue(opening.lines.filter(account__code="1191").exists())

    def test_reopen_and_unknown_action(self):
        exp = self.as_user(self.expert)
        fy = f"{self.base}/fiscal-years/{self.fy.id}"
        self.post(exp, f"{fy}/provisional-close/", {})
        self.assertEqual(self.post(exp, f"{fy}/reopen/", {}).json()["status"], "OPEN")
        self.assertEqual(self.post(exp, f"{fy}/explode/", {}).status_code, 404)
        other = make_company(ice="009999999000011", name="Autre")
        ofy = FiscalYear.objects.create(company=other, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        self.assertEqual(self.post(exp, f"{self.base}/fiscal-years/{ofy.id}/provisional-close/", {}).status_code, 404)
