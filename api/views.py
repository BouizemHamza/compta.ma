from datetime import date
from decimal import Decimal
import io
import time

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie

from django.core.exceptions import ValidationError

from core import audit, security as sec
from core.models import Cabinet, CabinetMembership, Company, CompanyMembership, Role, User, companies_for, permissions_for
from ledger import services
from ledger.errors import LedgerError
from ledger.models import (Account, AnalyticSplit, Entry, EntryLine, FiscalYear, Journal, TaxCode, ThirdParty, ZERO)

from .http import ApiError, api, body, company_for, dec, parse_date

ZERO_S = "0.00"
PENDING_2FA_TTL_SECONDS = 300


def s(d):
    return f"{Decimal(d):.2f}"


def user_json(u):
    return {
        "id": str(u.id),
        "email": u.email,
        "name": u.get_full_name() if hasattr(u, "get_full_name") else u.email,
        "totp_enabled": bool(getattr(u, "totp_enabled", False)),
    }


# ---------- auth ----------
@ensure_csrf_cookie
@api(("GET",), login=False)
def session(request):
    u = request.user
    if u.is_authenticated and not u.is_active:
        logout(request)
        u = request.user
    res = {
        "authenticated": u.is_authenticated,
        "user": user_json(u) if u.is_authenticated else None,
        "needs_setup": not User.objects.exists(),
        "csrf": get_token(request),
    }
    if getattr(request, "_session_expired", False):
        res["session_expired"] = True
    return res


@api(("POST",), login=False)
def setup_admin_view(request):
    """One-time first-run setup: create the initial Company + SUPER_ADMIN account.

    Only reachable while the database has zero users; permanently returns 403
    as soon as any user exists.
    """
    data = body(request)
    company_name = str(data.get("company_name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    full_name = str(data.get("full_name", "")).strip()

    if not company_name:
        raise ApiError("La raison sociale de la société est obligatoire.")
    if not email:
        raise ApiError("L'adresse email administrateur est obligatoire.")
    try:
        validate_email(email)
    except ValidationError:
        raise ApiError("Adresse email invalide.")
    if not password:
        raise ApiError("Le mot de passe est obligatoire.")

    with transaction.atomic():
        if User.objects.exists():
            raise ApiError("La configuration initiale a déjà été effectuée.", status=403)

        user_preview = User(email=email, full_name=full_name or email.split("@")[0])
        try:
            validate_password(password, user=user_preview)
        except ValidationError as exc:
            raise ApiError(" ".join(exc.messages))

        cabinet = Cabinet.objects.create(name=company_name, contact_email=email)
        company = Company.objects.create(
            cabinet=cabinet,
            name=company_name,
            legal_form=Company.LegalForm.SARL,
            ice="000000000000001",
            identifiant_fiscal="00000000",
            registre_commerce="À compléter",
            address="À compléter",
            city="Casablanca",
        )
        user = User.objects.create_superuser(
            email=email,
            password=password,
            full_name=full_name or email.split("@")[0],
        )
        CabinetMembership.objects.create(user=user, cabinet=cabinet, role=Role.SUPER_ADMIN)
        CompanyMembership.objects.create(user=user, company=company, role=Role.SUPER_ADMIN)

        call_command("init_company_ledger", company.ice, stdout=io.StringIO())
        today = date.today()
        FiscalYear.objects.create(
            company=company,
            start_date=date(today.year, 1, 1),
            end_date=date(today.year, 12, 31),
        )
        audit.log(
            "INITIAL_SETUP",
            user,
            company=company,
            after={"email": user.email, "company": company.name},
        )

    return JsonResponse(
        {
            "created": True,
            "email": user.email,
            "company": {"id": str(company.id), "name": company.name},
        },
        status=201,
    )


def _throttled_response(retry_after: int) -> JsonResponse:
    resp = JsonResponse({"error": sec.retry_after_message(retry_after), "retry_after": retry_after}, status=429)
    resp["Retry-After"] = str(retry_after)
    return resp


@api(("POST",), login=False)
def login_view(request):
    data = body(request)
    email = str(data.get("email", "")).strip().lower()
    password = data.get("password", "")
    ip = sec.client_ip_from_request(request)

    retry_after = sec.check_login_rate_limit(ip, email)
    if retry_after > 0:
        return _throttled_response(retry_after)

    user = authenticate(request, username=email, password=password)
    if user is None or not user.is_active:
        sec.record_login_failure(ip, email)
        raise ApiError("Email ou mot de passe incorrect.", status=401)

    if user.totp_enabled:
        inline_code = str(data.get("totp_code", "") or "").strip()
        if inline_code:
            if not sec.verify_totp(user.totp_secret, inline_code, replay_key=f"user:{user.id}"):
                sec.record_login_failure(ip, email)
                raise ApiError("Code d'authentification (2FA) invalide.", status=401)
        else:
            request.session["_pending_2fa_uid"] = str(user.id)
            request.session["_pending_2fa_at"] = int(time.time())
            request.session["_pending_2fa_tries"] = 0
            return {"authenticated": False, "requires_2fa": True, "email": user.email, "csrf": get_token(request)}

    sec.clear_login_failures(ip, email)
    login(request, user)
    request.session["_last_activity"] = int(time.time())
    audit.log("LOGIN_2FA" if user.totp_enabled else "LOGIN", user, after={"email": user.email})
    return {"authenticated": True, "user": user_json(user), "csrf": get_token(request)}


@api(("POST",), login=False)
def login_verify_2fa(request):
    data = body(request)
    uid = request.session.get("_pending_2fa_uid")
    started_at = request.session.get("_pending_2fa_at", 0)
    if not uid or (int(time.time()) - int(started_at)) > PENDING_2FA_TTL_SECONDS:
        for k in ("_pending_2fa_uid", "_pending_2fa_at", "_pending_2fa_tries"):
            request.session.pop(k, None)
        raise ApiError("Session de vérification 2FA expirée. Reconnectez-vous.", status=401)

    user = User.objects.filter(pk=uid, is_active=True, totp_enabled=True).first()
    if user is None:
        for k in ("_pending_2fa_uid", "_pending_2fa_at", "_pending_2fa_tries"):
            request.session.pop(k, None)
        raise ApiError("Vérification 2FA impossible.", status=401)

    ip = sec.client_ip_from_request(request)
    retry_after = sec.check_login_rate_limit(ip, user.email)
    if retry_after > 0:
        return _throttled_response(retry_after)

    code = str(data.get("code", "") or "").strip()
    if not sec.verify_totp(user.totp_secret, code, replay_key=f"user:{user.id}"):
        tries = int(request.session.get("_pending_2fa_tries", 0)) + 1
        request.session["_pending_2fa_tries"] = tries
        sec.record_login_failure(ip, user.email)
        if tries >= 5:
            for k in ("_pending_2fa_uid", "_pending_2fa_at", "_pending_2fa_tries"):
                request.session.pop(k, None)
            raise ApiError("Trop de codes 2FA invalides. Reconnectez-vous.", status=429)
        raise ApiError("Code d'authentification (2FA) invalide.", status=401)

    for k in ("_pending_2fa_uid", "_pending_2fa_at", "_pending_2fa_tries"):
        request.session.pop(k, None)
    sec.clear_login_failures(ip, user.email)
    login(request, user)
    request.session["_last_activity"] = int(time.time())
    audit.log("LOGIN_2FA", user, after={"email": user.email})
    return {"authenticated": True, "user": user_json(user), "csrf": get_token(request)}


@api(("POST",))
def logout_view(request):
    logout(request)
    return {"authenticated": False}


# ---------- reference data ----------
@api(("GET",))
def companies(request):
    out = []
    for c in companies_for(request.user).order_by("name"):
        out.append({"id": str(c.id), "name": c.name, "ice": c.ice,
                    "permissions": sorted(permissions_for(request.user, c))})
    return out


@api(("GET",))
def fiscal_years(request, company_id):
    c = company_for(request, company_id)
    return [{"id": str(f.id), "start_date": f.start_date.isoformat(), "end_date": f.end_date.isoformat(),
             "status": f.status} for f in FiscalYear.objects.filter(company=c).order_by("-start_date")]


@api(("GET",))
def accounts(request, company_id):
    c = company_for(request, company_id)
    q = request.GET.get("q", "").strip()
    try:
        limit = min(int(request.GET.get("limit", 20)), 50)
    except ValueError:
        limit = 20
    qs = Account.objects.filter(company=c, is_active=True).select_related("default_analytic_section")
    if q:
        qs = qs.filter(Q(code__startswith=q) | Q(label__icontains=q))
    return [{"id": str(a.id), "code": a.code, "label": a.label, "type": a.account_type,
             "is_reconcilable": a.is_reconcilable,
             "default_analytic_section": (
                 {"id": str(a.default_analytic_section_id), "code": a.default_analytic_section.code,
                  "label": a.default_analytic_section.label}
                 if a.default_analytic_section_id and a.default_analytic_section.is_active else None)}
            for a in qs.order_by("code")[:limit]]


@api(("GET",))
def journals(request, company_id):
    c = company_for(request, company_id)
    used = Exists(Entry.objects.filter(journal=OuterRef("pk")))
    return [{"id": str(j.id), "code": j.code, "name": j.name, "type": j.journal_type,
             "counterpart": j.counterpart_account.code if j.counterpart_account_id else "", "used": j.used}
            for j in Journal.objects.filter(company=c).select_related("counterpart_account").annotate(used=used).order_by("code")]


@api(("GET",))
def third_parties(request, company_id):
    c = company_for(request, company_id)
    q = request.GET.get("q", "").strip()
    qs = ThirdParty.objects.filter(company=c, is_active=True)
    if q:
        qs = qs.filter(name__icontains=q)
    return [{"id": str(t.id), "name": t.name, "kind": t.kind, "account_id": str(t.account_id) if t.account_id else None,
             "account_code": t.account.code} for t in qs.select_related("account").order_by("name")[:50]]


@api(("GET",))
def tax_codes(request, company_id):
    """?active=1 (&date=YYYY-MM-DD) returns only codes usable for entry (active and valid at that date)."""
    c = company_for(request, company_id)
    qs = TaxCode.objects.filter(company=c).select_related("account").annotate(
        used=Exists(EntryLine.objects.filter(tax_code=OuterRef("pk"))))
    if request.GET.get("active") == "1":
        d = parse_date(request.GET["date"]) if request.GET.get("date") else date.today()
        qs = qs.filter(is_active=True).filter(Q(valid_from__isnull=True) | Q(valid_from__lte=d)).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=d))
    return [{"id": str(t.id), "code": t.code, "label": t.label, "rate": s(t.rate), "kind": t.kind,
             "account": t.account.code if t.account_id else "", "valid_from": t.valid_from.isoformat() if t.valid_from else None,
             "valid_to": t.valid_to.isoformat() if t.valid_to else None, "is_active": t.is_active, "used": t.used}
            for t in qs.order_by("code")]


# ---------- entries ----------
def entry_json(e, lines=False):
    d = getattr(e, "total_debit", None)
    c = getattr(e, "total_credit", None)
    out = {"id": str(e.id), "number": e.number, "status": e.status, "journal_id": str(e.journal_id),
           "journal_code": e.journal.code, "entry_date": e.entry_date.isoformat(),
           "description": e.description, "document_ref": e.document_ref, "source_module": e.source_module,
           "fiscal_year_id": str(e.fiscal_year_id),
           "total_debit": s(d if d is not None else ZERO), "total_credit": s(c if c is not None else ZERO),
           "lines_count": getattr(e, "lines_count", None),
           "has_analytic": bool(getattr(e, "has_analytic", False)),
           "has_fx": bool(getattr(e, "has_fx", False))}
    if lines:
        out["lines"] = [{"id": str(l.id), "account": l.account.code, "account_label": l.account.label, "label": l.label,
                         "debit": s(l.debit), "credit": s(l.credit),
                         "third_party": str(l.third_party_id) if l.third_party_id else None,
                         "tax_code": str(l.tax_code_id) if l.tax_code_id else None,
                         "due_date": l.due_date.isoformat() if l.due_date else None,
                         "currency_code": l.currency_code,
                         "exchange_rate": f"{l.exchange_rate:.6f}",
                         "foreign_amount": s(l.foreign_amount) if l.foreign_amount is not None else None,
                         "analytic_splits": [{"section": str(sp.section_id), "section_code": sp.section.code,
                                              "section_label": sp.section.label, "axis_code": sp.section.axis.code,
                                              "amount": s(sp.amount),
                                              "percentage": f"{sp.percentage:.4f}".rstrip("0").rstrip(".") if sp.percentage is not None else None}
                                             for sp in l.analytic_splits.all()]}
                        for l in e.lines.select_related("account").prefetch_related("analytic_splits__section__axis").order_by("position", "id")]
    return out


def _annotated(company):
    return (Entry.objects.filter(company=company).select_related("journal")
            .annotate(total_debit=Sum("lines__debit"), total_credit=Sum("lines__credit"),
                      lines_count=Count("lines"),
                      has_analytic=Exists(AnalyticSplit.objects.filter(entry_line__entry=OuterRef("pk"))),
                      has_fx=Exists(EntryLine.objects.filter(entry=OuterRef("pk")).exclude(currency_code=company.base_currency))))


def parse_lines(company, raw):
    if not isinstance(raw, list):
        raise ApiError("Liste de lignes attendue.", field="lines")
    out = []
    for i, ln in enumerate(raw, 1):
        if not isinstance(ln, dict):
            raise ApiError(f"Ligne {i} invalide.", field=f"lines.{i}")
        code = str(ln.get("account", "")).strip()
        acc = Account.objects.filter(company=company, code=code).first()
        if acc is None:
            raise ApiError(f"Ligne {i} : compte inconnu « {code} ».", field=f"lines.{i}.account")
        tp = tc = None
        if ln.get("third_party"):
            tp = ThirdParty.objects.filter(company=company, pk=ln["third_party"]).first()
            if tp is None:
                raise ApiError(f"Ligne {i} : tiers inconnu.", field=f"lines.{i}.third_party")
        if ln.get("tax_code"):
            tc = TaxCode.objects.filter(company=company, pk=ln["tax_code"]).first()
            if tc is None:
                raise ApiError(f"Ligne {i} : code TVA inconnu.", field=f"lines.{i}.tax_code")
        due = parse_date(ln["due_date"], "échéance") if ln.get("due_date") else None
        try:
            debit, credit = dec(ln.get("debit"), f"Ligne {i} débit"), dec(ln.get("credit"), f"Ligne {i} crédit")
        except ApiError as e:
            e.field = f"lines.{i}"
            raise
        line_dict = {"account": acc, "debit": debit, "credit": credit, "label": str(ln.get("label", ""))[:255],
                     "third_party": tp, "tax_code": tc, "due_date": due}
        if ln.get("currency_code"):
            line_dict["currency_code"] = str(ln["currency_code"]).strip().upper()
        if ln.get("exchange_rate") not in (None, ""):
            line_dict["exchange_rate"] = ln["exchange_rate"]
        if ln.get("foreign_amount") not in (None, ""):
            line_dict["foreign_amount"] = ln["foreign_amount"]
        if "analytic_splits" in ln:
            if ln["analytic_splits"] is not None and not isinstance(ln["analytic_splits"], list):
                raise ApiError(f"Ligne {i} : ventilation analytique invalide.", field=f"lines.{i}")
            line_dict["analytic_splits"] = ln["analytic_splits"]
        out.append(line_dict)
    return out


def _journal(company, jid):
    j = Journal.objects.filter(company=company, pk=jid).first() if jid else None
    if j is None:
        raise ApiError("Journal inconnu.", field="journal")
    return j


@api(("GET", "POST"))
def entries(request, company_id):
    if request.method == "POST":
        c = company_for(request, company_id, "write")
        data = body(request)
        validate = bool(data.get("validate"))
        if validate and "validate" not in permissions_for(request.user, c):
            raise ApiError("Droit de validation manquant.", status=403)
        entry = services.create_entry(
            c, _journal(c, data.get("journal")), parse_date(data.get("entry_date")),
            str(data.get("description", "")).strip(), parse_lines(c, data.get("lines", [])),
            document_ref=str(data.get("document_ref", ""))[:100], validate=validate, user=request.user)
        return _json_one(c, entry)
    c = company_for(request, company_id)
    g = request.GET
    qs = _annotated(c)
    if g.get("fiscal_year"):
        qs = qs.filter(fiscal_year_id=g["fiscal_year"])
    if g.get("journal"):
        qs = qs.filter(journal_id=g["journal"])
    if g.get("status") in ("DRAFT", "VALIDATED"):
        qs = qs.filter(status=g["status"])
    if g.get("date_from"):
        qs = qs.filter(entry_date__gte=parse_date(g["date_from"], "date_from"))
    if g.get("date_to"):
        qs = qs.filter(entry_date__lte=parse_date(g["date_to"], "date_to"))
    if g.get("q"):
        qs = qs.filter(Q(description__icontains=g["q"]) | Q(document_ref__icontains=g["q"]))
    qs = qs.order_by("-entry_date", "-created_at")
    if g.get("page_size") == "all":
        rows = [entry_json(e) for e in qs]
        return {"count": len(rows), "page": 1, "pages": 1, "results": rows}
    try:
        size = max(1, min(int(g.get("page_size", 25)), 200))
        page = max(1, int(g.get("page", 1)))
    except ValueError:
        raise ApiError("Pagination invalide.")
    p = Paginator(qs, size)
    pg = p.get_page(page)
    return {"count": p.count, "page": pg.number, "pages": p.num_pages, "results": [entry_json(e) for e in pg]}


def _json_one(company, entry):
    e = _annotated(company).get(pk=entry.pk)
    return entry_json(e, lines=True)


def _entry(company, pk):
    e = Entry.objects.filter(company=company, pk=pk).first()
    if e is None:
        raise ApiError("Écriture introuvable.", status=404)
    return e


@api(("GET", "PUT", "DELETE"))
def entry_detail(request, company_id, entry_id):
    perm = "read" if request.method == "GET" else "write"
    c = company_for(request, company_id, perm)
    e = _entry(c, entry_id)
    if request.method == "GET":
        return _json_one(c, e)
    if request.method == "DELETE":
        services.delete_draft_entry(e, user=request.user)
        return {"deleted": True}
    data = body(request)
    kw = {}
    if "journal" in data:
        kw["journal"] = _journal(c, data["journal"])
    if "entry_date" in data:
        kw["entry_date"] = parse_date(data["entry_date"])
    if "description" in data:
        kw["description"] = str(data["description"]).strip()
    if "document_ref" in data:
        kw["document_ref"] = str(data["document_ref"])[:100]
    if "lines" in data:
        kw["lines"] = parse_lines(c, data["lines"])
    services.replace_draft_entry(e, user=request.user, **kw)
    return _json_one(c, e)


@api(("POST",))
def entry_validate(request, company_id, entry_id):
    c = company_for(request, company_id, "validate")
    e = services.validate_entry(_entry(c, entry_id), user=request.user)
    return _json_one(c, e)


@api(("POST",))
def entries_bulk_validate(request, company_id):
    c = company_for(request, company_id, "validate")
    ids = body(request).get("ids")
    if not isinstance(ids, list):
        raise ApiError("Liste d'identifiants attendue.", field="ids")
    results = []
    for pk in ids:
        try:
            e = Entry.objects.filter(company=c, pk=pk).first()
            if e is None:
                raise LedgerError("Écriture introuvable.")
            e = services.validate_entry(e, user=request.user)
            results.append({"id": str(pk), "ok": True, "number": e.number})
        except (LedgerError, ValueError, ValidationError) as ex:
            results.append({"id": str(pk), "ok": False, "error": " ".join(getattr(ex, 'messages', [str(ex)]))})
    return {"results": results}


# ---------- reports ----------
def _fy(company, request):
    fid = request.GET.get("fiscal_year")
    fy = FiscalYear.objects.filter(company=company, pk=fid).first() if fid else \
        FiscalYear.objects.filter(company=company).order_by("-start_date").first()
    if fy is None:
        raise ApiError("Exercice introuvable.", status=404)
    return fy


@api(("GET",))
def trial_balance(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    rows = services.trial_balance(c, fy, include_closing=request.GET.get("include_closing") == "1")
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("debit", "credit", "solde_debiteur", "solde_crediteur")}
    return {"fiscal_year_id": str(fy.id),
            "rows": [{**{k: (s(v) if isinstance(v, Decimal) else v) for k, v in r.items()}} for r in rows],
            "totals": {k: s(v) for k, v in tot.items()}}


@api(("GET",))
def dashboard(request, company_id):
    c = company_for(request, company_id)
    fy = _fy(c, request)
    lines = (EntryLine.objects.filter(company=c, entry__fiscal_year=fy, entry__status=Entry.Status.VALIDATED)
             .exclude(entry__source_module=Entry.Source.CLOSING))

    def net(cls, sign):
        a = lines.filter(account__account_class=cls).aggregate(d=Sum("debit"), c=Sum("credit"))
        d, cr = a["d"] or ZERO, a["c"] or ZERO
        return (d - cr) if sign == "D" else (cr - d)
    treasury, charges, produits = net(5, "D"), net(6, "D"), net(7, "C")
    counts = Entry.objects.filter(company=c, fiscal_year=fy).aggregate(
        draft=Count("id", filter=Q(status="DRAFT")), validated=Count("id", filter=Q(status="VALIDATED")))
    # monthly series (validated, no closing entries): produits, charges, cumulative treasury
    from django.db.models.functions import TruncMonth
    by_month = {}
    for r in (lines.filter(account__account_class__in=(5, 6, 7)).annotate(m=TruncMonth("entry__entry_date"))
              .values("m", "account__account_class").annotate(d=Sum("debit"), c=Sum("credit"))):
        key = r["m"].strftime("%Y-%m")
        e = by_month.setdefault(key, {"produits": ZERO, "charges": ZERO, "treasury": ZERO})
        d, cr = r["d"] or ZERO, r["c"] or ZERO
        cls = r["account__account_class"]
        if cls == 7:
            e["produits"] += cr - d
        elif cls == 6:
            e["charges"] += d - cr
        else:
            e["treasury"] += d - cr
    months, cum, y, m = [], ZERO, fy.start_date.year, fy.start_date.month
    while (y, m) <= (fy.end_date.year, fy.end_date.month) and len(months) < 24:
        e = by_month.get(f"{y}-{m:02d}", {"produits": ZERO, "charges": ZERO, "treasury": ZERO})
        cum += e["treasury"]
        months.append({"month": f"{y}-{m:02d}", "produits": s(e["produits"]), "charges": s(e["charges"]), "treasury": s(cum)})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    top = (lines.filter(account__account_class=6).values("account__code", "account__label")
           .annotate(d=Sum("debit"), c=Sum("credit")))
    top = sorted(({"code": r["account__code"], "label": r["account__label"], "amount": (r["d"] or ZERO) - (r["c"] or ZERO)}
                  for r in top), key=lambda r: -r["amount"])[:5]
    open_items = EntryLine.objects.filter(company=c, account__is_reconcilable=True, lettering__isnull=True,
                                          entry__status=Entry.Status.VALIDATED, entry__fiscal_year=fy).exclude(
        entry__source_module=Entry.Source.CLOSING).count()
    from assets.services import dotation_rows
    dot_todo = sum(1 for r in dotation_rows(c, fy) if r["status"] == "TODO")
    return {"fiscal_year_id": str(fy.id), "treasury": s(treasury), "charges": s(charges),
            "produits": s(produits), "result": s(produits - charges),
            "drafts": counts["draft"], "validated": counts["validated"],
            "months": months, "top_charges": [{**r, "amount": s(r["amount"])} for r in top],
            "open_items": open_items, "dotations_todo": dot_todo, "fiscal_year_status": fy.status}
