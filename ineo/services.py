"""INEO pre-accounting services: private uploads, validation of extracted data, explainable account
suggestions, DRAFT entry proposal via ledger.services.create_entry (idempotent, never auto-validated),
bank-statement preview hand-off, email notifications, and cabinet pending reminders."""
import re
import uuid
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Q

from core.context import current_user
from core.models import companies_for, permissions_for
from ledger import bank, master
from ledger.errors import LedgerError
from ledger.models import Account, Entry, EntryLine, FiscalYear, Journal, TaxCode, ThirdParty, ZERO
from ledger.services import create_entry

from . import ocr, storage
from .models import Document, DocumentComment, IneoSettings

CENT = Decimal("0.01")
ICE_RE = re.compile(r"^\d{15}$")


def q(v) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def _dec(val, label="montant", allow_empty=False):
    if val in (None, ""):
        if allow_empty:
            return None
        return ZERO
    try:
        d = Decimal(str(val).replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise LedgerError(f"{label} invalide.")
    if not d.is_finite():
        raise LedgerError(f"{label} invalide.")
    return q(d)


def settings_for(company) -> IneoSettings:
    st, _ = IneoSettings.objects.get_or_create(company=company)
    return st


# ------------------------------------------------------------------ uploads & comments
@transaction.atomic
def upload_document(company, *, filename: str, data: bytes, kind: str = Document.Kind.PURCHASE_INVOICE,
                    user=None, scanner: storage.VirusScanner | None = None) -> Document:
    user = user or current_user()
    if kind not in Document.Kind.values:
        raise LedgerError("Type de pièce invalide.")
    _ext, ctype = storage.sniff_and_validate(filename, data)
    (scanner or storage.get_virus_scanner()).scan(filename, data)
    digest = storage.sha256_hex(data)
    if Document.objects.filter(company=company, sha256=digest).exists():
        raise LedgerError("Cette pièce a déjà été déposée dans ce dossier (doublon détecté par empreinte SHA-256).")

    doc_id = uuid.uuid4()
    stored = storage.store_private_file(company.id, doc_id, filename, data)
    st = settings_for(company)
    extracted = ocr.ManualOcrEngine().extract(None, data).to_dict()
    if st.ocr_engine == IneoSettings.OcrMode.TESSERACT:
        try:
            extracted = ocr.get_ocr_engine("TESSERACT").extract(None, data).to_dict()
        except LedgerError:
            pass  # fall back cleanly to manual when Tesseract unavailable or PDF needs manual entry
    return Document.objects.create(
        id=doc_id, company=company, uploaded_by=user, kind=kind,
        original_filename=str(filename)[:255], stored_path=stored, content_type=ctype,
        sha256=digest, size=len(data), status=Document.Status.RECEIVED, extracted_data=extracted,
    )


@transaction.atomic
def add_comment(company, document: Document, body_text: str, user=None) -> DocumentComment:
    text = str(body_text or "").strip()
    if not text:
        raise LedgerError("Le commentaire ne peut pas être vide.")
    return DocumentComment.objects.create(company=company, document=document, author=user or current_user(), body=text)


@transaction.atomic
def assign_document(document: Document, assignee) -> Document:
    document.assigned_to = assignee
    if document.status == Document.Status.RECEIVED:
        document.status = Document.Status.IN_TREATMENT
    document.save()
    return document


@transaction.atomic
def reject_document(document: Document, reason: str) -> Document:
    reason = str(reason or "").strip()
    if not reason:
        raise LedgerError("Un motif de rejet est obligatoire.")
    if document.status == Document.Status.POSTED:
        raise LedgerError("Une pièce déjà comptabilisée ne peut pas être rejetée.")
    document.status = Document.Status.REJECTED
    document.rejection_reason = reason
    document.save()
    notify_status(document)
    return document


@transaction.atomic
def save_extraction(document: Document, data: dict) -> Document:
    if document.status == Document.Status.POSTED:
        raise LedgerError("Pièce déjà comptabilisée : extraction verrouillée.")
    merged = {**(document.extracted_data or {}), **data}
    document.extracted_data = merged
    if document.status == Document.Status.RECEIVED:
        document.status = Document.Status.IN_TREATMENT
    document.save()
    return document


@transaction.atomic
def run_ocr(document: Document, mode: str | None = None) -> Document:
    raw = storage.read_private_file(document.stored_path)
    st = settings_for(document.company)
    eng = ocr.get_ocr_engine(mode or st.ocr_engine)
    res = eng.extract(document, raw).to_dict()
    document.extracted_data = {**(document.extracted_data or {}), **res}
    if document.status == Document.Status.RECEIVED:
        document.status = Document.Status.IN_TREATMENT
    document.save()
    return document


# ------------------------------------------------------------------ validation & suggestions
def _find_tiers(company, *, third_party_id=None, ice="", name="", kind=None):
    if third_party_id:
        tp = ThirdParty.objects.filter(company=company, pk=third_party_id).select_related("account").first()
        if tp:
            return tp
    if ice:
        qs = ThirdParty.objects.filter(company=company, ice=ice.strip())
        if kind:
            qs = qs.filter(kind=kind)
        tp = qs.select_related("account").first()
        if tp:
            return tp
    if name:
        qs = ThirdParty.objects.filter(company=company, name__iexact=name.strip())
        if kind:
            qs = qs.filter(kind=kind)
        tp = qs.select_related("account").first()
        if tp:
            return tp
    return None


def validate_extraction(company, document: Document, data: dict) -> dict:
    """Validate extracted invoice fields:
      * ICE is 15 digits (when given)
      * HT + TVA = TTC within IneoSettings.amount_tolerance
      * invoice_date inside an OPEN fiscal year
      * TVA rates exist among the company's active TaxCodes
      * duplicate invoice number per supplier (warning/error)"""
    errors, warnings = [], []
    st = settings_for(company)

    ice = str(data.get("ice") or "").strip()
    if ice and not ICE_RE.match(ice):
        errors.append("ICE invalide : doit comporter exactement 15 chiffres.")

    inv_date = None
    raw_date = str(data.get("invoice_date") or "").strip()
    if not raw_date:
        errors.append("Date de facture obligatoire.")
    else:
        try:
            inv_date = date.fromisoformat(raw_date)
        except ValueError:
            errors.append("Date de facture invalide (format AAAA-MM-JJ).")
        else:
            fy = FiscalYear.objects.filter(company=company, start_date__lte=inv_date, end_date__gte=inv_date).first()
            if fy is None:
                errors.append(f"Aucun exercice comptable ne couvre le {inv_date:%d/%m/%Y}.")
            elif fy.status != FiscalYear.Status.OPEN:
                errors.append(f"L'exercice couvrant le {inv_date:%d/%m/%Y} n'est pas ouvert.")

    ht = ttc = None
    try:
        ht = _dec(data.get("ht"), "Montant HT", allow_empty=True)
        ttc = _dec(data.get("ttc"), "Montant TTC", allow_empty=True)
    except LedgerError as e:
        errors.append(str(e))
    if ht is None or ht <= 0:
        errors.append("Montant HT strictement positif requis.")
    if ttc is None or ttc <= 0:
        errors.append("Montant TTC strictement positif requis.")

    # TVA lines
    active_tcs = list(TaxCode.objects.filter(company=company, is_active=True))
    if inv_date:
        active_tcs = [t for t in active_tcs
                      if (t.valid_from is None or t.valid_from <= inv_date) and (t.valid_to is None or t.valid_to >= inv_date)]
    active_rates = {q(t.rate) for t in active_tcs}

    tva_lines = data.get("tva_lines") or []
    tva_sum = ZERO
    for i, tl in enumerate(tva_lines, 1):
        try:
            rate = _dec(tl.get("rate"), f"Taux TVA {i}")
            tva_amt = _dec(tl.get("tva"), f"Montant TVA {i}")
        except LedgerError as e:
            errors.append(str(e))
            continue
        tva_sum += tva_amt
        if rate not in active_rates:
            errors.append(f"Taux TVA {rate}% absent des codes TVA actifs de la société.")

    if ht is not None and ttc is not None and ht > 0 and ttc > 0:
        gap = abs((ht + tva_sum) - ttc)
        if gap > st.amount_tolerance:
            errors.append(f"Incohérence HT ({ht:.2f}) + TVA ({tva_sum:.2f}) ≠ TTC ({ttc:.2f}) — écart {gap:.2f} MAD.")

    # Duplicate invoice number per supplier
    inv_num = str(data.get("invoice_number") or "").strip()
    is_sale = document.kind == Document.Kind.SALES_INVOICE
    tp_kind = ThirdParty.Kind.CLIENT if is_sale else ThirdParty.Kind.FOURNISSEUR
    tp = _find_tiers(company, third_party_id=data.get("third_party"), ice=ice, name=data.get("supplier_name", ""), kind=tp_kind)
    if inv_num and tp:
        dup_entry = Entry.objects.filter(company=company, document_ref__iexact=inv_num, lines__third_party=tp)
        if document.entry_id:
            dup_entry = dup_entry.exclude(pk=document.entry_id)
        if dup_entry.exists():
            errors.append(f"Facture en doublon : le n° « {inv_num} » existe déjà pour {tp.name}.")
    elif inv_num and ice:
        other_docs = Document.objects.filter(company=company).exclude(pk=document.pk).exclude(status=Document.Status.REJECTED)
        for od in other_docs:
            ex = od.extracted_data or {}
            if str(ex.get("ice") or "").strip() == ice and str(ex.get("invoice_number") or "").strip().lower() == inv_num.lower():
                warnings.append(f"Une autre pièce ({od.original_filename}) porte déjà le n° {inv_num} pour cet ICE.")
                break

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def suggest_imputation(company, document: Document, data: dict) -> dict:
    """Explainable frequency-based account & tax-code suggestion from last validated entries for a known tiers.
    Unknown tiers proposes creating the tiers (reusing step 2 create_third_party)."""
    is_sale = document.kind == Document.Kind.SALES_INVOICE
    tp_kind = ThirdParty.Kind.CLIENT if is_sale else ThirdParty.Kind.FOURNISSEUR
    target_cls = 7 if is_sale else 6
    tp = _find_tiers(company, third_party_id=data.get("third_party"),
                     ice=str(data.get("ice") or ""), name=str(data.get("supplier_name") or ""), kind=tp_kind)
    if tp is None:
        return {
            "known_tiers": False, "third_party": None, "propose_create_tiers": True,
            "suggested_kind": tp_kind, "suggested_account": None, "suggested_tax_code": None,
            "explanation": "Tiers inconnu : créez la fiche tiers (compte auxiliaire généré automatiquement) avant de proposer l'écriture.",
        }
    entry_ids = list(
        EntryLine.objects.filter(company=company, third_party=tp, entry__status=Entry.Status.VALIDATED)
        .exclude(entry__source_module=Entry.Source.CLOSING)
        .values_list("entry_id", flat=True).distinct()[:50]
    )
    counts = Counter()
    meta = {}
    for ln in EntryLine.objects.filter(company=company, entry_id__in=entry_ids, account__account_class=target_cls).select_related("account", "tax_code"):
        k = (ln.account.code, str(ln.tax_code_id) if ln.tax_code_id else "")
        counts[k] += 1
        meta[k] = (ln.account, ln.tax_code)

    if counts:
        (acc_code, tc_id), freq = counts.most_common(1)[0]
        acc, tc = meta[(acc_code, tc_id)]
        explanation = f"Proposé car utilisé sur {freq} écriture(s) validée(s) précédente(s) pour {tp.name}."
        return {
            "known_tiers": True,
            "third_party": {"id": str(tp.id), "name": tp.name, "ice": tp.ice, "account": tp.account.code,
                            "payment_term_days": tp.payment_term_days},
            "propose_create_tiers": False,
            "suggested_account": {"code": acc.code, "label": acc.label},
            "suggested_tax_code": ({"id": str(tc.id), "code": tc.code, "rate": f"{tc.rate:.2f}"} if tc else None),
            "frequency": freq,
            "explanation": explanation,
        }
    return {
        "known_tiers": True,
        "third_party": {"id": str(tp.id), "name": tp.name, "ice": tp.ice, "account": tp.account.code,
                        "payment_term_days": tp.payment_term_days},
        "propose_create_tiers": False, "suggested_account": None, "suggested_tax_code": None, "frequency": 0,
        "explanation": f"Tiers {tp.name} connu, mais aucune écriture validée antérieure de classe {target_cls} : choisissez le compte manuellement.",
    }


# ------------------------------------------------------------------ DRAFT entry proposal
@transaction.atomic
def propose_entry(company, document: Document, payload: dict, user=None) -> Entry:
    """Create ONE balanced DRAFT entry via ledger.services.create_entry (source='INEO', source_ref=str(doc.id),
    idempotent). NEVER auto-validates. Exact cent balance HT + TVA == TTC."""
    if document.status == Document.Status.POSTED and document.entry_id:
        return document.entry
    if document.status == Document.Status.REJECTED:
        raise LedgerError("Impossible de proposer une écriture pour une pièce rejetée.")
    existing = Entry.objects.filter(company=company, source_module=Entry.Source.INEO,
                                    source_ref=str(document.id)).first()
    if existing:
        if document.entry_id != existing.id:
            document.entry = existing
            if document.status == Document.Status.RECEIVED:
                document.status = Document.Status.IN_TREATMENT
            document.save()
        return existing

    if document.kind == Document.Kind.BANK_STATEMENT:
        raise LedgerError("Un relevé bancaire s'importe via le module Rapprochement bancaire (aperçu d'import).")

    is_sale = document.kind == Document.Kind.SALES_INVOICE
    jtype = Journal.Type.VENTES if is_sale else Journal.Type.ACHATS
    journal = Journal.objects.filter(company=company, journal_type=jtype).first()
    if journal is None:
        raise LedgerError(f"Aucun journal de type {jtype} trouvé.")

    tp_kind = ThirdParty.Kind.CLIENT if is_sale else ThirdParty.Kind.FOURNISSEUR
    tp = _find_tiers(company, third_party_id=payload.get("third_party"),
                     ice=str(payload.get("ice") or ""), name=str(payload.get("supplier_name") or ""), kind=tp_kind)
    if tp is None:
        raise LedgerError("Sélectionnez ou créez d'abord le tiers (client / fournisseur).")

    acc_code = str(payload.get("account") or "").strip()
    charge_acc = Account.objects.filter(company=company, code=acc_code).first()
    if charge_acc is None:
        raise LedgerError(f"Compte de charge/produit inconnu : {acc_code or '(vide)'}.")
    expected_cls = 7 if is_sale else 6
    if charge_acc.account_class != expected_cls:
        raise LedgerError(f"Choisissez un compte de classe {expected_cls} pour cette pièce.")

    try:
        inv_date = date.fromisoformat(str(payload.get("invoice_date") or ""))
    except ValueError:
        raise LedgerError("Date de facture invalide (AAAA-MM-JJ).")

    raw_due = str(payload.get("due_date") or "").strip()
    if raw_due:
        try:
            due_date = date.fromisoformat(raw_due)
        except ValueError:
            raise LedgerError("Date d'échéance invalide (AAAA-MM-JJ).")
    else:
        due_date = inv_date + timedelta(days=tp.payment_term_days)

    ht = _dec(payload.get("ht"), "Montant HT")
    ttc = _dec(payload.get("ttc"), "Montant TTC")
    if ht <= 0 or ttc <= 0:
        raise LedgerError("Montants HT et TTC strictement positifs requis.")

    tva_lines = payload.get("tva_lines") or []
    tva_entries = []
    tva_total = ZERO
    main_tc = None
    for i, tl in enumerate(tva_lines, 1):
        amt = _dec(tl.get("tva"), f"TVA ligne {i}")
        tc = None
        if tl.get("tax_code"):
            tc = TaxCode.objects.filter(company=company, pk=tl["tax_code"]).first()
        elif tl.get("rate") not in (None, ""):
            rate = _dec(tl.get("rate"), f"Taux TVA {i}")
            want_kinds = [TaxCode.Kind.COLLECTEE] if is_sale else (
                [TaxCode.Kind.DEDUCTIBLE_IMMOS, TaxCode.Kind.DEDUCTIBLE_CHARGES]
                if charge_acc.account_class == 2
                else [TaxCode.Kind.DEDUCTIBLE_CHARGES, TaxCode.Kind.DEDUCTIBLE_IMMOS]
            )
            for k in want_kinds:
                tc = TaxCode.objects.filter(company=company, is_active=True, rate=rate, kind=k).first()
                if tc is not None:
                    break
            if tc is None and rate == 0:
                tc = TaxCode.objects.filter(company=company, is_active=True, kind=TaxCode.Kind.EXONERE).first()
        if main_tc is None and tc is not None:
            main_tc = tc
        if amt > 0:
            if tc is None or tc.account is None:
                raise LedgerError(f"Ligne TVA {i} : aucun code TVA actif avec compte comptable configuré.")
            tva_entries.append((tc, amt))
            tva_total += amt

    if ht + tva_total != ttc:
        raise LedgerError(f"L'écriture doit s'équilibrer au centime : HT ({ht:.2f}) + TVA ({tva_total:.2f}) ≠ TTC ({ttc:.2f}).")

    inv_num = str(payload.get("invoice_number") or "").strip()[:100]
    desc = f"{'Facture client' if is_sale else 'Facture fournisseur'} {tp.name}" + (f" ({inv_num})" if inv_num else "")

    entry_lines = []
    if is_sale:
        entry_lines.append({"account": tp.account, "third_party": tp, "debit": ttc, "due_date": due_date, "label": desc})
        entry_lines.append({"account": charge_acc, "third_party": tp, "credit": ht, "tax_code": main_tc, "label": desc})
        for tc, amt in tva_entries:
            entry_lines.append({"account": tc.account, "credit": amt, "label": f"TVA {tc.code} — {tp.name}"})
    else:
        entry_lines.append({"account": charge_acc, "third_party": tp, "debit": ht, "tax_code": main_tc, "label": desc})
        for tc, amt in tva_entries:
            entry_lines.append({"account": tc.account, "debit": amt, "label": f"TVA {tc.code} — {tp.name}"})
        entry_lines.append({"account": tp.account, "third_party": tp, "credit": ttc, "due_date": due_date, "label": desc})

    entry = create_entry(
        company, journal, inv_date, desc, entry_lines,
        source_module=Entry.Source.INEO, source_ref=str(document.id),
        document_ref=inv_num, validate=False, user=user,
    )
    document.extracted_data = {**(document.extracted_data or {}), **payload}
    document.entry = entry
    document.status = Document.Status.IN_TREATMENT
    document.save()
    return entry


def bank_preview_from_document(company, document: Document, config_id):
    """Feed a BANK_STATEMENT INEO document into Step 4's bank statement import preview."""
    if document.kind != Document.Kind.BANK_STATEMENT:
        raise LedgerError("Cette pièce n'est pas marquée comme relevé bancaire.")
    cfg = bank.BankAccountConfig.objects.filter(company=company, pk=config_id).first()
    if cfg is None:
        raise LedgerError("Configuration bancaire introuvable.")
    raw = storage.read_private_file(document.stored_path)
    rows = bank.parse_statement(cfg, document.original_filename, raw)
    plan = bank.plan_import(cfg, rows)
    return {
        "summary": bank.summarize(plan),
        "rows": [
            {
                "line": p["line"],
                "date": p["date"].isoformat() if p["date"] else None,
                "value_date": p["value_date"].isoformat() if p["value_date"] else None,
                "label": p["label"],
                "reference": p["reference"],
                "amount": f"{p['amount']:.2f}" if p["amount"] is not None else None,
                "action": p["action"],
                "error": p["error"],
            }
            for p in plan
        ],
    }


# ------------------------------------------------------------------ notifications & cabinet reminders
def notify_status(document: Document) -> bool:
    """Email notification hook (console backend by default) when a document is REJECTED or POSTED."""
    st = settings_for(document.company)
    if document.status == Document.Status.REJECTED and not st.notify_on_reject:
        return False
    if document.status == Document.Status.POSTED and not st.notify_on_post:
        return False
    recipient = getattr(document.uploaded_by, "email", "")
    if not recipient:
        return False
    if document.status == Document.Status.REJECTED:
        subject = f"[Compta MA] Pièce rejetée : {document.original_filename}"
        msg = f"Votre pièce « {document.original_filename} » ({document.company.name}) a été rejetée.\nMotif : {document.rejection_reason}"
    elif document.status == Document.Status.POSTED:
        subject = f"[Compta MA] Pièce comptabilisée : {document.original_filename}"
        msg = f"Votre pièce « {document.original_filename} » ({document.company.name}) a été comptabilisée et validée."
    else:
        return False
    send_mail(subject, msg, settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=True)
    return True


def pending_reminders(user) -> list[dict]:
    """Cabinet dashboard reminder list: pending documents (RECEIVED / IN_TREATMENT) per accessible client company."""
    visible = [c for c in companies_for(user).order_by("name") if "read" in permissions_for(user, c)]
    if not visible:
        return []
    agg = (Document.objects.filter(company__in=visible, status__in=(Document.Status.RECEIVED, Document.Status.IN_TREATMENT))
           .values("company_id")
           .annotate(received=Count("id", filter=Q(status=Document.Status.RECEIVED)),
                     in_treatment=Count("id", filter=Q(status=Document.Status.IN_TREATMENT)),
                     total=Count("id")))
    by_co = {r["company_id"]: r for r in agg}
    out = []
    for c in visible:
        r = by_co.get(c.id, {"received": 0, "in_treatment": 0, "total": 0})
        out.append({"company_id": str(c.id), "company_name": c.name, "ice": c.ice,
                    "received": r["received"], "in_treatment": r["in_treatment"], "pending": r["total"]})
    return out
