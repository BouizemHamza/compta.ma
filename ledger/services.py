"""Business rules of the ledger. Other modules (PAIE, TAX, INEO) post through create_entry()
and never write entries directly: this is the integration contract."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core import audit
from core.context import current_user
from core.models import permissions_for

from . import analytic, currency
from .errors import LedgerError
from .models import (Account, AnalyticSplit, Entry, EntryLine, FiscalYear, Journal, JournalSequence, LetteringGroup, ZERO)

CENT = Decimal("0.01")


def _q(v):
    return Decimal(v).quantize(CENT)


def fiscal_year_for(company, d):
    fy = FiscalYear.objects.filter(company=company, start_date__lte=d, end_date__gte=d).first()
    if fy is None:
        raise LedgerError(f"Aucun exercice ne couvre la date {d:%d/%m/%Y}.")
    return fy


@transaction.atomic
def create_entry(company, journal, entry_date, description, lines, *, source_module=Entry.Source.MANUAL,
                 source_ref="", document_ref="", validate=False, user=None):
    """lines: iterable of dicts {account (code or Account), debit, credit, label, third_party, tax_code,
    due_date, currency_code, exchange_rate, foreign_amount}. Idempotent when source_ref is given."""
    if journal.company_id != company.id:
        raise LedgerError("Journal d'une autre société.")
    if source_ref:
        existing = Entry.objects.filter(company=company, source_module=source_module, source_ref=source_ref).first()
        if existing:
            return existing
    fy = fiscal_year_for(company, entry_date)
    closing_ok = source_module == Entry.Source.CLOSING and fy.status == FiscalYear.Status.PROVISIONALLY_CLOSED
    if fy.status != FiscalYear.Status.OPEN and not closing_ok:
        raise LedgerError("L'exercice n'est pas ouvert : impossible de créer une écriture.")
    lines = currency.normalize_entry_currencies(company, list(lines))
    check_lines(lines)
    entry = Entry.objects.create(
        company=company, fiscal_year=fy, journal=journal, entry_date=entry_date, description=description,
        source_module=source_module, source_ref=source_ref, document_ref=document_ref,
        created_by=user or current_user())
    _create_entry_lines(company, entry, lines)
    if validate:
        entry = validate_entry(entry, user=user)
    return entry


def _create_entry_lines(company, entry, lines):
    for pos, ln in enumerate(lines, 1):
        acc = ln["account"]
        if not isinstance(acc, Account):
            acc = Account.objects.select_related("default_analytic_section").get(company=company, code=acc)
        el = EntryLine.objects.create(
            entry=entry, position=pos, account=acc, debit=_q(ln.get("debit", 0) or 0), credit=_q(ln.get("credit", 0) or 0),
            label=ln.get("label", ""), third_party=ln.get("third_party"), tax_code=ln.get("tax_code"),
            due_date=ln.get("due_date"), currency_code=ln.get("currency_code", company.base_currency),
            exchange_rate=ln.get("exchange_rate", Decimal("1")), foreign_amount=ln.get("foreign_amount"))
        splits_raw = ln.get("analytic_splits")
        if splits_raw is None and acc.default_analytic_section_id and acc.default_analytic_section.is_active and acc.account_class in (6, 7):
            splits_raw = [{"section": acc.default_analytic_section, "percentage": Decimal("100")}]
        if splits_raw:
            line_amt = el.debit or el.credit
            for sec, amt, pct in analytic.resolve_splits(company, acc, line_amt, splits_raw):
                AnalyticSplit.objects.create(entry_line=el, section=sec, amount=amt, percentage=pct)


def check_lines(lines):
    """A line has exactly one positive side. Raised here so callers get a clean error, not a DB one."""
    for i, ln in enumerate(lines, 1):
        d, c = _q(ln.get("debit", 0) or 0), _q(ln.get("credit", 0) or 0)
        if d < 0 or c < 0:
            raise LedgerError(f"Ligne {i} : montant négatif interdit.")
        if (d > 0) == (c > 0):
            raise LedgerError(f"Ligne {i} : renseigner un montant au débit OU au crédit (pas les deux, pas aucun).")


@transaction.atomic
def replace_draft_entry(entry, *, journal=None, entry_date=None, description=None, document_ref=None,
                        lines=None, user=None):
    """Edit a DRAFT entry in place (header and/or all lines). Validated entries are never touched."""
    entry = Entry.objects.select_for_update().get(pk=entry.pk)
    user = user or current_user()
    if entry.status != Entry.Status.DRAFT:
        raise LedgerError("Seul un brouillon peut être modifié.")
    if user is not None and "write" not in permissions_for(user, entry.company):
        raise LedgerError("Droit d'écriture manquant.")
    if journal is not None:
        if journal.company_id != entry.company_id:
            raise LedgerError("Journal d'une autre société.")
        entry.journal = journal
    if entry_date is not None:
        entry.fiscal_year = fiscal_year_for(entry.company, entry_date)
        if entry.fiscal_year.status != FiscalYear.Status.OPEN:
            raise LedgerError("L'exercice n'est pas ouvert.")
        entry.entry_date = entry_date
    if description is not None:
        entry.description = description
    if document_ref is not None:
        entry.document_ref = document_ref
    entry.save()
    if lines is not None:
        lines = currency.normalize_entry_currencies(entry.company, list(lines))
        check_lines(lines)
        entry.lines.all().delete()
        _create_entry_lines(entry.company, entry, lines)
    return entry


@transaction.atomic
def delete_draft_entry(entry, user=None):
    entry = Entry.objects.select_for_update().get(pk=entry.pk)
    user = user or current_user()
    if entry.status != Entry.Status.DRAFT:
        raise LedgerError("Une écriture validée ne peut pas être supprimée.")
    if user is not None and "write" not in permissions_for(user, entry.company):
        raise LedgerError("Droit d'écriture manquant.")
    entry.lines.all().delete()
    entry.delete()


def entry_totals(entry):
    agg = entry.lines.aggregate(d=Sum("debit"), c=Sum("credit"))
    return (agg["d"] or ZERO), (agg["c"] or ZERO)


@transaction.atomic
def validate_entry(entry, user=None):
    """DRAFT -> VALIDATED. Enforces balance, open period, date in exercise, then numbers gaplessly."""
    entry = Entry.objects.select_for_update().select_related("fiscal_year", "journal").get(pk=entry.pk)
    user = user or current_user()
    if entry.status == Entry.Status.VALIDATED:
        raise LedgerError("Écriture déjà validée.")
    if user is not None and "validate" not in permissions_for(user, entry.company):
        raise LedgerError("Droit de validation manquant.")
    fy = entry.fiscal_year
    closing_ok = entry.source_module == Entry.Source.CLOSING and fy.status == FiscalYear.Status.PROVISIONALLY_CLOSED
    if fy.status != FiscalYear.Status.OPEN and not closing_ok:
        raise LedgerError("L'exercice n'est pas ouvert.")
    if not fy.contains(entry.entry_date):
        raise LedgerError("La date de l'écriture est hors de l'exercice.")
    lines = list(entry.lines.select_related("account"))
    if len(lines) < 2:
        raise LedgerError("Une écriture comporte au moins deux lignes.")
    debit = sum((l.debit for l in lines), ZERO)
    credit = sum((l.credit for l in lines), ZERO)
    if debit != credit:
        raise LedgerError(f"Écriture déséquilibrée : débit {debit} ≠ crédit {credit}.")
    for l in lines:
        if not l.account.is_active:
            raise LedgerError(f"Compte inactif : {l.account.code}.")
    analytic.validate_entry_splits(entry)

    seq, _ = JournalSequence.objects.get_or_create(journal=entry.journal, fiscal_year=fy)
    seq = JournalSequence.objects.select_for_update().get(pk=seq.pk)
    seq.last_number += 1
    seq.save(update_fields=["last_number"])

    before = audit.snapshot(entry)
    entry.number = seq.last_number
    entry.status = Entry.Status.VALIDATED
    entry.validated_at = timezone.now()
    entry.validated_by = user
    entry._allow_validation = True
    entry.save()
    audit.log("VALIDATE", entry, before=before, after=audit.snapshot(entry))
    return entry


@transaction.atomic
def letter_lines(lines, user=None, allow_cross_year=False):
    """Mark lines as settling each other. Requires same company+account, all unlettered, validated and balanced.
    A lettering must not span two fiscal years unless allow_cross_year=True (the à-nouveaux generation would then
    carry a half-settled set); lines of a LOCKED year cannot be lettered. Differences are handled by
    ledger.lettering.letter_with_tolerance, never here."""
    lines = list(lines)
    if len(lines) < 2:
        raise LedgerError("Le lettrage demande au moins deux lignes.")
    company_id = {l.company_id for l in lines}
    accounts = {l.account_id for l in lines}
    if len(company_id) != 1 or len(accounts) != 1:
        raise LedgerError("Les lignes doivent appartenir à la même société et au même compte.")
    if any(l.lettering_id for l in lines):
        raise LedgerError("Une ligne est déjà lettrée.")
    if any(l.entry.status != Entry.Status.VALIDATED for l in lines):
        raise LedgerError("Seules les écritures validées sont lettrables.")
    years = {l.entry.fiscal_year_id: l.entry.fiscal_year for l in lines}
    if any(fy.status == FiscalYear.Status.LOCKED for fy in years.values()):
        raise LedgerError("Un exercice verrouillé ne peut plus être modifié (lettrage impossible).")
    if len(years) > 1 and not allow_cross_year:
        raise LedgerError("Ce lettrage couvre plusieurs exercices : confirmez-le explicitement "
                          "(les à-nouveaux porteront les lignes non lettrées de chaque exercice).")
    d = sum((l.debit for l in lines), ZERO)
    c = sum((l.credit for l in lines), ZERO)
    if d != c:
        raise LedgerError(f"Lettrage non soldé : débit {d} ≠ crédit {c}.")
    acc = lines[0].account
    code = next_lettering_code(lines[0].company_id, acc)
    group = LetteringGroup.objects.create(company_id=lines[0].company_id, account=acc, code=code,
                                          created_by=user or current_user())
    now = timezone.now()
    for l in lines:
        l.lettering = group
        l.lettered_at = now
        l.save(update_fields=["lettering", "lettered_at"])
    return group


def next_lettering_code(company_id, account):
    """First free code for the account. Counting groups would reuse a code after a délettrage."""
    n = LetteringGroup.objects.filter(company_id=company_id, account=account).count()
    while LetteringGroup.objects.filter(company_id=company_id, account=account, code=_lettering_code(n)).exists():
        n += 1
    return _lettering_code(n)


def _lettering_code(n):
    """0 -> AA, 1 -> AB ... 26 -> BA ... (3 letters after 676 groups)."""
    width = 2 if n < 26 ** 2 else 3 if n < 26 ** 3 else 4
    chars = []
    for _ in range(width):
        n, r = divmod(n, 26)
        chars.append(chr(65 + r))
    return "".join(reversed(chars))


def trial_balance(company, fiscal_year, include_closing=False):
    """Balance générale: validated lines only, sorted by account code.
    By default the closing entry (classes 6/7 zeroing) is EXCLUDED so that charges and produits are
    still visible (this is what CPC / ESG / liasse must use). include_closing=True = balance after closing."""
    lines = EntryLine.objects.filter(company=company, entry__fiscal_year=fiscal_year,
                                     entry__status=Entry.Status.VALIDATED)
    if not include_closing:
        lines = lines.exclude(entry__source_module=Entry.Source.CLOSING)
    qs = (lines
          .values("account__code", "account__label").annotate(d=Sum("debit"), c=Sum("credit")))
    out = []
    for r in qs:
        d, c = r["d"] or ZERO, r["c"] or ZERO
        out.append({"code": r["account__code"], "label": r["account__label"], "debit": d, "credit": c,
                    "solde_debiteur": max(d - c, ZERO), "solde_crediteur": max(c - d, ZERO)})
    return sorted(out, key=lambda r: r["code"])
