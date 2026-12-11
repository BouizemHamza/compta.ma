"""Fixed assets. Legal/accounting parameters (families, durations, accounts, prorata convention) are DATA that the
expert edits; nothing here is a hard-coded legal rule."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import Company
from ledger.models import Account, Entry, EntryLine, FiscalYear, ZERO


class AssetSettings(models.Model):
    class Prorata(models.TextChoices):
        FULL_YEAR = "FULL_YEAR", "Année pleine (pas de prorata la première année)"
        MONTHS_12 = "MONTHS_12", "Mois entiers / 12 (le mois de mise en service compte en entier)"
        DAYS_365 = "DAYS_365", "Jours réels / 365 (du jour de mise en service inclus)"

    company = models.OneToOneField(Company, on_delete=models.PROTECT, related_name="asset_settings")
    prorata_convention = models.CharField(max_length=12, choices=Prorata.choices, default=Prorata.MONTHS_12,
                                          help_text="Convention provisoire : à confirmer par l'expert (voir OPEN_QUESTIONS).")
    disposal_proceeds_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                                  verbose_name="Compte produit de cession")
    disposal_nbv_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                             verbose_name="Compte valeur nette d'amortissement des immobilisations cédées")
    disposal_receivable_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                                    verbose_name="Compte créances sur cessions")

    def clean(self):
        for a in (self.disposal_proceeds_account, self.disposal_nbv_account, self.disposal_receivable_account):
            if a is not None and a.company_id != self.company_id:
                raise ValidationError("Un compte appartient à une autre société.")


class AssetFamily(models.Model):
    """Dated table: a family proposes defaults (method, duration, accounts); the asset keeps its own copy."""

    class Method(models.TextChoices):
        LINEAIRE = "LINEAIRE", "Linéaire"
        DEGRESSIF = "DEGRESSIF", "Dégressif (non disponible : coefficients à fournir)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="asset_families")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=150)
    default_method = models.CharField(max_length=10, choices=Method.choices, default=Method.LINEAIRE)
    default_duration_years = models.PositiveSmallIntegerField(null=True, blank=True)
    asset_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    depreciation_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    expense_account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code", "-valid_from"]
        constraints = [models.UniqueConstraint(fields=["company", "code", "valid_from"], name="uniq_asset_family_version")]

    def __str__(self):
        return f"{self.code} {self.label}"

    def clean(self):
        if self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError("La date de fin précède la date de début.")
        if self.default_duration_years is not None and not 1 <= self.default_duration_years <= 99:
            raise ValidationError("Durée par défaut invalide (1 à 99 ans).")
        for a in (self.asset_account, self.depreciation_account, self.expense_account):
            if a is not None and a.company_id != self.company_id:
                raise ValidationError("Un compte appartient à une autre société.")


class Asset(models.Model):
    class Status(models.TextChoices):
        ACTIF = "ACTIF", "En service"
        CEDE = "CEDE", "Cédée"
        REFORME = "REFORME", "Mise au rebut"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="assets")
    code = models.CharField(max_length=30)
    label = models.CharField(max_length=255)
    family = models.ForeignKey(AssetFamily, on_delete=models.PROTECT, related_name="assets")
    acquisition_date = models.DateField()
    in_service_date = models.DateField()
    acquisition_value = models.DecimalField(max_digits=15, decimal_places=2, help_text="Valeur d'acquisition HT")
    residual_value = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    method = models.CharField(max_length=10, choices=AssetFamily.Method.choices, default=AssetFamily.Method.LINEAIRE)
    duration_years = models.PositiveSmallIntegerField()
    asset_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    depreciation_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    expense_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    purchase_entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    purchase_line = models.OneToOneField(EntryLine, null=True, blank=True, on_delete=models.PROTECT, related_name="asset")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIF)
    disposal_date = models.DateField(null=True, blank=True)
    disposal_price = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="uniq_asset_code"),
            models.CheckConstraint(condition=Q(acquisition_value__gt=0), name="asset_value_positive"),
            models.CheckConstraint(condition=Q(residual_value__gte=0), name="asset_residual_nonneg"),
            models.CheckConstraint(condition=Q(duration_years__gte=1), name="asset_duration_positive"),
        ]

    def __str__(self):
        return f"{self.code} {self.label}"

    @property
    def depreciable_base(self):
        return self.acquisition_value - self.residual_value

    def clean(self):
        if self.in_service_date < self.acquisition_date:
            raise ValidationError("La mise en service précède l'acquisition.")
        if self.residual_value >= self.acquisition_value:
            raise ValidationError("La valeur résiduelle doit rester inférieure à la valeur d'acquisition.")
        for a, cls, name in ((self.asset_account, 2, "immobilisation"), (self.depreciation_account, 2, "amortissement"),
                             (self.expense_account, 6, "dotation")):
            if a.company_id != self.company_id:
                raise ValidationError("Un compte appartient à une autre société.")
            if a.account_class != cls:
                raise ValidationError(f"Le compte d'{name} doit être de classe {cls}.")


class DepreciationLine(models.Model):
    """One period of the plan. `entry` is set when the dotation has been posted (draft or validated)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(Asset, on_delete=models.CASCADE, related_name="plan")
    year_index = models.PositiveSmallIntegerField()
    period_start = models.DateField()
    period_end = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    cumulative = models.DecimalField(max_digits=15, decimal_places=2)
    entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["asset", "year_index"]
        constraints = [models.UniqueConstraint(fields=["asset", "year_index"], name="uniq_asset_plan_period")]
