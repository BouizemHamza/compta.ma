import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from core.models import Company, User, ice_validator

from .errors import LedgerError

ZERO = Decimal("0.00")
# columns that may change on a validated line: lettering and bank-reconciliation pointers (never amounts)
LETTERING_FIELDS = {"lettering", "lettering_id", "lettered_at", "bank_match", "bank_match_id"}
account_code_validator = RegexValidator(r"^\d{4,10}$", "Le code compte doit comporter 4 à 10 chiffres.")


class CompanyOwnedQuerySet(models.QuerySet):
    def for_company(self, company):
        return self.filter(company=company)


class FiscalYear(models.Model):
    """Exercice comptable. Dates are free (first exercise may be 6-24 months, not always calendar)."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Ouvert"
        PROVISIONALLY_CLOSED = "PROVISIONALLY_CLOSED", "Clôturé provisoirement"
        LOCKED = "LOCKED", "Verrouillé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="fiscal_years")
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.OPEN)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.UniqueConstraint(fields=["company", "start_date"], name="uniq_fy_company_start"),
            models.CheckConstraint(condition=Q(end_date__gt=models.F("start_date")), name="fy_end_after_start"),
        ]

    def __str__(self):
        return f"{self.company} {self.start_date:%d/%m/%Y}-{self.end_date:%d/%m/%Y}"

    @property
    def year(self):
        return self.end_date.year

    def contains(self, d):
        return self.start_date <= d <= self.end_date

    def clean(self):
        if self.start_date and self.end_date:
            if self.end_date <= self.start_date:
                raise ValidationError("La date de fin doit suivre la date de début.")
            overlap = FiscalYear.objects.filter(
                company_id=self.company_id, start_date__lte=self.end_date, end_date__gte=self.start_date
            ).exclude(pk=self.pk)
            if overlap.exists():
                raise ValidationError("Cet exercice chevauche un exercice existant.")


class Account(models.Model):
    class Type(models.TextChoices):
        GENERAL = "GENERAL"
        TIERS_FOURNISSEUR = "TIERS_FOURNISSEUR", "Fournisseur"
        TIERS_CLIENT = "TIERS_CLIENT", "Client"
        BANQUE = "BANQUE"
        CAISSE = "CAISSE"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="accounts")
    code = models.CharField(max_length=10, validators=[account_code_validator])
    label = models.CharField(max_length=255)
    account_class = models.PositiveSmallIntegerField(editable=False)
    account_type = models.CharField(max_length=20, choices=Type.choices, default=Type.GENERAL)
    is_reconcilable = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    default_analytic_section = models.ForeignKey(
        "AnalyticSection", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name="Section analytique par défaut")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_account_company_code")]

    def __str__(self):
        return f"{self.code} {self.label}"

    def clean(self):
        if self.default_analytic_section_id:
            if self.default_analytic_section.company_id != self.company_id:
                raise ValidationError("La section analytique appartient à une autre société.")
            cls = int(self.code[0]) if self.code and self.code[:1].isdigit() else 0
            if cls not in (6, 7):
                raise ValidationError("Une section analytique par défaut s'applique uniquement aux comptes de classe 6 ou 7.")

    def save(self, *args, **kwargs):
        self.account_class = int(self.code[0])  # class is always the first digit: cannot drift
        super().save(*args, **kwargs)


class Journal(models.Model):
    class Type(models.TextChoices):
        ACHATS = "ACHATS"
        VENTES = "VENTES"
        BANQUE = "BANQUE"
        CAISSE = "CAISSE"
        OD = "OD", "Opérations diverses"
        PAIE = "PAIE"
        A_NOUVEAUX = "AN", "À-nouveaux"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="journals")
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=100)
    journal_type = models.CharField(max_length=10, choices=Type.choices)
    counterpart_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Compte de contrepartie par défaut (ex. 5141 pour un journal de banque).")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_journal_company_code")]

    def __str__(self):
        return self.code


class ThirdParty(models.Model):
    """Tiers (client / fournisseur). Source of truth for ICE/IF used by TVA, RAS and délais de paiement."""

    class Kind(models.TextChoices):
        CLIENT = "CLIENT"
        FOURNISSEUR = "FOURNISSEUR"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="third_parties")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    name = models.CharField(max_length=255)
    ice = models.CharField(max_length=15, blank=True, validators=[ice_validator])
    identifiant_fiscal = models.CharField(max_length=20, blank=True)
    payment_term_days = models.PositiveSmallIntegerField(default=60)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="third_parties",
                                help_text="Compte auxiliaire (ex. 4411xxxx / 3421xxxx).")
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "third parties"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.account_id and self.account.company_id != self.company_id:
            raise ValidationError("Le compte appartient à une autre société.")


class TaxCode(models.Model):
    """TVA code carried by entry lines: this is what lets the TAX module derive returns from the ledger."""

    class Kind(models.TextChoices):
        COLLECTEE = "COLLECTEE", "TVA collectée"
        DEDUCTIBLE_CHARGES = "DEDUCTIBLE_CHARGES", "TVA déductible sur charges"
        DEDUCTIBLE_IMMOS = "DEDUCTIBLE_IMMOS", "TVA déductible sur immobilisations"
        EXONERE = "EXONERE", "Exonéré / hors champ"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tax_codes")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=100)
    rate = models.DecimalField(max_digits=5, decimal_places=2)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField(null=True, blank=True, help_text="Début de validité (vide = depuis toujours).")
    valid_to = models.DateField(null=True, blank=True, help_text="Fin de validité (vide = sans limite).")
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_taxcode_company_code")]

    def clean(self):
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError("La fin de validité précède le début.")
        if not (0 <= self.rate <= 100):
            raise ValidationError("Le taux doit être compris entre 0 et 100.")

    def __str__(self):
        return f"{self.code} ({self.rate}%)"


class LetteringGroup(models.Model):
    """A set of lines on one account that settle each other (invoice + payment)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="lettering_groups")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lettering_groups")
    code = models.CharField(max_length=10)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "account", "code"], name="uniq_lettering_code")]


class JournalSequence(models.Model):
    """Gapless counter per (journal, fiscal year). Row-locked when an entry is validated."""

    journal = models.ForeignKey(Journal, on_delete=models.CASCADE)
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.CASCADE)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["journal", "fiscal_year"], name="uniq_sequence")]


class EntryQuerySet(CompanyOwnedQuerySet):
    def delete(self):
        if self.filter(status=Entry.Status.VALIDATED).exists():
            raise LedgerError("Une écriture validée ne peut pas être supprimée.")
        return super().delete()

    def update(self, **kwargs):
        if self.filter(status=Entry.Status.VALIDATED).exists():
            raise LedgerError("Une écriture validée est immuable.")
        return super().update(**kwargs)


class Entry(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        VALIDATED = "VALIDATED", "Validée"

    class Source(models.TextChoices):
        MANUAL = "MANUAL"
        IMPORT = "IMPORT"
        INEO = "INEO"
        PAIE = "PAIE"
        TAX = "TAX"
        OPENING = "OPENING", "À-nouveaux"
        CLOSING = "CLOSING", "Écriture de clôture (classes 6/7)"
        LETTRAGE = "LETTRAGE", "Écart de lettrage"
        IMMO = "IMMO", "Immobilisations"
        REEVAL = "REEVAL", "Réévaluation devises"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="entries")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="entries")
    journal = models.ForeignKey(Journal, on_delete=models.PROTECT, related_name="entries")
    number = models.PositiveIntegerField(null=True, blank=True, editable=False,
                                         help_text="Numéro chronologique sans trou, attribué à la validation.")
    entry_date = models.DateField()
    document_ref = models.CharField(max_length=100, blank=True)
    description = models.TextField()
    source_module = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    source_ref = models.CharField(max_length=100, blank=True,
                                  help_text="Identifiant de l'objet source (ex. période de paie). Sert à l'idempotence.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    _allow_validation = False

    objects = EntryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "entries"
        ordering = ["entry_date", "number"]
        constraints = [
            models.UniqueConstraint(fields=["journal", "fiscal_year", "number"], name="uniq_entry_number",
                                    condition=Q(number__isnull=False)),
            models.UniqueConstraint(fields=["company", "source_module", "source_ref"], name="uniq_entry_source",
                                    condition=~Q(source_ref="")),
            models.CheckConstraint(
                condition=Q(status="DRAFT") | Q(number__isnull=False, validated_at__isnull=False),
                name="validated_entry_has_number"),
        ]
        indexes = [
            models.Index(fields=["company", "fiscal_year", "entry_date"]),
            models.Index(fields=["company"], condition=Q(status="DRAFT"), name="idx_entry_co_draft"),
            models.Index(
                fields=["company", "fiscal_year", "journal", "entry_date", "number"],
                name="idx_entry_co_fy_jnl_dt_num",
            ),
            models.Index(
                fields=["company", "fiscal_year", "entry_date", "id"],
                condition=Q(status="VALIDATED") & ~Q(source_module="CLOSING"),
                name="idx_entry_valid_fy_dt",
            ),
        ]

    def __str__(self):
        return f"{self.journal.code}/{self.number or 'brouillon'}"

    def clean(self):
        if self.company_id and self.fiscal_year_id and self.fiscal_year.company_id != self.company_id:
            raise ValidationError("L'exercice appartient à une autre société.")
        if self.company_id and self.journal_id and self.journal.company_id != self.company_id:
            raise ValidationError("Le journal appartient à une autre société.")
        if self.fiscal_year_id and self.entry_date and not self.fiscal_year.contains(self.entry_date):
            raise ValidationError("La date de l'écriture est hors de l'exercice.")

    def save(self, *args, **kwargs):
        if not self._state.adding and not self._allow_validation:
            old = Entry.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if old == self.Status.VALIDATED:
                raise LedgerError("Une écriture validée est immuable.")
        try:
            super().save(*args, **kwargs)
        finally:
            self._allow_validation = False  # single-use: only validate_entry() may set it

    def delete(self, *args, **kwargs):
        if self.status == self.Status.VALIDATED:
            raise LedgerError("Une écriture validée ne peut pas être supprimée.")
        return super().delete(*args, **kwargs)


class EntryLineQuerySet(CompanyOwnedQuerySet):
    def delete(self):
        if self.filter(entry__status=Entry.Status.VALIDATED).exists():
            raise LedgerError("Les lignes d'une écriture validée ne peuvent pas être supprimées.")
        return super().delete()

    def update(self, **kwargs):
        if self.filter(entry__status=Entry.Status.VALIDATED).exists() and not set(kwargs) <= LETTERING_FIELDS:
            raise LedgerError("Les lignes d'une écriture validée sont immuables (sauf lettrage).")
        return super().update(**kwargs)


class EntryLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="lines")
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    third_party = models.ForeignKey(ThirdParty, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveIntegerField(default=0, editable=False)
    debit = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    credit = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    label = models.CharField(max_length=255, blank=True)
    due_date = models.DateField(null=True, blank=True)
    tax_code = models.ForeignKey(TaxCode, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    currency_code = models.CharField(max_length=3, default="MAD")
    exchange_rate = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal("1"))
    foreign_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    lettering = models.ForeignKey(LetteringGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    lettered_at = models.DateTimeField(null=True, blank=True)
    bank_match = models.ForeignKey("BankMatch", null=True, blank=True, on_delete=models.PROTECT, related_name="lines",
                                   help_text="Pointage bancaire (rapprochement).")

    objects = EntryLineQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0)),
                name="line_one_side_positive"),
        ]
        indexes = [
            models.Index(fields=["company", "account"]),
            models.Index(fields=["company", "lettering"]),
            models.Index(fields=["company", "due_date"]),
            models.Index(fields=["entry", "position"], name="idx_line_entry_pos"),
            models.Index(
                fields=["company", "account", "entry"],
                condition=Q(lettering__isnull=True),
                name="idx_line_unlet_co_acc",
            ),
            models.Index(
                fields=["company", "third_party", "due_date"],
                condition=Q(lettering__isnull=True, third_party__isnull=False),
                name="idx_line_unlet_co_tp",
            ),
            models.Index(
                fields=["company", "account"],
                condition=Q(bank_match__isnull=True),
                name="idx_line_unrec_bank",
            ),
            models.Index(
                fields=["company", "tax_code"],
                condition=Q(tax_code__isnull=False),
                name="idx_line_co_tax",
            ),
        ]

    def save(self, *args, **kwargs):
        validated = self.entry.status == Entry.Status.VALIDATED
        if validated:
            uf = kwargs.get("update_fields")
            if self._state.adding or uf is None or not set(uf) <= LETTERING_FIELDS:
                raise LedgerError("Les lignes d'une écriture validée sont immuables (sauf lettrage).")
        else:
            self.company_id = self.entry.company_id
            for rel in ("account", "third_party", "tax_code"):
                obj = getattr(self, rel)
                if obj is not None and obj.company_id != self.company_id:
                    raise LedgerError(f"{rel}: appartient à une autre société.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.entry.status == Entry.Status.VALIDATED:
            raise LedgerError("Les lignes d'une écriture validée ne peuvent pas être supprimées.")
        return super().delete(*args, **kwargs)


class LedgerSettings(models.Model):
    """Per-company accounting parameters. The result accounts are NOT defaulted: they must be
    chosen from the validated CGNC chart (see docs/OPEN_QUESTIONS.md)."""

    company = models.OneToOneField(Company, on_delete=models.PROTECT, related_name="ledger_settings")
    result_profit_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte de résultat (bénéfice)")
    result_loss_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte de résultat (perte)")

    client_account_prefix = models.CharField(max_length=8, default="3421", validators=[RegexValidator(r"^\d{3,8}$", "3 à 8 chiffres.")],
                                             verbose_name="Préfixe des comptes clients")
    supplier_account_prefix = models.CharField(max_length=8, default="4411", validators=[RegexValidator(r"^\d{3,8}$", "3 à 8 chiffres.")],
                                               verbose_name="Préfixe des comptes fournisseurs")
    tiers_suffix_width = models.PositiveSmallIntegerField(default=4, verbose_name="Chiffres du numéro de tiers")
    lettering_tolerance = models.DecimalField(
        max_digits=15, decimal_places=2, default=ZERO, verbose_name="Tolérance de lettrage (MAD)",
        help_text="Écart maximal accepté pour lettrer des lignes qui ne soldent pas exactement. 0 = désactivé.")
    lettering_gain_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte d'écart de lettrage (gain)")
    lettering_loss_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte d'écart de lettrage (perte)")
    fx_conversion_asset_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte écart de conversion — Actif (perte latente)")
    fx_conversion_liability_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Compte écart de conversion — Passif (gain latent)")

    class Meta:
        verbose_name_plural = "ledger settings"

    def __str__(self):
        return f"Paramètres comptables {self.company}"

    def clean(self):
        for prefix in (self.client_account_prefix, self.supplier_account_prefix):
            if len(prefix) + self.tiers_suffix_width > 10:
                raise ValidationError("Préfixe + numéro de tiers : 10 chiffres maximum.")
        if not 1 <= self.tiers_suffix_width <= 6:
            raise ValidationError("Le numéro de tiers comporte 1 à 6 chiffres.")
        if self.lettering_tolerance is None or self.lettering_tolerance < 0:
            raise ValidationError("La tolérance de lettrage ne peut pas être négative.")
        for acc in (self.result_profit_account, self.result_loss_account, self.lettering_gain_account,
                    self.lettering_loss_account, self.fx_conversion_asset_account, self.fx_conversion_liability_account):
            if acc is not None and acc.company_id != self.company_id:
                raise ValidationError("Le compte appartient à une autre société.")


# ------------------------------------------------------------------ bank reconciliation
class BankAccountConfig(models.Model):
    """Links a bank ledger account + journal and stores how to read that bank's statement files
    (banks differ: the column mapping is DATA, never hard-coded).
    column_mapping keys: date, value_date, label, reference (header names), then EITHER debit + credit
    (debit = money out of the account, credit = money in) OR amount (signed, + = receipt); date_format (strptime)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="bank_configs")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="bank_configs")
    journal = models.ForeignKey(Journal, on_delete=models.PROTECT, related_name="+")
    bank_name = models.CharField(max_length=100)
    column_mapping = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "account"], name="uniq_bank_config_account")]

    def __str__(self):
        return f"{self.bank_name} ({self.account.code})"

    def clean(self):
        if self.account_id and self.account.company_id != self.company_id:
            raise ValidationError("Le compte appartient à une autre société.")
        if self.journal_id and self.journal.company_id != self.company_id:
            raise ValidationError("Le journal appartient à une autre société.")


class BankMatch(models.Model):
    """A reconciliation group: statement lines and ledger lines that settle each other (N to M)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    config = models.ForeignKey(BankAccountConfig, on_delete=models.PROTECT, related_name="matches")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")


class BankStatement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    config = models.ForeignKey(BankAccountConfig, on_delete=models.PROTECT, related_name="statements")
    period_start = models.DateField()
    period_end = models.DateField()
    opening_balance = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    closing_balance = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    source_filename = models.CharField(max_length=255, blank=True)
    imported_at = models.DateTimeField(auto_now_add=True)
    imported_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-period_end", "-imported_at"]


class BankStatementLine(models.Model):
    """amount is signed from the company's point of view: + = money received (ledger debit on the bank account)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    config = models.ForeignKey(BankAccountConfig, on_delete=models.PROTECT, related_name="statement_lines")
    statement = models.ForeignKey(BankStatement, on_delete=models.CASCADE, related_name="lines")
    date = models.DateField()
    value_date = models.DateField(null=True, blank=True)
    label = models.CharField(max_length=255, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    match = models.ForeignKey(BankMatch, null=True, blank=True, on_delete=models.PROTECT, related_name="statement_lines")
    entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                              help_text="Écriture (brouillon) créée depuis cette ligne.")

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["config", "date", "amount"])]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="bank_line_nonzero")]


# ------------------------------------------------------------------ analytic accounting
class AnalyticAxis(models.Model):
    """Analytic axis (e.g. Projet, Agence, Centre de coût)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="analytic_axes")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_analytic_axis_code")]

    def __str__(self):
        return f"{self.code} {self.label}"


class AnalyticSection(models.Model):
    """Analytic section belonging to an axis."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="analytic_sections")
    axis = models.ForeignKey(AnalyticAxis, on_delete=models.PROTECT, related_name="sections")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["axis__code", "code"]
        constraints = [models.UniqueConstraint(fields=["company", "axis", "code"], name="uniq_analytic_section_code")]

    def clean(self):
        if self.axis_id and self.axis.company_id != self.company_id:
            raise ValidationError("L'axe analytique appartient à une autre société.")

    def __str__(self):
        return f"{self.code} {self.label}"


class VentilationKey(models.Model):
    """Reusable percentage distribution template across sections of one axis (sums to 100%)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="ventilation_keys")
    axis = models.ForeignKey(AnalyticAxis, on_delete=models.PROTECT, related_name="ventilation_keys")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_ventilation_key_code")]

    def clean(self):
        if self.axis_id and self.axis.company_id != self.company_id:
            raise ValidationError("L'axe analytique appartient à une autre société.")

    def __str__(self):
        return f"{self.code} {self.label}"


class VentilationKeyLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)
    key = models.ForeignKey(VentilationKey, on_delete=models.CASCADE, related_name="lines")
    section = models.ForeignKey(AnalyticSection, on_delete=models.PROTECT, related_name="+")
    percentage = models.DecimalField(max_digits=7, decimal_places=4)

    class Meta:
        ordering = ["section__code"]
        constraints = [
            models.UniqueConstraint(fields=["key", "section"], name="uniq_ventilation_key_section"),
            models.CheckConstraint(condition=Q(percentage__gt=0, percentage__lte=100), name="ventilation_pct_range"),
        ]

    def save(self, *args, **kwargs):
        self.company_id = self.key.company_id
        super().save(*args, **kwargs)


class AnalyticSplitQuerySet(CompanyOwnedQuerySet):
    def delete(self):
        if self.filter(entry_line__entry__status=Entry.Status.VALIDATED).exists():
            raise LedgerError("La ventilation analytique d'une écriture validée ne peut pas être supprimée.")
        return super().delete()

    def update(self, **kwargs):
        if self.filter(entry_line__entry__status=Entry.Status.VALIDATED).exists():
            raise LedgerError("La ventilation analytique d'une écriture validée est immuable.")
        return super().update(**kwargs)


class AnalyticSplit(models.Model):
    """Split of a class 6/7 entry line onto an analytic section. Immutable once the entry is VALIDATED
    (enforced in Python here AND by PostgreSQL trigger in migration 0010)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)
    entry_line = models.ForeignKey(EntryLine, on_delete=models.CASCADE, related_name="analytic_splits")
    section = models.ForeignKey(AnalyticSection, on_delete=models.PROTECT, related_name="splits")
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    percentage = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)

    objects = AnalyticSplitQuerySet.as_manager()

    class Meta:
        ordering = ["section__axis__code", "section__code"]
        constraints = [
            models.UniqueConstraint(fields=["entry_line", "section"], name="uniq_analytic_split_line_section"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="analytic_split_amount_positive"),
        ]
        indexes = [
            models.Index(fields=["company", "section"]),
            models.Index(fields=["company", "entry_line"]),
        ]

    def save(self, *args, **kwargs):
        if self.entry_line.entry.status == Entry.Status.VALIDATED:
            raise LedgerError("La ventilation analytique d'une écriture validée est immuable.")
        if not self._state.adding:
            old_status = AnalyticSplit.objects.filter(pk=self.pk).values_list("entry_line__entry__status", flat=True).first()
            if old_status == Entry.Status.VALIDATED:
                raise LedgerError("La ventilation analytique d'une écriture validée est immuable.")
        self.company_id = self.entry_line.company_id
        if self.section.company_id != self.company_id:
            raise LedgerError("La section analytique appartient à une autre société.")
        if self.entry_line.account.account_class not in (6, 7):
            raise LedgerError("La ventilation analytique s'applique uniquement aux comptes de classe 6 ou 7.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.entry_line.entry.status == Entry.Status.VALIDATED:
            raise LedgerError("La ventilation analytique d'une écriture validée ne peut pas être supprimée.")
        return super().delete(*args, **kwargs)


# ------------------------------------------------------------------ multi-currency
currency_code_validator = RegexValidator(r"^[A-Z]{3}$", "Le code devise doit comporter 3 lettres majuscules (ex. EUR, USD).")


class Currency(models.Model):
    """Foreign currencies as DATA per company (MAD stays the accounting truth)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="currencies")
    code = models.CharField(max_length=3, validators=[currency_code_validator])
    label = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="uniq_currency_company_code")]

    def __str__(self):
        return f"{self.code} — {self.label}"


class ExchangeRate(models.Model):
    """Dated exchange rate: 1 unit of `currency` = `rate` MAD. Precision up to 6 decimals, Decimal only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="exchange_rates")
    currency = models.ForeignKey(Currency, on_delete=models.PROTECT, related_name="rates")
    rate_date = models.DateField()
    rate = models.DecimalField(max_digits=12, decimal_places=6)
    source = models.CharField(max_length=100, blank=True, default="")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-rate_date", "currency__code"]
        constraints = [
            models.UniqueConstraint(fields=["company", "currency", "rate_date"], name="uniq_fx_rate_date"),
            models.CheckConstraint(condition=Q(rate__gt=0), name="fx_rate_positive"),
        ]
        indexes = [models.Index(fields=["company", "currency", "rate_date"])]

    def clean(self):
        if self.currency_id and self.currency.company_id != self.company_id:
            raise ValidationError("La devise appartient à une autre société.")
        if self.rate is not None and self.rate <= 0:
            raise ValidationError("Le taux de change doit être strictement positif.")

    def __str__(self):
        return f"{self.currency.code} {self.rate_date}: {self.rate}"
