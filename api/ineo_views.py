"""INEO API: private document inbox, client portal uploads, side-by-side extraction & suggestions,
DRAFT entry proposal, bank-statement preview hand-off, cabinet pending reminders, and INEO settings.

CLIENT_USER has ONLY 'upload': they can access ONLY their company's document list, upload, download,
and comments; all ledger endpoints and accountant INEO actions return 403 (and other companies return 404)."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin

from core.models import User, companies_for, permissions_for
from ineo import services as svc, storage
from ineo.models import Document, IneoSettings
from ledger import master

from .http import ApiError, api, body, company_for, dec, parse_date


def _company_any(request, company_id, perms):
    company = get_object_or_404(companies_for(request.user), pk=company_id)
    user_perms = permissions_for(request.user, company)
    if not (set(perms) & user_perms):
        raise ApiError("Droit insuffisant.", status=403)
    return company, user_perms


def _doc(company, doc_id):
    d = Document.objects.filter(company=company, pk=doc_id).select_related("uploaded_by", "assigned_to", "entry").first()
    if d is None:
        raise ApiError("Pièce introuvable.", status=404)
    return d


def doc_json(d: Document, *, accountant: bool = False, with_detail: bool = False):
    out = {
        "id": str(d.id), "kind": d.kind, "original_filename": d.original_filename,
        "content_type": d.content_type, "size": d.size, "sha256": d.sha256,
        "status": d.status, "rejection_reason": d.rejection_reason,
        "uploaded_by": d.uploaded_by.email, "assigned_to": d.assigned_to.email if d.assigned_to_id else "",
        "created_at": d.created_at.isoformat(), "updated_at": d.updated_at.isoformat(),
    }
    if accountant:
        out["entry_id"] = str(d.entry_id or "")
        out["entry_status"] = d.entry.status if d.entry_id else ""
    if with_detail:
        out["comments"] = [{"id": str(c.id), "author": c.author.email, "body": c.body,
                            "created_at": c.created_at.isoformat()} for c in d.comments.select_related("author").all()]
        if accountant:
            out["extracted_data"] = d.extracted_data or {}
            out["validation"] = svc.validate_extraction(d.company, d, d.extracted_data or {})
            out["suggestion"] = svc.suggest_imputation(d.company, d, d.extracted_data or {})
    return out


@api(("GET", "POST"))
def documents(request, company_id):
    if request.method == "POST":
        c = company_for(request, company_id, "upload")
        perms = permissions_for(request.user, c)
        files = request.FILES.getlist("files") or ([request.FILES["file"]] if "file" in request.FILES else [])
        if not files:
            raise ApiError("Aucun fichier reçu.", field="file")
        kind = request.POST.get("kind") or Document.Kind.PURCHASE_INVOICE
        created = []
        for f in files:
            doc = svc.upload_document(c, filename=f.name, data=f.read(), kind=kind, user=request.user)
            created.append(doc_json(doc, accountant="read" in perms))
        return created[0] if len(created) == 1 and "file" in request.FILES else {"uploaded": created, "count": len(created)}

    c, perms = _company_any(request, company_id, ("upload", "read"))
    accountant = "read" in perms
    qs = Document.objects.filter(company=c).select_related("uploaded_by", "assigned_to", "entry")
    g = request.GET
    if g.get("status"):
        qs = qs.filter(status=g["status"])
    if g.get("kind"):
        qs = qs.filter(kind=g["kind"])
    if g.get("uploader"):
        qs = qs.filter(uploaded_by__email__icontains=g["uploader"].strip())
    if g.get("date_from"):
        qs = qs.filter(created_at__date__gte=parse_date(g["date_from"], "Date début"))
    if g.get("date_to"):
        qs = qs.filter(created_at__date__lte=parse_date(g["date_to"], "Date fin"))
    return [doc_json(d, accountant=accountant) for d in qs[:300]]


@api(("GET",))
def document_detail(request, company_id, doc_id):
    c, perms = _company_any(request, company_id, ("upload", "read"))
    d = _doc(c, doc_id)
    return doc_json(d, accountant="read" in perms, with_detail=True)


@xframe_options_sameorigin
@api(("GET",))
def document_download(request, company_id, doc_id):
    c, _perms = _company_any(request, company_id, ("upload", "read"))
    d = _doc(c, doc_id)
    raw = storage.read_private_file(d.stored_path)
    disp = "inline" if request.GET.get("inline") == "1" and d.content_type in ("application/pdf", "image/jpeg", "image/png") else "attachment"
    resp = HttpResponse(raw, content_type=d.content_type)
    resp["Content-Disposition"] = f'{disp}; filename="{storage.safe_filename(d.original_filename)}"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@api(("POST",))
def document_comments(request, company_id, doc_id):
    c, _perms = _company_any(request, company_id, ("upload", "write"))
    d = _doc(c, doc_id)
    cm = svc.add_comment(c, d, body(request).get("body", ""), user=request.user)
    return {"id": str(cm.id), "author": cm.author.email, "body": cm.body, "created_at": cm.created_at.isoformat()}


@api(("POST",))
def document_assign(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    uid = body(request).get("user_id")
    assignee = User.objects.filter(pk=uid).first() if uid else request.user
    if assignee is None:
        raise ApiError("Utilisateur introuvable.", status=404)
    return doc_json(svc.assign_document(d, assignee), accountant=True, with_detail=True)


@api(("POST",))
def document_reject(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    d = svc.reject_document(d, body(request).get("reason", ""))
    return doc_json(d, accountant=True, with_detail=True)


@api(("PUT",))
def document_extract(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    d = svc.save_extraction(d, body(request))
    return doc_json(d, accountant=True, with_detail=True)


@api(("POST",))
def document_ocr(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    mode = body(request).get("mode")
    d = svc.run_ocr(d, mode=mode)
    return doc_json(d, accountant=True, with_detail=True)


@api(("POST",))
def document_create_tiers(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    b = body(request)
    kind = b.get("kind") or ("CLIENT" if d.kind == Document.Kind.SALES_INVOICE else "FOURNISSEUR")
    tp = master.create_third_party(
        c, kind, b.get("name", ""), ice=b.get("ice", ""),
        identifiant_fiscal=b.get("identifiant_fiscal", ""),
        payment_term_days=int(b.get("payment_term_days") or 60),
    )
    svc.save_extraction(d, {"third_party": str(tp.id), "supplier_name": tp.name, "ice": tp.ice})
    return {"id": str(tp.id), "name": tp.name, "ice": tp.ice, "account": tp.account.code}


@api(("POST",))
def document_propose_entry(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    entry = svc.propose_entry(c, d, body(request), user=request.user)
    return {"entry_id": str(entry.id), "status": entry.status, "journal": entry.journal.code,
            "entry_date": entry.entry_date.isoformat(), "document_status": Document.objects.get(pk=d.pk).status}


@api(("POST",))
def document_bank_preview(request, company_id, doc_id):
    c = company_for(request, company_id, "write")
    d = _doc(c, doc_id)
    cfg_id = body(request).get("config_id")
    if not cfg_id:
        raise ApiError("Configuration bancaire requise.", field="config_id")
    return svc.bank_preview_from_document(c, d, cfg_id)


@api(("GET", "PUT"))
def ineo_settings(request, company_id):
    c = company_for(request, company_id, "read" if request.method == "GET" else "manage_master_data")
    st = svc.settings_for(c)
    if request.method == "PUT":
        b = body(request)
        if "ocr_engine" in b:
            if b["ocr_engine"] not in IneoSettings.OcrMode.values:
                raise ApiError("Moteur OCR invalide.")
            st.ocr_engine = b["ocr_engine"]
        if "external_ocr_provider" in b:
            st.external_ocr_provider = str(b["external_ocr_provider"] or "")[:80]
        if "amount_tolerance" in b:
            tol = dec(b["amount_tolerance"], "Tolérance")
            if tol < 0:
                raise ApiError("La tolérance ne peut pas être négative.")
            st.amount_tolerance = tol
        if "notify_on_reject" in b:
            st.notify_on_reject = bool(b["notify_on_reject"])
        if "notify_on_post" in b:
            st.notify_on_post = bool(b["notify_on_post"])
        st.save()
    return {
        "ocr_engine": st.ocr_engine, "external_ocr_provider": st.external_ocr_provider,
        "amount_tolerance": f"{st.amount_tolerance:.2f}",
        "notify_on_reject": st.notify_on_reject, "notify_on_post": st.notify_on_post,
    }


@api(("GET",))
def pending_reminders(request):
    """Cabinet-wide pending pieces count per company (accountants with 'read' only)."""
    items = svc.pending_reminders(request.user)
    if not items and not any("read" in permissions_for(request.user, c) for c in companies_for(request.user)):
        raise ApiError("Droit insuffisant.", status=403)
    return items
