"""TVA API: declarations (engine) + TVA-seule invoices + reports."""
from datetime import date

from ledger.models import Account, TaxCode

from tva import reports as treports
from tva import services as svc
from tva.exporters import TvaExporter
from tva.models import TvaDeclaration, TvaOnlyInvoice, TvaProrataRate, TvaSettings

from .http import ApiError, api, body, company_for, dec, parse_date
from .report_views import _respond
from .views import s


def decl_json(d, with_items=False):
    out = {"id": str(d.id), "period_start": d.period_start.isoformat(), "period_end": d.period_end.isoformat(),
          "regime": d.regime, "status": d.status, "collectee": s(d.collectee), "deductible_charges": s(d.deductible_charges),
          "deductible_immos": s(d.deductible_immos), "credit_reported": s(d.credit_reported), "tva_due": s(d.tva_due),
          "credit_carried": s(d.credit_carried), "entry_id": str(d.entry_id or ""),
          "validated_at": d.validated_at.isoformat() if d.validated_at else None}
    if with_items:
        out["items"] = [{"id": str(i.id), "kind": i.kind, "rate": s(i.rate), "document_date": i.document_date.isoformat(),
                         "document_ref": i.document_ref, "third_party_name": i.third_party_name,
                         "third_party_ice": i.third_party_ice, "base": s(i.base), "tva_amount": s(i.tva_amount),
                         "fraction": s(i.fraction * 100), "source_entry_id": str(i.source_entry_id or ""),
                         "source_invoice_id": str(i.source_invoice_id or "")} for i in d.items.order_by("document_date")]
    return out


def invoice_json(i):
    return {"id": str(i.id), "kind": i.kind, "third_party_name": i.third_party_name, "third_party_ice": i.third_party_ice,
           "third_party_if": i.third_party_if, "number": i.number, "invoice_date": i.invoice_date.isoformat(),
           "ht": s(i.ht), "tax_code": i.tax_code.code, "rate": s(i.rate), "tva_amount": s(i.tva_amount), "ttc": s(i.ttc),
           "payment_date": i.payment_date.isoformat() if i.payment_date else None, "payment_mode": i.payment_mode}


@api(("GET",))
def periods(request, company_id):
    c = company_for(request, company_id)
    try:
        year = int(request.GET.get("year", date.today().year))
    except ValueError:
        raise ApiError("Année invalide.")
    existing = {d.period_start.isoformat(): d for d in TvaDeclaration.objects.filter(company=c, period_start__year=year)}
    out = []
    for p in svc.periods_for_year(c, year):
        d = existing.get(p["start"].isoformat())
        out.append({"start": p["start"].isoformat(), "end": p["end"].isoformat(), "label": p["label"],
                   "declaration": decl_json(d) if d else None})
    return out


@api(("POST",))
def calculate(request, company_id):
    c = company_for(request, company_id, "write")
    b = body(request)
    decl = svc.compute_declaration(c, parse_date(b.get("period_start"), "Début de période"),
                                   parse_date(b.get("period_end"), "Fin de période"), user=request.user)
    return decl_json(decl, with_items=True)


@api(("GET",))
def declaration_detail(request, company_id, declaration_id):
    c = company_for(request, company_id)
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    return decl_json(d, with_items=True)


@api(("POST",))
def validate(request, company_id, declaration_id):
    c = company_for(request, company_id, "validate")
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    return decl_json(svc.validate_declaration(d, user=request.user), with_items=True)


@api(("POST",))
def file(request, company_id, declaration_id):
    c = company_for(request, company_id, "validate")
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    return decl_json(svc.file_declaration(d, user=request.user))


@api(("GET",))
def report_declaration(request, company_id, declaration_id):
    c = company_for(request, company_id)
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    return _respond(request, c, None, treports.declaration_report(d))


@api(("GET",))
def report_detail_ice(request, company_id, declaration_id):
    c = company_for(request, company_id)
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    return _respond(request, c, None, treports.detail_par_ice(d))


@api(("GET",))
def export_dgi(request, company_id, declaration_id):
    c = company_for(request, company_id)
    d = TvaDeclaration.objects.filter(company=c, pk=declaration_id).first()
    if d is None:
        raise ApiError("Déclaration introuvable.", status=404)
    try:
        TvaExporter().export(d)
    except NotImplementedError as e:
        raise ApiError(str(e), status=501)


@api(("GET", "PUT"))
def settings_view(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "manage_master_data")
    st = svc.settings_for(c)
    if request.method == "PUT":
        b = body(request)

        def acc(code):
            if not str(code or "").strip():
                return None
            a = Account.objects.filter(company=c, code=str(code).strip()).first()
            if a is None:
                raise ApiError("Compte introuvable.", status=404)
            return a
        if "account_due" in b:
            st.account_due = acc(b["account_due"])
        if "account_credit" in b:
            st.account_credit = acc(b["account_credit"])
        if "prorata_enabled" in b:
            st.prorata_enabled = bool(b["prorata_enabled"])
        st.full_clean()
        st.save()
    return {"account_due": st.account_due.code if st.account_due_id else "", "account_credit": st.account_credit.code if st.account_credit_id else "",
           "prorata_enabled": st.prorata_enabled}


@api(("GET", "POST"))
def prorata_rates(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "manage_master_data")
    if request.method == "POST":
        b = body(request)
        try:
            year = int(b.get("year"))
        except (TypeError, ValueError):
            raise ApiError("Année invalide.", field="year")
        r, _ = TvaProrataRate.objects.update_or_create(company=c, year=year, defaults={"percentage": dec(b.get("percentage"), "Pourcentage")})
        r.full_clean()
        r.save()
    return [{"year": r.year, "percentage": s(r.percentage)} for r in TvaProrataRate.objects.filter(company=c)]


@api(("GET", "POST"))
def invoices(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "write")
    if request.method == "POST":
        b = body(request)
        tc = TaxCode.objects.filter(company=c, pk=b.get("tax_code")).first()
        if tc is None:
            raise ApiError("Code TVA introuvable.", status=404, field="tax_code")
        inv = svc.save_invoice(c, kind=b.get("kind"), third_party_name=b.get("third_party_name"),
                               third_party_ice=b.get("third_party_ice", ""), third_party_if=b.get("third_party_if", ""),
                               number=b.get("number"), invoice_date=parse_date(b.get("invoice_date"), "Date de facture"),
                               ht=dec(b.get("ht"), "HT"), tax_code=tc,
                               payment_date=parse_date(b["payment_date"], "Date de paiement") if b.get("payment_date") else None,
                               payment_mode=b.get("payment_mode", ""), user=request.user)
        return invoice_json(inv)
    g = request.GET
    qs = TvaOnlyInvoice.objects.filter(company=c).select_related("tax_code")
    if g.get("kind"):
        qs = qs.filter(kind=g["kind"])
    if g.get("q"):
        from django.db.models import Q
        qs = qs.filter(Q(number__icontains=g["q"]) | Q(third_party_name__icontains=g["q"]))
    return [invoice_json(i) for i in qs]


@api(("PUT", "DELETE"))
def invoice_detail(request, company_id, invoice_id):
    c = company_for(request, company_id, "write")
    inv = TvaOnlyInvoice.objects.filter(company=c, pk=invoice_id).select_related("tax_code").first()
    if inv is None:
        raise ApiError("Facture introuvable.", status=404)
    if request.method == "DELETE":
        svc.delete_invoice(inv, user=request.user)
        return {"ok": True}
    b = body(request)
    tc = TaxCode.objects.filter(company=c, pk=b["tax_code"]).first() if "tax_code" in b else None
    if "tax_code" in b and tc is None:
        raise ApiError("Code TVA introuvable.", status=404, field="tax_code")
    inv = svc.save_invoice(c, invoice=inv, kind=b.get("kind"), third_party_name=b.get("third_party_name"),
                           third_party_ice=b.get("third_party_ice"), third_party_if=b.get("third_party_if"),
                           number=b.get("number"), invoice_date=parse_date(b["invoice_date"], "Date de facture") if b.get("invoice_date") else None,
                           ht=dec(b["ht"], "HT") if "ht" in b else None, tax_code=tc,
                           payment_date=parse_date(b["payment_date"], "Date de paiement") if b.get("payment_date") else None,
                           payment_mode=b.get("payment_mode"), fields=set(b), user=request.user)
    return invoice_json(inv)
