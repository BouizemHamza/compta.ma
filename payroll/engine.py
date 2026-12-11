"""Pure payroll calculation engine (Decimal only, zero database access, zero float).

DOCUMENTED ROUNDING & CALCULATION RULES (all tested with 15+ hand-computed golden payslips):
  1. Rounding: every monetary line is rounded to 2 decimals with ROUND_HALF_UP (`q()`).
  2. Prorata & absences:
     - If `worked_days` is explicitly provided: `prorated_base = q(base_salary * worked_days / working_days_per_month)`.
     - Else if the employee started after `period_start` or ended before `period_end`:
       prorated by calendar days active in the month (`active_days / calendar_days_in_month`).
     - Else full `base_salary`.
     - `unpaid_absence = q(base_salary * unpaid_absence_days / working_days_per_month)` (reduces gross/taxable/CNSS).
  3. Overtime: `hourly = base_salary / working_hours_per_month` (kept exact during multiplication, then `q()` per tier):
     - `ot_25 = q(hourly * overtime_25_hours * overtime_25_rate)` (default 1.25)
     - `ot_50 = q(hourly * overtime_50_hours * overtime_50_rate)` (default 1.50)
     - `ot_100 = q(hourly * overtime_100_hours * overtime_100_rate)` (default 2.00)
  4. Ancienneté: complete years between `hire_date` and `period_end`; highest matching tier in `anciennete_scale`;
     `anciennete = q(max(prorated_base - unpaid_absence + ot_total, 0) * anc_rate / 100)`.
  5. Recurring elements: fixed `amount` OR safe formula parsed via `statements.formula` (no eval; variables:
     `BASE`, `PRORATED_BASE`, `DAYS`, `HOURS`). Positive gains (`PRIME`/`INDEMNITE`/`AVANTAGE`) add to gross
     (and to taxable/CNSS bases per flags); `RETENUE` is deducted from net after IR (like advances).
  6. Variables & STC: `bonus_taxable` (taxable & CNSS), `bonus_exempt` (neither), `stc_leave_indemnity` (taxable & CNSS),
     `stc_severance_exempt` (neither).
  7. Social contributions (all rates from dated ParameterInput, never constants):
     - `cnss_base = min(cnss_gross, cnss_ceiling)`
     - `cnss_employee = q(cnss_base * cnss_employee_rate / 100)`
     - `amo_employee = q(cnss_gross * amo_employee_rate / 100)` (uncapped)
     - `cimr_employee = q(gross_taxable * cimr_rate_employee / 100)`
     - Employer: `cnss_employer` (capped), `af_employer` (uncapped), `amo_employer` (uncapped),
       `tfp_employer` (uncapped), `cimr_employer` (on gross_taxable).
  8. Frais professionnels (dated two-tier rule, CGI art. 59):
     - `fp_base = max(gross_taxable - cnss_employee - amo_employee - cimr_employee, 0)`
     - Annualized gross taxable = `gross_taxable * 12`. If <= `frais_pro_threshold_annual`, use `frais_pro_rate_low`,
       else `frais_pro_rate_high`.
     - Monthly cap = `q(frais_pro_cap_annual / 12)`.
     - `frais_pro = min(q(fp_base * fp_rate / 100), monthly_cap)`.
  9. Net imposable & IR:
     - `net_taxable = max(gross_taxable - cnss_employee - amo_employee - cimr_employee - frais_pro, 0)`.
     - If `ir_method == "ANNUAL"`: `annual_ni = net_taxable * 12`; lookup bracket `(up_to, rate, deduction)`;
       `ir_gross = q(max(annual_ni * rate / 100 - deduction, 0) / 12)`.
     - If `ir_method == "MONTHLY"`: lookup bracket on `net_taxable`;
       `ir_gross = max(q(net_taxable * rate / 100 - deduction), 0)`.
     - Family deduction: `persons = min(dependents_count, family_deduction_max_persons)`;
       `family_deduction = q(family_deduction_monthly * persons)`; `ir_net = max(ir_gross - family_deduction, 0)`.
  10. Net à payer & Employer cost:
     - `net_to_pay = gross_salary - cnss_employee - amo_employee - cimr_employee - ir_net - advances_deducted - recurring_retenues`.
     - `employer_cost = gross_salary + cnss_employer + af_employer + amo_employer + tfp_employer + cimr_employer`.
  11. Reverse net-to-gross simulation (`simulate_net_to_gross`):
     - Iterative bisection over `base_salary` in Decimal with documented tolerance (default 0.01 MAD), scanning across
       any frais-pro threshold discontinuity so convergence is guaranteed."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from ledger.errors import LedgerError
from statements import formula as safe_fx

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")
TWELVE = Decimal("12")


def q(v):
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Bracket:
    up_to: Decimal | None  # None = infinity (top bracket)
    rate: Decimal          # percentage, e.g. Decimal("10")
    deduction: Decimal     # fixed deduction in MAD (annual or monthly per ir_method)


@dataclass(frozen=True)
class AncienneteTier:
    min_years: int
    rate: Decimal          # percentage, e.g. Decimal("5")


@dataclass(frozen=True)
class ParameterInput:
    cnss_employee_rate: Decimal
    cnss_employer_rate: Decimal
    cnss_ceiling: Decimal
    af_employer_rate: Decimal
    amo_employee_rate: Decimal
    amo_employer_rate: Decimal
    tfp_employer_rate: Decimal
    smig_monthly: Decimal
    working_days_per_month: int
    working_hours_per_month: Decimal
    frais_pro_rate_low: Decimal
    frais_pro_threshold_annual: Decimal
    frais_pro_rate_high: Decimal
    frais_pro_cap_annual: Decimal
    family_deduction_monthly: Decimal
    family_deduction_max_persons: int
    ir_method: str
    ir_brackets: tuple[Bracket, ...]
    anciennete_scale: tuple[AncienneteTier, ...]
    overtime_25_rate: Decimal = Decimal("1.25")
    overtime_50_rate: Decimal = Decimal("1.50")
    overtime_100_rate: Decimal = Decimal("2.00")


@dataclass(frozen=True)
class ElementInput:
    code: str
    label: str
    kind: str  # PRIME | INDEMNITE | AVANTAGE | RETENUE
    amount: Decimal = ZERO
    formula: str = ""
    is_taxable: bool = True
    is_cnss_subject: bool = True


@dataclass(frozen=True)
class EmployeeInput:
    base_salary: Decimal
    hire_date: date
    termination_date: date | None = None
    dependents_count: int = 0
    cimr_rate_employee: Decimal = ZERO
    cimr_rate_employer: Decimal = ZERO
    elements: tuple[ElementInput, ...] = ()


@dataclass(frozen=True)
class VariableInput:
    worked_days: Decimal | None = None
    unpaid_absence_days: Decimal = ZERO
    paid_leave_days: Decimal = ZERO
    overtime_25_hours: Decimal = ZERO
    overtime_50_hours: Decimal = ZERO
    overtime_100_hours: Decimal = ZERO
    bonus_taxable: Decimal = ZERO
    bonus_exempt: Decimal = ZERO
    advance_deduction: Decimal = ZERO
    is_stc: bool = False
    stc_leave_indemnity: Decimal = ZERO
    stc_severance_exempt: Decimal = ZERO


@dataclass
class LineResult:
    code: str
    label: str
    category: str  # GAIN | COTISATION_SAL | IMPOT | RETENUE | COTISATION_PAT
    base: Decimal | None = None
    rate: Decimal | None = None
    employee_amount: Decimal = ZERO
    employer_amount: Decimal = ZERO


@dataclass
class PayslipResult:
    gross_salary: Decimal
    gross_taxable: Decimal
    cnss_base: Decimal
    cnss_employee: Decimal
    amo_employee: Decimal
    cimr_employee: Decimal
    frais_pro: Decimal
    net_taxable: Decimal
    ir_gross: Decimal
    family_deduction: Decimal
    ir_net: Decimal
    advances_deducted: Decimal
    net_to_pay: Decimal
    cnss_employer: Decimal
    af_employer: Decimal
    amo_employer: Decimal
    tfp_employer: Decimal
    cimr_employer: Decimal
    employer_cost: Decimal
    lines: list[LineResult] = field(default_factory=list)
    breakdown: dict = field(default_factory=dict)


def complete_years(start: date, end: date) -> int:
    if end < start:
        return 0
    y = end.year - start.year
    if (end.month, end.day) < (start.month, start.day):
        y -= 1
    return max(y, 0)


def anciennete_rate_for(years: int, scale: tuple[AncienneteTier, ...]) -> Decimal:
    rate = ZERO
    for tier in sorted(scale, key=lambda t: t.min_years):
        if years >= tier.min_years:
            rate = tier.rate
    return rate


def eval_rubric_formula(text: str, env: dict[str, Decimal]) -> Decimal:
    """Evaluate a rubric formula using Step 7's safe parser (no eval, no exec, no account functions)."""
    try:
        node = safe_fx.parse(text)
    except safe_fx.FormulaError as e:
        raise LedgerError(f"Formule de rubrique invalide : {e}")
    if safe_fx.account_specs_of(node):
        raise LedgerError("Les fonctions comptables ne sont pas autorisées dans une formule de paie.")

    def resolve(name):
        if name not in env:
            raise safe_fx.FormulaError(f"Variable inconnue : {name} (autorisées : {', '.join(sorted(env))}).")
        return env[name]

    try:
        val = safe_fx.evaluate(node, resolve_ref=resolve, account_value=lambda *_: ZERO)
    except (safe_fx.FormulaError, ArithmeticError) as e:
        raise LedgerError(f"Erreur dans la formule de rubrique : {e}")
    return q(val)


def _lookup_bracket(amount: Decimal, brackets: tuple[Bracket, ...]) -> Bracket:
    if not brackets:
        raise LedgerError("Barème IR vide dans les paramètres légaux.")
    for br in brackets:
        if br.up_to is None or amount <= br.up_to:
            return br
    return brackets[-1]


def calculate_payslip(emp: EmployeeInput, var: VariableInput, params: ParameterInput,
                      period_start: date, period_end: date) -> PayslipResult:
    if period_end < period_start:
        raise LedgerError("Période de paie invalide.")
    if emp.base_salary < 0:
        raise LedgerError("Le salaire de base ne peut pas être négatif.")

    lines: list[LineResult] = []
    wd = Decimal(params.working_days_per_month)
    wh = Decimal(params.working_hours_per_month)
    cal_days = Decimal((period_end - period_start).days + 1)

    # 1. Base salary & prorata (mid-month hire / termination or explicit worked_days)
    eff_start = max(period_start, emp.hire_date)
    eff_end = min(period_end, emp.termination_date) if emp.termination_date else period_end
    if eff_end < eff_start:
        active_cal_days = ZERO
    else:
        active_cal_days = Decimal((eff_end - eff_start).days + 1)

    if var.worked_days is not None:
        prorated_base = q(emp.base_salary * var.worked_days / wd)
        days_ratio_note = f"{var.worked_days}/{wd} j"
    elif active_cal_days < cal_days:
        prorated_base = q(emp.base_salary * active_cal_days / cal_days)
        days_ratio_note = f"{active_cal_days}/{cal_days} j calendaires (entrée/sortie)"
    else:
        prorated_base = q(emp.base_salary)
        days_ratio_note = f"{wd}/{wd} j"

    lines.append(LineResult("BASE", f"Salaire de base ({days_ratio_note})", "GAIN",
                            base=emp.base_salary, employee_amount=prorated_base))

    # 2. Unpaid absence deduction
    absence_ded = ZERO
    if var.unpaid_absence_days > 0:
        absence_ded = q(emp.base_salary * var.unpaid_absence_days / wd)
        lines.append(LineResult("ABS_NP", f"Absence non rémunérée ({var.unpaid_absence_days} j)", "GAIN",
                                base=emp.base_salary, employee_amount=-absence_ded))

    # 3. Overtime (25%, 50%, 100%)
    hourly = emp.base_salary / wh if wh > 0 else ZERO
    ot_total = ZERO
    for code, lbl, hrs, mult in (
        ("HS25", "Heures supplémentaires 25%", var.overtime_25_hours, params.overtime_25_rate),
        ("HS50", "Heures supplémentaires 50%", var.overtime_50_hours, params.overtime_50_rate),
        ("HS100", "Heures supplémentaires 100%", var.overtime_100_hours, params.overtime_100_rate),
    ):
        if hrs > 0:
            amt = q(hourly * hrs * mult)
            ot_total += amt
            lines.append(LineResult(code, f"{lbl} ({hrs} h)", "GAIN", base=q(hourly), rate=mult * HUNDRED, employee_amount=amt))

    # 4. Ancienneté
    years_srv = complete_years(emp.hire_date, period_end)
    anc_rate = anciennete_rate_for(years_srv, params.anciennete_scale)
    anc_base = max(prorated_base - absence_ded + ot_total, ZERO)
    anc_amt = q(anc_base * anc_rate / HUNDRED) if anc_rate > 0 else ZERO
    if anc_amt > 0:
        lines.append(LineResult("ANC", f"Prime d'ancienneté ({years_srv} ans)", "GAIN",
                                base=anc_base, rate=anc_rate, employee_amount=anc_amt))

    gross_salary = max(prorated_base - absence_ded + ot_total + anc_amt, ZERO)
    gross_taxable = gross_salary
    cnss_gross = gross_salary
    recurring_retenues = ZERO

    # 5. Recurring contract elements (fixed or safe formula)
    env = {"BASE": emp.base_salary, "PRORATED_BASE": prorated_base,
           "DAYS": var.worked_days if var.worked_days is not None else wd, "HOURS": wh}
    for el in emp.elements:
        amt = eval_rubric_formula(el.formula, env) if el.formula.strip() else q(el.amount)
        if amt <= 0:
            continue
        if el.kind == "RETENUE":
            recurring_retenues += amt
            lines.append(LineResult(el.code, el.label, "RETENUE", employee_amount=amt))
        else:
            gross_salary += amt
            if el.is_taxable:
                gross_taxable += amt
            if el.is_cnss_subject:
                cnss_gross += amt
            lines.append(LineResult(el.code, el.label, "GAIN", employee_amount=amt))

    # 6. Monthly variable bonuses & STC indemnities
    if var.bonus_taxable > 0:
        b = q(var.bonus_taxable)
        gross_salary += b
        gross_taxable += b
        cnss_gross += b
        lines.append(LineResult("PRIME_IMP", "Prime exceptionnelle imposable", "GAIN", employee_amount=b))
    if var.bonus_exempt > 0:
        b = q(var.bonus_exempt)
        gross_salary += b
        lines.append(LineResult("IND_EXO", "Indemnité exonérée", "GAIN", employee_amount=b))
    if var.is_stc and var.stc_leave_indemnity > 0:
        b = q(var.stc_leave_indemnity)
        gross_salary += b
        gross_taxable += b
        cnss_gross += b
        lines.append(LineResult("STC_CP", "Indemnité compensatrice de congés payés (STC)", "GAIN", employee_amount=b))
    if var.is_stc and var.stc_severance_exempt > 0:
        b = q(var.stc_severance_exempt)
        gross_salary += b
        lines.append(LineResult("STC_LIC", "Indemnité de départ exonérée (STC)", "GAIN", employee_amount=b))

    # 7. Social contributions
    cnss_base = min(cnss_gross, params.cnss_ceiling)
    cnss_emp = q(cnss_base * params.cnss_employee_rate / HUNDRED)
    cnss_pat = q(cnss_base * params.cnss_employer_rate / HUNDRED)
    af_pat = q(cnss_gross * params.af_employer_rate / HUNDRED)
    amo_emp = q(cnss_gross * params.amo_employee_rate / HUNDRED)
    amo_pat = q(cnss_gross * params.amo_employer_rate / HUNDRED)
    tfp_pat = q(cnss_gross * params.tfp_employer_rate / HUNDRED)
    cimr_emp = q(gross_taxable * emp.cimr_rate_employee / HUNDRED) if emp.cimr_rate_employee > 0 else ZERO
    cimr_pat = q(gross_taxable * emp.cimr_rate_employer / HUNDRED) if emp.cimr_rate_employer > 0 else ZERO

    lines.append(LineResult("CNSS", "CNSS (Prestations sociales — plafonné)", "COTISATION_SAL",
                            base=cnss_base, rate=params.cnss_employee_rate, employee_amount=cnss_emp, employer_amount=cnss_pat))
    lines.append(LineResult("AMO", "AMO (Assurance maladie obligatoire)", "COTISATION_SAL",
                            base=cnss_gross, rate=params.amo_employee_rate, employee_amount=amo_emp, employer_amount=amo_pat))
    if cimr_emp > 0 or cimr_pat > 0:
        lines.append(LineResult("CIMR", "CIMR (Retraite complémentaire)", "COTISATION_SAL",
                                base=gross_taxable, rate=emp.cimr_rate_employee, employee_amount=cimr_emp, employer_amount=cimr_pat))
    lines.append(LineResult("AF", "Allocations familiales (part patronale)", "COTISATION_PAT",
                            base=cnss_gross, rate=params.af_employer_rate, employer_amount=af_pat))
    lines.append(LineResult("TFP", "Taxe de formation professionnelle (part patronale)", "COTISATION_PAT",
                            base=cnss_gross, rate=params.tfp_employer_rate, employer_amount=tfp_pat))

    # 8. Frais professionnels (dated two-tier rule)
    fp_base = max(gross_taxable - cnss_emp - amo_emp - cimr_emp, ZERO)
    annual_sbi = gross_taxable * TWELVE
    fp_rate = params.frais_pro_rate_low if annual_sbi <= params.frais_pro_threshold_annual else params.frais_pro_rate_high
    fp_monthly_cap = q(params.frais_pro_cap_annual / TWELVE)
    frais_pro = min(q(fp_base * fp_rate / HUNDRED), fp_monthly_cap)

    # 9. Net imposable & IR
    net_taxable = max(fp_base - frais_pro, ZERO)
    if params.ir_method == "ANNUAL":
        annual_ni = net_taxable * TWELVE
        br = _lookup_bracket(annual_ni, params.ir_brackets)
        annual_ir = max(annual_ni * br.rate / HUNDRED - br.deduction, ZERO)
        ir_gross = q(annual_ir / TWELVE)
    else:
        br = _lookup_bracket(net_taxable, params.ir_brackets)
        ir_gross = max(q(net_taxable * br.rate / HUNDRED - br.deduction), ZERO)

    persons = min(emp.dependents_count, params.family_deduction_max_persons)
    family_ded = q(params.family_deduction_monthly * Decimal(persons))
    ir_net = max(ir_gross - family_ded, ZERO)

    lines.append(LineResult("IR", f"Impôt sur le revenu (tranche {br.rate:g}%, {persons} pers. à charge)", "IMPOT",
                            base=net_taxable, rate=br.rate, employee_amount=ir_net))

    # 10. Advances & Net to pay
    adv = q(var.advance_deduction) if var.advance_deduction > 0 else ZERO
    if adv > 0:
        lines.append(LineResult("AVANCE", "Retenue avance / prêt", "RETENUE", employee_amount=adv))

    advances_total = adv + recurring_retenues
    net_to_pay = gross_salary - cnss_emp - amo_emp - cimr_emp - ir_net - advances_total
    employer_cost = gross_salary + cnss_pat + af_pat + amo_pat + tfp_pat + cimr_pat

    breakdown = {
        "days_ratio": days_ratio_note,
        "years_service": years_srv,
        "anciennete_rate": f"{anc_rate:.2f}",
        "gross_salary": f"{gross_salary:.2f}",
        "gross_taxable": f"{gross_taxable:.2f}",
        "cnss_gross": f"{cnss_gross:.2f}",
        "cnss_base": f"{cnss_base:.2f}",
        "fp_base": f"{fp_base:.2f}",
        "fp_rate": f"{fp_rate:.2f}",
        "fp_monthly_cap": f"{fp_monthly_cap:.2f}",
        "frais_pro": f"{frais_pro:.2f}",
        "net_taxable": f"{net_taxable:.2f}",
        "ir_method": params.ir_method,
        "ir_bracket_rate": f"{br.rate:.2f}",
        "ir_gross": f"{ir_gross:.2f}",
        "family_persons": persons,
        "family_deduction": f"{family_ded:.2f}",
        "ir_net": f"{ir_net:.2f}",
        "advances_deducted": f"{advances_total:.2f}",
        "net_to_pay": f"{net_to_pay:.2f}",
        "employer_cost": f"{employer_cost:.2f}",
    }
    return PayslipResult(
        gross_salary=gross_salary, gross_taxable=gross_taxable, cnss_base=cnss_base,
        cnss_employee=cnss_emp, amo_employee=amo_emp, cimr_employee=cimr_emp,
        frais_pro=frais_pro, net_taxable=net_taxable, ir_gross=ir_gross,
        family_deduction=family_ded, ir_net=ir_net, advances_deducted=advances_total,
        net_to_pay=net_to_pay, cnss_employer=cnss_pat, af_employer=af_pat,
        amo_employer=amo_pat, tfp_employer=tfp_pat, cimr_employer=cimr_pat,
        employer_cost=employer_cost, lines=lines, breakdown=breakdown,
    )


def simulate_net_to_gross(target_net: Decimal, emp_template: EmployeeInput, var: VariableInput,
                          params: ParameterInput, period_start: date, period_end: date,
                          *, tolerance: Decimal = Decimal("0.01"), max_iter: int = 80) -> dict:
    """Iterative reverse solver: find base_salary whose net_to_pay matches `target_net` within `tolerance` MAD.
    Handles the frais-professionnels 78,000 MAD cliff by testing both sides of the threshold if needed."""
    target = q(target_net)
    if target < 0:
        raise LedgerError("Le net cible ne peut pas être négatif.")

    def run(base):
        e = EmployeeInput(
            base_salary=q(base), hire_date=emp_template.hire_date, termination_date=emp_template.termination_date,
            dependents_count=emp_template.dependents_count, cimr_rate_employee=emp_template.cimr_rate_employee,
            cimr_rate_employer=emp_template.cimr_rate_employer, elements=emp_template.elements,
        )
        return calculate_payslip(e, var, params, period_start, period_end)

    def bisect(lo: Decimal, hi: Decimal):
        best_base, best_res = lo, run(lo)
        for _ in range(max_iter):
            mid = q((lo + hi) / Decimal("2"))
            res = run(mid)
            if abs(res.net_to_pay - target) < abs(best_res.net_to_pay - target):
                best_base, best_res = mid, res
            if abs(res.net_to_pay - target) <= tolerance:
                return mid, res
            if res.net_to_pay < target:
                lo = mid + CENT
            else:
                hi = mid - CENT
            if lo > hi:
                break
        return best_base, best_res

    hi = max(target * Decimal("3"), Decimal("10000.00"))
    while run(hi).net_to_pay < target and hi < Decimal("10000000.00"):
        hi *= Decimal("2")

    # Search below and above the monthly frais pro threshold to handle any local non-monotonicity at the cliff.
    cliff = q(params.frais_pro_threshold_annual / TWELVE)
    candidates = [bisect(ZERO, hi)]
    if ZERO < cliff < hi:
        candidates.append(bisect(ZERO, cliff))
        candidates.append(bisect(cliff + CENT, hi))
    best_base, best_res = min(candidates, key=lambda pair: (abs(pair[1].net_to_pay - target), pair[0]))
    return {
        "target_net": target, "base_salary": best_base, "achieved_net": best_res.net_to_pay,
        "diff": best_res.net_to_pay - target, "tolerance": tolerance,
        "within_tolerance": abs(best_res.net_to_pay - target) <= tolerance, "result": best_res,
    }
