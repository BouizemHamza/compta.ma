"""Multi-currency API: currencies, dated exchange rates + CSV/XLSX import, year-end revaluation, FX balances report."""
from datetime import date

from ledger import currency as svc
from ledger.models import Currency, ExchangeRate

from .http import ApiError, api, body, company_for, parse_date, upload
from .report_views import _common, _fy, _respond

MASTER = "manage_master_data"


def ccy_json(c):
    return {"id": str(c.id), "code": c.code, "label": c.label, "is_active": c.is_active}


def rate_json(r):
    return {"id": str(r.id), "currency_id": str(r.currency_id), "currency": r.currency.code,
            "rate_date": r.rate_date.isoformat(), "rate": f"{r.rate:.6f}", "source": r.source}


@api(("GET", "POST"))
def currencies(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = Currency.objects.filter(company=c)
        if request.GET.get("active") == "1":
            qs = qs.filter(is_active=True)
        return [ccy_json(x) for x in qs]
    c = company_for(request, company_id, MASTER)
    d = body(request)
    return ccy_json(svc.save_currency(c, code=d.get("code"), label=d.get("label"), is_active=d.get("is_active")))


@api(("PUT", "DELETE"))
def currency_detail(request, company_id, currency_id):
    c = company_for(request, company_id, MASTER)
    obj = Currency.objects.filter(company=c, pk=currency_id).first()
    if obj is None:
        raise ApiError("Devise introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_currency(obj)
        return {"deleted": True}
    d = body(request)
    return ccy_json(svc.save_currency(c, currency=obj, code=d.get("code"), label=d.get("label"),
                                      is_active=d.get("is_active")))


@api(("GET", "POST"))
def exchange_rates(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        qs = ExchangeRate.objects.filter(company=c).select_related("currency")
        if request.GET.get("currency"):
            qs = qs.filter(currency__code=request.GET["currency"].strip().upper())
        return [rate_json(r) for r in qs[:500]]
    c = company_for(request, company_id, MASTER)
    d = body(request)
    r = svc.save_rate(c, currency=d.get("currency"), rate_date=parse_date(d.get("rate_date"), "Date"),
                      rate=d.get("rate"), source=d.get("source", ""))
    return rate_json(r)


@api(("DELETE",))
def exchange_rate_detail(request, company_id, rate_id):
    c = company_for(request, company_id, MASTER)
    obj = ExchangeRate.objects.filter(company=c, pk=rate_id).first()
    if obj is None:
        raise ApiError("Taux de change introuvable.", status=404)
    svc.delete_rate(obj)
    return {"deleted": True}


@api(("GET",))
def rate_lookup(request, company_id):
    c = company_for(request, company_id)
    ccy = (request.GET.get("currency") or "").strip().upper()
    if not ccy:
        raise ApiError("Devise requise.", field="currency")
    on_date = parse_date(request.GET["date"], "Date") if request.GET.get("date") else date.today()
    r = svc.rate_for(c, ccy, on_date)
    return {"currency": ccy, "date": on_date.isoformat(), "rate": f"{r:.6f}" if r is not None else None}


@api(("POST",))
def rates_import(request, company_id):
    c = company_for(request, company_id, MASTER)
    name, raw = upload(request)
    commit = not request.path.endswith("/preview/")
    return svc.import_rates(c, name, raw, commit=commit)


@api(("GET", "POST"))
def revaluation(request, company_id):
    if request.method == "GET":
        c = company_for(request, company_id)
        fy = _fy(c, request)
        prev = svc.preview_revaluation(c, fy)
        return {
            "fiscal_year": str(fy.id), "as_of": fy.end_date.isoformat(),
            "rates": {k: f"{v:.6f}" for k, v in prev["rates"].items()},
            "total_loss": f"{prev['total_loss']:.2f}", "total_gain": f"{prev['total_gain']:.2f}",
            "existing_entry_id": str(prev["existing_entry"].id) if prev["existing_entry"] else None,
            "items": [{
                "line_id": it["line_id"], "entry_id": it["entry_id"], "entry_date": it["entry_date"].isoformat(),
                "document_ref": it["document_ref"], "account": it["account"].code,
                "third_party": it["third_party"].name if it["third_party"] else "",
                "side": it["side"], "currency": it["currency"],
                "foreign_amount": f"{it['foreign_amount']:.2f}",
                "historical_rate": f"{it['historical_rate']:.6f}", "closing_rate": f"{it['closing_rate']:.6f}",
                "historical_mad": f"{it['historical_mad']:.2f}", "revalued_mad": f"{it['revalued_mad']:.2f}",
                "latent_loss": f"{it['latent_loss']:.2f}", "latent_gain": f"{it['latent_gain']:.2f}",
            } for it in prev["items"]],
        }
    c = company_for(request, company_id, "write")
    fy = _fy(c, request)
    d = body(request)
    entry = svc.post_revaluation(c, fy, closing_rates=d.get("rates"), user=request.user)
    return {"entry_id": str(entry.id), "status": entry.status, "journal": entry.journal.code,
            "entry_date": entry.entry_date.isoformat()}


@api(("GET",))
def fx_balances(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    as_of = parse_date(request.GET["as_of"], "Date d'arrêté") if request.GET.get("as_of") else fy.end_date
    rep = svc.fx_balances_report(c, fy, as_of=as_of, currency=request.GET.get("currency", ""), **_common(request))
    return _respond(request, c, fy, rep)
