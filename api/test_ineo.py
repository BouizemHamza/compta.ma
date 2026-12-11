"""Step 10: INEO (pre-accounting, OCR, client portal) tests.
Covers upload sniffing/magic-bytes/size/virus-hook/duplicate-hash, hard CLIENT_USER isolation
(cannot access other companies OR any ledger endpoint), extraction rules, explainable suggestions,
idempotent balanced DRAFT entry proposal, entry validate/delete lifecycle sync, bank-statement hand-off,
email notifications, and audit trail."""
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from core.models import AuditLog, CompanyMembership, Role, User
from core.tests import make_company
from ledger import bank, master, services as ledger_svc
from ledger.errors import LedgerError
from ledger.models import Entry, FiscalYear, Journal, TaxCode

from ineo import ocr, services as svc, storage
from ineo.models import Document

from .tests import ApiBase

MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
MINIMAL_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
MINIMAL_JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class RejectAllScanner(storage.VirusScanner):
    def scan(self, filename: str, data: bytes) -> None:
        raise LedgerError("Virus détecté dans la pièce.")


class IneoBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp(prefix="compta_ineo_test_")
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.media_override = override_settings(
            MEDIA_ROOT=Path(self.tmpdir),
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        )
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

        self.portal_user = User.objects.create_user("portal@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=self.portal_user, company=self.company, role=Role.CLIENT_USER)
        self.url = f"{self.base}/ineo"
        self.ven = Journal.objects.get(company=self.company, code="VEN")


class UploadSecurityTests(IneoBase):
    def upload_doc(self, cli, name, content, kind="PURCHASE_INVOICE"):
        return cli.post(f"{self.url}/documents/", {"file": SimpleUploadedFile(name, content), "kind": kind},
                        HTTP_X_CSRFTOKEN=cli.token)

    def test_upload_validation_type_magic_size_virus_and_duplicate_hash(self):
        cli = self.as_user(self.portal_user)
        # wrong extension
        self.assertEqual(self.upload_doc(cli, "evil.exe", b"MZ\x90\x00").status_code, 400)
        self.assertEqual(self.upload_doc(cli, "page.html", b"<html></html>").status_code, 400)
        # magic-byte mismatch
        self.assertEqual(self.upload_doc(cli, "fake.pdf", b"not a pdf at all").status_code, 400)
        self.assertEqual(self.upload_doc(cli, "fake.png", MINIMAL_JPG).status_code, 400)
        self.assertEqual(self.upload_doc(cli, "fake.jpg", MINIMAL_PNG).status_code, 400)
        self.assertEqual(self.upload_doc(cli, "fake.csv", MINIMAL_PDF).status_code, 400)
        self.assertEqual(self.upload_doc(cli, "fake.xlsx", b"plain text").status_code, 400)
        # oversize
        with override_settings(INEO_MAX_UPLOAD_MB=0):
            self.assertEqual(self.upload_doc(cli, "ok.pdf", MINIMAL_PDF).status_code, 400)
        # virus-scan hook blocks before storage
        with self.assertRaisesMessage(LedgerError, "Virus"):
            svc.upload_document(self.company, filename="v.pdf", data=MINIMAL_PDF, user=self.portal_user, scanner=RejectAllScanner())
        self.assertEqual(Document.objects.count(), 0)

        # valid PDF succeeds & stored privately under MEDIA_ROOT/<company_id>/
        r = self.upload_doc(cli, "../dir/facture 1.pdf", MINIMAL_PDF)
        self.assertEqual(r.status_code, 200, r.content)
        doc_id = r.json()["id"]
        doc = Document.objects.get(pk=doc_id)
        self.assertTrue(doc.stored_path.startswith(f"{self.company.id}/"))
        self.assertTrue((Path(self.tmpdir) / doc.stored_path).is_file())
        # duplicate hash refused in same company
        r_dup = self.upload_doc(cli, "other_name.pdf", MINIMAL_PDF)
        self.assertEqual(r_dup.status_code, 400)
        self.assertIn("doublon", r_dup.json()["error"])
        # valid PNG & JPEG succeed
        self.assertEqual(self.upload_doc(cli, "receipt.png", MINIMAL_PNG).status_code, 200)
        self.assertEqual(self.upload_doc(cli, "photo.jpg", MINIMAL_JPG).status_code, 200)
        # audit recorded
        self.assertTrue(AuditLog.objects.filter(company=self.company, model="Document", action="CREATE").exists())


class ClientPortalIsolationTests(IneoBase):
    def test_client_user_cannot_access_other_company_or_any_ledger_endpoint(self):
        # Company B with its own document
        other = make_company(ice="006666666000011", name="Company B")
        other_user = User.objects.create_user("b@x.ma", "pw-long-enough-1")
        CompanyMembership.objects.create(user=other_user, company=other, role=Role.CLIENT_USER)
        doc_a = svc.upload_document(self.company, filename="a.pdf", data=MINIMAL_PDF, user=self.portal_user)
        doc_b = svc.upload_document(other, filename="b.pdf", data=MINIMAL_PDF + b"\n", user=other_user)

        # Anonymous -> 401
        self.assertEqual(Client().get(f"{self.url}/documents/").status_code, 401)
        self.assertEqual(Client().get(f"{self.url}/documents/{doc_a.id}/download/").status_code, 401)

        # Client A downloads A -> 200; cannot see or download B -> 404
        cli_a = self.as_user(self.portal_user)
        dl_a = cli_a.get(f"{self.url}/documents/{doc_a.id}/download/")
        self.assertEqual(dl_a.status_code, 200)
        self.assertEqual(dl_a.content, MINIMAL_PDF)
        self.assertEqual(dl_a["X-Content-Type-Options"], "nosniff")
        self.assertEqual(cli_a.get(f"/api/companies/{other.id}/ineo/documents/").status_code, 404)
        self.assertEqual(cli_a.get(f"/api/companies/{other.id}/ineo/documents/{doc_b.id}/download/").status_code, 404)
        self.assertEqual(cli_a.get(f"{self.url}/documents/{doc_b.id}/download/").status_code, 404)

        # Client A can comment on their own doc
        self.assertEqual(self.post(cli_a, f"{self.url}/documents/{doc_a.id}/comments/", {"body": "Bonjour"}).status_code, 200)

        # Client A MUST BE BLOCKED (403) on EVERY ledger, report, master, TVA, statement, payroll, & accountant-INEO endpoint
        blocked_gets = [
            f"{self.base}/entries/",
            f"{self.base}/trial-balance/",
            f"{self.base}/accounts/",
            f"{self.base}/journals/",
            f"{self.base}/dashboard/",
            f"{self.base}/reports/balance/",
            f"{self.base}/statements/compute/?kind=BILAN",
            f"{self.base}/payroll/employees/",
            f"{self.url}/settings/",
            "/api/ineo/pending/",
        ]
        for path in blocked_gets:
            with self.subTest(path=path):
                self.assertEqual(cli_a.get(path).status_code, 403)
        self.assertEqual(self.post(cli_a, f"{self.url}/documents/{doc_a.id}/reject/", {"reason": "x"}).status_code, 403)
        self.assertEqual(self.post(cli_a, f"{self.url}/documents/{doc_a.id}/propose-entry/", {}).status_code, 403)
        self.assertEqual(self.post(cli_a, f"{self.url}/documents/{doc_a.id}/assign/", {}).status_code, 403)

        # Outsider gets 404
        out = self.as_user(self.outsider)
        self.assertEqual(out.get(f"{self.url}/documents/").status_code, 404)
        self.assertEqual(out.get(f"{self.url}/documents/{doc_a.id}/download/").status_code, 404)


class WorkflowExtractionSuggestionTests(IneoBase):
    def test_validation_rules_suggestions_entry_lifecycle_and_notifications(self):
        sup = master.create_third_party(self.company, "FOURNISSEUR", "Fournisseur Atlas", ice="001234567000055", payment_term_days=45)
        tc20 = TaxCode.objects.get(company=self.company, code="DED20")
        # 2 previous validated entries on 6111 + DED20 -> frequency-based suggestion
        for k in (1, 2):
            ledger_svc.create_entry(
                self.company, self.ach, date(2026, 1, k), f"Achat prev {k}",
                [{"account": "6111", "debit": D("1000.00"), "tax_code": tc20, "third_party": sup},
                 {"account": tc20.account, "debit": D("200.00")},
                 {"account": sup.account, "credit": D("1200.00"), "third_party": sup}],
                document_ref=f"PREV-{k}", validate=True, user=self.expert)

        doc = svc.upload_document(self.company, filename="facture_atlas.pdf", data=MINIMAL_PDF,
                                  kind=Document.Kind.PURCHASE_INVOICE, user=self.portal_user)
        # Suggestion explains "2 écriture(s) validée(s)"
        sug = svc.suggest_imputation(self.company, doc, {"ice": "001234567000055"})
        self.assertTrue(sug["known_tiers"])
        self.assertEqual(sug["suggested_account"]["code"], "6111")
        self.assertEqual(sug["suggested_tax_code"]["code"], "DED20")
        self.assertIn("2 écriture(s) validée(s)", sug["explanation"])

        # Unknown supplier proposes creating tiers
        sug_unk = svc.suggest_imputation(self.company, doc, {"supplier_name": "Nouveau SARL", "ice": "009999999000099"})
        self.assertFalse(sug_unk["known_tiers"])
        self.assertTrue(sug_unk["propose_create_tiers"])

        # Extraction validation rules: bad ICE, HT+TVA!=TTC, unknown rate, outside FY, duplicate invoice number
        bad = svc.validate_extraction(self.company, doc, {
            "ice": "123", "invoice_date": "2020-01-01", "invoice_number": "PREV-1", "third_party": str(sup.id),
            "ht": "1000.00", "ttc": "1500.00", "tva_lines": [{"rate": "99.00", "tva": "200.00"}],
        })
        self.assertFalse(bad["valid"])
        joined = " | ".join(bad["errors"])
        self.assertIn("15 chiffres", joined)
        self.assertIn("Aucun exercice", joined)
        self.assertIn("99.00%", joined)
        self.assertIn("Incohérence", joined)
        self.assertIn("doublon", joined)

        # Valid extraction -> propose DRAFT entry (idempotent, balanced HT+TVA=TTC, due_date +45d)
        good_payload = {
            "third_party": str(sup.id), "supplier_name": sup.name, "ice": sup.ice,
            "invoice_number": "FA-2026-99", "invoice_date": "2026-03-10",
            "ht": "1000.00", "ttc": "1200.00", "account": "6111",
            "tva_lines": [{"rate": "20.00", "base": "1000.00", "tva": "200.00"}],
        }
        self.assertTrue(svc.validate_extraction(self.company, doc, good_payload)["valid"])
        e1 = svc.propose_entry(self.company, doc, good_payload, user=self.expert)
        self.assertEqual((e1.status, e1.source_module, e1.journal.code), (Entry.Status.DRAFT, Entry.Source.INEO, "ACH"))
        self.assertEqual(ledger_svc.entry_totals(e1), (D("1200.00"), D("1200.00")))
        tiers_ln = e1.lines.get(account=sup.account)
        self.assertEqual(tiers_ln.due_date, date(2026, 3, 10) + timedelta(days=45))
        # idempotent
        e2 = svc.propose_entry(self.company, doc, good_payload, user=self.expert)
        self.assertEqual(e1.pk, e2.pk)

        # Deleting the draft entry returns document to IN_TREATMENT and unlinks entry
        ledger_svc.delete_draft_entry(e1, user=self.expert)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.IN_TREATMENT)
        self.assertIsNone(doc.entry_id)

        # Re-propose, then validate -> doc automatically becomes POSTED + email sent
        mail.outbox.clear()
        e3 = svc.propose_entry(self.company, doc, good_payload, user=self.expert)
        ledger_svc.validate_entry(e3, user=self.expert)
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.POSTED)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("comptabilisée", mail.outbox[0].subject)

    def test_reject_notification_bank_statement_preview_and_pending_reminders(self):
        # Reject sends notification
        doc2 = svc.upload_document(self.company, filename="floue.jpg", data=MINIMAL_JPG, user=self.portal_user)
        mail.outbox.clear()
        with self.assertRaises(LedgerError):
            svc.reject_document(doc2, "  ")
        svc.reject_document(doc2, "Image illisible")
        doc2.refresh_from_db()
        self.assertEqual((doc2.status, doc2.rejection_reason), (Document.Status.REJECTED, "Image illisible"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("rejetée", mail.outbox[0].subject)

        # Bank statement document feeds Step 4 bank import preview
        cfg = bank.save_config(self.company, account_code="5141", journal_code="BQ1", bank_name="Test Bank", mapping={
            "date": "Date", "label": "Libellé", "reference": "Ref", "debit": "Débit", "credit": "Crédit", "date_format": "%d/%m/%Y"})
        stmt_csv = "Date;Libellé;Ref;Débit;Crédit\r\n15/03/2026;Virement client;V1;;1500,00\r\n".encode("utf-8")
        doc_stmt = svc.upload_document(self.company, filename="releve.csv", data=stmt_csv,
                                       kind=Document.Kind.BANK_STATEMENT, user=self.portal_user)
        prev = svc.bank_preview_from_document(self.company, doc_stmt, cfg.id)
        self.assertEqual(prev["summary"]["new"], 1)

        # Cabinet pending reminders count doc_stmt (RECEIVED)
        exp = self.as_user(self.expert)
        pend = exp.get("/api/ineo/pending/").json()
        self.assertEqual(pend[0]["pending"], 1)
        self.assertEqual(pend[0]["received"], 1)

        # OCR text heuristic parser works cleanly
        parsed = ocr.parse_ocr_text("Facture N° FA-778\nICE: 001234567000055\nDate: 15/03/2026")
        self.assertEqual((parsed.ice, parsed.invoice_date, parsed.invoice_number),
                         ("001234567000055", "2026-03-15", "FA-778"))
