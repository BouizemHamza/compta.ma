"""Lettrage workflow: proposals (never applied silently), lettering with a tolerance entry, délettrage.

Rules (all tested):
  * proposals only look at VALIDATED, unlettered lines of reconcilable accounts, per (account, tiers);
  * a difference is accepted only when 0 < |diff| <= the company tolerance (default 0 = off) AND the gain/loss
    accounts are configured; the difference is then posted as a balanced entry in the OD journal
    (source LETTRAGE, idempotent source_ref) and lettered together with the original lines;
  * délettrage needs the 'validate' right, is audited, and never touches a LOCKED year; a tolerance entry that was
    created for the group stays in the books (reverse it with an OD if needed) - the result tells the caller."""
import hashlib
from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from core import audit
from core.context import current_user
from core.models import permissions_for

from .errors import LedgerError
from .models import Entry, EntryLine, FiscalYear, Journal, LedgerSettings, LetteringGroup, ZERO
from .services import create_entry, letter_lines


def settings_for(company):
    return LedgerSettings.objects.get_or_create(company=company)[0]


def _lines_qs(company):
    return (EntryLine.objects.filter(company=company, lettering__isnull=True, entry__status=Entry.Status.VALIDATED)
            .exclude(entry__source_module=Entry.Source.CLOSING)
            .select_related("entry", "entry__fiscal_year", "account", "third_party"))


# ------------------------------------------------------------------ proposals
def propose_lettering(company, *, account=None, third_party=None, max_lines=5000):
    """List of proposals {kind, account, third_party, lines, debit, credit, diff, cross_year}.
    kind: REFERENCE (same document reference, balances), AMOUNT (one debit = one credit),
    TOLERANCE (one debit ~ one credit within the tolerance). Nothing is applied."""
    tol = settings_for(company).lettering_tolerance
    qs = _lines_qs(company).filter(account__is_reconcilable=True)
    if account is not None:
        qs = qs.filter(account=account)
    if third_party is not None:
        qs = qs.filter(third_party=third_party)
    buckets = defaultdict(list)
    for l in qs.order_by("account__code", "entry__entry_date", "entry__number", "position")[:max_lines]:
        buckets[(l.account_id, l.third_party_id)].append(l)
    out = []

    def add(kind, ls):
        d = sum((l.debit for l in ls), ZERO)
        c = sum((l.credit for l in ls), ZERO)
        out.append({"kind": kind, "account": ls[0].account, "third_party": ls[0].third_party, "lines": ls,
                    "debit": d, "credit": c, "diff": d - c,
                    "cross_year": len({l.entry.fiscal_year_id for l in ls}) > 1})

    for lines in buckets.values():
        used = set()
        by_ref = defaultdict(list)
        for l in lines:
            ref = (l.entry.document_ref or "").strip().lower()
            if ref:
                by_ref[ref].append(l)
        for ref_lines in by_ref.values():
            if len(ref_lines) >= 2 and sum((l.debit for l in ref_lines), ZERO) == sum((l.credit for l in ref_lines), ZERO):
                add("REFERENCE", ref_lines)
                used.update(l.pk for l in ref_lines)
        debits = [l for l in lines if l.debit > 0 and l.pk not in used]
        credits = [l for l in lines if l.credit > 0 and l.pk not in used]
        for dl in debits:
            match = next((cl for cl in credits if cl.pk not in used and cl.credit == dl.debit), None)
            if match:
                add("AMOUNT", [dl, match])
                used.update((dl.pk, match.pk))
        for dl in debits:
            if dl.pk in used or not dl.foreign_amount or dl.currency_code == company.base_currency:
                continue
            match = next((cl for cl in credits if cl.pk not in used and cl.currency_code == dl.currency_code
                          and cl.foreign_amount == dl.foreign_amount), None)
            if match:
                add("FX_AMOUNT", [dl, match])
                used.update((dl.pk, match.pk))
        if tol > 0:
            for dl in debits:
                if dl.pk in used:
                    continue
                cands = [cl for cl in credits if cl.pk not in used and abs(dl.debit - cl.credit) <= tol]
                if cands:
                    best = min(cands, key=lambda cl: (abs(dl.debit - cl.credit), cl.entry.entry_date))
                    add("TOLERANCE", [dl, best])
                    used.update((dl.pk, best.pk))
    return out


# ------------------------------------------------------------------ lettering
def _is_realised_fx_settlement(company, lines):
    """True when all lines share one foreign currency and foreign debits == foreign credits."""
    ccys = {l.currency_code for l in lines}
    if len(ccys) != 1:
        return None
    ccy = next(iter(ccys))
    if ccy == company.base_currency or any(not l.foreign_amount for l in lines):
        return None
    fd = sum((l.foreign_amount for l in lines if l.debit > 0), ZERO)
    fc = sum((l.foreign_amount for l in lines if l.credit > 0), ZERO)
    return ccy if fd == fc and fd > 0 else None


def _tolerance_entry(company, lines, diff, user, *, fx_currency=None):
    cfg = settings_for(company)
    acc = lines[0].account
    gain, loss = cfg.lettering_gain_account, cfg.lettering_loss_account
    target = loss if diff > 0 else gain
    if target is None:
        raise LedgerError("Choisissez les comptes d'écart de lettrage / change (gain / perte) dans les paramètres comptables.")
    journal = Journal.objects.filter(company=company, journal_type=Journal.Type.OD).first()
    if journal is None:
        raise LedgerError("Aucun journal d'opérations diverses (OD).")
    tps = {l.third_party_id for l in lines}
    tp = lines[0].third_party if len(tps) == 1 else None
    amount = abs(diff)
    key = hashlib.sha1(",".join(sorted(str(l.pk) for l in lines)).encode()).hexdigest()[:40]
    day = max(l.entry.entry_date for l in lines)
    label = f"Écart de change réalisé {fx_currency} {acc.code}" if fx_currency else f"Écart de lettrage {acc.code}"
    offset = {"account": acc, "third_party": tp, "label": label}
    other = {"account": target, "label": label}
    if diff > 0:   # debit excess: credit the account, debit the loss
        offset["credit"], other["debit"] = amount, amount
    else:          # credit excess: debit the account, credit the gain
        offset["debit"], other["credit"] = amount, amount
    entry = create_entry(company, journal, day, label, [offset, other], source_module=Entry.Source.LETTRAGE,
                         source_ref="L:" + key, validate=True, user=user)
    return entry.lines.get(account=acc)


@transaction.atomic
def letter_with_tolerance(lines, user=None, *, allow_cross_year=False, use_tolerance=True):
    """Letter the lines; when they do not balance in MAD, settle either an exact foreign-currency settlement
    (realised exchange difference, using step 4 gain/loss accounts) or |diff| <= tolerance with a LETTRAGE entry."""
    lines = list(lines)
    if len(lines) < 2:
        raise LedgerError("Le lettrage demande au moins deux lignes.")
    if len({l.company_id for l in lines}) != 1 or len({l.account_id for l in lines}) != 1:
        raise LedgerError("Les lignes doivent appartenir à la même société et au même compte.")
    d = sum((l.debit for l in lines), ZERO)
    c = sum((l.credit for l in lines), ZERO)
    diff = d - c
    if diff == 0:
        return letter_lines(lines, user=user, allow_cross_year=allow_cross_year)
    if any(l.lettering_id for l in lines):
        raise LedgerError("Une ligne est déjà lettrée.")
    if any(l.entry.status != Entry.Status.VALIDATED for l in lines):
        raise LedgerError("Seules les écritures validées sont lettrables.")
    company = lines[0].company
    fx_ccy = _is_realised_fx_settlement(company, lines)
    if not fx_ccy:
        tol = settings_for(company).lettering_tolerance
        if not use_tolerance or tol <= 0:
            raise LedgerError(f"Lettrage non soldé : débit {d} ≠ crédit {c}. Aucune tolérance n'est activée.")
        if abs(diff) > tol:
            raise LedgerError(f"Écart de {abs(diff)} MAD : supérieur à la tolérance ({tol} MAD).")
    elif not use_tolerance:
        raise LedgerError(f"Lettrage non soldé en MAD ({d} ≠ {c}) : confirmez le passage de l'écart de change.")
    user = user or current_user()
    if user is not None and "validate" not in permissions_for(user, company):
        raise LedgerError("Un lettrage avec écart (passage en perte/gain) exige le droit de validation.")
    new_line = _tolerance_entry(company, lines, diff, user, fx_currency=fx_ccy)
    # the tolerance entry is dated at the latest line: a lettering across years needs the same explicit consent
    return letter_lines(lines + [EntryLine.objects.select_related("entry__fiscal_year", "account").get(pk=new_line.pk)],
                        user=user, allow_cross_year=allow_cross_year)


def _require(user, company, perm):
    user = user or current_user()
    if user is not None and perm not in permissions_for(user, company):
        raise LedgerError("Droit insuffisant pour délettrer (droit de validation requis).")


@transaction.atomic
def unletter_group(group, user=None):
    """Remove a lettering (audited). Returns {'lines': n, 'tolerance_entries': [entry numbers kept in the books]}."""
    group = LetteringGroup.objects.select_for_update().get(pk=group.pk)
    _require(user, group.company, "validate")
    lines = list(group.lines.select_related("entry__fiscal_year"))
    if any(l.entry.fiscal_year.status == FiscalYear.Status.LOCKED for l in lines):
        raise LedgerError("Un exercice verrouillé ne peut plus être modifié (délettrage impossible).")
    kept = sorted({str(l.entry.number or l.entry_id) for l in lines if l.entry.source_module == Entry.Source.LETTRAGE})
    before = {"group": group.code, "account": group.account.code, "lines": [str(l.pk) for l in lines]}
    for l in lines:
        l.lettering = None
        l.lettered_at = None
        l.save(update_fields=["lettering", "lettered_at"])
    audit.log("UNLETTER", group, before=before, after={"lines": len(lines)}, company=group.company)
    group.delete()
    return {"lines": len(lines), "tolerance_entries": kept}
