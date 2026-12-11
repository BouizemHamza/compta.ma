"""États financiers API: templates (editable mapping), computed statements with checks, line drill-down,
fiscal-result capture, Simpl-IS stub. Rules live in the `statements` app; permissions: read for consultation,
manage_master_data for the mapping, write for the fiscal-result items."""
import re

from django.http import HttpResponse

from ledger import exports
from ledger.errors import LedgerError
from ledger.models import FiscalYear

from statements import engine, fiscal, mapping
from statements.exporter import SimplIsExporter
from statements.models import FiscalResultItem, StatementTemplate

from .http import ApiError, api, body, company_for, upload
from .report_views import _flag, _respond


def _fy(company, request):
    fid = request.GET.get("fiscal_year")
    fy = FiscalYear.objects.filter(company=company, pk=fid).first() if fid else \
        FiscalYear.objects.filter(company=company).order_by("-start_date").first()
    if fy is None:
        raise ApiError("Exercice introuvable.", status=404)
    return fy


def _template(company, template_id):
    t = StatementTemplate.objects.filter(company=company, pk=template_id).first()
    if t is None:
        raise ApiError("Modèle introuvable.", status=404)
    return t


def _kind(request):
    kind = request.GET.get("kind", "")
    if kind not in {c for c, _ in StatementTemplate.Kind.choices}:
        raise ApiError("Type d'état invalide.", field="kind")
    return kind


def template_json(t, with_lines=False):
    out = {"id": str(t.id), "kind": t.kind, "accounting_model": t.accounting_model, "name": t.name, "version": t.version,
           "valid_from": t.valid_from.isoformat(), "valid_to": t.valid_to.isoformat() if t.valid_to else None,
           "is_placeholder": t.is_placeholder, "source_note": t.source_note, "lines_count": t.lines.count()}
    if with_lines:
        out["lines"] = mapping.template_to_dict(t)["lines"]
    return out


def _file(data, filename, ctype):
    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@api(("GET", "POST"))
def templates(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = StatementTemplate.objects.filter(company=c)
        if request.GET.get("kind"):
            qs = qs.filter(kind=request.GET["kind"])
        return [template_json(t) for t in qs]
    c = company_for(request, company_id, "manage_master_data")
    b = body(request)
    return template_json(mapping.create_template(c, b, b.get("lines") or []), with_lines=True)


@api(("POST",))
def template_import(request, company_id):
    c = company_for(request, company_id, "manage_master_data")
    name, raw = upload(request)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ApiError("Le fichier doit être encodé en UTF-8.", field="file")
    if name.lower().endswith(".csv"):
        meta = {k: request.POST.get(k, "") for k in ("kind", "accounting_model", "name", "version", "valid_from", "valid_to", "source_note")}
        t = mapping.import_template(c, text, fmt="csv", meta=meta)
    else:
        t = mapping.import_template(c, text, fmt="json")
    return template_json(t, with_lines=True)


@api(("GET", "PATCH", "DELETE"))
def template_detail(request, company_id, template_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        return template_json(_template(c, template_id), with_lines=True)
    c = company_for(request, company_id, "manage_master_data")
    t = _template(c, template_id)
    if request.method == "DELETE":
        t.delete()
        return {"deleted": True}
    return template_json(mapping.update_template(t, body(request)), with_lines=True)


@api(("PUT",))
def template_lines(request, company_id, template_id):
    c = company_for(request, company_id, "manage_master_data")
    t = _template(c, template_id)
    lines = body(request).get("lines")
    if not isinstance(lines, list) or not all(isinstance(x, dict) for x in lines):
        raise ApiError("Liste de lignes attendue.", field="lines")
    mapping.replace_lines(t, lines)
    return template_json(t, with_lines=True)


@api(("GET",))
def template_export(request, company_id, template_id):
    c = company_for(request, company_id)
    t = _template(c, template_id)
    fmt = request.GET.get("format", "json")
    base = re.sub(r"[^A-Za-z0-9]+", "_", f"{t.kind}_{t.accounting_model}_{t.valid_from}").lower()
    if fmt == "csv":
        return _file(mapping.lines_to_csv(t).encode("utf-8"), f"{base}.csv", "text/csv; charset=utf-8")
    if fmt == "json":
        return _file(mapping.template_to_json(t).encode("utf-8"), f"{base}.json", "application/json; charset=utf-8")
    raise ApiError("Format d'export inconnu (json, csv).")


@api(("GET",))
def compute(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    kind = _kind(request)
    template = None
    if request.GET.get("template"):
        template = _template(c, request.GET["template"])
        if template.kind != kind:
            raise ApiError("Ce modèle n'est pas du type demandé.")
    result = engine.compute(c, fy, kind, template=template)
    fmt = request.GET.get("format", "json")
    if fmt == "json":
        return result
    if fmt not in exports.CONTENT_TYPES:
        raise ApiError("Format d'export inconnu (json, csv, xlsx, pdf).")
    if result["template"] is None:
        raise ApiError(result["message"], status=404)
    data, ctype, ext = exports.render(engine.report_dict(result), fmt, company=c, fiscal_year=fy,
                                      decimal_comma=_flag(request, "decimal_comma"))
    return _file(data, f"{kind.lower()}.{ext}", ctype)


@api(("GET",))
def line_detail(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    kind = _kind(request)
    t = _template(c, request.GET["template"]) if request.GET.get("template") else \
        mapping.active_template(c, kind, fy.end_date)
    if t is None:
        raise ApiError("Aucun modèle actif.", status=404)
    out = engine.line_accounts(c, fy, t, request.GET.get("code", ""))
    if out is None:
        raise ApiError("Ligne introuvable.", status=404)
    return out


# --------------------------------------------------------------------------- résultat fiscal
def _item_json(i):
    return {"id": str(i.id), "kind": i.kind, "label": i.label, "amount": f"{i.amount:.2f}", "note": i.note}


def _summary_json(c, fy):
    s = fiscal.summary(c, fy)
    return {"fiscal_year": str(fy.id), "accounting_result": f"{s['accounting_result']:.2f}",
            "reintegrations": f"{s['reintegrations']:.2f}", "deductions": f"{s['deductions']:.2f}",
            "fiscal_result": f"{s['fiscal_result']:.2f}", "is_deficit": s["is_deficit"],
            "locked": fy.status == FiscalYear.Status.LOCKED, "items": [_item_json(i) for i in s["items"]]}


@api(("GET", "POST"))
def fiscal_result(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        return _summary_json(c, _fy(c, request))
    c = company_for(request, company_id, "write")
    fy = _fy(c, request)
    b = body(request)
    fiscal.add_item(c, fy, b.get("kind"), b.get("label"), b.get("amount"), b.get("note", ""))
    return _summary_json(c, fy)


@api(("PATCH", "DELETE"))
def fiscal_item(request, company_id, item_id):
    c = company_for(request, company_id, "write")
    item = FiscalResultItem.objects.filter(company=c, pk=item_id).select_related("fiscal_year").first()
    if item is None:
        raise ApiError("Ligne introuvable.", status=404)
    fy = item.fiscal_year
    if request.method == "DELETE":
        fiscal.delete_item(item)
    else:
        b = body(request)
        fiscal.update_item(item, **{k: b[k] for k in ("kind", "label", "amount", "note") if k in b})
    return _summary_json(c, fy)


@api(("GET",))
def fiscal_result_report(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    fmt = request.GET.get("format", "csv")
    if fmt not in exports.CONTENT_TYPES:
        raise ApiError("Format d'export inconnu (csv, xlsx, pdf).")
    data, ctype, ext = exports.render(fiscal.report_dict(c, fy), fmt, company=c, fiscal_year=fy,
                                      decimal_comma=_flag(request, "decimal_comma"))
    return _file(data, f"resultat_fiscal.{ext}", ctype)


@api(("POST",))
def simpl_is_export(request, company_id):
    c = company_for(request, company_id, "validate")
    fy = _fy(c, request)
    try:
        SimplIsExporter().export(c, fy)
    except NotImplementedError as e:
        raise ApiError(str(e), status=501)
    return {}


@api(("GET",))
def ice_summary(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    kind = request.GET.get("kind", "VENTES").upper()
    return _respond(request, c, fy, fiscal.ice_summary_report(c, fy, kind=kind))
