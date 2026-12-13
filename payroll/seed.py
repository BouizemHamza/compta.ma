"""Seed helpers for payroll legal parameter sets, reference data, and accounting mappings.

STATUS SUMMARY (2026 parameter set — see docs/REFERENCE_DATA_STATUS.md):
- CONFIRMED:
  * IR 2026 brackets (Art. 73-I), family deduction (Art. 74), frais professionnels (Art. 59-I):
    CGI 2026, Articles 59-I, 73-I, 74 — JO n°7465 bis du 16/12/2025, Dahir n°1-25-67 du 10/12/2025.
  * CNSS Allocations familiales (6.40% / 0%), Prestations court terme (1.05% / 0.52%, cap 6 000 MAD),
    Prestations long terme / retraite (7.93% / 3.96%, cap 6 000 MAD):
    Fiche synthétique CNSS, ACAPS (acaps.ma), référence légale Dahir n°1-59-148 du 31/12/1959 et Dahir n°1-72-184 (1972).
  * CIMR exercice 2025 actuarial parameters (dated 2025, revised annually by CIMR board — not evergreen):
    Rapport d'Activité Annuel 2025, CIMR (officiel, audité).
- CHECK (kept at CHECK until primary decree/arrêté or real payslip confirms them):
  * CNSS AMO (4.11% / 2.26%), IPE (0.38% / 0.19%, cap 6 000 MAD), Formation professionnelle / TFP (1.60% / 0%):
    Convergent secondary sources (humantal.ma, upsilon-consulting.com, wafir.ma, macalculatriceenligne.com),
    no primary decree obtained.
  * SMIG, ancienneté scale, overtime multipliers, and accounting mappings.

NOTE ON 2027 REFORM: A reform taking effect in 2027 (decided ~24/10/2026) changes some parameters.
Never bleed 2027 rules into this 2026 parameter set; add a separate dated entry effective 2027-01-01 when enacted.
Never reuse the old WRONG monthly IR table."""
from datetime import date
from decimal import Decimal

from ledger.master import create_account
from ledger.models import Account

from .models import PayrollAccountMapping, PayrollParameterSet

CGI_2026_CITATION = "CGI 2026, Articles 59-I, 73-I, 74 — JO n°7465 bis du 16/12/2025, Dahir n°1-25-67 du 10/12/2025"
CNSS_ACAPS_CITATION = (
    "Fiche synthétique CNSS, ACAPS (acaps.ma), référence légale Dahir n°1-59-148 du 31/12/1959 et Dahir n°1-72-184 (1972)"
)
CNSS_SECONDARY_CITATION = (
    "Convergent secondary sources (humantal.ma, upsilon-consulting.com, wafir.ma, macalculatriceenligne.com), "
    "no primary decree obtained — do not raise above CHECK until a décret/arrêté or an actual payslip confirms it"
)
CIMR_2025_CITATION = "Rapport d'Activité Annuel 2025, CIMR (officiel, audité)"

# Annual 2026 IR scale — STATUS: CONFIRMED
# Source: CGI 2026, Articles 59-I, 73-I, 74 — JO n°7465 bis du 16/12/2025, Dahir n°1-25-67 du 10/12/2025.
#
# Audit derivation of `deduction` ("somme à déduire") — NOT published directly in the CGI;
# mathematically derived from continuity of `tax(R) = R * rate - deduction` across bracket boundaries:
#   d_k = d_{k-1} + boundary_{k-1} * (rate_k - rate_{k-1})
#   - 0..40 000      @  0%: d_1 = 0
#   - 40 000..60 000 @ 10%: d_2 = 0      +  40 000 * (0.10 - 0.00) =  4 000
#   - 60 000..80 000 @ 20%: d_3 = 4 000  +  60 000 * (0.20 - 0.10) = 10 000
#   - 80 000..100 000@ 30%: d_4 = 10 000 +  80 000 * (0.30 - 0.20) = 18 000
#   - 100 000..180k  @ 34%: d_5 = 18 000 + 100 000 * (0.34 - 0.30) = 22 000
#   - > 180 000      @ 37%: d_6 = 22 000 + 180 000 * (0.37 - 0.34) = 27 400
IR_2026_ANNUAL = [
    {"up_to": "40000.00", "rate": "0.00", "deduction": "0.00"},
    {"up_to": "60000.00", "rate": "10.00", "deduction": "4000.00"},
    {"up_to": "80000.00", "rate": "20.00", "deduction": "10000.00"},
    {"up_to": "100000.00", "rate": "30.00", "deduction": "18000.00"},
    {"up_to": "180000.00", "rate": "34.00", "deduction": "22000.00"},
    {"up_to": None, "rate": "37.00", "deduction": "27400.00"},
]

# CNSS 2026 branch breakdown (with per-branch confirmation status and citations).
# Note on capped prestations total: Prestations court terme (1.05% pat / 0.52% sal, CONFIRMED — ACAPS)
# + Prestations long terme / retraite (7.93% pat / 3.96% sal, CONFIRMED — ACAPS) = 8.98% pat / 4.48% sal
# (ceiling 6 000 MAD). The ACAPS short-term rate (1.05% / 0.52%) already incorporates the 0.38% / 0.19% IPE
# share (0.67% + 0.38% = 1.05%; 0.33% + 0.19% = 0.52%), so IPE is tracked separately at CHECK without
# double-counting it on top of 8.98% / 4.48%.
CNSS_2026_BRANCHES = {
    "allocations_familiales": {
        "label": "Allocations familiales",
        "employer_rate": Decimal("6.400"),
        "employee_rate": Decimal("0.000"),
        "ceiling": None,
        "status": PayrollParameterSet.Status.CONFIRMED,
        "citation": CNSS_ACAPS_CITATION,
    },
    "prestations_court_terme": {
        "label": "Prestations court terme",
        "employer_rate": Decimal("1.050"),
        "employee_rate": Decimal("0.520"),
        "ceiling": Decimal("6000.00"),
        "status": PayrollParameterSet.Status.CONFIRMED,
        "citation": CNSS_ACAPS_CITATION,
    },
    "prestations_long_terme": {
        "label": "Prestations long terme (retraite)",
        "employer_rate": Decimal("7.930"),
        "employee_rate": Decimal("3.960"),
        "ceiling": Decimal("6000.00"),
        "status": PayrollParameterSet.Status.CONFIRMED,
        "citation": CNSS_ACAPS_CITATION,
    },
    "amo": {
        "label": "AMO (Assurance maladie obligatoire)",
        "employer_rate": Decimal("4.110"),
        "employee_rate": Decimal("2.260"),
        "ceiling": None,
        "status": PayrollParameterSet.Status.CHECK,
        "citation": CNSS_SECONDARY_CITATION,
    },
    "ipe": {
        "label": "Indemnité pour perte d'emploi (IPE)",
        "employer_rate": Decimal("0.380"),
        "employee_rate": Decimal("0.190"),
        "ceiling": Decimal("6000.00"),
        "included_in_court_terme": True,
        "status": PayrollParameterSet.Status.CHECK,
        "citation": CNSS_SECONDARY_CITATION,
    },
    "formation_professionnelle": {
        "label": "Taxe de formation professionnelle (TFP)",
        "employer_rate": Decimal("1.600"),
        "employee_rate": Decimal("0.000"),
        "ceiling": None,
        "status": PayrollParameterSet.Status.CHECK,
        "citation": CNSS_SECONDARY_CITATION,
    },
}

# CIMR actuarial reference parameters — dated exercice 2025 (STATUS: CONFIRMED).
# Revised ~annually by CIMR's board (typically each March) after reviewing the prior year's bilan actuariel:
# do NOT treat as evergreen. Contribution rates (%) remain contract-level settings on Employee.
CIMR_2025_PARAMETERS = {
    "exercice": 2025,
    "status": PayrollParameterSet.Status.CONFIRMED,
    "source": CIMR_2025_CITATION,
    "revision_note": "Révisé annuellement par le CA de la CIMR (en général en mars) selon le bilan actuariel — non permanent.",
    "salaire_reference": {
        "value": Decimal("32.22"),
        "unit": "MAD",
        "legal_basis": "Art. 15, Règlement Général de Retraite CIMR",
        "status": PayrollParameterSet.Status.CONFIRMED,
    },
    "valeur_point_liquidation": {
        "value": Decimal("19.33"),
        "unit": "MAD",
        "legal_basis": "Art. 25, RGR",
        "status": PayrollParameterSet.Status.CONFIRMED,
    },
    "valeur_point_service": {
        "value": Decimal("13.54"),
        "unit": "MAD",
        "legal_basis": "Décision CA mars 2025",
        "status": PayrollParameterSet.Status.CONFIRMED,
    },
    "revalorisation_option_capital": {
        "value": Decimal("3.00"),
        "unit": "%",
        "legal_basis": "Art. 21, RGR",
        "status": PayrollParameterSet.Status.CONFIRMED,
    },
}

# Per-item status registry for 2026 payroll reference data (auditable in code & tests)
REFERENCE_STATUS_2026 = {
    "ir_brackets": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CGI_2026_CITATION},
    "family_deduction": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CGI_2026_CITATION},
    "frais_pro": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CGI_2026_CITATION},
    "cnss_af": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CNSS_ACAPS_CITATION},
    "cnss_court_terme": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CNSS_ACAPS_CITATION},
    "cnss_long_terme": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CNSS_ACAPS_CITATION},
    "cnss_amo": {"status": PayrollParameterSet.Status.CHECK, "citation": CNSS_SECONDARY_CITATION},
    "cnss_ipe": {"status": PayrollParameterSet.Status.CHECK, "citation": CNSS_SECONDARY_CITATION},
    "cnss_tfp": {"status": PayrollParameterSet.Status.CHECK, "citation": CNSS_SECONDARY_CITATION},
    "cimr_2025": {"status": PayrollParameterSet.Status.CONFIRMED, "citation": CIMR_2025_CITATION},
}

ANCIENNETE_DEFAULT = [
    {"min_years": 2, "rate": "5.00"},
    {"min_years": 5, "rate": "10.00"},
    {"min_years": 12, "rate": "15.00"},
    {"min_years": 20, "rate": "20.00"},
    {"min_years": 25, "rate": "25.00"},
]

# Kept <= 400 chars (PayrollParameterSet.source_note max_length=400).
# Overall parameter set stays CHECK because AMO, IPE, TFP (and SMIG) remain CHECK pending primary decrees.
SOURCE_NOTE_2026 = (
    "CONFIRME : IR art. 59-I/73-I/74 (CGI 2026, JO 7465 bis 16/12/2025, Dahir 1-25-67) ; "
    "CNSS AF 6.40%, CT 1.05/0.52%, LT 7.93/3.96% plaf. 6000 (ACAPS, Dahirs 1-59-148 & 1-72-184) ; "
    "CIMR 2025 (Rapport annuel 2025). "
    "A CONFIRMER (CHECK, sources secondaires sans decret) : AMO 4.11/2.26%, IPE 0.38/0.19%, TFP 1.60%, SMIG."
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
                       name="Barème Maroc 2026 (IR/CNSS confirmés ; AMO/TFP À CONFIRMER)",
                       source_note=SOURCE_NOTE_2026):
    """Idempotent seed of the dated 2026 parameter set.

    Overall status defaults to CHECK because AMO (4.11%/2.26%), IPE (0.38%/0.19%), TFP (1.60%), and SMIG
    remain at CHECK pending primary decree texts, even though IR (CGI 2026 art. 59-I/73-I/74) and
    CNSS AF/CT/LT (ACAPS) are CONFIRMED.
    """
    existing = PayrollParameterSet.objects.filter(company=company, valid_from=valid_from).first()
    if existing:
        return existing
    ct = CNSS_2026_BRANCHES["prestations_court_terme"]
    lt = CNSS_2026_BRANCHES["prestations_long_terme"]
    af = CNSS_2026_BRANCHES["allocations_familiales"]
    amo = CNSS_2026_BRANCHES["amo"]
    tfp = CNSS_2026_BRANCHES["formation_professionnelle"]
    return PayrollParameterSet.objects.create(
        company=company, name=name, valid_from=valid_from, status=status, source_note=source_note,
        # Capped CNSS prestations = court terme (1.05%/0.52%) + long terme (7.93%/3.96%) = 8.98%/4.48%
        cnss_employee_rate=ct["employee_rate"] + lt["employee_rate"],
        cnss_employer_rate=ct["employer_rate"] + lt["employer_rate"],
        cnss_ceiling=ct["ceiling"],
        af_employer_rate=af["employer_rate"],
        amo_employee_rate=amo["employee_rate"],
        amo_employer_rate=amo["employer_rate"],
        tfp_employer_rate=tfp["employer_rate"],
        smig_monthly=Decimal("3111.39"),
        working_days_per_month=26, working_hours_per_month=Decimal("191.00"),
        # CGI 2026 Art. 59-I (CONFIRMED): 35% if annual gross taxable <= 78 000 MAD, 25% above, cap 35 000 MAD/yr
        frais_pro_rate_low=Decimal("35.000"), frais_pro_threshold_annual=Decimal("78000.00"),
        frais_pro_rate_high=Decimal("25.000"), frais_pro_cap_annual=Decimal("35000.00"),
        # CGI 2026 Art. 74 (CONFIRMED): 600 MAD/yr per dependent (50 MAD/month), capped at 3 600 MAD/yr (max 6)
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
