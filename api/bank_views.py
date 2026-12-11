"""Bank reconciliation API."""
from datetime import date

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404

from core.models import companies_for
from ledger import bank
from ledger.models import BankAccountConfig, BankMatch, BankStatementLine, EntryLine

from .http import ApiError, api, body, company_for, dec, parse_date, upload
from .report_views import _respond
from .views import s

MASTER = "manage_master_data"


def config_json(cfg):
    return {"id": str(cfg.id), "account": cfg.account.code, "account_label": cfg.account.label,
            "journal": cfg.journal.code, "bank_name": cfg.bank_name, "column_mapping": cfg.column_mapping,
            "is_active": cfg.is_active}


def _cfg(request, company_id, config_id, perm="read"):
    c = company_for(request, company_id, perm)
    cfg = BankAccountConfig.objects.filter(company=c, pk=config_id).select_related("account", "journal").first()
    if cfg is None:
        raise ApiError("Compte bancaire introuvable.", status=404)
    return c, cfg


def sline_json(l):
    return {"id": str(l.id), "date": l.date.isoformat(), "value_date": l.value_date.isoformat() if l.value_date else None,
            "label": l.label, "reference": l.reference, "amount": s(l.amount), "match_id": str(l.match_id or ""),
            "entry_id": str(l.entry_id or "")}


def eline_json(l):
    e = l.entry
    return {"id": str(l.id), "entry_id": str(e.id), "date": e.entry_date.isoformat(), "piece": e.document_ref,
            "label": l.label or e.description, "net": s(l.debit - l.credit), "number": e.number}


@api(("GET", "POST"))
def configs(request, company_id):
    if request.method == "POST":
        c = company_for(request, company_id, MASTER)
        d = body(request)
        cfg = bank.save_config(c, account_code=d.get("account"), journal_code=d.get("journal"),
                               bank_name=d.get("bank_name"), mapping=d.get("column_mapping", {}) or {})
        return config_json(cfg)
    c = company_for(request, company_id)
    return [config_json(x) for x in BankAccountConfig.objects.filter(company=c).select_related("account", "journal")
            .order_by("account__code")]


@api(("GET", "PUT"))
def config_detail(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id, "read" if request.method == "GET" else MASTER)
    if request.method == "GET":
        return config_json(cfg)
    d = body(request)
    cfg = bank.save_config(c, config=cfg, journal_code=d.get("journal"), bank_name=d.get("bank_name"),
                           mapping=d.get("column_mapping"), is_active=d.get("is_active"))
    return config_json(cfg)


def _opt_amount(request, name):
    v = request.POST.get(name, "").strip()
    if not v:
        return None
    try:
        return bank.parse_decimal_amount(v)
    except Exception as e:
        raise ApiError(str(e), field=name)


def _do_import(request, company_id, config_id, preview):
    c, cfg = _cfg(request, company_id, config_id, "write")
    name, data = upload(request)
    plan = bank.plan_import(cfg, bank.parse_statement(cfg, name, data))
    summary = bank.summarize(plan)
    if preview:
        return {"summary": summary, "rows": [
            {"line": p["line"], "action": p["action"], "date": p["date"].isoformat() if p["date"] else None,
             "label": p["label"], "reference": p["reference"], "amount": s(p["amount"]) if p["amount"] is not None else None,
             "message": p["error"]} for p in plan[:300]], "truncated": len(plan) > 300}
    st = bank.apply_import(cfg, plan, user=request.user, filename=name, opening_balance=_opt_amount(request, "opening_balance"),
                           closing_balance=_opt_amount(request, "closing_balance"))
    return {"summary": summary, "statement_id": str(st.id) if st else None}


@api(("POST",))
def statement_import(request, company_id, config_id):
    return _do_import(request, company_id, config_id, preview=False)


@api(("POST",))
def statement_preview(request, company_id, config_id):
    return _do_import(request, company_id, config_id, preview=True)


@api(("GET",))
def statement_lines(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id)
    g = request.GET
    qs = BankStatementLine.objects.filter(config=cfg)
    if g.get("status") == "unmatched":
        qs = qs.filter(match__isnull=True)
    elif g.get("status") == "matched":
        qs = qs.filter(match__isnull=False)
    page = Paginator(qs.order_by("date", "id"), 100).get_page(g.get("page", 1))
    return {"count": page.paginator.count, "page": page.number, "pages": page.paginator.num_pages,
            "results": [sline_json(l) for l in page]}


@api(("GET",))
def ledger_lines(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id)
    qs = bank.ledger_candidates(cfg)
    page = Paginator(qs, 100).get_page(request.GET.get("page", 1))
    return {"count": page.paginator.count, "page": page.number, "pages": page.paginator.num_pages,
            "results": [eline_json(l) for l in page]}


@api(("GET",))
def proposals(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id)
    try:
        window = int(request.GET.get("window", "5"))
    except ValueError:
        raise ApiError("Fenêtre invalide.", field="window")
    if not 0 <= window <= 60:
        raise ApiError("Fenêtre invalide (0 à 60 jours).", field="window")
    return [{"statement_line": sline_json(p["statement_line"]), "lines": [eline_json(l) for l in p["lines"]],
             "reasons": p["reasons"]} for p in bank.propose_matches(cfg, window_days=window)]


@api(("POST",))
def reconcile(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id, "write")
    d = body(request)
    m = bank.reconcile(cfg, d.get("statement_line_ids") or [], d.get("entry_line_ids") or [], user=request.user)
    return {"match_id": str(m.id)}


@api(("POST",))
def unreconcile(request, company_id, match_id):
    c = company_for(request, company_id, "write")
    m = BankMatch.objects.filter(company=c, pk=match_id).first()
    if m is None:
        raise ApiError("Pointage introuvable.", status=404)
    return {"lines": bank.unreconcile(m, user=request.user)}


@api(("POST",))
def create_entry(request, company_id, line_id):
    c = company_for(request, company_id, "write")
    l = BankStatementLine.objects.filter(company=c, pk=line_id).select_related("config__account", "config__journal").first()
    if l is None:
        raise ApiError("Ligne de relevé introuvable.", status=404)
    d = body(request)
    e = bank.create_entry_from_statement_line(l, d.get("account"), user=request.user, label=d.get("label", ""),
                                              third_party=d.get("third_party") or None)
    return {"entry_id": str(e.id), "status": e.status}


@api(("GET",))
def report(request, company_id, config_id):
    c, cfg = _cfg(request, company_id, config_id)
    g = request.GET
    as_of = parse_date(g["as_of"], "Date d'arrêté") if g.get("as_of") else date.today()
    sb = None
    if g.get("statement_balance"):
        try:
            sb = bank.parse_decimal_amount(g["statement_balance"])
        except Exception as e:
            raise ApiError(str(e), field="statement_balance")
    rep = bank.reconciliation_report(cfg, as_of, sb)
    return _respond(request, c, None, rep)
