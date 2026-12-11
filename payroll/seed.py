"""Seed helpers for payroll legal parameter sets and accounting mappings.

IMPORTANT: Every value seeded here comes from docs/REFERENCE_DATA_STATUS.md (web sources, NOT confirmed by
the expert-comptable) and is explicitly marked status='CHECK' with a source_note. Never reuse the old WRONG
monthly IR table. Never hard-code 2027 PLF proposals (wait for published Loi de Finances 2027)."""
from datetime import date
from decimal import Decimal

from ledger.master import create_account
from ledger.models import Account

from .models import PayrollAccountMapping, PayrollParameterSet

# Annual 2026 IR scale from docs/REFERENCE_DATA_STATUS.md (status CHECK until expert confirms)
IR_2026_ANNUAL = [
    {"up_to": "40000.00", "rate": "0.00", "deduction": "0.00"},
    {"up_to": "60000.00", "rate": "10.00", "deduction": "4000.00"},
    {"up_to": "80000.00", "rate": "20.00", "deduction": "10000.00"},
    {"up_to": "100000.00", "rate": "30.00", "deduction": "18000.00"},
    {"up_to": "180000.00", "rate": "34.00", "deduction": "22000.00"},
    {"up_to": None, "rate": "37.00", "deduction": "27400.00"},
]

ANCIENNETE_DEFAULT = [
    {"min_years": 2, "rate": "5.00"},
    {"min_years": 5, "rate": "10.00"},
    {"min_years": 12, "rate": "15.00"},
    {"min_years": 20, "rate": "20.00"},
    {"min_years": 25, "rate": "25.00"},
]

SOURCE_NOTE_2026 = (
    "À CONFIRMER par l'expert-comptable (docs/REFERENCE_DATA_STATUS.md — sources web 2026 : IR annuel 0-40k..>180k 37%, "
    "frais pro 35% <=78k / 25% au-delà plafonné 35k, CNSS 4.48/8.98% plafond 6000, AF 6.40%, AMO 2.26/4.11%, TFP 1.60%, "
    "déduction famille 50 MAD/pers max 6)."
)

# Default CHECK mapping from docs/REFERENCE_DATA_STATUS.md (accounts created as CHECK if missing)
DEFAULT_ACCOUNTS = [
    ("6171", "Rémunérations du personnel"),
    ("6174", "CHECK - Charges sociales patronales (à confirmer)"),
    ("4432", "Rémunérations dues au personnel"),
    ("4441", "CHECK - CNSS (à confirmer)"),
    ("4443", "CHECK - CIMR / caisses de retraite (à confirmer)"),
    ("4452", "CHECK - État, impôt sur le revenu (à confirmer)"),
    ("3431", "CHECK - Avances et acomptes au personnel (à confirmer)"),
]

DEFAULT_MAPPINGS = [
    (PayrollAccountMapping.Rubric.SALAIRE_BRUT, "6171", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.CHARGES_CNSS_PAT, "6174", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.CHARGES_AF_PAT, "6174", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.CHARGES_AMO_PAT, "6174", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.CHARGES_TFP_PAT, "6174", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.CHARGES_CIMR_PAT, "6174", PayrollAccountMapping.Side.DEBIT),
    (PayrollAccountMapping.Rubric.NET_A_PAYER, "4432", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.CNSS_TOTAL, "4441", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.AMO_TOTAL, "4441", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.TFP_TOTAL, "4441", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.CIMR_TOTAL, "4443", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.IR_A_PAYER, "4452", PayrollAccountMapping.Side.CREDIT),
    (PayrollAccountMapping.Rubric.AVANCES, "3431", PayrollAccountMapping.Side.CREDIT),
]


def seed_parameter_set(company, *, status=PayrollParameterSet.Status.CHECK, valid_from=date(2026, 1, 1),
                       name="Barème Maroc 2026 (À CONFIRMER)", source_note=SOURCE_NOTE_2026):
    """Idempotent seed of the dated parameter set from REFERENCE_DATA_STATUS (status CHECK by default)."""
    existing = PayrollParameterSet.objects.filter(company=company, valid_from=valid_from).first()
    if existing:
        return existing
    return PayrollParameterSet.objects.create(
        company=company, name=name, valid_from=valid_from, status=status, source_note=source_note,
        cnss_employee_rate=Decimal("4.480"), cnss_employer_rate=Decimal("8.980"), cnss_ceiling=Decimal("6000.00"),
        af_employer_rate=Decimal("6.400"), amo_employee_rate=Decimal("2.260"), amo_employer_rate=Decimal("4.110"),
        tfp_employer_rate=Decimal("1.600"), smig_monthly=Decimal("3111.39"),
        working_days_per_month=26, working_hours_per_month=Decimal("191.00"),
        frais_pro_rate_low=Decimal("35.000"), frais_pro_threshold_annual=Decimal("78000.00"),
        frais_pro_rate_high=Decimal("25.000"), frais_pro_cap_annual=Decimal("35000.00"),
        family_deduction_monthly=Decimal("50.00"), family_deduction_max_persons=6,
        ir_method=PayrollParameterSet.IrMethod.ANNUAL, ir_brackets=IR_2026_ANNUAL,
        anciennete_scale=ANCIENNETE_DEFAULT,
        overtime_25_rate=Decimal("1.25"), overtime_50_rate=Decimal("1.50"), overtime_100_rate=Decimal("2.00"),
    )


def seed_account_mappings(company, *, status=PayrollParameterSet.Status.CHECK):
    """Ensure the CHECK payroll accounts exist and seed configurable PayrollAccountMapping rows (idempotent)."""
    for code, label in DEFAULT_ACCOUNTS:
        if not Account.objects.filter(company=company, code=code).exists():
            create_account(company, code, label)
    note = "Mapping CHECK (docs/REFERENCE_DATA_STATUS.md) — à confirmer par l'expert-comptable."
    out = []
    for rubric, code, side in DEFAULT_MAPPINGS:
        acc = Account.objects.get(company=company, code=code)
        obj, _ = PayrollAccountMapping.objects.get_or_create(
            company=company, rubric=rubric,
            defaults={"account": acc, "side": side, "status": status, "source_note": note})
        out.append(obj)
    return out
