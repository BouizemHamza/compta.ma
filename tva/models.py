"""TVA declarations: engine models. Account numbers and the prorata rate are company DATA (settings), never
hard-coded - the documents we received disagree on them (see docs/OPEN_QUESTIONS Q12, Q21*)."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import Company
from ledger.models import Account, Entry, TaxCode, ThirdParty, ZERO


class TvaSettings(models.Model):
    """Accounts used to clear the period's TVA into a payable/credit position. PLACEHOLDER in the demo: the
    documents disagree (4456/3456 vs other numbers) - the expert must confirm."""

    company = models.OneToOneField(Company, on_delete=models.PROTECT, related_name="tva_settings")
    account_due = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                    verbose_name="Compte TVA due (État, TVA due)")
    account_credit = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                       verbose_name="Compte crédit de TVA (État, crédit de TVA)")
    prorata_enabled = models.BooleanField(default=False, help_text="Applique le prorata de déduction annuel aux charges.")

    def clean(self):
        for a in (self.account_due, self.account_credit):
            if a is not None and a.company_id != self.company_id:
                raise ValidationError("Un compte appartient à une autre société.")


class TvaProrataRate(models.Model):
    """Annual prorata de déduction (%), dated data: the expert enters it once computed from the previous year."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tva_prorata_rates")
    year = models.PositiveSmallIntegerField()
    percentage = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        ordering = ["-year"]
        constraints = [models.UniqueConstraint(fields=["company", "year"], name="uniq_prorata_year"),
                       models.CheckConstraint(condition=Q(percentage__gte=0, percentage__lte=100), name="prorata_0_100")]

    def __str__(self):
        return f"{self.year}: {self.percentage}%"


class TvaDeclaration(models.Model):
    """One period's declaration. Regime and periodicity are snapshotted from the company at creation time, so a
    later change of company setting never alters a past declaration."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        VALIDATED = "VALIDATED", "Validée"
        FILED = "FILED", "Déposée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tva_declarations")
    period_start = models.DateField()
    period_end = models.DateField()
    regime = models.CharField(max_length=12, choices=Company.TvaRegime.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    collectee = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    deductible_charges = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    deductible_immos = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    credit_reported = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO,
                                          help_text="Crédit de TVA reporté de la déclaration précédente.")
    tva_due = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    credit_carried = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO,
                                         help_text="Crédit de TVA à reporter sur la déclaration suivante.")
    entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    validated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_start"]
        constraints = [models.UniqueConstraint(fields=["company", "period_start"], name="uniq_tva_period")]

    def __str__(self):
        return f"TVA {self.period_start:%Y-%m} - {self.period_end:%Y-%m}"

    @property
    def net_before_credit(self):
        return self.collectee - self.deductible_charges - self.deductible_immos


class TvaDeclarationItem(models.Model):
    """Snapshot line used by a declaration: one row per (source entry or TVA-seule invoice) x tax code, so a later
    change to the ledger or to a tax code never alters a validated declaration."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    declaration = models.ForeignKey(TvaDeclaration, on_delete=models.CASCADE, related_name="items")
    source_entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    source_invoice = models.ForeignKey("TvaOnlyInvoice", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kind = models.CharField(max_length=20, choices=TaxCode.Kind.choices)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    third_party_name = models.CharField(max_length=255, blank=True)
    third_party_ice = models.CharField(max_length=15, blank=True)
    third_party_if = models.CharField(max_length=20, blank=True)
    document_ref = models.CharField(max_length=100, blank=True)
    document_date = models.DateField()
    account = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+",
                                help_text="Compte du code TVA au moment du calcul (figé pour la déclaration).")
    base = models.DecimalField(max_digits=15, decimal_places=2)
    tva_amount = models.DecimalField(max_digits=15, decimal_places=2)
    fraction = models.DecimalField(max_digits=6, decimal_places=4, default=1,
                                   help_text="Part de la pièce reconnue dans cette période (régime encaissement, paiement partiel).")

    class Meta:
        ordering = ["document_date"]


class TvaOnlyInvoice(models.Model):
    """TVA-seule mode: a client without full bookkeeping. No ledger entry is ever created from this model."""

    class Kind(models.TextChoices):
        VENTE = "VENTE", "Vente"
        ACHAT = "ACHAT", "Achat"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tva_only_invoices")
    kind = models.CharField(max_length=5, choices=Kind.choices)
    third_party_name = models.CharField(max_length=255)
    third_party_ice = models.CharField(max_length=15, blank=True)
    third_party_if = models.CharField(max_length=20, blank=True)
    number = models.CharField(max_length=50)
    invoice_date = models.DateField()
    ht = models.DecimalField(max_digits=15, decimal_places=2)
    tax_code = models.ForeignKey(TaxCode, on_delete=models.PROTECT, related_name="+")
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    tva_amount = models.DecimalField(max_digits=15, decimal_places=2)
    payment_date = models.DateField(null=True, blank=True, help_text="Vide = non réglée (non comptée en régime encaissement).")
    payment_mode = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-invoice_date"]
        constraints = [models.UniqueConstraint(fields=["company", "kind", "number", "invoice_date"], name="uniq_tva_only_invoice")]

    def __str__(self):
        return f"{self.number} {self.third_party_name}"

    @property
    def ttc(self):
        return self.ht + self.tva_amount
