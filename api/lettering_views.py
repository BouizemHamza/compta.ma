"""Lettrage API."""
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum

from ledger import lettering
from ledger.errors import LedgerError
from ledger.models import Account, Entry, EntryLine, LetteringGroup, ThirdParty, ZERO

from .http import ApiError, api, body, company_for
from .views import s


def line_json(l):
    e = l.entry
    return {"id": str(l.id), "entry_id": str(e.id), "date": e.entry_date.isoformat(), "journal": e.journal.code,
            "number": e.number, "piece": e.document_ref, "label": l.label or e.description, "debit": s(l.debit),
            "credit": s(l.credit), "due_date": l.due_date.isoformat() if l.due_date else None,
            "third_party": l.third_party.name if l.third_party_id else "", "third_party_id": str(l.third_party_id or ""),
            "lettering": l.lettering.code if l.lettering_id else "", "lettering_id": str(l.lettering_id or ""),
            "fiscal_year_id": str(e.fiscal_year_id)}


def _account(c, code):
    a = Account.objects.filter(company=c, code=str(code or "").strip()).first()
    if a is None:
        raise ApiError("Compte introuvable.", status=404, field="account")
    return a


@api(("GET",))
def accounts(request, company_id):
    """Reconcilable accounts that have validated lines, with the open (unlettered) count and balance."""
    c = company_for(request, company_id)
    rows = (EntryLine.objects.filter(company=c, account__is_reconcilable=True, entry__status=Entry.Status.VALIDATED)
            .exclude(entry__source_module=Entry.Source.CLOSING)
            .values("account__code", "account__label")
            .annotate(open=Count("id", filter=Q(lettering__isnull=True)),
                      d=Sum("debit", filter=Q(lettering__isnull=True)), cr=Sum("credit", filter=Q(lettering__isnull=True)))
            .order_by("account__code"))
    return [{"code": r["account__code"], "label": r["account__label"], "open": r["open"],
             "balance": s((r["d"] or ZERO) - (r["cr"] or ZERO))} for r in rows]


@api(("GET",))
def lines(request, company_id):
    c = company_for(request, company_id)
    g = request.GET
    acc = _account(c, g.get("account"))
    qs = (EntryLine.objects.filter(company=c, account=acc, entry__status=Entry.Status.VALIDATED)
          .exclude(entry__source_module=Entry.Source.CLOSING)
          .select_related("entry", "entry__journal", "third_party", "lettering"))
    status = g.get("status", "unlettered")
    if status == "unlettered":
        qs = qs.filter(lettering__isnull=True)
    elif status == "lettered":
        qs = qs.filter(lettering__isnull=False)
    elif status != "all":
        raise ApiError("Statut invalide.", field="status")
    if g.get("third_party"):
        qs = qs.filter(third_party_id=g["third_party"])
    if g.get("q"):
        q = g["q"].strip()
        qs = qs.filter(Q(label__icontains=q) | Q(entry__document_ref__icontains=q) | Q(entry__description__icontains=q)
                       | Q(third_party__name__icontains=q))
    qs = qs.order_by("entry__entry_date", "entry__number", "position")
    page = Paginator(qs, 100).get_page(g.get("page", 1))
    tot = qs.filter(lettering__isnull=True).aggregate(d=Sum("debit"), cr=Sum("credit"))
    return {"count": page.paginator.count, "page": page.number, "pages": page.paginator.num_pages,
            "open_balance": s((tot["d"] or ZERO) - (tot["cr"] or ZERO)), "results": [line_json(l) for l in page]}


@api(("GET",))
def proposals(request, company_id):
    c = company_for(request, company_id)
    g = request.GET
    acc = _account(c, g["account"]) if g.get("account") else None
    tp = None
    if g.get("third_party"):
        tp = ThirdParty.objects.filter(company=c, pk=g["third_party"]).first()
        if tp is None:
            raise ApiError("Tiers introuvable.", status=404, field="third_party")
    out = []
    for p in lettering.propose_lettering(c, account=acc, third_party=tp):
        out.append({"kind": p["kind"], "account": p["account"].code, "third_party": p["third_party"].name if p["third_party"] else "",
                    "debit": s(p["debit"]), "credit": s(p["credit"]), "diff": s(p["diff"]), "cross_year": p["cross_year"],
                    "line_ids": [str(l.pk) for l in p["lines"]], "lines": [line_json_light(l) for l in p["lines"]]})
    return {"tolerance": s(lettering.settings_for(c).lettering_tolerance), "proposals": out}


def line_json_light(l):
    return {"id": str(l.pk), "date": l.entry.entry_date.isoformat(), "piece": l.entry.document_ref,
            "label": l.label or l.entry.description, "debit": s(l.debit), "credit": s(l.credit)}


def _lines_by_ids(c, ids):
    if not isinstance(ids, list) or not ids:
        raise ApiError("Sélectionnez des lignes.", field="line_ids")
    try:
        found = list(EntryLine.objects.filter(company=c, pk__in=ids).select_related("entry__fiscal_year", "account", "third_party"))
    except Exception:
        raise ApiError("Identifiant de ligne invalide.", field="line_ids")
    if len(found) != len(set(ids)):
        raise ApiError("Ligne introuvable.", status=404, field="line_ids")
    return found


@api(("POST",))
def letter(request, company_id):
    c = company_for(request, company_id, "write")
    d = body(request)
    group = lettering.letter_with_tolerance(_lines_by_ids(c, d.get("line_ids")), user=request.user,
                                            allow_cross_year=bool(d.get("allow_cross_year")),
                                            use_tolerance=d.get("use_tolerance", True) is not False)
    n = group.lines.count()
    tol = group.lines.filter(entry__source_module=Entry.Source.LETTRAGE).exists()
    return {"group_id": str(group.id), "code": group.code, "lines": n, "tolerance_entry": tol}


@api(("POST",))
def unletter(request, company_id):
    c = company_for(request, company_id, "validate")
    d = body(request)
    gid = d.get("group_id")
    if not gid and d.get("line_id"):
        l = EntryLine.objects.filter(company=c, pk=d["line_id"]).first()
        gid = l.lettering_id if l else None
    group = LetteringGroup.objects.filter(company=c, pk=gid).first() if gid else None
    if group is None:
        raise ApiError("Lettrage introuvable.", status=404)
    return lettering.unletter_group(group, user=request.user)
