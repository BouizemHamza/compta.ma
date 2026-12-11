"""INEO (pre-accounting, OCR, client portal) models.
Files are stored privately under MEDIA_ROOT/<company_id>/ and NEVER served by a static URL."""
import uuid
from decimal import Decimal

from django.db import models

from core.models import Company, User
from ledger.models import CompanyOwnedQuerySet, Entry


class IneoSettings(models.Model):
    class OcrMode(models.TextChoices):
        MANUAL = "MANUAL", "Saisie manuelle (par défaut)"
        TESSERACT = "TESSERACT", "Tesseract OCR local (optionnel)"
        EXTERNAL = "EXTERNAL", "API externe (désactivée — non configurée)"

    company = models.OneToOneField(Company, on_delete=models.PROTECT, related_name="ineo_settings")
    ocr_engine = models.CharField(max_length=16, choices=OcrMode.choices, default=OcrMode.MANUAL)
    external_ocr_provider = models.CharField(max_length=80, blank=True, default="",
                                             help_text="Emplacement réservé pour un futur fournisseur OCR externe (aucun appel externe actif).")
    amount_tolerance = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.05"),
                                           help_text="Tolérance maximale (MAD) pour le contrôle HT + TVA = TTC.")
    notify_on_reject = models.BooleanField(default=True)
    notify_on_post = models.BooleanField(default=True)

    def __str__(self):
        return f"Paramètres INEO {self.company}"


class Document(models.Model):
    class Kind(models.TextChoices):
        PURCHASE_INVOICE = "PURCHASE_INVOICE", "Facture d'achat"
        SALES_INVOICE = "SALES_INVOICE", "Facture de vente"
        BANK_STATEMENT = "BANK_STATEMENT", "Relevé bancaire"
        EXPENSE = "EXPENSE", "Note de frais"
        OTHER = "OTHER", "Autre pièce"

    class Status(models.TextChoices):
        RECEIVED = "RECEIVED", "Reçue"
        IN_TREATMENT = "IN_TREATMENT", "En traitement"
        POSTED = "POSTED", "Comptabilisée"
        REJECTED = "REJECTED", "Rejetée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="ineo_documents")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="uploaded_documents")
    assigned_to = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="assigned_documents")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.PURCHASE_INVOICE)
    original_filename = models.CharField(max_length=255)
    stored_path = models.CharField(max_length=500)
    content_type = models.CharField(max_length=100, default="application/octet-stream")
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RECEIVED)
    rejection_reason = models.TextField(blank=True, default="")
    extracted_data = models.JSONField(default=dict, blank=True)
    entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="ineo_documents")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["company", "sha256"], name="uniq_ineo_doc_company_hash"),
        ]
        indexes = [
            models.Index(fields=["company", "status", "created_at"]),
            models.Index(fields=["company", "kind"]),
        ]

    def __str__(self):
        return f"{self.original_filename} ({self.status})"


class DocumentComment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["created_at"]
