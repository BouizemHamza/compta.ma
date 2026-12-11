"""Analytic accounting: axes, sections, ventilation keys, split calculation/validation, and analytic reports.

Rules (all tested):
  * Only class 6 and 7 accounts may carry analytic splits.
  * For every axis present on an entry line, the splits MUST sum to the line's amount (debit or credit) to the exact cent.
  * When splitting by percentage (or applying a VentilationKey), each split except the last is rounded half-up to the
    cent and the LAST split absorbs the rounding remainder so the sum equals the line amount exactly.
  * Validated entries' splits are immutable (enforced by Python in AnalyticSplit AND by PostgreSQL trigger 0010).
  * Analytic balance includes an explicit 'Non ventilé (classes 6/7)' row per axis so totals reconcile 100% with the
    general ledger for classes 6 and 7."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum

from . import reports as ledger_reports
from .errors import LedgerError
from .models import (Account, AnalyticAxis, AnalyticSection, AnalyticSplit, Entry, EntryLine, VentilationKey,
                     VentilationKeyLine, ZERO)

CENT = Decimal("0.01")
PCT_Q = Decimal("0.0001")
HUNDRED = Decimal("100")


def _q(v):
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _dec(val, label="valeur"):
    try:
        d = Decimal(str(val).replace(",", ".").strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise LedgerError(f"{label} invalide.")
    if not d.is_finite():
        raise LedgerError(f"{label} invalide.")
    return d


# ------------------------------------------------------------------ master data: axes, sections, keys
@transaction.atomic
def save_axis(company, *, axis=None, code=None, label=None, is_active=None):
    code_s = (code if code is not None else (axis.code if axis else "")).strip().upper()
    label_s = (label if label is not None else (axis.label if axis else "")).strip()
    if not code_s or len(code_s) > 20:
        raise LedgerError("Code d'axe obligatoire (20 caractères max).")
    if not label_s:
        raise LedgerError("Intitulé d'axe obligatoire.")
    qs = AnalyticAxis.objects.filter(company=company, code=code_s)
    if axis:
        qs = qs.exclude(pk=axis.pk)
    if qs.exists():
        raise LedgerError(f"L'axe analytique « {code_s} » existe déjà.")
    if axis is None:
        return AnalyticAxis.objects.create(company=company, code=code_s, label=label_s,
                                           is_active=True if is_active is None else bool(is_active))
    axis.code, axis.label = code_s, label_s
    if is_active is not None:
        axis.is_active = bool(is_active)
    axis.save()
    return axis


@transaction.atomic
def delete_axis(axis):
    if axis.sections.exists():
        raise LedgerError("Cet axe contient des sections analytiques : supprimez-les ou désactivez l'axe.")
    axis.delete()


@transaction.atomic
def save_section(company, *, section=None, axis=None, code=None, label=None, is_active=None):
    ax = axis or (section.axis if section else None)
    if ax is None or ax.company_id != company.id:
        raise LedgerError("Axe analytique introuvable.")
    code_s = (code if code is not None else (section.code if section else "")).strip().upper()
    label_s = (label if label is not None else (section.label if section else "")).strip()
    if not code_s or len(code_s) > 20:
        raise LedgerError("Code de section obligatoire (20 caractères max).")
    if not label_s:
        raise LedgerError("Intitulé de section obligatoire.")
    qs = AnalyticSection.objects.filter(company=company, axis=ax, code=code_s)
    if section:
        qs = qs.exclude(pk=section.pk)
    if qs.exists():
        raise LedgerError(f"La section « {code_s} » existe déjà dans l'axe {ax.code}.")
    if section is None:
        return AnalyticSection.objects.create(company=company, axis=ax, code=code_s, label=label_s,
                                              is_active=True if is_active is None else bool(is_active))
    if section.axis_id != ax.id and section.splits.exists():
        raise LedgerError("Section déjà utilisée : impossible de changer son axe.")
    section.axis, section.code, section.label = ax, code_s, label_s
    if is_active is not None:
        section.is_active = bool(is_active)
    section.save()
    return section


@transaction.atomic
def delete_section(section):
    if section.splits.exists() or VentilationKeyLine.objects.filter(section=section).exists():
        raise LedgerError("Section déjà utilisée : désactivez-la au lieu de la supprimer.")
    section.delete()


@transaction.atomic
def save_ventilation_key(company, *, key=None, axis=None, code=None, label=None, lines=None, is_active=None):
    """lines: [{'section': AnalyticSection|uuid, 'percentage': Decimal|str}, ...] summing to 100%."""
    ax = axis or (key.axis if key else None)
    if ax is None or ax.company_id != company.id:
        raise LedgerError("Axe analytique introuvable.")
    code_s = (code if code is not None else (key.code if key else "")).strip().upper()
    label_s = (label if label is not None else (key.label if key else "")).strip()
    if not code_s or len(code_s) > 20:
        raise LedgerError("Code de clé obligatoire (20 caractères max).")
    if not label_s:
        raise LedgerError("Intitulé de clé obligatoire.")
    qs = VentilationKey.objects.filter(company=company, code=code_s)
    if key:
        qs = qs.exclude(pk=key.pk)
    if qs.exists():
        raise LedgerError(f"La clé de ventilation « {code_s} » existe déjà.")

    parsed = None
    if lines is not None:
        if not isinstance(lines, list) or not lines:
            raise LedgerError("Une clé de ventilation comporte au moins une ligne.")
        seen = set()
        parsed = []
        total_pct = Decimal("0")
        for i, ln in enumerate(lines, 1):
            sec = ln.get("section")
            if not isinstance(sec, AnalyticSection):
                sec = AnalyticSection.objects.filter(company=company, pk=sec).first()
            if sec is None or sec.company_id != company.id:
                raise LedgerError(f"Ligne {i} : section analytique introuvable.")
            if sec.axis_id != ax.id:
                raise LedgerError(f"Ligne {i} : la section {sec.code} n'appartient pas à l'axe {ax.code}.")
            if sec.pk in seen:
                raise LedgerError(f"Section en double dans la clé : {sec.code}.")
            seen.add(sec.pk)
            pct = _dec(ln.get("percentage"), f"Ligne {i} pourcentage")
            if pct <= 0 or pct > HUNDRED:
                raise LedgerError(f"Ligne {i} : le pourcentage doit être compris entre 0 et 100.")
            pct = pct.quantize(PCT_Q, rounding=ROUND_HALF_UP)
            total_pct += pct
            parsed.append((sec, pct))
        if total_pct != HUNDRED:
            raise LedgerError(f"La somme des pourcentages doit être égale à 100% (actuellement {total_pct:f}%).")
    elif key is None:
        raise LedgerError("Les lignes de répartition sont obligatoires.")

    if key is None:
        key = VentilationKey.objects.create(company=company, axis=ax, code=code_s, label=label_s,
                                            is_active=True if is_active is None else bool(is_active))
    else:
        key.axis, key.code, key.label = ax, code_s, label_s
        if is_active is not None:
            key.is_active = bool(is_active)
        key.save()
    if parsed is not None:
        key.lines.all().delete()
        for sec, pct in parsed:
            VentilationKeyLine.objects.create(key=key, section=sec, percentage=pct)
    return key


@transaction.atomic
def delete_ventilation_key(key):
    key.delete()


# ------------------------------------------------------------------ split resolution & validation
def resolve_splits(company, account, line_amount, specs):
    """Resolve raw split specs into [(AnalyticSection, Decimal amount, Decimal percentage)].
    Each spec is {'section': AnalyticSection|uuid, 'amount': ...} OR {'section': ..., 'percentage': ...}.
    Supports multiple axes on the same line: within EACH axis, splits must sum to `line_amount` to the cent.
    Percentage mode rounds each split except the last half-up and lets the LAST split absorb the remainder."""
    if not specs:
        return []
    if account.account_class not in (6, 7):
        raise LedgerError(f"Compte {account.code} : la ventilation analytique s'applique uniquement aux classes 6 et 7.")
    line_amount = _q(line_amount)
    if line_amount <= 0:
        raise LedgerError("Montant de ligne nul : ventilation analytique impossible.")

    by_axis = defaultdict(list)
    seen_sections = set()
    for i, sp in enumerate(specs, 1):
        if not isinstance(sp, dict):
            raise LedgerError(f"Ventilation ligne {i} invalide.")
        sec = sp.get("section")
        if not isinstance(sec, AnalyticSection):
            sec = AnalyticSection.objects.filter(company=company, pk=sec).select_related("axis").first()
        if sec is None or sec.company_id != company.id:
            raise LedgerError(f"Ventilation {i} : section analytique introuvable.")
        if not sec.is_active:
            raise LedgerError(f"Section analytique inactive : {sec.code}.")
        if sec.pk in seen_sections:
            raise LedgerError(f"Section analytique en double sur la même ligne : {sec.code}.")
        seen_sections.add(sec.pk)
        by_axis[sec.axis_id].append((sec, sp))

    resolved = []
    for axis_items in by_axis.values():
        has_amt = [sp.get("amount") not in (None, "") for _, sp in axis_items]
        has_pct = [sp.get("percentage") not in (None, "") for _, sp in axis_items]
        if all(has_amt):
            total = ZERO
            items = []
            for sec, sp in axis_items:
                amt = _q(_dec(sp["amount"], f"Montant section {sec.code}"))
                if amt <= 0:
                    raise LedgerError(f"Section {sec.code} : le montant doit être strictement positif.")
                total += amt
                pct = (amt * HUNDRED / line_amount).quantize(PCT_Q, rounding=ROUND_HALF_UP)
                items.append((sec, amt, pct))
            if total != line_amount:
                raise LedgerError(
                    f"Somme analytique ({total:.2f}) ≠ montant de la ligne ({line_amount:.2f}) sur l'axe {axis_items[0][0].axis.code}.")
            resolved.extend(items)
        elif all(has_pct):
            pcts = []
            for sec, sp in axis_items:
                pct = _dec(sp["percentage"], f"Pourcentage section {sec.code}").quantize(PCT_Q, rounding=ROUND_HALF_UP)
                if pct <= 0 or pct > HUNDRED:
                    raise LedgerError(f"Section {sec.code} : pourcentage invalide ({pct}).")
                pcts.append((sec, pct))
            total_pct = sum((p for _, p in pcts), Decimal("0"))
            if total_pct != HUNDRED:
                raise LedgerError(
                    f"La somme des pourcentages doit être égale à 100% sur l'axe {axis_items[0][0].axis.code} ({total_pct:f}%).")
            running = ZERO
            for idx, (sec, pct) in enumerate(pcts):
                if idx == len(pcts) - 1:
                    amt = line_amount - running
                else:
                    amt = _q(line_amount * pct / HUNDRED)
                    running += amt
                if amt <= 0:
                    raise LedgerError(f"Section {sec.code} : montant ventilé nul ou négatif après arrondi.")
                resolved.append((sec, amt, pct))
        else:
            raise LedgerError("Sur un même axe, renseignez soit les montants, soit les pourcentages pour toutes les sections.")
    return resolved


def validate_entry_splits(entry):
    """Called during validate_entry(): verifies every analytic split on the entry reconciles to the cent per axis."""
    lines = list(entry.lines.select_related("account").prefetch_related("analytic_splits__section__axis"))
    for l in lines:
        splits = list(l.analytic_splits.all())
        if not splits:
            continue
        if l.account.account_class not in (6, 7):
            raise LedgerError(f"Compte {l.account.code} : ventilation analytique interdite hors classes 6 et 7.")
        line_amt = l.debit or l.credit
        by_axis = defaultdict(lambda: ZERO)
        for sp in splits:
            if sp.company_id != entry.company_id or sp.section.company_id != entry.company_id:
                raise LedgerError("Ventilation analytique d'une autre société.")
            by_axis[sp.section.axis_id] += sp.amount
        for axis_id, total in by_axis.items():
            if total != line_amt:
                raise LedgerError(f"Ventilation analytique déséquilibrée sur le compte {l.account.code} ({total:.2f} ≠ {line_amt:.2f}).")


# ------------------------------------------------------------------ analytic reports (Step 3 format)
BAL_COLS = [
    ledger_reports._col("axis", "Axe"),
    ledger_reports._col("code", "Section"),
    ledger_reports._col("label", "Intitulé"),
    ledger_reports._col("debit", "Débit", "money"),
    ledger_reports._col("credit", "Crédit", "money"),
    ledger_reports._col("solde_d", "Solde débiteur", "money"),
    ledger_reports._col("solde_c", "Solde créditeur", "money"),
]

GL_COLS = [
    {**ledger_reports._col("group", "Section"), "export_only": True},
    ledger_reports._col("date", "Date", "date"),
    ledger_reports._col("journal", "Jnl"),
    ledger_reports._col("number", "N°"),
    ledger_reports._col("piece", "Pièce"),
    ledger_reports._col("account", "Compte"),
    ledger_reports._col("label", "Libellé"),
    ledger_reports._col("debit", "Débit", "money"),
    ledger_reports._col("credit", "Crédit", "money"),
    ledger_reports._col("solde", "Solde", "money"),
    ledger_reports._col("sens", "Sens"),
]


def _gl_class67_totals(company, fy, df, dt, *, include_drafts=False, include_closing=False):
    agg = (ledger_reports._lines(company, fy, include_drafts=include_drafts, include_closing=include_closing)
           .filter(account__account_class__in=(6, 7), entry__entry_date__gte=df, entry__entry_date__lte=dt)
           .aggregate(d=Sum("debit"), c=Sum("credit")))
    return (agg["d"] or ZERO), (agg["c"] or ZERO)


def analytic_balance(company, fy, *, axis_id=None, date_from=None, date_to=None,
                     include_drafts=False, include_closing=False):
    """Balance analytique par section/axe. For each axis, includes a 'Non ventilé (classes 6/7)' line so that
    total debit and total credit of the axis equal the general ledger classes 6/7 totals exactly."""
    df, dt = ledger_reports._period(fy, date_from, date_to)
    axes_qs = AnalyticAxis.objects.filter(company=company).order_by("code")
    if axis_id:
        axes_qs = axes_qs.filter(pk=axis_id)
    axes = list(axes_qs)
    gl_d, gl_c = _gl_class67_totals(company, fy, df, dt, include_drafts=include_drafts, include_closing=include_closing)

    splits_qs = AnalyticSplit.objects.filter(
        company=company, entry_line__entry__fiscal_year=fy,
        entry_line__entry__entry_date__gte=df, entry_line__entry__entry_date__lte=dt,
        entry_line__account__account_class__in=(6, 7),
    ).select_related("section", "section__axis", "entry_line")
    if not include_drafts:
        splits_qs = splits_qs.filter(entry_line__entry__status=Entry.Status.VALIDATED)
    if not include_closing:
        splits_qs = splits_qs.exclude(entry_line__entry__source_module=Entry.Source.CLOSING)
    if axis_id:
        splits_qs = splits_qs.filter(section__axis_id=axis_id)

    per_sec = defaultdict(lambda: [ZERO, ZERO])
    for sp in splits_qs:
        if sp.entry_line.debit > 0:
            per_sec[sp.section_id][0] += sp.amount
        else:
            per_sec[sp.section_id][1] += sp.amount

    rows = []
    tot_d = tot_c = tot_sd = tot_sc = ZERO
    for ax in axes:
        ax_d = ax_c = ZERO
        for sec in ax.sections.order_by("code"):
            d, c = per_sec.get(sec.id, [ZERO, ZERO])
            if d == 0 and c == 0:
                continue
            sd, sc = max(d - c, ZERO), max(c - d, ZERO)
            rows.append({"axis": ax.code, "code": sec.code, "label": sec.label, "section_id": str(sec.id),
                         "debit": d, "credit": c, "solde_d": sd, "solde_c": sc})
            ax_d += d
            ax_c += c
        un_d, un_c = gl_d - ax_d, gl_c - ax_c
        if un_d != 0 or un_c != 0:
            sd, sc = max(un_d - un_c, ZERO), max(un_c - un_d, ZERO)
            rows.append({"axis": ax.code, "code": "(NON VENTILÉ)", "label": "Non ventilé (classes 6/7)",
                         "debit": un_d, "credit": un_c, "solde_d": sd, "solde_c": sc, "_kind": "opening"})
        # When displaying a single axis, report totals reconcile directly with GL class 6/7.
        if len(axes) == 1:
            tot_d, tot_c = gl_d, gl_c
            tot_sd = sum((r["solde_d"] for r in rows), ZERO)
            tot_sc = sum((r["solde_c"] for r in rows), ZERO)

    totals = ({"debit": tot_d, "credit": tot_c, "solde_d": tot_sd, "solde_c": tot_sc} if len(axes) == 1 else None)
    title = f"Balance analytique — {axes[0].label}" if len(axes) == 1 else "Balance analytique"
    return {"title": title, "subtitle": ledger_reports._subtitle(fy, df, dt), "columns": BAL_COLS, "rows": rows,
            "totals": totals, "meta": {"gl_class67_debit": gl_d, "gl_class67_credit": gl_c}}


def analytic_grand_livre(company, fy, *, axis_id=None, section_id=None, date_from=None, date_to=None,
                         include_drafts=False, include_closing=False):
    """Grand livre analytique par section/axe, with drill-down entry_id and running balance."""
    df, dt = ledger_reports._period(fy, date_from, date_to)
    qs = AnalyticSplit.objects.filter(
        company=company, entry_line__entry__fiscal_year=fy,
        entry_line__entry__entry_date__gte=df, entry_line__entry__entry_date__lte=dt,
    ).select_related("section", "section__axis", "entry_line__account", "entry_line__entry__journal")
    if not include_drafts:
        qs = qs.filter(entry_line__entry__status=Entry.Status.VALIDATED)
    if not include_closing:
        qs = qs.exclude(entry_line__entry__source_module=Entry.Source.CLOSING)
    if axis_id:
        qs = qs.filter(section__axis_id=axis_id)
    if section_id:
        qs = qs.filter(section_id=section_id)
    qs = qs.order_by("section__axis__code", "section__code", "entry_line__entry__entry_date",
                     "entry_line__entry__number", "entry_line__position", "id")

    groups = defaultdict(list)
    for sp in qs:
        groups[sp.section].append(sp)

    rows = []
    tot_d = tot_c = ZERO
    for sec, splits in groups.items():
        grp = f"{sec.axis.code} / {sec.code} — {sec.label}"
        rows.append({"_kind": "group", "group": grp, "label": grp})
        bal = ZERO
        sd = sc = ZERO
        for sp in splits:
            el = sp.entry_line
            e = el.entry
            d = sp.amount if el.debit > 0 else ZERO
            c = sp.amount if el.credit > 0 else ZERO
            bal += d - c
            sd += d
            sc += c
            s_amt, s_sens = ledger_reports._side(bal)
            rows.append({"group": grp, "date": e.entry_date, "journal": e.journal.code,
                         "number": str(e.number) if e.number is not None else "Brouillon",
                         "piece": e.document_ref, "account": el.account.code, "label": el.label or e.description,
                         "debit": d, "credit": c, "solde": s_amt, "sens": s_sens, "entry_id": str(e.id)})
        s_amt, s_sens = ledger_reports._side(bal)
        rows.append({"_kind": "total", "group": grp, "label": f"Total {sec.code}",
                     "debit": sd, "credit": sc, "solde": s_amt, "sens": s_sens})
        tot_d += sd
        tot_c += sc
    return {"title": "Grand livre analytique", "subtitle": ledger_reports._subtitle(fy, df, dt), "columns": GL_COLS,
            "rows": rows, "totals": {"debit": tot_d, "credit": tot_c}, "meta": {}}
