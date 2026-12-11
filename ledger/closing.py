"""Fiscal-year closing and opening balances (à-nouveaux).

Flow:  OPEN -> provisional_close -> generate_closing_entry / generate_opening_entry (DRAFTS, repeatable)
            -> lock_fiscal_year: validates the closing entry, then the à-nouveaux; year becomes LOCKED (final)
A provisionally closed year can be reopened while those entries are still drafts.

Closing entry (source CLOSING, dated last day of the exercise, journal OD): debits every class 7
balance, credits every class 6 balance, and balances with the result account (profit / loss).
It is EXCLUDED from year_result() and from trial_balance() by default: CPC / ESG / liasse must be
computed before closing.

Opening entry (journal AN, first day of next exercise):
 * classes 1-5 only; classes 6-7 are never carried (they were zeroed by the closing entry);
 * reconcilable accounts (clients, fournisseurs, TVA en attente...): UNLETTERED lines carried one by one
   (keeps due dates and lets open items be lettered in the new year);
 * other accounts: one line per account with its net balance (this includes the result account)."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Sum

from core.context import current_user
from core.models import permissions_for

from .errors import LedgerError
from .models import (Entry, EntryLine, FiscalYear, Journal, LedgerSettings, ZERO)
from .services import create_entry, validate_entry

BALANCE_SHEET_CLASSES = (1, 2, 3, 4, 5)


def _require(user, company, perm):
    user = user or current_user()
    if user is not None and perm not in permissions_for(user, company):
        raise LedgerError("Droit de clôture manquant.")


def _add_year(d):
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + 1, day=28)


def next_fiscal_year(fy):
    return FiscalYear.objects.filter(company=fy.company, start_date=fy.end_date + timedelta(days=1)).first()


def create_next_fiscal_year(fy):
    """12-month exercise starting the day after fy ends (returns the existing one if present)."""
    existing = next_fiscal_year(fy)
    if existing:
        return existing
    start = fy.end_date + timedelta(days=1)
    nxt = FiscalYear(company=fy.company, start_date=start, end_date=_add_year(start) - timedelta(days=1))
    nxt.full_clean()
    nxt.save()
    return nxt


def year_result(company, fy):
    """Net result of the year from validated lines (closing entry excluded): > 0 profit, < 0 loss."""
    agg = EntryLine.objects.filter(
        company=company, entry__fiscal_year=fy, entry__status=Entry.Status.VALIDATED,
        account__account_class__in=(6, 7)).exclude(entry__source_module=Entry.Source.CLOSING
                                                   ).aggregate(d=Sum("debit"), c=Sum("credit"))
    return (agg["c"] or ZERO) - (agg["d"] or ZERO)


def _opening_entry_qs(fy):
    return Entry.objects.filter(company=fy.company, source_module=Entry.Source.OPENING, source_ref=str(fy.pk))


def _closing_entry_qs(fy):
    return Entry.objects.filter(company=fy.company, source_module=Entry.Source.CLOSING, fiscal_year=fy)


@transaction.atomic
def provisional_close(fy, user=None):
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    _require(user, fy.company, "close_period")
    if fy.status != FiscalYear.Status.OPEN:
        raise LedgerError("Seul un exercice ouvert peut être clôturé provisoirement.")
    drafts = Entry.objects.filter(fiscal_year=fy, status=Entry.Status.DRAFT).exclude(
        source_module__in=(Entry.Source.OPENING, Entry.Source.CLOSING)).count()
    if drafts:
        raise LedgerError(f"{drafts} écriture(s) en brouillon : validez-les ou supprimez-les avant la clôture.")
    fy.status = FiscalYear.Status.PROVISIONALLY_CLOSED
    fy.save()
    return fy


@transaction.atomic
def reopen_fiscal_year(fy, user=None):
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    _require(user, fy.company, "close_period")
    if fy.status != FiscalYear.Status.PROVISIONALLY_CLOSED:
        raise LedgerError("Seul un exercice clôturé provisoirement peut être rouvert (un exercice verrouillé est définitif).")
    if _opening_entry_qs(fy).filter(status=Entry.Status.VALIDATED).exists():
        raise LedgerError("Les à-nouveaux sont déjà validés : réouverture impossible.")
    if _closing_entry_qs(fy).filter(status=Entry.Status.VALIDATED).exists():
        raise LedgerError("L'écriture de clôture est déjà validée : réouverture impossible.")
    for e in list(_opening_entry_qs(fy)) + list(_closing_entry_qs(fy)):
        e.delete()
    fy.status = FiscalYear.Status.OPEN
    fy.save()
    return fy


def _opening_lines(company, fy):
    base = EntryLine.objects.filter(
        company=company, entry__fiscal_year=fy, entry__status=Entry.Status.VALIDATED,
        account__account_class__in=BALANCE_SHEET_CLASSES)
    lines = []
    # open items of reconcilable accounts, carried one by one
    for l in base.filter(account__is_reconcilable=True, lettering__isnull=True).select_related(
            "account", "entry").order_by("account__code", "entry__entry_date"):
        lines.append({
            "account": l.account, "debit": l.debit, "credit": l.credit, "third_party": l.third_party,
            "due_date": l.due_date, "label": ("AN - " + (l.label or l.entry.description))[:255],
            "currency_code": l.currency_code, "exchange_rate": l.exchange_rate,
            "foreign_amount": l.foreign_amount})
    # other accounts: net balance per account
    agg = (base.filter(account__is_reconcilable=False).values("account")
           .annotate(d=Sum("debit"), c=Sum("credit")).order_by("account__code"))
    from .models import Account
    accounts = {a.pk: a for a in Account.objects.filter(pk__in=[r["account"] for r in agg])}
    for r in agg:
        net = (r["d"] or ZERO) - (r["c"] or ZERO)
        if net == 0:
            continue
        lines.append({"account": accounts[r["account"]], "debit": net if net > 0 else ZERO,
                      "credit": -net if net < 0 else ZERO, "label": "À-nouveaux"})
    # net result of the year: already inside the class-1 result account once the closing entry is validated;
    # before that (draft preview of the à-nouveaux) it is added as an explicit line.
    closed = _closing_entry_qs(fy).filter(status=Entry.Status.VALIDATED).exists()
    res = year_result(company, fy)
    if res != 0 and not closed:
        cfg = LedgerSettings.objects.filter(company=company).select_related(
            "result_profit_account", "result_loss_account").first()
        acc = None if cfg is None else (cfg.result_profit_account if res > 0 else cfg.result_loss_account)
        if acc is None:
            raise LedgerError("Choisissez les comptes de résultat (bénéfice / perte) dans les paramètres comptables.")
        lines.append({"account": acc, "debit": -res if res < 0 else ZERO, "credit": res if res > 0 else ZERO,
                      "label": "Résultat de l'exercice"})
    return lines


def _closing_lines(company, fy):
    from .models import Account
    agg = (EntryLine.objects.filter(company=company, entry__fiscal_year=fy, entry__status=Entry.Status.VALIDATED,
                                    account__account_class__in=(6, 7))
           .exclude(entry__source_module=Entry.Source.CLOSING)
           .values("account").annotate(d=Sum("debit"), c=Sum("credit")).order_by("account__code"))
    accounts = {a.pk: a for a in Account.objects.filter(pk__in=[r["account"] for r in agg])}
    lines = []
    for r in agg:
        net = (r["d"] or ZERO) - (r["c"] or ZERO)
        if net == 0:
            continue
        lines.append({"account": accounts[r["account"]], "debit": -net if net < 0 else ZERO,
                      "credit": net if net > 0 else ZERO, "label": "Clôture"})
    diff = sum((l["debit"] for l in lines), ZERO) - sum((l["credit"] for l in lines), ZERO)
    if diff != 0:  # > 0: more produits than charges = profit
        cfg = LedgerSettings.objects.filter(company=company).select_related(
            "result_profit_account", "result_loss_account").first()
        acc = None if cfg is None else (cfg.result_profit_account if diff > 0 else cfg.result_loss_account)
        if acc is None:
            raise LedgerError("Choisissez les comptes de résultat (bénéfice / perte) dans les paramètres comptables.")
        lines.append({"account": acc, "debit": -diff if diff < 0 else ZERO, "credit": diff if diff > 0 else ZERO,
                      "label": "Résultat de l'exercice"})
    return lines


@transaction.atomic
def generate_closing_entry(fy, user=None):
    """(Re)generate the closing entry of a provisionally closed year as a DRAFT. None if nothing to close."""
    fy = FiscalYear.objects.get(pk=fy.pk)
    _require(user, fy.company, "close_period")
    if fy.status != FiscalYear.Status.PROVISIONALLY_CLOSED:
        raise LedgerError("Clôturez d'abord provisoirement l'exercice.")
    journal = Journal.objects.filter(company=fy.company, journal_type=Journal.Type.OD).first()
    if journal is None:
        raise LedgerError("Aucun journal d'opérations diverses (OD).")
    existing = _closing_entry_qs(fy).first()
    if existing is not None:
        if existing.status == Entry.Status.VALIDATED:
            raise LedgerError("L'écriture de clôture est déjà validée.")
        existing.delete()
    lines = _closing_lines(fy.company, fy)
    if not lines:
        return None
    return create_entry(fy.company, journal, fy.end_date, f"Écriture de clôture de l'exercice {fy.end_date:%Y}", lines,
                        source_module=Entry.Source.CLOSING, source_ref=str(fy.pk), user=user)


@transaction.atomic
def generate_opening_entry(fy, user=None):
    """(Re)generate the à-nouveaux of the NEXT exercise as a DRAFT. Returns None if nothing to carry."""
    fy = FiscalYear.objects.get(pk=fy.pk)
    _require(user, fy.company, "close_period")
    if fy.status == FiscalYear.Status.LOCKED:
        raise LedgerError("Exercice verrouillé : les à-nouveaux sont définitifs.")
    nxt = next_fiscal_year(fy)
    if nxt is None:
        raise LedgerError("Créez d'abord l'exercice suivant.")
    if nxt.status != FiscalYear.Status.OPEN:
        raise LedgerError("L'exercice suivant n'est pas ouvert.")
    journal = Journal.objects.filter(company=fy.company, journal_type=Journal.Type.A_NOUVEAUX).first()
    if journal is None:
        raise LedgerError("Aucun journal de type à-nouveaux (AN).")
    existing = _opening_entry_qs(fy).first()
    if existing is not None:
        if existing.status == Entry.Status.VALIDATED:
            raise LedgerError("Les à-nouveaux sont déjà validés.")
        existing.delete()
    lines = _opening_lines(fy.company, fy)
    if not lines:
        return None
    debit = sum((l["debit"] for l in lines), ZERO)
    credit = sum((l["credit"] for l in lines), ZERO)
    if debit != credit:
        raise LedgerError(
            f"À-nouveaux déséquilibrés (débit {debit} ≠ crédit {credit}). Cause probable : un lettrage "
            f"couvre plusieurs exercices. Vérifiez les lettrages avant de clôturer.")
    return create_entry(fy.company, journal, nxt.start_date, f"À-nouveaux de l'exercice {fy.end_date:%Y}", lines,
                        source_module=Entry.Source.OPENING, source_ref=str(fy.pk), user=user)


@transaction.atomic
def lock_fiscal_year(fy, user=None):
    """Final step: validate the closing entry, then the à-nouveaux; the year becomes read-only forever."""
    fy = FiscalYear.objects.select_for_update().get(pk=fy.pk)
    _require(user, fy.company, "close_period")
    if fy.status != FiscalYear.Status.PROVISIONALLY_CLOSED:
        raise LedgerError("Clôturez d'abord provisoirement l'exercice.")
    if next_fiscal_year(fy) is None:
        raise LedgerError("Créez d'abord l'exercice suivant.")
    closing_entry = generate_closing_entry(fy, user=user)
    if closing_entry is not None:
        validate_entry(closing_entry, user=user)
    opening = generate_opening_entry(fy, user=user)   # regenerated AFTER the closing entry is validated
    if opening is not None:
        validate_entry(opening, user=user)
    fy.status = FiscalYear.Status.LOCKED
    fy.save()
    return fy
