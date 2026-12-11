"""Payroll (PAIE) API. Every endpoint enforces permission 'payroll' (403 without it, 404 other company, 401 anon).
Every READ of a payslip (JSON detail or PDF bulletin) writes an explicit AuditLog 'READ' entry."""
from datetime import date
from decimal import Decimal

from django.http import HttpResponse

from core import audit
from ledger import exports
from payroll import engine, reports, seed, services as svc
from payroll.exporters import CnssDamancomExporter, SimplIrExporter
from payroll.models import (Employee, EmployeeAdvance, PayrollAccountMapping, PayrollParameterSet, PayrollPeriod,
                            PayrollVariable, Payslip, SalaryElement)

from .http import ApiError, api, body, company_for, dec, parse_date
from .report_views import _flag, _respond
from .views import s

PERM = "payroll"


def _obj(model, company, pk, what):
    o = model.objects.filter(company=company, pk=pk).first()
    if o is None:
        raise ApiError(f"{what} introuvable.", status=404)
    return o


def emp_json(e):
    return {
        "id": str(e.id), "matricule": e.matricule, "first_name": e.first_name, "last_name": e.last_name,
        "full_name": e.full_name, "cin": e.cin, "cnss_number": e.cnss_number,
        "hire_date": e.hire_date.isoformat(), "termination_date": e.termination_date.isoformat() if e.termination_date else None,
        "contract_type": e.contract_type, "family_status": e.family_status, "dependents_count": e.dependents_count,
        "bank_name": e.bank_name, "rib": e.rib, "base_salary": s(e.base_salary),
        "cimr_rate_employee": s(e.cimr_rate_employee), "cimr_rate_employer": s(e.cimr_rate_employer),
        "is_active": e.is_active,
        "elements": [{"id": str(el.id), "code": el.code, "label": el.label, "kind": el.kind,
                      "amount": s(el.amount), "formula": el.formula, "is_taxable": el.is_taxable,
                      "is_cnss_subject": el.is_cnss_subject, "is_active": el.is_active}
                     for el in e.elements.all()],
    }


def param_json(p):
    return {
        "id": str(p.id), "name": p.name, "valid_from": p.valid_from.isoformat(),
        "valid_to": p.valid_to.isoformat() if p.valid_to else None, "status": p.status,
        "source_note": p.source_note, "cnss_employee_rate": f"{p.cnss_employee_rate:.3f}",
        "cnss_employer_rate": f"{p.cnss_employer_rate:.3f}", "cnss_ceiling": s(p.cnss_ceiling),
        "af_employer_rate": f"{p.af_employer_rate:.3f}", "amo_employee_rate": f"{p.amo_employee_rate:.3f}",
        "amo_employer_rate": f"{p.amo_employer_rate:.3f}", "tfp_employer_rate": f"{p.tfp_employer_rate:.3f}",
        "smig_monthly": s(p.smig_monthly), "working_days_per_month": p.working_days_per_month,
        "working_hours_per_month": s(p.working_hours_per_month),
        "frais_pro_rate_low": f"{p.frais_pro_rate_low:.3f}", "frais_pro_threshold_annual": s(p.frais_pro_threshold_annual),
        "frais_pro_rate_high": f"{p.frais_pro_rate_high:.3f}", "frais_pro_cap_annual": s(p.frais_pro_cap_annual),
        "family_deduction_monthly": s(p.family_deduction_monthly),
        "family_deduction_max_persons": p.family_deduction_max_persons,
        "ir_method": p.ir_method, "ir_brackets": p.ir_brackets, "anciennete_scale": p.anciennete_scale,
        "overtime_25_rate": s(p.overtime_25_rate), "overtime_50_rate": s(p.overtime_50_rate),
        "overtime_100_rate": s(p.overtime_100_rate),
    }


def period_json(p):
    return {
        "id": str(p.id), "year": p.year, "month": p.month, "label": f"{p.month:02d}/{p.year}",
        "start_date": p.start_date.isoformat(), "end_date": p.end_date.isoformat(), "status": p.status,
        "entry_id": str(p.entry_id or ""), "payslips_count": p.payslips.count(),
        "validated_at": p.validated_at.isoformat() if p.validated_at else None,
    }


def slip_json(sl, with_lines=False):
    out = {
        "id": str(sl.id), "period_id": str(sl.period_id), "period_label": f"{sl.period.month:02d}/{sl.period.year}",
        "employee_id": str(sl.employee_id), "matricule": sl.employee.matricule,
        "employee_name": sl.employee.full_name, "status": sl.status,
        "parameter_set_name": sl.parameter_set.name, "parameter_set_status": sl.parameter_set.status,
        "gross_salary": s(sl.gross_salary), "gross_taxable": s(sl.gross_taxable), "cnss_base": s(sl.cnss_base),
        "cnss_employee": s(sl.cnss_employee), "amo_employee": s(sl.amo_employee), "cimr_employee": s(sl.cimr_employee),
        "frais_pro": s(sl.frais_pro), "net_taxable": s(sl.net_taxable), "ir_gross": s(sl.ir_gross),
        "family_deduction": s(sl.family_deduction), "ir_net": s(sl.ir_net),
        "advances_deducted": s(sl.advances_deducted), "net_to_pay": s(sl.net_to_pay),
        "cnss_employer": s(sl.cnss_employer), "af_employer": s(sl.af_employer), "amo_employer": s(sl.amo_employer),
        "tfp_employer": s(sl.tfp_employer), "cimr_employer": s(sl.cimr_employer), "employer_cost": s(sl.employer_cost),
        "breakdown": sl.breakdown,
    }
    if with_lines:
        ytd = svc.ytd_totals(sl)
        out["ytd"] = {k: s(v) for k, v in ytd.items()}
        out["lines"] = [{"id": str(l.id), "code": l.code, "label": l.label, "category": l.category,
                         "base": s(l.base) if l.base is not None else None,
                         "rate": f"{l.rate:.2f}" if l.rate is not None else None,
                         "employee_amount": s(l.employee_amount), "employer_amount": s(l.employer_amount)}
                        for l in sl.lines.all()]
    return out


# ------------------------------------------------------------------ employees, elements, advances
@api(("GET", "POST"))
def employees(request, company_id):
    c = company_for(request, company_id, PERM)
    if request.method == "GET":
        qs = Employee.objects.filter(company=c).prefetch_related("elements")
        return [emp_json(e) for e in qs]
    return emp_json(svc.save_employee(c, body(request)))


@api(("GET", "PUT", "DELETE"))
def employee_detail(request, company_id, employee_id):
    c = company_for(request, company_id, PERM)
    e = _obj(Employee, c, employee_id, "Salarié")
    if request.method == "GET":
        return emp_json(e)
    if request.method == "DELETE":
        if e.payslips.exists():
            raise ApiError("Salarié ayant déjà des bulletins : désactivez-le au lieu de le supprimer.")
        e.delete()
        return {"deleted": True}
    return emp_json(svc.save_employee(c, body(request), instance=e))


@api(("POST",))
def employee_elements(request, company_id, employee_id):
    c = company_for(request, company_id, PERM)
    e = _obj(Employee, c, employee_id, "Salarié")
    el = svc.save_element(c, e, body(request))
    return {"id": str(el.id), "code": el.code, "label": el.label, "kind": el.kind, "amount": s(el.amount),
            "formula": el.formula, "is_taxable": el.is_taxable, "is_cnss_subject": el.is_cnss_subject}


@api(("DELETE",))
def element_detail(request, company_id, element_id):
    c = company_for(request, company_id, PERM)
    el = _obj(SalaryElement, c, element_id, "Rubrique")
    el.delete()
    return {"deleted": True}


@api(("GET", "POST"))
def advances(request, company_id):
    c = company_for(request, company_id, PERM)
    if request.method == "GET":
        qs = EmployeeAdvance.objects.filter(company=c).select_related("employee")
        return [{"id": str(a.id), "employee_id": str(a.employee_id), "employee_name": a.employee.full_name,
                 "kind": a.kind, "label": a.label, "grant_date": a.grant_date.isoformat(),
                 "total_amount": s(a.total_amount), "monthly_installment": s(a.monthly_installment),
                 "remaining_amount": s(a.remaining_amount), "start_year": a.start_year,
                 "start_month": a.start_month, "is_active": a.is_active} for a in qs]
    d = body(request)
    emp = _obj(Employee, c, d.get("employee"), "Salarié")
    a = svc.create_advance(c, emp, d)
    return {"id": str(a.id), "remaining_amount": s(a.remaining_amount)}


@api(("DELETE",))
def advance_detail(request, company_id, advance_id):
    c = company_for(request, company_id, PERM)
    a = _obj(EmployeeAdvance, c, advance_id, "Avance")
    a.delete()
    return {"deleted": True}


# ------------------------------------------------------------------ parameters & mappings
@api(("GET", "POST"))
def parameters(request, company_id):
    c = company_for(request, company_id, PERM)
    if request.method == "GET":
        return [param_json(p) for p in PayrollParameterSet.objects.filter(company=c)]
    return param_json(svc.save_parameter_set(c, body(request)))


@api(("PUT", "DELETE"))
def parameter_detail(request, company_id, param_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollParameterSet, c, param_id, "Jeu de paramètres")
    if request.method == "DELETE":
        if Payslip.objects.filter(parameter_set=p).exists():
            raise ApiError("Ce jeu de paramètres a déjà été utilisé pour des bulletins : clôturez-le avec une date de fin.")
        p.delete()
        return {"deleted": True}
    return param_json(svc.save_parameter_set(c, body(request), instance=p))


@api(("POST",))
def parameters_seed(request, company_id):
    c = company_for(request, company_id, PERM)
    return param_json(seed.seed_parameter_set(c))


@api(("GET", "POST"))
def mappings(request, company_id):
    c = company_for(request, company_id, PERM)
    if request.method == "GET":
        rows = PayrollAccountMapping.objects.filter(company=c).select_related("account")
        return {
            "rubrics": [{"value": v, "label": l} for v, l in PayrollAccountMapping.Rubric.choices],
            "items": [{"id": str(m.id), "rubric": m.rubric, "rubric_label": m.get_rubric_display(),
                       "account": m.account.code, "account_label": m.account.label, "side": m.side,
                       "status": m.status, "source_note": m.source_note} for m in rows],
        }
    d = body(request)
    m = svc.save_mapping(c, d.get("rubric"), d.get("account"), d.get("side"),
                         status=d.get("status", PayrollParameterSet.Status.CHECK),
                         source_note=d.get("source_note", ""))
    return {"id": str(m.id), "rubric": m.rubric, "account": m.account.code, "side": m.side, "status": m.status}


@api(("POST",))
def mappings_seed(request, company_id):
    c = company_for(request, company_id, PERM)
    seed.seed_account_mappings(c)
    return {"seeded": True}


# ------------------------------------------------------------------ periods, variables, calculation, posting
@api(("GET", "POST"))
def periods(request, company_id):
    c = company_for(request, company_id, PERM)
    if request.method == "GET":
        qs = PayrollPeriod.objects.filter(company=c)
        if request.GET.get("year") and request.GET["year"].isdigit():
            qs = qs.filter(year=int(request.GET["year"]))
        return [period_json(p) for p in qs]
    d = body(request)
    return period_json(svc.get_or_create_period(c, d.get("year"), d.get("month")))


@api(("GET", "PUT"))
def period_variables(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    if request.method == "GET":
        emps = list(Employee.objects.filter(company=c, is_active=True))
        vmap = {v.employee_id: v for v in PayrollVariable.objects.filter(company=c, period=p)}
        out = []
        for e in emps:
            v = vmap.get(e.id)
            out.append({
                "employee_id": str(e.id), "matricule": e.matricule, "employee_name": e.full_name,
                "worked_days": s(v.worked_days) if (v and v.worked_days is not None) else "",
                "unpaid_absence_days": s(v.unpaid_absence_days) if v else "0.00",
                "paid_leave_days": s(v.paid_leave_days) if v else "0.00",
                "overtime_25_hours": s(v.overtime_25_hours) if v else "0.00",
                "overtime_50_hours": s(v.overtime_50_hours) if v else "0.00",
                "overtime_100_hours": s(v.overtime_100_hours) if v else "0.00",
                "bonus_taxable": s(v.bonus_taxable) if v else "0.00",
                "bonus_exempt": s(v.bonus_exempt) if v else "0.00",
                "advance_deduction": s(v.advance_deduction) if (v and v.advance_deduction is not None) else "",
                "scheduled_advance": s(svc.scheduled_advance_for(e, p)),
                "is_stc": v.is_stc if v else False,
                "stc_leave_indemnity": s(v.stc_leave_indemnity) if v else "0.00",
                "stc_severance_exempt": s(v.stc_severance_exempt) if v else "0.00",
                "note": v.note if v else "",
            })
        return out
    d = body(request)
    emp = _obj(Employee, c, d.get("employee_id"), "Salarié")
    svc.save_variable(c, p, emp, d)
    return {"saved": True}


@api(("POST",))
def period_calculate(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    slips = svc.calculate_period(c, p, user=request.user)
    return {"period": period_json(PayrollPeriod.objects.get(pk=p.pk)),
            "payslips": [slip_json(sl) for sl in slips]}


@api(("POST",))
def period_validate(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    p = svc.validate_period(c, p, user=request.user)
    return period_json(p)


@api(("POST",))
def period_post(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    e = svc.post_period(c, p, user=request.user)
    return {"entry_id": str(e.id), "status": e.status, "journal": e.journal.code,
            "entry_date": e.entry_date.isoformat()}


@api(("GET",))
def period_payslips(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    qs = p.payslips.select_related("employee", "period", "parameter_set")
    return [slip_json(sl) for sl in qs]


@api(("GET",))
def payslip_detail(request, company_id, payslip_id):
    c = company_for(request, company_id, PERM)
    sl = Payslip.objects.filter(company=c, pk=payslip_id).select_related(
        "employee", "period", "parameter_set").prefetch_related("lines").first()
    if sl is None:
        raise ApiError("Bulletin de paie introuvable.", status=404)
    audit.log("READ", sl, after={"employee": sl.employee.matricule, "period": f"{sl.period.month:02d}/{sl.period.year}"}, company=c)
    return slip_json(sl, with_lines=True)


@api(("GET",))
def payslip_pdf(request, company_id, payslip_id):
    c = company_for(request, company_id, PERM)
    sl = Payslip.objects.filter(company=c, pk=payslip_id).select_related(
        "company", "employee", "period", "parameter_set").prefetch_related("lines").first()
    if sl is None:
        raise ApiError("Bulletin de paie introuvable.", status=404)
    audit.log("READ", sl, after={"format": "pdf", "employee": sl.employee.matricule}, company=c)
    pdf = reports.bulletin_pdf(sl)
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="bulletin_{sl.employee.matricule}_{sl.period.year}{sl.period.month:02d}.pdf"'
    return resp


@api(("POST",))
def simulate_net_to_gross(request, company_id):
    c = company_for(request, company_id, PERM)
    d = body(request)
    target = dec(d.get("target_net"), "Net cible")
    on_date = parse_date(d["date"], "Date") if d.get("date") else date.today()
    ps = svc.active_parameter_set(c, on_date)
    params = svc.to_parameter_input(ps)
    emp = engine.EmployeeInput(
        base_salary=Decimal("0"), hire_date=on_date,
        dependents_count=max(0, int(d.get("dependents_count") or 0)),
        cimr_rate_employee=dec(d.get("cimr_rate_employee") or "0", "CIMR sal."),
        cimr_rate_employer=dec(d.get("cimr_rate_employer") or "0", "CIMR pat."),
    )
    sim = engine.simulate_net_to_gross(target, emp, engine.VariableInput(), params,
                                       date(on_date.year, on_date.month, 1), on_date)
    res = sim["result"]
    return {
        "target_net": s(sim["target_net"]), "base_salary": s(sim["base_salary"]),
        "achieved_net": s(sim["achieved_net"]), "diff": s(sim["diff"]),
        "within_tolerance": sim["within_tolerance"], "gross_salary": s(res.gross_salary),
        "cnss_employee": s(res.cnss_employee), "amo_employee": s(res.amo_employee),
        "ir_net": s(res.ir_net), "employer_cost": s(res.employer_cost),
        "parameter_set_status": ps.status,
    }


# ------------------------------------------------------------------ reports & declaration stubs
REPORT_MAP = {
    "journal": reports.journal_de_paie,
    "recap": reports.etat_recapitulatif,
    "virement": reports.ordre_de_virement,
    "ir": reports.ir_monthly_summary,
}


@api(("GET",))
def period_report(request, company_id, period_id, kind):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    fn = REPORT_MAP.get(kind)
    if fn is None:
        raise ApiError("Rapport de paie inconnu (journal, recap, virement, ir).")
    rep = fn(c, p)
    fmt = request.GET.get("format", "json")
    if fmt == "json":
        return _respond(request, c, None, rep)
    if fmt not in exports.CONTENT_TYPES:
        raise ApiError("Format d'export inconnu (json, csv, xlsx, pdf).")
    data, ctype, ext = exports.render(rep, fmt, company=c, fiscal_year=None,
                                      decimal_comma=_flag(request, "decimal_comma"))
    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="paie_{kind}_{p.year}{p.month:02d}.{ext}"'
    return resp


@api(("POST",))
def export_cnss_stub(request, company_id, period_id):
    c = company_for(request, company_id, PERM)
    p = _obj(PayrollPeriod, c, period_id, "Période de paie")
    try:
        CnssDamancomExporter().export(c, p)
    except NotImplementedError as e:
        raise ApiError(str(e), status=501)
    return {}


@api(("POST",))
def export_simpl_ir_stub(request, company_id):
    c = company_for(request, company_id, PERM)
    year = int(body(request).get("year") or date.today().year)
    try:
        SimplIrExporter().export(c, year)
    except NotImplementedError as e:
        raise ApiError(str(e), status=501)
    return {}
