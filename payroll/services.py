"""Payroll orchestration: employees, dated parameters, monthly calculation, validation, and accounting posting.

Integration rule: accounting entries are created ONLY through ledger.services.create_entry() (journal PAI,
source PAIE, source_ref=f'PAIE:{period.id}', idempotent, as DRAFT). Account numbers ALWAYS come from
PayrollAccountMapping (configurable per company, never constants)."""
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core import audit
from core.context import current_user
from core.models import permissions_for
from ledger.errors import LedgerError
from ledger.models import Account, Entry, Journal, ZERO
from ledger.services import create_entry

from . import engine
from .models import (Employee, EmployeeAdvance, PayrollAccountMapping, PayrollParameterSet, PayrollPeriod,
                     PayrollVariable, Payslip, PayslipLine, SalaryElement)


def _dec(val, label="montant", allow_zero=True):
    if val in (None, ""):
        return ZERO
    try:
        d = Decimal(str(val).replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise LedgerError(f"{label} invalide.")
    if not d.is_finite() or (d < 0 if allow_zero else d <= 0):
        raise LedgerError(f"{label} invalide.")
    return d


def _require_payroll(user, company):
    user = user or current_user()
    if user is not None and "payroll" not in permissions_for(user, company):
        raise LedgerError("Droit « payroll » (paie) requis.")


# ------------------------------------------------------------------ parameter sets (dated)
def _validate_brackets(brackets):
    if not isinstance(brackets, list) or not brackets:
        raise LedgerError("Le barème IR doit comporter au moins une tranche.")
    out = []
    prev_up = Decimal("-1")
    for i, b in enumerate(brackets, 1):
        if not isinstance(b, dict):
            raise LedgerError(f"Tranche IR {i} invalide.")
        up = b.get("up_to")
        up_dec = None if up in (None, "") else _dec(up, f"Tranche {i} plafond")
        if up_dec is not None:
            if up_dec <= prev_up:
                raise LedgerError(f"Tranche IR {i} : les plafonds doivent être strictement croissants.")
            prev_up = up_dec
        elif i != len(brackets):
            raise LedgerError("Seule la dernière tranche IR peut être sans plafond.")
        rate = _dec(b.get("rate"), f"Tranche {i} taux")
        ded = _dec(b.get("deduction", "0"), f"Tranche {i} déduction")
        if rate > Decimal("100"):
            raise LedgerError(f"Tranche IR {i} : taux > 100%.")
        out.append({"up_to": f"{up_dec:.2f}" if up_dec is not None else None,
                    "rate": f"{rate:.2f}", "deduction": f"{ded:.2f}"})
    return out


def _validate_anciennete(scale):
    if not isinstance(scale, list):
        raise LedgerError("Barème d'ancienneté invalide.")
    out = []
    for i, t in enumerate(scale, 1):
        if not isinstance(t, dict):
            raise LedgerError(f"Palier ancienneté {i} invalide.")
        try:
            yrs = int(t.get("min_years"))
        except (TypeError, ValueError):
            raise LedgerError(f"Palier ancienneté {i} : années invalides.")
        rate = _dec(t.get("rate"), f"Palier ancienneté {i} taux")
        if yrs < 0 or rate > Decimal("100"):
            raise LedgerError(f"Palier ancienneté {i} hors bornes.")
        out.append({"min_years": yrs, "rate": f"{rate:.2f}"})
    return sorted(out, key=lambda x: x["min_years"])


def to_parameter_input(ps: PayrollParameterSet) -> engine.ParameterInput:
    brackets = tuple(
        engine.Bracket(
            up_to=None if b.get("up_to") in (None, "") else Decimal(str(b["up_to"])),
            rate=Decimal(str(b["rate"])),
            deduction=Decimal(str(b.get("deduction", "0"))),
        ) for b in (ps.ir_brackets or [])
    )
    scale = tuple(
        engine.AncienneteTier(min_years=int(t["min_years"]), rate=Decimal(str(t["rate"])))
        for t in (ps.anciennete_scale or [])
    )
    return engine.ParameterInput(
        cnss_employee_rate=ps.cnss_employee_rate, cnss_employer_rate=ps.cnss_employer_rate,
        cnss_ceiling=ps.cnss_ceiling, af_employer_rate=ps.af_employer_rate,
        amo_employee_rate=ps.amo_employee_rate, amo_employer_rate=ps.amo_employer_rate,
        tfp_employer_rate=ps.tfp_employer_rate, smig_monthly=ps.smig_monthly,
        working_days_per_month=ps.working_days_per_month, working_hours_per_month=ps.working_hours_per_month,
        frais_pro_rate_low=ps.frais_pro_rate_low, frais_pro_threshold_annual=ps.frais_pro_threshold_annual,
        frais_pro_rate_high=ps.frais_pro_rate_high, frais_pro_cap_annual=ps.frais_pro_cap_annual,
        family_deduction_monthly=ps.family_deduction_monthly,
        family_deduction_max_persons=ps.family_deduction_max_persons,
        ir_method=ps.ir_method, ir_brackets=brackets, anciennete_scale=scale,
        overtime_25_rate=ps.overtime_25_rate, overtime_50_rate=ps.overtime_50_rate,
        overtime_100_rate=ps.overtime_100_rate,
    )


def active_parameter_set(company, on_date: date) -> PayrollParameterSet:
    ps = (PayrollParameterSet.objects.filter(company=company, valid_from__lte=on_date)
          .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=on_date))
          .order_by("-valid_from").first())
    if ps is None:
        raise LedgerError(f"Aucun jeu de paramètres légaux de paie actif au {on_date:%d/%m/%Y}.")
    return ps


@transaction.atomic
def save_parameter_set(company, data, *, instance=None):
    vf = data.get("valid_from", instance.valid_from if instance else None)
    if not isinstance(vf, date):
        try:
            vf = date.fromisoformat(str(vf))
        except (TypeError, ValueError):
            raise LedgerError("Date de début de validité invalide (AAAA-MM-JJ).")
    vt = data.get("valid_to", instance.valid_to if instance else None)
    if vt in ("", None):
        vt = None
    elif not isinstance(vt, date):
        try:
            vt = date.fromisoformat(str(vt))
        except (TypeError, ValueError):
            raise LedgerError("Date de fin de validité invalide (AAAA-MM-JJ).")
    if vt and vt < vf:
        raise LedgerError("La fin de validité précède le début.")
    qs = PayrollParameterSet.objects.filter(company=company)
    if instance:
        qs = qs.exclude(pk=instance.pk)
    for o in qs:
        if o.valid_from <= (vt or date.max) and vf <= (o.valid_to or date.max):
            raise LedgerError(
                f"Les dates chevauchent « {o.name} » ({o.valid_from} - {o.valid_to or 'sans fin'}). "
                "Clôturez d'abord l'ancienne version avec une date de fin.")
    name = (data.get("name") if "name" in data else (instance.name if instance else "")).strip()
    if not name:
        raise LedgerError("Nom du jeu de paramètres obligatoire.")
    status = data.get("status", instance.status if instance else PayrollParameterSet.Status.CHECK)
    if status not in PayrollParameterSet.Status.values:
        raise LedgerError("Statut invalide (CHECK, CONFIRMED ou PLACEHOLDER).")
    ir_method = data.get("ir_method", instance.ir_method if instance else PayrollParameterSet.IrMethod.ANNUAL)
    if ir_method not in PayrollParameterSet.IrMethod.values:
        raise LedgerError("Méthode IR invalide (ANNUAL ou MONTHLY).")
    brackets = _validate_brackets(data["ir_brackets"]) if "ir_brackets" in data else (instance.ir_brackets if instance else [])
    if not brackets:
        raise LedgerError("Barème IR obligatoire.")
    anc = _validate_anciennete(data["anciennete_scale"]) if "anciennete_scale" in data else (instance.anciennete_scale if instance else [])

    obj = instance or PayrollParameterSet(company=company)
    obj.name, obj.valid_from, obj.valid_to, obj.status = name, vf, vt, status
    obj.source_note = str(data.get("source_note", obj.source_note))[:400]
    obj.ir_method, obj.ir_brackets, obj.anciennete_scale = ir_method, brackets, anc
    dec_fields = (
        "cnss_employee_rate", "cnss_employer_rate", "cnss_ceiling", "af_employer_rate",
        "amo_employee_rate", "amo_employer_rate", "tfp_employer_rate", "smig_monthly",
        "working_hours_per_month", "frais_pro_rate_low", "frais_pro_threshold_annual",
        "frais_pro_rate_high", "frais_pro_cap_annual", "family_deduction_monthly",
        "overtime_25_rate", "overtime_50_rate", "overtime_100_rate",
    )
    for f in dec_fields:
        if f in data and data[f] not in (None, ""):
            setattr(obj, f, _dec(data[f], f))
    for f in ("working_days_per_month", "family_deduction_max_persons"):
        if f in data and data[f] not in (None, ""):
            try:
                setattr(obj, f, int(data[f]))
            except (TypeError, ValueError):
                raise LedgerError(f"{f} invalide.")
    obj.save()
    return obj


# ------------------------------------------------------------------ employees, elements, advances
@transaction.atomic
def save_employee(company, data, *, instance=None):
    mat = (data.get("matricule") if "matricule" in data else (instance.matricule if instance else "")).strip().upper()
    fn = (data.get("first_name") if "first_name" in data else (instance.first_name if instance else "")).strip()
    ln = (data.get("last_name") if "last_name" in data else (instance.last_name if instance else "")).strip()
    if not mat or not fn or not ln:
        raise LedgerError("Matricule, prénom et nom sont obligatoires.")
    qs = Employee.objects.filter(company=company, matricule=mat)
    if instance:
        qs = qs.exclude(pk=instance.pk)
    if qs.exists():
        raise LedgerError(f"Un salarié avec le matricule {mat} existe déjà.")
    hd = data.get("hire_date", instance.hire_date if instance else None)
    if not isinstance(hd, date):
        try:
            hd = date.fromisoformat(str(hd))
        except (TypeError, ValueError):
            raise LedgerError("Date d'embauche invalide (AAAA-MM-JJ).")
    td = data.get("termination_date", instance.termination_date if instance else None)
    if td in ("", None):
        td = None
    elif not isinstance(td, date):
        try:
            td = date.fromisoformat(str(td))
        except (TypeError, ValueError):
            raise LedgerError("Date de sortie invalide.")
    if td and td < hd:
        raise LedgerError("La date de sortie précède la date d'embauche.")
    emp = instance or Employee(company=company)
    emp.matricule, emp.first_name, emp.last_name = mat, fn, ln
    emp.hire_date, emp.termination_date = hd, td
    for f in ("cin", "cnss_number", "bank_name", "rib"):
        if f in data:
            setattr(emp, f, str(data[f] or "").strip())
    if "contract_type" in data:
        if data["contract_type"] not in Employee.ContractType.values:
            raise LedgerError("Type de contrat invalide.")
        emp.contract_type = data["contract_type"]
    if "family_status" in data:
        if data["family_status"] not in Employee.FamilyStatus.values:
            raise LedgerError("Situation familiale invalide.")
        emp.family_status = data["family_status"]
    if "dependents_count" in data:
        try:
            emp.dependents_count = max(0, int(data["dependents_count"]))
        except (TypeError, ValueError):
            raise LedgerError("Nombre de personnes à charge invalide.")
    for f in ("base_salary", "cimr_rate_employee", "cimr_rate_employer"):
        if f in data:
            setattr(emp, f, _dec(data[f], f))
    if "is_active" in data:
        emp.is_active = bool(data["is_active"])
    emp.save()
    return emp


@transaction.atomic
def save_element(company, employee, data, *, instance=None):
    if employee.company_id != company.id:
        raise LedgerError("Salarié introuvable.")
    code = (data.get("code") if "code" in data else (instance.code if instance else "")).strip().upper()
    label = (data.get("label") if "label" in data else (instance.label if instance else "")).strip()
    if not code or not label:
        raise LedgerError("Code et libellé de rubrique obligatoires.")
    formula = str(data.get("formula", instance.formula if instance else "") or "").strip()
    if formula:
        # validate formula syntax eagerly via safe parser (no eval)
        engine.eval_rubric_formula(formula, {"BASE": Decimal("1000"), "PRORATED_BASE": Decimal("1000"),
                                             "DAYS": Decimal("26"), "HOURS": Decimal("191")})
    el = instance or SalaryElement(company=company, employee=employee)
    el.code, el.label, el.formula = code, label, formula
    if "kind" in data:
        if data["kind"] not in SalaryElement.Kind.values:
            raise LedgerError("Nature de rubrique invalide.")
        el.kind = data["kind"]
    if "amount" in data:
        el.amount = _dec(data["amount"], "montant")
    for b in ("is_taxable", "is_cnss_subject", "is_active"):
        if b in data:
            setattr(el, b, bool(data[b]))
    el.save()
    return el


@transaction.atomic
def create_advance(company, employee, data):
    if employee.company_id != company.id:
        raise LedgerError("Salarié introuvable.")
    label = str(data.get("label", "")).strip()
    if not label:
        raise LedgerError("Libellé d'avance obligatoire.")
    total = _dec(data.get("total_amount"), "montant total", allow_zero=False)
    inst = _dec(data.get("monthly_installment"), "mensualité", allow_zero=False)
    if inst > total:
        inst = total
    gd = data.get("grant_date")
    if not isinstance(gd, date):
        try:
            gd = date.fromisoformat(str(gd))
        except (TypeError, ValueError):
            raise LedgerError("Date d'octroi invalide.")
    kind = data.get("kind", EmployeeAdvance.Kind.AVANCE)
    if kind not in EmployeeAdvance.Kind.values:
        raise LedgerError("Type d'avance invalide.")
    return EmployeeAdvance.objects.create(
        company=company, employee=employee, kind=kind, label=label[:150], grant_date=gd,
        total_amount=total, monthly_installment=inst, remaining_amount=total,
        start_year=int(data.get("start_year") or gd.year),
        start_month=int(data.get("start_month") or gd.month),
    )


# ------------------------------------------------------------------ periods, variables, calculation, validation
@transaction.atomic
def get_or_create_period(company, year: int, month: int) -> PayrollPeriod:
    if not (1 <= int(month) <= 12) or not (2000 <= int(year) <= 2100):
        raise LedgerError("Mois ou année de paie invalide.")
    year, month = int(year), int(month)
    start = date(year, month, 1)
    end = date(year, month, calendar.monthrange(year, month)[1])
    p, _ = PayrollPeriod.objects.get_or_create(
        company=company, year=year, month=month,
        defaults={"start_date": start, "end_date": end})
    return p


@transaction.atomic
def save_variable(company, period, employee, data):
    if period.status in (PayrollPeriod.Status.VALIDATED, PayrollPeriod.Status.POSTED):
        raise LedgerError("Période déjà validée : les variables ne peuvent plus être modifiées.")
    if employee.company_id != company.id or period.company_id != company.id:
        raise LedgerError("Salarié ou période d'une autre société.")
    var, _ = PayrollVariable.objects.get_or_create(company=company, period=period, employee=employee)
    for f in ("unpaid_absence_days", "paid_leave_days", "overtime_25_hours", "overtime_50_hours",
              "overtime_100_hours", "bonus_taxable", "bonus_exempt", "stc_leave_indemnity", "stc_severance_exempt"):
        if f in data:
            setattr(var, f, _dec(data[f], f))
    for f in ("worked_days", "advance_deduction"):
        if f in data:
            setattr(var, f, None if data[f] in (None, "") else _dec(data[f], f))
    if "is_stc" in data:
        var.is_stc = bool(data["is_stc"])
    if "note" in data:
        var.note = str(data["note"] or "")[:255]
    var.save()
    return var


def scheduled_advance_for(employee, period) -> Decimal:
    """Sum of monthly installments due on `period` for active advances with remaining balance."""
    total = ZERO
    for adv in EmployeeAdvance.objects.filter(company=employee.company, employee=employee, is_active=True, remaining_amount__gt=0):
        if (period.year, period.month) >= (adv.start_year, adv.start_month):
            total += min(adv.monthly_installment, adv.remaining_amount)
    return total


def _build_employee_input(emp: Employee) -> engine.EmployeeInput:
    els = tuple(
        engine.ElementInput(
            code=e.code, label=e.label, kind=e.kind, amount=e.amount, formula=e.formula,
            is_taxable=e.is_taxable, is_cnss_subject=e.is_cnss_subject,
        ) for e in emp.elements.filter(is_active=True)
    )
    return engine.EmployeeInput(
        base_salary=emp.base_salary, hire_date=emp.hire_date, termination_date=emp.termination_date,
        dependents_count=emp.dependents_count, cimr_rate_employee=emp.cimr_rate_employee,
        cimr_rate_employer=emp.cimr_rate_employer, elements=els,
    )


def _build_variable_input(emp: Employee, period: PayrollPeriod, var: PayrollVariable | None) -> engine.VariableInput:
    auto_adv = scheduled_advance_for(emp, period)
    if var is None:
        return engine.VariableInput(advance_deduction=auto_adv)
    adv = auto_adv if var.advance_deduction is None else var.advance_deduction
    return engine.VariableInput(
        worked_days=var.worked_days, unpaid_absence_days=var.unpaid_absence_days,
        paid_leave_days=var.paid_leave_days, overtime_25_hours=var.overtime_25_hours,
        overtime_50_hours=var.overtime_50_hours, overtime_100_hours=var.overtime_100_hours,
        bonus_taxable=var.bonus_taxable, bonus_exempt=var.bonus_exempt, advance_deduction=adv,
        is_stc=var.is_stc, stc_leave_indemnity=var.stc_leave_indemnity,
        stc_severance_exempt=var.stc_severance_exempt,
    )


@transaction.atomic
def calculate_period(company, period: PayrollPeriod, user=None):
    """Calculate (or recalculate) DRAFT payslips for all active employees overlapping the period."""
    _require_payroll(user, company)
    period = PayrollPeriod.objects.select_for_update().get(pk=period.pk)
    if period.status in (PayrollPeriod.Status.VALIDATED, PayrollPeriod.Status.POSTED):
        raise LedgerError("Période déjà validée : les bulletins ne peuvent plus être recalculés.")
    ps_model = active_parameter_set(company, period.end_date)
    params = to_parameter_input(ps_model)
    emps = list(Employee.objects.filter(
        company=company, is_active=True, hire_date__lte=period.end_date
    ).filter(Q(termination_date__isnull=True) | Q(termination_date__gte=period.start_date)).prefetch_related("elements"))
    vars_map = {v.employee_id: v for v in PayrollVariable.objects.filter(company=company, period=period)}

    # remove previous DRAFT payslips before regenerating
    Payslip.objects.filter(company=company, period=period, status=Payslip.Status.DRAFT).delete()
    created = []
    for emp in emps:
        res = engine.calculate_payslip(_build_employee_input(emp), _build_variable_input(emp, period, vars_map.get(emp.id)),
                                       params, period.start_date, period.end_date)
        slip = Payslip.objects.create(
            company=company, period=period, employee=emp, parameter_set=ps_model,
            gross_salary=res.gross_salary, gross_taxable=res.gross_taxable, cnss_base=res.cnss_base,
            cnss_employee=res.cnss_employee, amo_employee=res.amo_employee, cimr_employee=res.cimr_employee,
            frais_pro=res.frais_pro, net_taxable=res.net_taxable, ir_gross=res.ir_gross,
            family_deduction=res.family_deduction, ir_net=res.ir_net, advances_deducted=res.advances_deducted,
            net_to_pay=res.net_to_pay, cnss_employer=res.cnss_employer, af_employer=res.af_employer,
            amo_employer=res.amo_employer, tfp_employer=res.tfp_employer, cimr_employer=res.cimr_employer,
            employer_cost=res.employer_cost, breakdown=res.breakdown,
        )
        for idx, ln in enumerate(res.lines, 1):
            PayslipLine.objects.create(
                payslip=slip, order=idx, code=ln.code, label=ln.label, category=ln.category,
                base=ln.base, rate=ln.rate, employee_amount=ln.employee_amount, employer_amount=ln.employer_amount,
            )
        created.append(slip)
    period.status = PayrollPeriod.Status.CALCULATED
    period.save()
    return created


@transaction.atomic
def validate_period(company, period: PayrollPeriod, user=None):
    """Lock every payslip in the period (immutable afterwards) and update remaining advance balances."""
    _require_payroll(user, company)
    period = PayrollPeriod.objects.select_for_update().get(pk=period.pk)
    if period.status in (PayrollPeriod.Status.VALIDATED, PayrollPeriod.Status.POSTED):
        raise LedgerError("Cette période de paie est déjà validée.")
    slips = list(period.payslips.select_related("employee"))
    if not slips:
        raise LedgerError("Aucun bulletin calculé pour cette période : lancez d'abord le calcul.")
    now = timezone.now()
    for slip in slips:
        before = audit.snapshot(slip)
        slip.status = Payslip.Status.VALIDATED
        slip.validated_at = now
        slip._allow_validation = True
        slip.save()
        audit.log("VALIDATE", slip, before=before, after=audit.snapshot(slip), company=company)
        # Decrement active advances proportionally up to advances_deducted
        rem_to_apply = slip.advances_deducted
        if rem_to_apply > 0:
            for adv in EmployeeAdvance.objects.select_for_update().filter(
                company=company, employee=slip.employee, is_active=True, remaining_amount__gt=0
            ).order_by("grant_date"):
                if (period.year, period.month) < (adv.start_year, adv.start_month):
                    continue
                take = min(rem_to_apply, adv.monthly_installment, adv.remaining_amount)
                if take > 0:
                    adv.remaining_amount -= take
                    if adv.remaining_amount == 0:
                        adv.is_active = False
                    adv.save()
                    rem_to_apply -= take
                if rem_to_apply <= 0:
                    break
    period.status = PayrollPeriod.Status.VALIDATED
    period.validated_at = now
    period.validated_by = user or current_user()
    period.save()
    return period


# ------------------------------------------------------------------ accounting mapping & posting
@transaction.atomic
def save_mapping(company, rubric, account_code, side, *, status=PayrollParameterSet.Status.CHECK, source_note=""):
    if rubric not in PayrollAccountMapping.Rubric.values:
        raise LedgerError("Rubrique de mapping inconnue.")
    if side not in PayrollAccountMapping.Side.values:
        raise LedgerError("Sens comptable invalide (DEBIT ou CREDIT).")
    acc = Account.objects.filter(company=company, code=str(account_code).strip()).first()
    if acc is None:
        raise LedgerError(f"Compte comptable inconnu : {account_code}.")
    obj, _ = PayrollAccountMapping.objects.update_or_create(
        company=company, rubric=rubric,
        defaults={"account": acc, "side": side, "status": status, "source_note": str(source_note or "")[:300]})
    return obj


@transaction.atomic
def post_period(company, period: PayrollPeriod, user=None):
    """Post monthly payroll as ONE balanced DRAFT entry in journal PAI (source PAIE, idempotent per period).
    Uses ONLY PayrollAccountMapping (never hard-coded accounts). Never auto-validates."""
    _require_payroll(user, company)
    period = PayrollPeriod.objects.select_for_update().get(pk=period.pk)
    if period.status == PayrollPeriod.Status.POSTED and period.entry_id:
        return period.entry
    if period.status != PayrollPeriod.Status.VALIDATED:
        raise LedgerError("Validez d'abord la période de paie avant de la comptabiliser.")

    existing = Entry.objects.filter(company=company, source_module=Entry.Source.PAIE,
                                    source_ref=f"PAIE:{period.id}").first()
    if existing:
        period.entry = existing
        period.status = PayrollPeriod.Status.POSTED
        period.save()
        return existing

    journal = Journal.objects.filter(company=company, journal_type=Journal.Type.PAIE).first()
    if journal is None:
        raise LedgerError("Aucun journal de paie (PAI) configuré pour cette société.")

    agg = period.payslips.aggregate(
        gross=Sum("gross_salary"), cnss_e=Sum("cnss_employee"), cnss_p=Sum("cnss_employer"),
        af_p=Sum("af_employer"), amo_e=Sum("amo_employee"), amo_p=Sum("amo_employer"),
        tfp_p=Sum("tfp_employer"), cimr_e=Sum("cimr_employee"), cimr_p=Sum("cimr_employer"),
        ir=Sum("ir_net"), adv=Sum("advances_deducted"), net=Sum("net_to_pay"),
    )
    v = {k: (agg[k] or ZERO) for k in agg}
    R = PayrollAccountMapping.Rubric
    rubric_amounts = [
        (R.SALAIRE_BRUT, v["gross"]),
        (R.CHARGES_CNSS_PAT, v["cnss_p"]),
        (R.CHARGES_AF_PAT, v["af_p"]),
        (R.CHARGES_AMO_PAT, v["amo_p"]),
        (R.CHARGES_TFP_PAT, v["tfp_p"]),
        (R.CHARGES_CIMR_PAT, v["cimr_p"]),
        (R.NET_A_PAYER, v["net"]),
        (R.CNSS_TOTAL, v["cnss_e"] + v["cnss_p"] + v["af_p"]),
        (R.AMO_TOTAL, v["amo_e"] + v["amo_p"]),
        (R.TFP_TOTAL, v["tfp_p"]),
        (R.CIMR_TOTAL, v["cimr_e"] + v["cimr_p"]),
        (R.IR_A_PAYER, v["ir"]),
        (R.AVANCES, v["adv"]),
    ]
    mappings = {m.rubric: m for m in PayrollAccountMapping.objects.filter(company=company).select_related("account")}
    # Group by (account, side) so the entry stays clean and compact
    grouped = defaultdict(lambda: ZERO)
    labels = {}
    for rubric, amt in rubric_amounts:
        if amt == 0:
            continue
        m = mappings.get(rubric)
        if m is None:
            raise LedgerError(f"Mapping comptable manquant pour la rubrique « {rubric.label} ».")
        side = m.side
        # handle negative net (rare if advance > net) cleanly by flipping side
        if amt < 0:
            side = PayrollAccountMapping.Side.DEBIT if side == PayrollAccountMapping.Side.CREDIT else PayrollAccountMapping.Side.CREDIT
            amt = -amt
        key = (m.account_id, side, m.account)
        grouped[key] += amt
        labels.setdefault(key, []).append(rubric.label.split(" (")[0])

    entry_lines = []
    for (acc_id, side, acc), amt in grouped.items():
        if amt == 0:
            continue
        lbl = f"Paie {period.month:02d}/{period.year} — {', '.join(labels[(acc_id, side, acc)])}"[:255]
        ln = {"account": acc, "label": lbl}
        if side == PayrollAccountMapping.Side.DEBIT:
            ln["debit"] = amt
        else:
            ln["credit"] = amt
        entry_lines.append(ln)

    tot_d = sum((l.get("debit", ZERO) for l in entry_lines), ZERO)
    tot_c = sum((l.get("credit", ZERO) for l in entry_lines), ZERO)
    if tot_d != tot_c:
        raise LedgerError(f"Écriture de paie déséquilibrée ({tot_d:.2f} ≠ {tot_c:.2f}) : vérifiez le sens débit/crédit du mapping.")

    entry = create_entry(
        company, journal, period.end_date, f"Paie {period.month:02d}/{period.year}",
        entry_lines, source_module=Entry.Source.PAIE, source_ref=f"PAIE:{period.id}",
        document_ref=f"PAIE-{period.year}{period.month:02d}", validate=False, user=user,
    )
    period.entry = entry
    period.status = PayrollPeriod.Status.POSTED
    period.save()
    return entry


def ytd_totals(payslip: Payslip) -> dict:
    """Cumulative year-to-date totals for the employee up to and including `payslip`'s month."""
    qs = Payslip.objects.filter(
        company=payslip.company, employee=payslip.employee,
        period__year=payslip.period.year, period__month__lte=payslip.period.month,
    ).filter(Q(status=Payslip.Status.VALIDATED) | Q(pk=payslip.pk))
    agg = qs.aggregate(
        gross_salary=Sum("gross_salary"), gross_taxable=Sum("gross_taxable"),
        cnss_employee=Sum("cnss_employee"), amo_employee=Sum("amo_employee"),
        net_taxable=Sum("net_taxable"), ir_net=Sum("ir_net"), net_to_pay=Sum("net_to_pay"),
    )
    return {k: (agg[k] or ZERO) for k in agg}
