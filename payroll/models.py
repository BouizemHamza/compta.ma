"""Payroll (PAIE) data models.

LEGAL DATA WARNING: ALL legal rates, brackets, ceilings, frais professionnels rules, family deductions,
ancienneté scale, overtime rates, and accounting mappings are DATED/EDITABLE DATA with an explicit
status (`CHECK` until confirmed by the expert-comptable against official texts; `PLACEHOLDER` in tests).
Nothing is hard-coded as legal truth."""
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from core.models import Company, User
from ledger.errors import LedgerError
from ledger.models import Account, CompanyOwnedQuerySet, Entry, ZERO


class Employee(models.Model):
    class ContractType(models.TextChoices):
        CDI = "CDI", "CDI"
        CDD = "CDD", "CDD"
        ANAPEC = "ANAPEC", "ANAPEC / Insertion"
        STAGE = "STAGE", "Stage"

    class FamilyStatus(models.TextChoices):
        CELIBATAIRE = "CELIBATAIRE", "Célibataire"
        MARIE = "MARIE", "Marié(e)"
        DIVORCE = "DIVORCE", "Divorcé(e)"
        VEUF = "VEUF", "Veuf / Veuve"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="employees")
    matricule = models.CharField(max_length=30)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    cin = models.CharField(max_length=30, blank=True, default="")
    cnss_number = models.CharField(max_length=30, blank=True, default="")
    hire_date = models.DateField()
    termination_date = models.DateField(null=True, blank=True)
    contract_type = models.CharField(max_length=12, choices=ContractType.choices, default=ContractType.CDI)
    family_status = models.CharField(max_length=15, choices=FamilyStatus.choices, default=FamilyStatus.CELIBATAIRE)
    dependents_count = models.PositiveSmallIntegerField(default=0, help_text="Personnes à charge (conjoint + enfants) pour la déduction IR.")
    bank_name = models.CharField(max_length=100, blank=True, default="")
    rib = models.CharField(max_length=34, blank=True, default="")
    base_salary = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    cimr_rate_employee = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    cimr_rate_employer = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["last_name", "first_name", "matricule"]
        constraints = [
            models.UniqueConstraint(fields=["company", "matricule"], name="uniq_employee_matricule"),
            models.CheckConstraint(condition=Q(base_salary__gte=0), name="emp_base_nonneg"),
            models.CheckConstraint(condition=Q(termination_date__isnull=True) | Q(termination_date__gte=F("hire_date")),
                                   name="emp_term_after_hire"),
        ]

    @property
    def full_name(self):
        return f"{self.last_name} {self.first_name}".strip()

    def __str__(self):
        return f"{self.matricule} — {self.full_name}"


class SalaryElement(models.Model):
    """Recurring contract rubrics attached to an employee (primes, indemnités, avantages, retenues)."""

    class Kind(models.TextChoices):
        PRIME = "PRIME", "Prime"
        INDEMNITE = "INDEMNITE", "Indemnité"
        AVANTAGE = "AVANTAGE", "Avantage en nature"
        RETENUE = "RETENUE", "Retenue récurrente"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="salary_elements")
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="elements")
    code = models.CharField(max_length=30)
    label = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PRIME)
    amount = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    formula = models.CharField(max_length=255, blank=True, default="",
                               help_text="Optionnel : formule sûre (BASE, PRORATED_BASE, DAYS, HOURS ; pas d'eval).")
    is_taxable = models.BooleanField(default=True, help_text="Soumis à l'IR.")
    is_cnss_subject = models.BooleanField(default=True, help_text="Soumis à la CNSS / AMO.")
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["employee", "code"], name="uniq_emp_element_code")]

    def clean(self):
        if self.employee_id and self.employee.company_id != self.company_id:
            raise ValidationError("Le salarié appartient à une autre société.")


class PayrollParameterSet(models.Model):
    """Dated, versioned legal payroll parameters. Status stays CHECK until confirmed by the expert-comptable."""

    class Status(models.TextChoices):
        CHECK = "CHECK", "À confirmer (CHECK)"
        CONFIRMED = "CONFIRMED", "Confirmé"
        PLACEHOLDER = "PLACEHOLDER", "Fictif (tests)"

    class IrMethod(models.TextChoices):
        ANNUAL = "ANNUAL", "Barème annuel (net imposable × 12)"
        MONTHLY = "MONTHLY", "Barème mensuel direct"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payroll_parameter_sets")
    name = models.CharField(max_length=120)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CHECK)
    source_note = models.CharField(max_length=400, blank=True, default="")

    # Social contributions (all percentages as 0..100, amounts in MAD)
    cnss_employee_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("4.480"))
    cnss_employer_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("8.980"))
    cnss_ceiling = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("6000.00"))
    af_employer_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("6.400"))
    amo_employee_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("2.260"))
    amo_employer_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("4.110"))
    tfp_employer_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1.600"))
    smig_monthly = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("3111.39"))
    working_days_per_month = models.PositiveSmallIntegerField(default=26)
    working_hours_per_month = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("191.00"))

    # Frais professionnels (dated two-tier rule)
    frais_pro_rate_low = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("35.000"))
    frais_pro_threshold_annual = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("78000.00"))
    frais_pro_rate_high = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("25.000"))
    frais_pro_cap_annual = models.DecimalField(max_digits=15, decimal_places=2, default=Decimal("35000.00"))

    # Family deduction
    family_deduction_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("50.00"))
    family_deduction_max_persons = models.PositiveSmallIntegerField(default=6)

    # IR brackets & method: JSON list [{"up_to": "40000.00"|null, "rate": "0.00", "deduction": "0.00"}, ...]
    ir_method = models.CharField(max_length=10, choices=IrMethod.choices, default=IrMethod.ANNUAL)
    ir_brackets = models.JSONField(default=list)

    # Ancienneté scale: JSON list [{"min_years": 2, "rate": "5.00"}, ...]
    anciennete_scale = models.JSONField(default=list)

    # Overtime multipliers (1.25 = +25%, 1.50 = +50%, 2.00 = +100%)
    overtime_25_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("1.25"))
    overtime_50_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("1.50"))
    overtime_100_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("2.00"))

    created_at = models.DateTimeField(auto_now_add=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["company", "valid_from"], name="uniq_payroll_param_start"),
            models.CheckConstraint(condition=Q(valid_to__isnull=True) | Q(valid_to__gte=F("valid_from")),
                                   name="payroll_param_to_after_from"),
        ]

    def __str__(self):
        return f"{self.name} ({self.valid_from} -> {self.valid_to or '…'}) [{self.status}]"


class PayrollPeriod(models.Model):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Ouverte"
        CALCULATED = "CALCULATED", "Calculée"
        VALIDATED = "VALIDATED", "Validée"
        POSTED = "POSTED", "Comptabilisée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payroll_periods")
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    entry = models.ForeignKey(Entry, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-year", "-month"]
        constraints = [
            models.UniqueConstraint(fields=["company", "year", "month"], name="uniq_payroll_period"),
            models.CheckConstraint(condition=Q(month__gte=1, month__lte=12), name="payroll_month_1_12"),
        ]

    def __str__(self):
        return f"Paie {self.month:02d}/{self.year}"


class EmployeeAdvance(models.Model):
    """Avance ou prêt accordé au salarié avec échéancier mensuel."""

    class Kind(models.TextChoices):
        AVANCE = "AVANCE", "Avance sur salaire"
        PRET = "PRET", "Prêt personnel"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="employee_advances")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="advances")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.AVANCE)
    label = models.CharField(max_length=150)
    grant_date = models.DateField()
    total_amount = models.DecimalField(max_digits=15, decimal_places=2)
    monthly_installment = models.DecimalField(max_digits=15, decimal_places=2)
    remaining_amount = models.DecimalField(max_digits=15, decimal_places=2)
    start_year = models.PositiveSmallIntegerField()
    start_month = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-grant_date"]
        constraints = [
            models.CheckConstraint(condition=Q(total_amount__gt=0, monthly_installment__gt=0, remaining_amount__gte=0),
                                   name="advance_amounts_valid"),
        ]


class PayrollVariable(models.Model):
    """Monthly variable elements for one employee in one period."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payroll_variables")
    period = models.ForeignKey(PayrollPeriod, on_delete=models.CASCADE, related_name="variables")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="variables")
    worked_days = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    unpaid_absence_days = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    paid_leave_days = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    overtime_25_hours = models.DecimalField(max_digits=6, decimal_places=2, default=ZERO)
    overtime_50_hours = models.DecimalField(max_digits=6, decimal_places=2, default=ZERO)
    overtime_100_hours = models.DecimalField(max_digits=6, decimal_places=2, default=ZERO)
    bonus_taxable = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    bonus_exempt = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    advance_deduction = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True,
                                            help_text="Laisser vide pour calculer automatiquement depuis les avances/prêts actifs.")
    is_stc = models.BooleanField(default=False, help_text="Solde de tout compte (départ).")
    stc_leave_indemnity = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO,
                                              help_text="Indemnité compensatrice de congés payés (imposable / CNSS).")
    stc_severance_exempt = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO,
                                               help_text="Indemnité de licenciement / départ exonérée.")
    note = models.CharField(max_length=255, blank=True, default="")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["period", "employee"], name="uniq_payroll_var_period_emp")]


class PayslipQuerySet(CompanyOwnedQuerySet):
    def delete(self):
        if self.filter(status=Payslip.Status.VALIDATED).exists():
            raise LedgerError("Un bulletin de paie validé ne peut pas être supprimé.")
        return super().delete()

    def update(self, **kwargs):
        if self.filter(status=Payslip.Status.VALIDATED).exists():
            raise LedgerError("Un bulletin de paie validé est immuable.")
        return super().update(**kwargs)


class Payslip(models.Model):
    """Calculated payslip for one employee in one period. Immutable once VALIDATED (Python + PG trigger)."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Brouillon"
        VALIDATED = "VALIDATED", "Validé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payslips")
    period = models.ForeignKey(PayrollPeriod, on_delete=models.PROTECT, related_name="payslips")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payslips")
    parameter_set = models.ForeignKey(PayrollParameterSet, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    gross_salary = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    gross_taxable = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    cnss_base = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    cnss_employee = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    amo_employee = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    cimr_employee = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    frais_pro = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    net_taxable = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    ir_gross = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    family_deduction = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    ir_net = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    advances_deducted = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    net_to_pay = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)

    cnss_employer = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    af_employer = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    amo_employer = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    tfp_employer = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    cimr_employer = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    employer_cost = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)

    breakdown = models.JSONField(default=dict, blank=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    _allow_validation = False
    objects = PayslipQuerySet.as_manager()

    class Meta:
        ordering = ["employee__last_name", "employee__first_name"]
        constraints = [models.UniqueConstraint(fields=["period", "employee"], name="uniq_payslip_period_emp")]

    def save(self, *args, **kwargs):
        if not self._state.adding and not self._allow_validation:
            old = Payslip.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if old == self.Status.VALIDATED:
                raise LedgerError("Un bulletin de paie validé est immuable.")
        try:
            super().save(*args, **kwargs)
        finally:
            self._allow_validation = False

    def delete(self, *args, **kwargs):
        if self.status == self.Status.VALIDATED:
            raise LedgerError("Un bulletin de paie validé ne peut pas être supprimé.")
        return super().delete(*args, **kwargs)


class PayslipLineQuerySet(CompanyOwnedQuerySet):
    def delete(self):
        if self.filter(payslip__status=Payslip.Status.VALIDATED).exists():
            raise LedgerError("Les lignes d'un bulletin validé ne peuvent pas être supprimées.")
        return super().delete()

    def update(self, **kwargs):
        if self.filter(payslip__status=Payslip.Status.VALIDATED).exists():
            raise LedgerError("Les lignes d'un bulletin validé sont immuables.")
        return super().update(**kwargs)


class PayslipLine(models.Model):
    class Category(models.TextChoices):
        GAIN = "GAIN", "Gain"
        COTISATION_SAL = "COTISATION_SAL", "Cotisation salariale"
        IMPOT = "IMPOT", "Impôt (IR)"
        RETENUE = "RETENUE", "Retenue / avance"
        COTISATION_PAT = "COTISATION_PAT", "Charge patronale"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)
    payslip = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name="lines")
    order = models.PositiveSmallIntegerField(default=0)
    code = models.CharField(max_length=30)
    label = models.CharField(max_length=150)
    category = models.CharField(max_length=16, choices=Category.choices)
    base = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    rate = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    employee_amount = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    employer_amount = models.DecimalField(max_digits=15, decimal_places=2, default=ZERO)
    objects = PayslipLineQuerySet.as_manager()

    class Meta:
        ordering = ["order", "id"]

    def save(self, *args, **kwargs):
        if self.payslip.status == Payslip.Status.VALIDATED:
            raise LedgerError("Les lignes d'un bulletin validé sont immuables.")
        self.company_id = self.payslip.company_id
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.payslip.status == Payslip.Status.VALIDATED:
            raise LedgerError("Les lignes d'un bulletin validé ne peuvent pas être supprimées.")
        return super().delete(*args, **kwargs)


class PayrollAccountMapping(models.Model):
    """Configurable rubric -> CGNC account mapping per company. Status CHECK until confirmed by the expert."""

    class Rubric(models.TextChoices):
        SALAIRE_BRUT = "SALAIRE_BRUT", "Rémunérations brutes (6171x)"
        CHARGES_CNSS_PAT = "CHARGES_CNSS_PAT", "Charges patronales CNSS (6174x)"
        CHARGES_AF_PAT = "CHARGES_AF_PAT", "Allocations familiales patronales (6174x)"
        CHARGES_AMO_PAT = "CHARGES_AMO_PAT", "Charges patronales AMO (6174x)"
        CHARGES_TFP_PAT = "CHARGES_TFP_PAT", "Taxe de formation professionnelle (6174x)"
        CHARGES_CIMR_PAT = "CHARGES_CIMR_PAT", "Charges patronales CIMR (6174x)"
        NET_A_PAYER = "NET_A_PAYER", "Rémunérations dues au personnel (4432)"
        CNSS_TOTAL = "CNSS_TOTAL", "CNSS (part salariale + patronale + AF, 4441)"
        AMO_TOTAL = "AMO_TOTAL", "AMO (part salariale + patronale, 4441/4448)"
        TFP_TOTAL = "TFP_TOTAL", "TFP à payer (4441)"
        CIMR_TOTAL = "CIMR_TOTAL", "CIMR (part salariale + patronale, 4443)"
        IR_A_PAYER = "IR_A_PAYER", "État — Impôt sur le revenu (4452x)"
        AVANCES = "AVANCES", "Avances et acomptes au personnel (3431)"

    class Side(models.TextChoices):
        DEBIT = "DEBIT", "Débit"
        CREDIT = "CREDIT", "Crédit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payroll_mappings")
    rubric = models.CharField(max_length=24, choices=Rubric.choices)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    side = models.CharField(max_length=6, choices=Side.choices)
    status = models.CharField(max_length=12, choices=PayrollParameterSet.Status.choices,
                              default=PayrollParameterSet.Status.CHECK)
    source_note = models.CharField(max_length=300, blank=True, default="")
    objects = CompanyOwnedQuerySet.as_manager()

    class Meta:
        ordering = ["rubric"]
        constraints = [models.UniqueConstraint(fields=["company", "rubric"], name="uniq_payroll_mapping_rubric")]

    def clean(self):
        if self.account_id and self.account.company_id != self.company_id:
            raise ValidationError("Le compte appartient à une autre société.")
