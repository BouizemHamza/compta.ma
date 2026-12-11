"""TVA computation engine. Nothing here is specific to a DGI format (see exporters.py): this only computes the
numbers and proposes the clearing entry.

Regime DEBIT: an invoice counts in the period that holds its entry (or document) date, in full.

Regime ENCAISSEMENT: an invoice counts in the period(s) that hold its PAYMENT date(s), pro rata when paid in
several instalments. In the ledger, "paid" means the invoice's reconcilable tiers line is lettered; the payment
date(s) are the dates of the OTHER lines in the same lettering group (settlement lines), taken in date order and
capped at the invoice's own amount - this also folds in a lettering-tolerance entry, since it lives in the same
group. An invoice entry with no reconcilable tiers line (a cash sale posted straight to 5141/5161) is treated as
paid in full on its own entry date. An unlettered invoice is not recognised yet. In TVA-seule mode there is one
payment_date per invoice (no instalments): this is a deliberate simplification, see docs/OPEN_QUESTIONS Q12b."""
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import permissions_for
from core.context import current_user
from ledger.errors import LedgerError
from ledger.models import Account, Entry, EntryLine, Journal, TaxCode, ZERO
from ledger.services import create_entry

from .models import TvaDeclaration, TvaDeclarationItem, TvaOnlyInvoice, TvaProrataRate, TvaSettings

CENT = Decimal("0.01")


def q(x):
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def settings_for(company):
    return TvaSettings.objects.get_or_create(company=company)[0]


def prorata_for(company, year):
    r = TvaProrataRate.objects.filter(company=company, year=year).first()
    return r.percentage if r else None


def _require(user, company, perm):
    user = user or current_user()
    if user is not None and perm not in permissions_for(user, company):
        raise LedgerError("Droit insuffisant.")


def _od_journal(company):
    j = Journal.objects.filter(company=company, journal_type=Journal.Type.OD).first()
    if j is None:
        raise LedgerError("Aucun journal d'opérations diverses (OD).")
    return j


# ------------------------------------------------------------------ periods
def periods_for_year(company, year):
    """Calendar periods for the company's periodicity: 12 months or 4 quarters."""
    from datetime import date
    import calendar
    out = []
    if company.tva_periodicity == company.TvaPeriodicity.TRIMESTRIEL:
        for q_i in range(4):
            m0 = q_i * 3 + 1
            start = date(year, m0, 1)
            end_m = m0 + 2
            end = date(year, end_m, calendar.monthrange(year, end_m)[1])
            out.append({"start": start, "end": end, "label": f"T{q_i + 1} {year}"})
    else:
        for m in range(1, 13):
            start = date(year, m, 1)
            end = date(year, m, calendar.monthrange(year, m)[1])
            out.append({"start": start, "end": end, "label": f"{start:%m}/{year}"})
    return out


# ------------------------------------------------------------------ ledger mode: settlement schedule
def _schedule(entry, tiers_line):
    """-> [(date, amount)] summing to at most the tiers line's own amount, sorted by date. [] when unlettered."""
    if tiers_line.lettering_id is None:
        return []
    total = tiers_line.debit or tiers_line.credit
    others = (EntryLine.objects.filter(lettering_id=tiers_line.lettering_id).exclude(entry_id=entry.id)
              .select_related("entry").order_by("entry__entry_date"))
    sched, remaining = [], total
    for l in others:
        if remaining <= 0:
            break
        amt = min(l.debit or l.credit, remaining)
        if amt > 0:
            sched.append((l.entry.entry_date, amt))
            remaining -= amt
    return sched


def _fraction(schedule, total, start, end):
    if total <= 0:
        return Decimal(0)
    before = sum((a for d, a in schedule if d < start), ZERO)
    through = sum((a for d, a in schedule if d <= end), ZERO)
    return max(Decimal(0), min(Decimal(1), (through - before) / total))


def _invoice_entries(company):
    """Validated, non-closing entries carrying at least one taxed line."""
    ids = (EntryLine.objects.filter(company=company, tax_code__isnull=False, entry__status=Entry.Status.VALIDATED)
           .exclude(entry__source_module=Entry.Source.CLOSING).values_list("entry_id", flat=True).distinct())
    return (Entry.objects.filter(id__in=ids).select_related("fiscal_year")
            .prefetch_related("lines__account", "lines__tax_code", "lines__third_party"))


def _item(*, kind, rate, base, tva, date_, ref, tp, fraction, source_entry=None, source_invoice=None, account=None):
    return {"kind": kind, "rate": rate, "base": base, "tva_amount": tva, "document_date": date_, "document_ref": ref,
            "third_party_name": tp.name if tp else "", "third_party_ice": tp.ice if tp else "",
            "third_party_if": tp.identifiant_fiscal if tp else "", "fraction": fraction,
            "source_entry": source_entry, "source_invoice": source_invoice, "account": account}


def _ledger_items(company, period_start, period_end, regime):
    items = []
    for e in _invoice_entries(company):
        taxed = [l for l in e.lines.all() if l.tax_code_id]
        if regime == company.TvaRegime.DEBIT:
            if not (period_start <= e.entry_date <= period_end):
                continue
            fraction = Decimal(1)
        else:
            tiers = next((l for l in e.lines.all() if l.account.is_reconcilable), None)
            if tiers is None:
                fraction = Decimal(1) if period_start <= e.entry_date <= period_end else Decimal(0)
            else:
                sched = _schedule(e, tiers)
                total = tiers.debit or tiers.credit
                fraction = _fraction(sched, total, period_start, period_end)
            if fraction <= 0:
                continue
        tp = next((l.third_party for l in e.lines.all() if l.third_party_id), None)
        for l in taxed:
            tc = l.tax_code
            if tc.kind == TaxCode.Kind.EXONERE:
                continue
            base = (l.credit - l.debit) if tc.kind == TaxCode.Kind.COLLECTEE else (l.debit - l.credit)
            base = q(base * fraction)
            tva = q(base * tc.rate / 100)
            items.append(_item(kind=tc.kind, rate=tc.rate, base=base, tva=tva, date_=e.entry_date,
                               ref=e.document_ref, tp=tp, fraction=fraction, source_entry=e, account=tc.account))
    return items


def _tva_only_items(company, period_start, period_end, regime):
    items = []
    qs = TvaOnlyInvoice.objects.filter(company=company).select_related("tax_code")
    for inv in qs:
        if regime == company.TvaRegime.DEBIT:
            d = inv.invoice_date
        else:
            if inv.payment_date is None:
                continue
            d = inv.payment_date
        if not (period_start <= d <= period_end):
            continue
        tc = inv.tax_code
        kind = TaxCode.Kind.COLLECTEE if inv.kind == TvaOnlyInvoice.Kind.VENTE else tc.kind
        items.append(_item(kind=kind, rate=inv.rate, base=inv.ht, tva=inv.tva_amount, date_=inv.invoice_date,
                           ref=inv.number, tp=None, fraction=Decimal(1), source_invoice=inv, account=tc.account))
        items[-1]["third_party_name"], items[-1]["third_party_ice"], items[-1]["third_party_if"] = (
            inv.third_party_name, inv.third_party_ice, inv.third_party_if)
    return items


def compute(company, period_start, period_end):
    """-> {"items": [...], "collectee", "deductible_charges", "deductible_immos", "prorata_pct"}."""
    items = (_tva_only_items if company.tva_only else _ledger_items)(company, period_start, period_end, company.tva_regime)
    tot = {"collectee": ZERO, "deductible_charges": ZERO, "deductible_immos": ZERO}
    key = {TaxCode.Kind.COLLECTEE: "collectee", TaxCode.Kind.DEDUCTIBLE_CHARGES: "deductible_charges",
           TaxCode.Kind.DEDUCTIBLE_IMMOS: "deductible_immos"}
    for it in items:
        tot[key[it["kind"]]] += it["tva_amount"]
    st = settings_for(company)
    pct = prorata_for(company, period_end.year) if st.prorata_enabled else None
    reductions = {"deductible_charges": ZERO, "deductible_immos": ZERO}
    if pct is not None:
        for k in reductions:
            kept = q(tot[k] * pct / 100)
            reductions[k] = tot[k] - kept
            tot[k] = kept
    return {"items": items, **tot, "prorata_pct": pct, "prorata_reductions": reductions}


# ------------------------------------------------------------------ declarations
@transaction.atomic
def compute_declaration(company, period_start, period_end, user=None):
    """Create or refresh the DRAFT declaration for this period (a validated one can no longer be recomputed)."""
    _require(user, company, "write")
    if period_end <= period_start:
        raise LedgerError("La période est invalide.")
    if TvaDeclaration.objects.filter(company=company, period_start__lt=period_start, period_end__gt=period_start).exists() or \
       TvaDeclaration.objects.filter(company=company, period_start__lt=period_end, period_end__gt=period_end).exists():
        raise LedgerError("Cette période chevauche une déclaration existante.")
    decl = TvaDeclaration.objects.filter(company=company, period_start=period_start).first()
    if decl and decl.status != TvaDeclaration.Status.DRAFT:
        raise LedgerError("Cette déclaration est déjà validée : elle ne peut plus être recalculée.")
    prev = (TvaDeclaration.objects.filter(company=company, period_end__lt=period_start,
                                          status__in=(TvaDeclaration.Status.VALIDATED, TvaDeclaration.Status.FILED))
            .order_by("-period_end").first())
    credit_reported = prev.credit_carried if prev else ZERO
    data = compute(company, period_start, period_end)
    net = data["collectee"] - data["deductible_charges"] - data["deductible_immos"] - credit_reported
    tva_due, credit_carried = (net, ZERO) if net > 0 else (ZERO, -net)
    if decl is None:
        decl = TvaDeclaration(company=company, period_start=period_start, period_end=period_end, regime=company.tva_regime)
    decl.collectee, decl.deductible_charges, decl.deductible_immos = data["collectee"], data["deductible_charges"], data["deductible_immos"]
    decl.credit_reported, decl.tva_due, decl.credit_carried = credit_reported, tva_due, credit_carried
    decl.regime = company.tva_regime
    decl.save()
    decl.items.all().delete()
    TvaDeclarationItem.objects.bulk_create([
        TvaDeclarationItem(declaration=decl, source_entry=it["source_entry"], source_invoice=it["source_invoice"],
                           kind=it["kind"], rate=it["rate"], third_party_name=it["third_party_name"],
                           third_party_ice=it["third_party_ice"], third_party_if=it["third_party_if"],
                           document_ref=it["document_ref"], document_date=it["document_date"], account=it["account"],
                           base=it["base"], tva_amount=it["tva_amount"], fraction=it["fraction"]) for it in data["items"]])
    decl._prorata_pct, decl._prorata_reductions = data["prorata_pct"], data["prorata_reductions"]
    return decl


@transaction.atomic
def validate_declaration(declaration, user=None):
    company = declaration.company
    _require(user, company, "validate")
    declaration = TvaDeclaration.objects.select_for_update().get(pk=declaration.pk)
    if declaration.status != TvaDeclaration.Status.DRAFT:
        raise LedgerError("Cette déclaration est déjà validée.")
    # refresh once more so what gets posted matches what the expert last saw
    declaration = compute_declaration(company, declaration.period_start, declaration.period_end, user=user)
    st = settings_for(company)
    pct = declaration._prorata_pct
    factor = (pct / 100) if pct is not None else Decimal(1)
    by_account = defaultdict(Decimal)
    for it in declaration.items.select_related("account"):
        if it.account_id is None:
            raise LedgerError(f"Le code TVA à {it.rate}% ({it.kind}) n'a pas de compte : complétez les codes TVA avant de valider.")
        amt = it.tva_amount if it.kind == TaxCode.Kind.COLLECTEE else q(it.tva_amount * factor)
        by_account[(it.kind, it.account)] += amt
    lines = []
    for (kind, account), amt in by_account.items():
        if amt <= 0:
            continue
        if kind == TaxCode.Kind.COLLECTEE:
            lines.append({"account": account, "debit": amt, "label": "Solde TVA collectée"})
        else:
            lines.append({"account": account, "credit": amt, "label": "Solde TVA déductible"})
    if declaration.credit_reported > 0:
        if st.account_credit is None:
            raise LedgerError("Configurez le compte de crédit de TVA (Paramètres TVA) avant de valider.")
        lines.append({"account": st.account_credit, "credit": declaration.credit_reported, "label": "Apurement du crédit de TVA reporté"})
    if declaration.credit_carried > 0:
        if st.account_credit is None:
            raise LedgerError("Configurez le compte de crédit de TVA (Paramètres TVA) avant de valider.")
        lines.append({"account": st.account_credit, "debit": declaration.credit_carried, "label": "Crédit de TVA à reporter"})
    if declaration.tva_due > 0:
        if st.account_due is None:
            raise LedgerError("Configurez le compte de TVA due (Paramètres TVA) avant de valider.")
        lines.append({"account": st.account_due, "credit": declaration.tva_due, "label": "TVA due"})
    entry = None
    if lines and not company.tva_only:
        entry = create_entry(company, _od_journal(company), declaration.period_end,
                             f"Déclaration TVA {declaration.period_start:%m/%Y}-{declaration.period_end:%m/%Y}", lines,
                             source_module=Entry.Source.TAX, source_ref=str(declaration.id),
                             document_ref=f"TVA-{declaration.period_start:%Y%m}", user=user)
    declaration.entry = entry
    declaration.status = TvaDeclaration.Status.VALIDATED
    declaration.validated_at = timezone.now()
    declaration.save()
    audit.log("VALIDATE", declaration, after={"tva_due": str(declaration.tva_due), "credit_carried": str(declaration.credit_carried)},
              company=company)
    return declaration


@transaction.atomic
def file_declaration(declaration, user=None):
    _require(user, declaration.company, "validate")
    if declaration.status != TvaDeclaration.Status.VALIDATED:
        raise LedgerError("Seule une déclaration validée peut être marquée déposée.")
    declaration.status = TvaDeclaration.Status.FILED
    declaration.save(update_fields=["status"])
    audit.log("FILE", declaration, company=declaration.company)
    return declaration


# ------------------------------------------------------------------ TVA-seule invoices
@transaction.atomic
def save_invoice(company, *, invoice=None, kind=None, third_party_name=None, third_party_ice="", third_party_if="",
                 number=None, invoice_date=None, ht=None, tax_code=None, payment_date=None, payment_mode="",
                 fields=None, user=None):
    """fields: when given (an update), only these keys are applied - lets the caller clear payment_date to None
    without that being mistaken for "leave unchanged"."""
    _require(user, company, "write")
    creating = invoice is None
    fields = set(fields) if fields is not None else None  # None = creating: everything given applies
    inv = TvaOnlyInvoice(company=company) if creating else invoice

    def given(name):
        return fields is None or name in fields
    if given("kind") and kind is not None:
        if kind not in TvaOnlyInvoice.Kind.values:
            raise LedgerError("Type de facture invalide (VENTE ou ACHAT).")
        inv.kind = kind
    if given("third_party_name") and third_party_name is not None:
        inv.third_party_name = str(third_party_name).strip()
    if not inv.third_party_name:
        raise LedgerError("Le nom du tiers est obligatoire.")
    if given("third_party_ice"):
        inv.third_party_ice = str(third_party_ice or "").strip()
    if given("third_party_if"):
        inv.third_party_if = str(third_party_if or "").strip()
    if given("number") and number is not None:
        inv.number = str(number).strip()
    if not inv.number:
        raise LedgerError("Le numéro de pièce est obligatoire.")
    if given("invoice_date") and invoice_date is not None:
        inv.invoice_date = invoice_date
    if given("ht") and ht is not None:
        inv.ht = q(ht)
    if given("tax_code") and tax_code is not None:
        if tax_code.company_id != company.id:
            raise LedgerError("Code TVA d'une autre société.")
        inv.tax_code = tax_code
        inv.rate = tax_code.rate
    if inv.tax_code_id is None:
        raise LedgerError("Le code TVA est obligatoire.")
    inv.tva_amount = q(inv.ht * inv.rate / 100)
    if given("payment_date"):
        inv.payment_date = payment_date
    if given("payment_mode"):
        inv.payment_mode = payment_mode or ""
    if inv.payment_date and inv.payment_date < inv.invoice_date:
        raise LedgerError("La date de paiement précède la date de facture.")
    inv.full_clean()
    inv.save()
    return inv


@transaction.atomic
def delete_invoice(invoice, user=None):
    _require(user, invoice.company, "write")
    if TvaDeclarationItem.objects.filter(source_invoice=invoice).exclude(declaration__status=TvaDeclaration.Status.DRAFT).exists():
        raise LedgerError("Cette facture est reprise dans une déclaration validée : elle ne peut plus être supprimée.")
    invoice.delete()
