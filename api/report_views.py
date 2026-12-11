"""Report endpoints: JSON for the screen, ?format=csv|xlsx|pdf for exports. Permission 'read'."""
import re
from datetime import date
from decimal import Decimal

from django.http import HttpResponse

from ledger import exports, reports
from ledger.models import FiscalYear

from .http import ApiError, api, company_for, parse_date

PAGE_SIZE = 500


def _s(v):
    return f"{v:.2f}" if isinstance(v, Decimal) else v


def _json_row(r):
    out = {}
    for k, v in r.items():
        out[k] = _s(v) if isinstance(v, Decimal) else (v.isoformat() if isinstance(v, date) else v)
    return out


def _flag(request, name):
    return request.GET.get(name) in ("1", "true", "on")


def _fy(company, request):
    fid = request.GET.get("fiscal_year")
    fy = FiscalYear.objects.filter(company=company, pk=fid).first() if fid else \
        FiscalYear.objects.filter(company=company).order_by("-start_date").first()
    if fy is None:
        raise ApiError("Exercice introuvable.", status=404)
    return fy


def _dates(request):
    g = request.GET
    return (parse_date(g["date_from"], "Date de début") if g.get("date_from") else None,
            parse_date(g["date_to"], "Date de fin") if g.get("date_to") else None)


def _tp(request):
    return request.GET.get("third_party") or None


def _respond(request, company, fy, report):
    fmt = request.GET.get("format", "json")
    if fmt == "json":
        try:
            page = max(1, int(request.GET.get("page", "1")))
        except ValueError:
            raise ApiError("Page invalide.")
        rows = report["rows"]
        pages = max(1, -(-len(rows) // PAGE_SIZE))
        chunk = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
        return {"title": report["title"], "subtitle": report["subtitle"], "columns": [c for c in report["columns"] if not c.get("export_only")],
                "rows": [_json_row(r) for r in chunk], "count": len(rows), "page": page, "pages": pages,
                "totals": {k: _s(v) for k, v in report["totals"].items()} if report.get("totals") else None,
                "meta": {k: _s(v) for k, v in report.get("meta", {}).items()}}
    if fmt not in exports.CONTENT_TYPES:
        raise ApiError("Format d'export inconnu (json, csv, xlsx, pdf).")
    data, ctype, ext = exports.render(report, fmt, company=company, fiscal_year=fy,
                                      decimal_comma=_flag(request, "decimal_comma"))
    name = re.sub(r"[^A-Za-z0-9]+", "_", report["title"]).strip("_").lower()
    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="{name}.{ext}"'
    return resp


def _common(request):
    return {"include_drafts": _flag(request, "include_drafts")}


@api(("GET",))
def general_ledger(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    g = request.GET
    df, dt = _dates(request)
    rep = reports.general_ledger(c, fy, date_from=df, date_to=dt, account_from=g.get("account_from", ""),
                                 account_to=g.get("account_to", ""), include_closing=_flag(request, "include_closing"),
                                 **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def auxiliary_ledger(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    df, dt = _dates(request)
    rep = reports.general_ledger(c, fy, date_from=df, date_to=dt, group="third_party", third_party=_tp(request),
                                 kind=request.GET.get("kind", ""), include_closing=_flag(request, "include_closing"),
                                 **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def journal_report(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    df, dt = _dates(request)
    if not request.GET.get("journal"):
        raise ApiError("Journal requis.", field="journal")
    rep = reports.journal_report(c, fy, journal_id=request.GET["journal"], date_from=df, date_to=dt, **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def journal_centralisateur(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    df, dt = _dates(request)
    return _respond(request, c, fy, reports.journal_centralisateur(c, fy, date_from=df, date_to=dt, **_common(request)))


@api(("GET",))
def balance(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    g = request.GET
    df, dt = _dates(request)
    classes = [x for x in g.get("classes", "").split(",") if x.strip().isdigit()]
    rep = reports.balance(c, fy, date_from=df, date_to=dt, classes=classes, only_moved=_flag(request, "only_moved"),
                          group="third_party" if g.get("group") == "third_party" else "account",
                          kind=g.get("kind", ""), include_closing=_flag(request, "include_closing"), **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def aged_balance(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    g = request.GET
    as_of = parse_date(g["as_of"], "Date d'arrêté") if g.get("as_of") else date.today()
    try:
        edges = [int(x) for x in g.get("edges", "30,60,90").split(",") if x.strip()]
    except ValueError:
        raise ApiError("Tranches invalides.", field="edges")
    rep = reports.aged_balance(c, kind=g.get("kind", "CLIENT"), as_of=as_of, edges=edges, third_party=_tp(request),
                               **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def justificatif(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    g = request.GET
    as_of = parse_date(g["as_of"], "Date d'arrêté") if g.get("as_of") else date.today()
    rep = reports.justificatif(c, as_of=as_of, account_code=g.get("account", ""), third_party=_tp(request),
                               **_common(request))
    return _respond(request, c, fy, rep)


@api(("GET",))
def fec(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    if request.GET.get("format", "json") == "pdf":
        raise ApiError("L'export de type FEC existe en csv ou xlsx uniquement.")
    return _respond(request, c, fy, reports.fec_export(c, fy))
