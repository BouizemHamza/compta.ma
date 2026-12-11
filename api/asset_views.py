"""Fixed-assets API."""
from django.db import transaction

from assets import reports as areports
from assets import services as svc
from assets.models import Asset, AssetFamily, DepreciationLine
from ledger.models import EntryLine, FiscalYear

from .http import ApiError, api, body, company_for, dec, parse_date
from .report_views import _fy, _respond
from .views import s


def family_json(f):
    return {"id": str(f.id), "code": f.code, "label": f.label, "default_method": f.default_method,
            "default_duration_years": f.default_duration_years,
            "asset_account": f.asset_account.code if f.asset_account_id else "",
            "depreciation_account": f.depreciation_account.code if f.depreciation_account_id else "",
            "expense_account": f.expense_account.code if f.expense_account_id else "",
            "valid_from": f.valid_from.isoformat(), "valid_to": f.valid_to.isoformat() if f.valid_to else None,
            "is_active": f.is_active, "used": f.assets.exists()}


def plan_json(l):
    st = "TODO"
    if l.entry_id:
        st = "VALIDATED" if l.entry.status == "VALIDATED" else "DRAFT"
    return {"id": str(l.id), "index": l.year_index, "start": l.period_start.isoformat(), "end": l.period_end.isoformat(),
            "amount": s(l.amount), "cumulative": s(l.cumulative), "entry_id": str(l.entry_id or ""), "status": st}


def asset_json(a, with_plan=False):
    plan = list(a.plan.select_related("entry").order_by("year_index"))
    posted = sum((l.amount for l in plan if l.entry_id and l.entry.status == "VALIDATED"), svc.ZERO)
    d = {"id": str(a.id), "code": a.code, "label": a.label, "family_id": str(a.family_id), "family": a.family.code,
         "acquisition_date": a.acquisition_date.isoformat(), "in_service_date": a.in_service_date.isoformat(),
         "acquisition_value": s(a.acquisition_value), "residual_value": s(a.residual_value),
         "method": a.method, "duration_years": a.duration_years,
         "asset_account": a.asset_account.code, "depreciation_account": a.depreciation_account.code,
         "expense_account": a.expense_account.code, "status": a.status,
         "disposal_date": a.disposal_date.isoformat() if a.disposal_date else None,
         "disposal_price": s(a.disposal_price) if a.disposal_price is not None else None,
         "purchase_entry_id": str(a.purchase_entry_id or ""), "notes": a.notes,
         "validated_depreciation": s(posted),
         "locked": any(l.entry_id and l.entry.status == "VALIDATED" for l in plan)}
    if with_plan:
        d["plan"] = [plan_json(l) for l in plan]
    return d


@api(("GET", "PUT"))
def settings(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "manage_master_data")
    if request.method == "PUT":
        b = body(request)
        svc.update_settings(c, prorata_convention=b.get("prorata_convention"), proceeds=b.get("disposal_proceeds_account"),
                            nbv=b.get("disposal_nbv_account"), receivable=b.get("disposal_receivable_account"),
                            fields=set(b))
    st = svc.settings_for(c)
    return {"prorata_convention": st.prorata_convention,
            "prorata_choices": [{"value": v, "label": l} for v, l in st.Prorata.choices],
            "disposal_proceeds_account": st.disposal_proceeds_account.code if st.disposal_proceeds_account_id else "",
            "disposal_nbv_account": st.disposal_nbv_account.code if st.disposal_nbv_account_id else "",
            "disposal_receivable_account": st.disposal_receivable_account.code if st.disposal_receivable_account_id else ""}


@api(("GET", "POST"))
def families(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "manage_master_data")
    if request.method == "POST":
        b = body(request)
        f = svc.save_family(c, code=b.get("code"), label=b.get("label"), default_method=b.get("default_method"),
                            default_duration_years=b.get("default_duration_years"), asset_account=b.get("asset_account"),
                            depreciation_account=b.get("depreciation_account"), expense_account=b.get("expense_account"),
                            valid_from=parse_date(b.get("valid_from"), "Début de validité"),
                            valid_to=parse_date(b["valid_to"], "Fin de validité") if b.get("valid_to") else None,
                            is_active=b.get("is_active", True), fields=set(b))
        return family_json(f)
    qs = AssetFamily.objects.filter(company=c).select_related("asset_account", "depreciation_account", "expense_account")
    if request.GET.get("active") == "1":
        qs = qs.filter(is_active=True)
    return [family_json(f) for f in qs]


@api(("PUT", "DELETE"))
def family_detail(request, company_id, family_id):
    c = company_for(request, company_id, "manage_master_data")
    f = AssetFamily.objects.filter(company=c, pk=family_id).first()
    if f is None:
        raise ApiError("Famille introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_family(f)
        return {"ok": True}
    b = body(request)
    f = svc.save_family(c, family=f, code=b.get("code"), label=b.get("label"), default_method=b.get("default_method"),
                        default_duration_years=b.get("default_duration_years"), asset_account=b.get("asset_account"),
                        depreciation_account=b.get("depreciation_account"), expense_account=b.get("expense_account"),
                        valid_from=parse_date(b["valid_from"], "Début de validité") if b.get("valid_from") else None,
                        valid_to=parse_date(b["valid_to"], "Fin de validité") if b.get("valid_to") else None,
                        is_active=b.get("is_active"), fields=set(b))
    return family_json(f)


@api(("GET", "POST"))
def assets(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "write")
    if request.method == "POST":
        b = body(request)
        fam = AssetFamily.objects.filter(company=c, pk=b.get("family")).first()
        if fam is None:
            raise ApiError("Famille introuvable.", field="family")
        line = None
        if b.get("purchase_line"):
            line = EntryLine.objects.filter(company=c, pk=b["purchase_line"]).select_related("entry", "account").first()
            if line is None:
                raise ApiError("Ligne d'écriture introuvable.", status=404)
        a = svc.create_asset(c, code=b.get("code"), label=b.get("label"), family=fam,
                             acquisition_date=parse_date(b.get("acquisition_date"), "Date d'acquisition"),
                             in_service_date=parse_date(b.get("in_service_date"), "Date de mise en service"),
                             acquisition_value=dec(b.get("acquisition_value"), "Valeur"),
                             residual_value=dec(b.get("residual_value"), "Valeur résiduelle"),
                             duration_years=b.get("duration_years"), method=b.get("method") or None,
                             asset_account=b.get("asset_account"), depreciation_account=b.get("depreciation_account"),
                             expense_account=b.get("expense_account"), purchase_line=line, notes=b.get("notes", ""),
                             user=request.user)
        return asset_json(a, with_plan=True)
    g = request.GET
    qs = Asset.objects.filter(company=c).select_related("family", "asset_account", "depreciation_account", "expense_account")
    if g.get("status"):
        qs = qs.filter(status=g["status"])
    if g.get("family"):
        qs = qs.filter(family_id=g["family"])
    if g.get("q"):
        from django.db.models import Q
        qs = qs.filter(Q(code__icontains=g["q"]) | Q(label__icontains=g["q"]))
    return [asset_json(a) for a in qs]


@api(("GET", "PUT", "DELETE"))
def asset_detail(request, company_id, asset_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "write")
    a = Asset.objects.filter(company=c, pk=asset_id).select_related("family").first()
    if a is None:
        raise ApiError("Immobilisation introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_asset(a, user=request.user)
        return {"ok": True}
    if request.method == "PUT":
        b = body(request)
        ch = {}
        for k in ("label", "notes", "method"):
            if k in b:
                ch[k] = b[k]
        for k in ("acquisition_value", "residual_value"):
            if k in b:
                ch[k] = dec(b[k], k)
        if "duration_years" in b:
            ch["duration_years"] = int(b["duration_years"])
        for k in ("in_service_date", "acquisition_date"):
            if k in b:
                ch[k] = parse_date(b[k], k)
        a = svc.update_asset(a, user=request.user, **ch)
    return asset_json(a, with_plan=True)


@api(("POST",))
def asset_regenerate(request, company_id, asset_id):
    c = company_for(request, company_id, "write")
    a = Asset.objects.filter(company=c, pk=asset_id).first()
    if a is None:
        raise ApiError("Immobilisation introuvable.", status=404)
    return asset_json(svc.regenerate_plan(a, user=request.user), with_plan=True)


@api(("POST",))
def asset_dispose(request, company_id, asset_id):
    c = company_for(request, company_id, "write")
    a = Asset.objects.filter(company=c, pk=asset_id).first()
    if a is None:
        raise ApiError("Immobilisation introuvable.", status=404)
    b = body(request)
    e = svc.dispose_asset(a, disposal_date=parse_date(b.get("date"), "Date de sortie"), price=dec(b.get("price"), "Prix"),
                          kind=b.get("kind", "CESSION"), user=request.user)
    a.refresh_from_db()
    d = asset_json(a, with_plan=True)
    d["entry_id"] = str(e.id)
    return d


def _dot_json(r):
    return {"line_id": str(r["line"].id), "asset_id": str(r["asset"].id), "code": r["asset"].code,
            "label": r["asset"].label, "period_end": r["line"].period_end.isoformat(), "amount": s(r["amount"]),
            "status": r["status"], "earlier_unposted": r["earlier_unposted"], "entry_id": str(r["line"].entry_id or "")}


@api(("GET", "POST"))
def dotations(request, company_id):
    """GET = preview of the fiscal year's dotations; POST = create the DRAFT entries (idempotent)."""
    c = company_for(request, company_id, "read" if request.method == "GET" else "write")
    fy = _fy(c, request if request.method == "GET" else _Q(request, body(request)))
    if request.method == "POST":
        b = body(request)
        res = svc.generate_year_dotations(c, fy, user=request.user, asset_ids=b.get("asset_ids") or None)
    else:
        res = None
    rows = svc.dotation_rows(c, fy)
    out = {"rows": [_dot_json(r) for r in rows],
           "total": s(sum((r["amount"] for r in rows), svc.ZERO))}
    if res:
        out.update(res)
    return out


class _Q:
    """Adapter so the report helper `_fy` can read fiscal_year from a JSON body."""
    def __init__(self, request, b):
        self.GET = {"fiscal_year": b.get("fiscal_year")}


@api(("GET",))
def report_etat(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    return _respond(request, c, fy, areports.etat_immobilisations(c, fy, family=request.GET.get("family") or None))


@api(("GET",))
def report_tableau(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    n = max(1, min(int(request.GET.get("years", 5) or 5), 15))
    fys = list(FiscalYear.objects.filter(company=c, start_date__gte=fy.start_date).order_by("start_date")[:n])
    return _respond(request, c, fy, areports.tableau_amortissements(c, fys, family=request.GET.get("family") or None))
