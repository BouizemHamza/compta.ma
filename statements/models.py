"""Financial statements: EDITABLE mapping tables (templates + lines) and the user's fiscal-result adjustments.

The official CGNC layouts and DGI liasse cell mappings were NOT provided: the tables ship EMPTY. A clearly labelled
PLACEHOLDER template (statements/data/placeholder_template.json) exists for tests/demo only (see docs/OPEN_QUESTIONS Q22+)."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from core.models import Company
from ledger.models import FiscalYear, ZERO


class StatementTemplate(models.Model):
    class Kind(models.TextChoices):
        BILAN = "BILAN", "Bilan"
        CPC = "CPC", "Compte de produits et charges"
        ESG = "ESG", "État des soldes de gestion"
        TFR = "TFR", "Tableau de financement (TFR)"
        FINANCEMENT = "FINANCEMENT", "Tableau de financement"
        ETIC = "ETIC", "ETIC"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="statement_templates")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    accounting_model = models.CharField(max_length=10, choices=Company.AccountingModel.choices,
                                        default=Company.AccountingModel.NORMAL)
    name = models.CharField(max_length=120)
    version = models.CharField(max_length=20, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    is_placeholder = models.BooleanField(default=False, help_text="Modèle fictif (tests/démo) : ne PAS utiliser pour une liasse réelle.")
    source_note = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "accounting_model", "-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["company", "kind", "accounting_model", "valid_from"], name="uniq_stmt_template_start"),
            models.CheckConstraint(condition=Q(valid_to__isnull=True) | Q(valid_to__gte=F("valid_from")), name="stmt_tpl_to_after_from"),
        ]

    def __str__(self):
        return f"{self.kind} {self.accounting_model} {self.version or self.valid_from}"


class StatementLine(models.Model):
    class Side(models.TextChoices):
        NONE = "", "-"
        ACTIF = "ACTIF", "Actif"
        PASSIF = "PASSIF", "Passif"

    class Role(models.TextChoices):
        NONE = "", "-"
        TOTAL_ACTIF = "TOTAL_ACTIF", "Total actif (contrôle bilan)"
        TOTAL_PASSIF = "TOTAL_PASSIF", "Total passif (contrôle bilan)"
        RESULT = "RESULT", "Résultat (contrôle avec le grand livre)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="statement_lines")
    template = models.ForeignKey(StatementTemplate, on_delete=models.CASCADE, related_name="lines")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=200)
    order = models.PositiveIntegerField(default=0)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    side = models.CharField(max_length=6, choices=Side.choices, blank=True, default="")
    role = models.CharField(max_length=12, choices=Role.choices, blank=True, default="")
    formula = models.TextField(blank=True, default="", help_text="Expression sûre (voir statements/formula.py). Vide = ligne de titre.")

    class Meta:
        ordering = ["template", "order", "code"]
        constraints = [models.UniqueConstraint(fields=["template", "code"], name="uniq_stmt_line_code")]

    def clean(self):
        if self.template_id and self.company_id != self.template.company_id:
            raise ValidationError("Le modèle appartient à une autre société.")

    def __str__(self):
        return f"{self.code} {self.label}"


class FiscalResultItem(models.Model):
    """Réintégration / déduction typed by the user to go from the accounting result to the fiscal result."""

    class Kind(models.TextChoices):
        REINTEGRATION = "REINTEGRATION", "Réintégration"
        DEDUCTION = "DEDUCTION", "Déduction"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="fiscal_result_items")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="fiscal_result_items")
    kind = models.CharField(max_length=14, choices=Kind.choices)
    label = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    note = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="fiscal_item_amount_positive")]
