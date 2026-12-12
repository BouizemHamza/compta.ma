"""Master data API: accounts, chart import, tiers, journals, TVA codes, settings, company, fiscal years."""
from datetime import date

from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q

from core.models import Company
from ledger import closing, master
from ledger.errors import LedgerError
from ledger.models import Account, Entry, EntryLine, FiscalYear, Journal, TaxCode, ThirdParty

from .http import ApiError, api, body, company_for, dec, parse_date, upload
from .views import s

MASTER = "manage_master_data"


def page_args(request, default=50):
    try:
        size = max(1, min(int(request.GET.get("page_size", default)), 200))
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        raise ApiError("Pagination invalide.")
    return page, size


def paged(qs, request, ser):
    if request.GET.get("page_size") == "all":
        items = [ser(x) for x in qs]
        return {"count": len(items), "page": 1, "pages": 1, "results": items}
    page, size = page_args(request)
    p = Paginator(qs, size)
    pg = p.get_page(page)
    return {"count": p.count, "page": pg.number, "pages": p.num_pages, "results": [ser(x) for x in pg]}


def get_or_404(model, company, pk, what):
    obj = model.objects.filter(company=company, pk=pk).first()
    if obj is None:
        raise ApiError(f"{what} introuvable.", status=404)
    return obj


# ------------------------------------------------------------------ accounts
def account_json(a, used=None):
    d = {"id": str(a.id), "code": a.code, "label": a.label, "class": a.account_class, "type": a.account_type,
         "is_reconcilable": a.is_reconcilable, "is_active": a.is_active,
         "default_analytic_section": str(a.default_analytic_section_id) if a.default_analytic_section_id else "",
         "default_analytic_section_code": a.default_analytic_section.code if a.default_analytic_section_id else ""}
    if used is not None:
        d["used"] = used
    return d


@api(("GET", "POST"))
def account_list(request, company_id):
    """Management list (paginated, all accounts). The autocomplete lives in views.accounts."""
    if request.method == "POST":
        c = company_for(request, company_id, MASTER)
        d = body(request)
        a = master.create_account(c, d.get("code", ""), d.get("label", ""), d.get("type", Account.Type.GENERAL),
                                  d.get("is_reconcilable", False))
        return account_json(a, used=False)
    c = company_for(request, company_id)
    g = request.GET
    used = Exists(EntryLine.objects.filter(account=OuterRef("pk"))) | Exists(ThirdParty.objects.filter(account=OuterRef("pk")))
    qs = Account.objects.filter(company=c).select_related("default_analytic_section").annotate(used=used)
    if g.get("q"):
        qs = qs.filter(Q(code__startswith=g["q"]) | Q(label__icontains=g["q"]))
    if g.get("class"):
        if not g["class"].isdigit():
            raise ApiError("Classe invalide.")
        qs = qs.filter(account_class=int(g["class"]))
    if g.get("type"):
        qs = qs.filter(account_type=g["type"])
    if g.get("active") in ("0", "1"):
        qs = qs.filter(is_active=g["active"] == "1")
    return paged(qs.order_by("code"), request, lambda a: account_json(a, a.used))


@api(("GET", "PUT"))
def account_detail(request, company_id, account_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else MASTER)
    a = get_or_404(Account, c, account_id, "Compte")
    if request.method == "GET":
        return {**account_json(a, master.account_is_used(a)), "balance": s(master.account_balance(a))}
    d = body(request)
    a = master.update_account(a, code=d.get("code"), label=d.get("label"), account_type=d.get("type"),
                              is_reconcilable=d.get("is_reconcilable"), is_active=d.get("is_active"),
                              default_analytic_section_id=d.get("default_analytic_section"),
                              set_default_section="default_analytic_section" in d)
    return account_json(a, master.account_is_used(a))


def _import(request, company_id, parse, plan, apply, perm):
    c = company_for(request, company_id, perm)
    name, data = upload(request)
    rows = parse(name, data)
    if request.path.endswith("/preview/"):
        p = plan(c, rows)
        return {"summary": master.summarize(p), "rows": p[:500], "truncated": len(p) > 500}
    return {"summary": apply(c, rows)}


@api(("POST",))
def account_import(request, company_id):
    return _import(request, company_id, master.parse_chart_rows, master.plan_chart_import, master.apply_chart_import, MASTER)


# --------------------------------------------------------------------- tiers
def tier_json(t):
    return {"id": str(t.id), "kind": t.kind, "name": t.name, "ice": t.ice, "identifiant_fiscal": t.identifiant_fiscal,
            "payment_term_days": t.payment_term_days, "account_code": t.account.code, "account_id": str(t.account_id),
            "is_active": t.is_active}


@api(("GET", "POST"))
def tier_list(request, company_id):
    if request.method == "POST":
        c = company_for(request, company_id, "write")
        d = body(request)
        t = master.create_third_party(c, d.get("kind"), d.get("name", ""), ice=d.get("ice", ""),
                                      identifiant_fiscal=d.get("identifiant_fiscal", ""),
                                      payment_term_days=d.get("payment_term_days", 60), account_code=d.get("account_code") or None)
        return tier_json(t)
    c = company_for(request, company_id)
    g = request.GET
    qs = ThirdParty.objects.filter(company=c).select_related("account")
    if g.get("kind") in ("CLIENT", "FOURNISSEUR"):
        qs = qs.filter(kind=g["kind"])
    if g.get("q"):
        qs = qs.filter(Q(name__icontains=g["q"]) | Q(ice__startswith=g["q"]) | Q(account__code__startswith=g["q"]))
    if g.get("active") in ("0", "1"):
        qs = qs.filter(is_active=g["active"] == "1")
    return paged(qs.order_by("name"), request, tier_json)


@api(("GET", "PUT"))
def tier_detail(request, company_id, tier_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "write")
    t = get_or_404(ThirdParty, c, tier_id, "Tiers")
    if request.method == "GET":
        return tier_json(t)
    d = body(request)
    return tier_json(master.update_third_party(t, name=d.get("name"), ice=d.get("ice"), identifiant_fiscal=d.get("identifiant_fiscal"),
                                               payment_term_days=d.get("payment_term_days"), is_active=d.get("is_active")))


@api(("POST",))
def tier_import(request, company_id):
    return _import(request, company_id, master.parse_tiers_rows, master.plan_tiers_import, master.apply_tiers_import, "write")


# ------------------------------------------------------------------ journals
def journal_json(j, used=None):
    d = {"id": str(j.id), "code": j.code, "name": j.name, "type": j.journal_type,
         "counterpart": j.counterpart_account.code if j.counterpart_account_id else ""}
    if used is not None:
        d["used"] = used
    return d


@api(("POST",))
def journal_create(request, company_id):
    c = company_for(request, company_id, MASTER)
    d = body(request)
    j = master.save_journal(c, code=d.get("code"), name=d.get("name"), journal_type=d.get("type"),
                            counterpart_code=d.get("counterpart"), set_counterpart=True)
    return journal_json(j, False)


@api(("PUT", "DELETE"))
def journal_detail(request, company_id, journal_id):
    c = company_for(request, company_id, MASTER)
    j = get_or_404(Journal, c, journal_id, "Journal")
    if request.method == "DELETE":
        master.delete_journal(j)
        return {"deleted": True}
    d = body(request)
    j = master.save_journal(c, journal=j, code=d.get("code"), name=d.get("name"), journal_type=d.get("type"),
                            counterpart_code=d.get("counterpart"), set_counterpart="counterpart" in d)
    return journal_json(j, Entry.objects.filter(journal=j).exists())


# ----------------------------------------------------------------- tax codes
def taxcode_json(t, used=None):
    d = {"id": str(t.id), "code": t.code, "label": t.label, "rate": s(t.rate), "kind": t.kind,
         "account": t.account.code if t.account_id else "", "valid_from": t.valid_from.isoformat() if t.valid_from else None,
         "valid_to": t.valid_to.isoformat() if t.valid_to else None, "is_active": t.is_active}
    if used is not None:
        d["used"] = used
    return d


def _dates(d):
    if "valid_from" in d or "valid_to" in d:
        return True, (parse_date(d["valid_from"], "début de validité") if d.get("valid_from") else None), \
            (parse_date(d["valid_to"], "fin de validité") if d.get("valid_to") else None)
    return False, None, None


@api(("POST",))
def taxcode_create(request, company_id):
    c = company_for(request, company_id, MASTER)
    d = body(request)
    has, vf, vt = _dates(d)
    t = master.save_tax_code(c, code=d.get("code"), label=d.get("label"), rate=dec(d.get("rate"), "taux") if "rate" in d else None,
                             kind=d.get("kind"), account_code=d.get("account"), set_account=True,
                             valid_from=vf, valid_to=vt, set_dates=has, is_active=d.get("is_active"))
    return taxcode_json(t, False)


@api(("PUT", "DELETE"))
def taxcode_detail(request, company_id, taxcode_id):
    c = company_for(request, company_id, MASTER)
    t = get_or_404(TaxCode, c, taxcode_id, "Code TVA")
    if request.method == "DELETE":
        master.delete_tax_code(t)
        return {"deleted": True}
    d = body(request)
    has, vf, vt = _dates(d)
    t = master.save_tax_code(c, tax_code=t, code=d.get("code"), label=d.get("label"),
                             rate=dec(d.get("rate"), "taux") if "rate" in d else None, kind=d.get("kind"),
                             account_code=d.get("account"), set_account="account" in d,
                             valid_from=vf, valid_to=vt, set_dates=has, is_active=d.get("is_active"))
    return taxcode_json(t, EntryLine.objects.filter(tax_code=t).exists())


# ------------------------------------------------------------------ settings
def settings_json(st):
    return {"result_profit_account": st.result_profit_account.code if st.result_profit_account_id else "",
            "result_loss_account": st.result_loss_account.code if st.result_loss_account_id else "",
            "client_account_prefix": st.client_account_prefix, "supplier_account_prefix": st.supplier_account_prefix,
            "tiers_suffix_width": st.tiers_suffix_width, "lettering_tolerance": f"{st.lettering_tolerance:.2f}",
            "lettering_gain_account": st.lettering_gain_account.code if st.lettering_gain_account_id else "",
            "lettering_loss_account": st.lettering_loss_account.code if st.lettering_loss_account_id else "",
            "fx_conversion_asset_account": st.fx_conversion_asset_account.code if st.fx_conversion_asset_account_id else "",
            "fx_conversion_liability_account": st.fx_conversion_liability_account.code if st.fx_conversion_liability_account_id else ""}


@api(("GET", "PUT"))
def ledger_settings(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else MASTER)
    if request.method == "GET":
        return settings_json(master.get_settings(c))
    d = body(request)
    try:
        width = int(d["tiers_suffix_width"]) if "tiers_suffix_width" in d else None
    except (TypeError, ValueError):
        raise ApiError("Nombre de chiffres invalide.", field="tiers_suffix_width")
    st = master.update_settings(
        c, result_profit_account=d.get("result_profit_account"), result_loss_account=d.get("result_loss_account"),
        client_account_prefix=d.get("client_account_prefix"), supplier_account_prefix=d.get("supplier_account_prefix"),
        tiers_suffix_width=width, lettering_tolerance=d.get("lettering_tolerance"),
        lettering_gain_account=d.get("lettering_gain_account"), lettering_loss_account=d.get("lettering_loss_account"),
        fx_conversion_asset_account=d.get("fx_conversion_asset_account"),
        fx_conversion_liability_account=d.get("fx_conversion_liability_account"),
        fields=[k for k in ("result_profit_account", "result_loss_account", "lettering_gain_account",
                            "lettering_loss_account", "fx_conversion_asset_account", "fx_conversion_liability_account")
                if k in d])
    return settings_json(st)


COMPANY_FIELDS = ("name", "legal_form", "ice", "identifiant_fiscal", "registre_commerce", "numero_cnss", "patente",
                  "address", "city", "tva_regime", "tva_periodicity", "accounting_model", "base_currency")
COMPANY_BOOL_FIELDS = ("tva_only",)


def company_json(c):
    return {**{f: getattr(c, f) for f in COMPANY_FIELDS}, **{f: getattr(c, f) for f in COMPANY_BOOL_FIELDS}}


@api(("GET", "PUT"))
def company_settings(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else MASTER)
    if request.method == "GET":
        return company_json(c)
    d = body(request)
    for f in COMPANY_FIELDS:
        if f in d:
            setattr(c, f, str(d[f]).strip())
    for f in COMPANY_BOOL_FIELDS:
        if f in d:
            setattr(c, f, bool(d[f]))
    c.full_clean()
    c.save()
    return company_json(c)


# --------------------------------------------------------------- fiscal years
def fy_json(fy):
    real = Entry.objects.filter(fiscal_year=fy)
    closing_e = real.filter(source_module=Entry.Source.CLOSING).first()
    nxt = closing.next_fiscal_year(fy)
    opening_e = Entry.objects.filter(company=fy.company, source_module=Entry.Source.OPENING, source_ref=str(fy.pk)).first()
    return {"id": str(fy.id), "start_date": fy.start_date.isoformat(), "end_date": fy.end_date.isoformat(), "status": fy.status,
            "drafts": real.filter(status=Entry.Status.DRAFT).exclude(source_module__in=(Entry.Source.OPENING, Entry.Source.CLOSING)).count(),
            "entries": real.count(), "result": s(closing.year_result(fy.company, fy)),
            "closing_entry": closing_e.status if closing_e else None, "opening_entry": opening_e.status if opening_e else None,
            "next_year_id": str(nxt.id) if nxt else None}


@api(("POST",))
def fiscal_year_create(request, company_id):
    c = company_for(request, company_id, "close_period")
    d = body(request)
    start, end = parse_date(d.get("start_date"), "début"), parse_date(d.get("end_date"), "fin")
    if end <= start:
        raise ApiError("La fin de l'exercice doit suivre son début.")
    if (end - start).days > 731:
        raise ApiError("Un exercice ne peut pas dépasser 24 mois.")
    fy = FiscalYear(company=c, start_date=start, end_date=end)
    fy.full_clean()
    fy.save()
    return fy_json(fy)


ACTIONS = {
    "provisional-close": closing.provisional_close,
    "reopen": closing.reopen_fiscal_year,
    "lock": closing.lock_fiscal_year,
}


@api(("GET", "POST"))
def fiscal_year_detail(request, company_id, fy_id):
    c = company_for(request, company_id)
    fy = get_or_404(FiscalYear, c, fy_id, "Exercice")
    return fy_json(fy)


@api(("POST",))
def fiscal_year_action(request, company_id, fy_id, action):
    c = company_for(request, company_id, "close_period")
    fy = get_or_404(FiscalYear, c, fy_id, "Exercice")
    if action in ACTIONS:
        ACTIONS[action](fy, user=request.user)
    elif action == "closing-entry":
        closing.generate_closing_entry(fy, user=request.user)
    elif action == "opening-entry":
        closing.generate_opening_entry(fy, user=request.user)
    elif action == "create-next":
        closing.create_next_fiscal_year(fy)
    else:
        raise ApiError("Action inconnue.", status=404)
    return fy_json(FiscalYear.objects.get(pk=fy.pk))
