"""Analytic accounting API: axes, sections, ventilation keys, and analytic reports (JSON/CSV/XLSX/PDF)."""
from ledger import analytic as svc
from ledger.models import AnalyticAxis, AnalyticSection, VentilationKey

from .http import ApiError, api, body, company_for
from .report_views import _common, _dates, _flag, _fy, _respond

MASTER = "manage_master_data"


def section_json(sec):
    return {"id": str(sec.id), "axis_id": str(sec.axis_id), "axis_code": sec.axis.code,
            "code": sec.code, "label": sec.label, "is_active": sec.is_active}


def axis_json(ax):
    return {"id": str(ax.id), "code": ax.code, "label": ax.label, "is_active": ax.is_active,
            "sections": [section_json(s) for s in ax.sections.all()]}


def key_json(k):
    return {"id": str(k.id), "axis_id": str(k.axis_id), "axis_code": k.axis.code,
            "code": k.code, "label": k.label, "is_active": k.is_active,
            "lines": [{"section": str(l.section_id), "section_code": l.section.code,
                       "section_label": l.section.label, "percentage": f"{l.percentage:.4f}".rstrip("0").rstrip(".")}
                      for l in k.lines.select_related("section").all()]}


@api(("GET", "POST"))
def axes(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = AnalyticAxis.objects.filter(company=c).prefetch_related("sections__axis")
        return [axis_json(a) for a in qs]
    c = company_for(request, company_id, MASTER)
    d = body(request)
    ax = svc.save_axis(c, code=d.get("code"), label=d.get("label"), is_active=d.get("is_active"))
    return axis_json(ax)


@api(("PUT", "DELETE"))
def axis_detail(request, company_id, axis_id):
    c = company_for(request, company_id, MASTER)
    ax = AnalyticAxis.objects.filter(company=c, pk=axis_id).first()
    if ax is None:
        raise ApiError("Axe analytique introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_axis(ax)
        return {"deleted": True}
    d = body(request)
    return axis_json(svc.save_axis(c, axis=ax, code=d.get("code"), label=d.get("label"), is_active=d.get("is_active")))


@api(("GET", "POST"))
def sections(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = AnalyticSection.objects.filter(company=c).select_related("axis")
        if request.GET.get("active") == "1":
            qs = qs.filter(is_active=True, axis__is_active=True)
        if request.GET.get("axis"):
            qs = qs.filter(axis_id=request.GET["axis"])
        return [section_json(s) for s in qs]
    c = company_for(request, company_id, MASTER)
    d = body(request)
    ax = AnalyticAxis.objects.filter(company=c, pk=d.get("axis")).first()
    if ax is None:
        raise ApiError("Axe analytique introuvable.", field="axis")
    sec = svc.save_section(c, axis=ax, code=d.get("code"), label=d.get("label"), is_active=d.get("is_active"))
    return section_json(sec)


@api(("PUT", "DELETE"))
def section_detail(request, company_id, section_id):
    c = company_for(request, company_id, MASTER)
    sec = AnalyticSection.objects.filter(company=c, pk=section_id).select_related("axis").first()
    if sec is None:
        raise ApiError("Section analytique introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_section(sec)
        return {"deleted": True}
    d = body(request)
    ax = None
    if "axis" in d:
        ax = AnalyticAxis.objects.filter(company=c, pk=d["axis"]).first()
        if ax is None:
            raise ApiError("Axe analytique introuvable.", field="axis")
    return section_json(svc.save_section(c, section=sec, axis=ax, code=d.get("code"), label=d.get("label"),
                                         is_active=d.get("is_active")))


@api(("GET", "POST"))
def keys(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = VentilationKey.objects.filter(company=c).select_related("axis").prefetch_related("lines__section")
        if request.GET.get("active") == "1":
            qs = qs.filter(is_active=True)
        return [key_json(k) for k in qs]
    c = company_for(request, company_id, MASTER)
    d = body(request)
    ax = AnalyticAxis.objects.filter(company=c, pk=d.get("axis")).first()
    if ax is None:
        raise ApiError("Axe analytique introuvable.", field="axis")
    k = svc.save_ventilation_key(c, axis=ax, code=d.get("code"), label=d.get("label"),
                                 lines=d.get("lines"), is_active=d.get("is_active"))
    return key_json(k)


@api(("PUT", "DELETE"))
def key_detail(request, company_id, key_id):
    c = company_for(request, company_id, MASTER)
    k = VentilationKey.objects.filter(company=c, pk=key_id).select_related("axis").first()
    if k is None:
        raise ApiError("Clé de ventilation introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_ventilation_key(k)
        return {"deleted": True}
    d = body(request)
    ax = None
    if "axis" in d:
        ax = AnalyticAxis.objects.filter(company=c, pk=d["axis"]).first()
        if ax is None:
            raise ApiError("Axe analytique introuvable.", field="axis")
    k = svc.save_ventilation_key(c, key=k, axis=ax, code=d.get("code"), label=d.get("label"),
                                 lines=d.get("lines") if "lines" in d else None, is_active=d.get("is_active"))
    return key_json(k)


# ------------------------------------------------------------------ analytic reports
@api(("GET",))
def analytic_balance(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    df, dt = _dates(request)
    rep = svc.analytic_balance(c, fy, axis_id=request.GET.get("axis") or None, date_from=df, date_to=dt,
                               include_closing=_flag(request, "include_closing"), **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def analytic_ledger(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    df, dt = _dates(request)
    rep = svc.analytic_grand_livre(c, fy, axis_id=request.GET.get("axis") or None,
                                   section_id=request.GET.get("section") or None, date_from=df, date_to=dt,
                                   include_closing=_flag(request, "include_closing"), **_common(request))
    return _respond(request, c, fy, rep)
