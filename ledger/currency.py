"""Multi-currency accounting: currencies, dated exchange rates, CSV import, conversion/rounding rules,
year-end revaluation (écarts de conversion), and foreign-currency balances by tiers.

ROUNDING RULE (documented once, tested):
  * Exchange rate precision: Decimal up to 6 decimal places (NUMERIC(12,6)), strictly positive. Never float.
  * Per-line MAD conversion: mad = (foreign_amount * exchange_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP).
  * MAD stays the accounting truth: every EntryLine stores MAD debit/credit, while currency_code, exchange_rate and
    foreign_amount are informational/derived.
  * Rounding imbalance on a foreign-currency entry: when every line of an entry shares the same non-MAD currency AND
    sum(foreign_debit) == sum(foreign_credit) (balanced in foreign currency), per-line cent rounding may produce a
    small MAD gap (up to 0.01 * number_of_lines, max 0.05 MAD). When `absorb_fx_rounding=True` (default in create_entry
    for foreign entries when rounding accounts are configured), the service appends an explicit rounding line on the
    configured gain/loss account (LedgerSettings.lettering_gain_account / lettering_loss_account) so the entry is
    ALWAYS balanced in MAD.

YEAR-END REVALUATION (écarts de conversion):
  * Open (unlettered, validated, non-closing) receivables/payables in a foreign currency with entry_date <= fy.end_date
    are revalued at the closing rate (latest rate on or before fy.end_date, or explicit rate map).
  * Receivable (debit line): revalued > historical => latent gain (Dr tiers, Cr fx_conversion_liability_account);
                             revalued < historical => latent loss (Dr fx_conversion_asset_account, Cr tiers).
  * Payable (credit line):   revalued > historical => latent loss (Dr fx_conversion_asset_account, Cr tiers);
                             revalued < historical => latent gain (Dr tiers, Cr fx_conversion_liability_account).
  * Accounts come from LedgerSettings (OPEN QUESTION Q26 — never hard-coded). Posted as ONE DRAFT entry via
    create_entry(source_module=Entry.Source.REEVAL, source_ref=f'REEVAL:{fy.id}') — idempotent, never auto-validated."""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction

from core.context import current_user
from core.models import permissions_for

from . import master, reports as ledger_reports
from .errors import LedgerError
from .models import (Account, Currency, Entry, EntryLine, ExchangeRate, FiscalYear, Journal, LedgerSettings, ZERO)

CENT = Decimal("0.01")
RATE_Q = Decimal("0.000001")
CCY_RE = re.compile(r"^[A-Z]{3}$")


def convert_to_mad(foreign_amount, exchange_rate):
    """Exact Decimal conversion: 1 unit of foreign currency = `exchange_rate` MAD, rounded half-up to the cent."""
    fa = Decimal(str(foreign_amount))
    r = Decimal(str(exchange_rate))
    if not fa.is_finite() or not r.is_finite() or fa <= 0 or r <= 0:
        raise LedgerError("Montant devise et taux de change doivent être strictement positifs.")
    return (fa * r).quantize(CENT, rounding=ROUND_HALF_UP)


def parse_rate(val):
    try:
        r = Decimal(str(val).replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise LedgerError("Taux de change invalide.")
    if not r.is_finite() or r <= 0:
        raise LedgerError("Le taux de change doit être strictement positif.")
    if r != r.quantize(RATE_Q):
        raise LedgerError("Le taux de change comporte au plus 6 décimales.")
    return r.quantize(RATE_Q)


def parse_amount(val, label="montant devise"):
    try:
        d = Decimal(str(val).replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise LedgerError(f"{label} invalide.")
    if not d.is_finite() or d <= 0:
        raise LedgerError(f"Le {label} doit être strictement positif.")
    if d != d.quantize(CENT):
        raise LedgerError(f"Le {label} comporte au plus 2 décimales.")
    return d.quantize(CENT)


def rate_for(company, currency_code, on_date):
    """Latest ExchangeRate for `(company, currency_code)` on or before `on_date` (None if none)."""
    code = (currency_code or "").strip().upper()
    if code == company.base_currency:
        return Decimal("1.000000")
    r = (ExchangeRate.objects.filter(company=company, currency__code=code, rate_date__lte=on_date)
         .order_by("-rate_date").first())
    return r.rate if r else None


# ------------------------------------------------------------------ currencies & rates CRUD
@transaction.atomic
def save_currency(company, *, currency=None, code=None, label=None, is_active=None):
    code_s = (code if code is not None else (currency.code if currency else "")).strip().upper()
    label_s = (label if label is not None else (currency.label if currency else "")).strip()
    if not CCY_RE.match(code_s):
        raise LedgerError("Le code devise doit comporter 3 lettres majuscules (ex. EUR, USD).")
    if code_s == company.base_currency:
        raise LedgerError(f"{company.base_currency} est la devise de référence de la société (toujours active, taux = 1).")
    if not label_s:
        raise LedgerError("Intitulé de devise obligatoire.")
    qs = Currency.objects.filter(company=company, code=code_s)
    if currency:
        qs = qs.exclude(pk=currency.pk)
    if qs.exists():
        raise LedgerError(f"La devise {code_s} existe déjà.")
    if currency is None:
        return Currency.objects.create(company=company, code=code_s, label=label_s,
                                       is_active=True if is_active is None else bool(is_active))
    if currency.code != code_s and (currency.rates.exists() or EntryLine.objects.filter(company=company, currency_code=currency.code).exists()):
        raise LedgerError("Devise déjà utilisée : son code n'est plus modifiable.")
    currency.code, currency.label = code_s, label_s
    if is_active is not None:
        currency.is_active = bool(is_active)
    currency.save()
    return currency


@transaction.atomic
def delete_currency(currency):
    if currency.rates.exists() or EntryLine.objects.filter(company=currency.company, currency_code=currency.code).exists():
        raise LedgerError("Devise déjà utilisée : désactivez-la au lieu de la supprimer.")
    currency.delete()


@transaction.atomic
def save_rate(company, *, currency, rate_date, rate, source=""):
    if not isinstance(currency, Currency):
        currency = Currency.objects.filter(company=company, code=str(currency).strip().upper()).first()
    if currency is None or currency.company_id != company.id:
        raise LedgerError("Devise introuvable.")
    if not isinstance(rate_date, date):
        try:
            rate_date = date.fromisoformat(str(rate_date))
        except (TypeError, ValueError):
            raise LedgerError("Date de taux invalide (AAAA-MM-JJ).")
    r = parse_rate(rate)
    obj, _ = ExchangeRate.objects.update_or_create(
        company=company, currency=currency, rate_date=rate_date,
        defaults={"rate": r, "source": str(source or "")[:100]})
    return obj


@transaction.atomic
def delete_rate(rate_obj):
    rate_obj.delete()


def _parse_date_flex(s):
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            from datetime import datetime
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


@transaction.atomic
def import_rates(company, filename, data, *, commit=False):
    """Preview / all-or-nothing idempotent import of dated exchange rates from CSV or XLSX.
    Columns: currency (or devise/code), date, rate (or taux), source (optional)."""
    raw_rows = master.read_table(filename, data)
    currencies = {c.code: c for c in Currency.objects.filter(company=company)}
    existing = {(r.currency.code, r.rate_date): r for r in ExchangeRate.objects.filter(company=company).select_related("currency")}
    plan = []
    seen = set()
    for idx, row in enumerate(raw_rows, 2):
        code = (row.get("currency") or row.get("devise") or row.get("code") or "").strip().upper()
        d_raw = row.get("date") or row.get("rate_date") or ""
        r_raw = row.get("rate") or row.get("taux") or ""
        src = (row.get("source") or "Import CSV").strip()[:100]
        if not code and not d_raw and not r_raw:
            continue
        if code not in currencies:
            plan.append({"line": idx, "action": "error", "code": code, "message": f"Devise inconnue « {code} » (créez-la d'abord)."})
            continue
        d = _parse_date_flex(d_raw)
        if d is None:
            plan.append({"line": idx, "action": "error", "code": code, "message": f"Date invalide : {d_raw!r} (AAAA-MM-JJ ou JJ/MM/AAAA)."})
            continue
        try:
            r = parse_rate(r_raw)
        except LedgerError as e:
            plan.append({"line": idx, "action": "error", "code": code, "message": str(e)})
            continue
        if (code, d) in seen:
            plan.append({"line": idx, "action": "error", "code": code, "message": f"Doublon dans le fichier ({code} le {d:%d/%m/%Y})."})
            continue
        seen.add((code, d))
        ex = existing.get((code, d))
        if ex is None:
            plan.append({"line": idx, "action": "create", "code": code, "date": d.isoformat(), "rate": f"{r:.6f}", "source": src,
                         "message": f"{code} {d:%d/%m/%Y} = {r:.6f}", "_obj": (currencies[code], d, r, src)})
        elif ex.rate == r and ex.source == src:
            plan.append({"line": idx, "action": "unchanged", "code": code, "date": d.isoformat(), "rate": f"{r:.6f}", "source": src,
                         "message": "Déjà présent"})
        else:
            plan.append({"line": idx, "action": "update", "code": code, "date": d.isoformat(), "rate": f"{r:.6f}", "source": src,
                         "message": f"{ex.rate:.6f} → {r:.6f}", "_obj": (currencies[code], d, r, src)})
    counts = master.summarize(plan)
    if commit:
        if counts["error"]:
            raise LedgerError(f"Import annulé : {counts['error']} erreur(s) dans le fichier.")
        for p in plan:
            if p["action"] in ("create", "update"):
                ccy, d, r, src = p["_obj"]
                ExchangeRate.objects.update_or_create(company=company, currency=ccy, rate_date=d, defaults={"rate": r, "source": src})
    clean_rows = [{k: v for k, v in p.items() if k != "_obj"} for p in plan[:500]]
    return {"summary": counts, "rows": clean_rows, "truncated": len(plan) > 500}


# ------------------------------------------------------------------ line validation & rounding line
def normalize_entry_currencies(company, lines, *, absorb_rounding=True):
    """Validate foreign-currency fields on lines and compute/verify MAD amounts.
    If all lines share one non-MAD currency, foreign debits == foreign credits, and per-line cent rounding causes
    a small MAD gap (<= max(0.05, 0.01 * len(lines))), appends an explicit rounding line using LedgerSettings'
    lettering_gain_account / lettering_loss_account so the entry is ALWAYS balanced in MAD."""
    base = company.base_currency
    active_ccys = set(Currency.objects.filter(company=company, is_active=True).values_list("code", flat=True))
    out = []
    foreign_sides = defaultdict(lambda: [ZERO, ZERO])  # ccy -> [foreign_debit, foreign_credit]
    non_base_count = 0

    for i, ln in enumerate(lines, 1):
        ln = dict(ln)
        ccy = (ln.get("currency_code") or base).strip().upper()
        if ccy == base:
            ln["currency_code"] = base
            ln["exchange_rate"] = Decimal("1.000000")
            ln["foreign_amount"] = None
            out.append(ln)
            continue
        if not CCY_RE.match(ccy) or ccy not in active_ccys:
            raise LedgerError(f"Ligne {i} : devise inconnue ou inactive « {ccy} ».")
        if ln.get("exchange_rate") in (None, ""):
            raise LedgerError(f"Ligne {i} : taux de change obligatoire pour la devise {ccy}.")
        rate = parse_rate(ln["exchange_rate"])
        if ln.get("foreign_amount") in (None, ""):
            raise LedgerError(f"Ligne {i} : montant en {ccy} obligatoire.")
        famt = parse_amount(ln["foreign_amount"], f"Ligne {i} montant devise")
        expected_mad = convert_to_mad(famt, rate)
        d = Decimal(str(ln.get("debit", 0) or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
        c = Decimal(str(ln.get("credit", 0) or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
        if d > 0 and c > 0:
            raise LedgerError(f"Ligne {i} : renseigner un montant au débit OU au crédit.")
        if d > 0:
            if d != expected_mad:
                raise LedgerError(f"Ligne {i} : montant MAD ({d:.2f}) ≠ {famt:.2f} {ccy} × {rate} ({expected_mad:.2f} MAD).")
            foreign_sides[ccy][0] += famt
        elif c > 0:
            if c != expected_mad:
                raise LedgerError(f"Ligne {i} : montant MAD ({c:.2f}) ≠ {famt:.2f} {ccy} × {rate} ({expected_mad:.2f} MAD).")
            foreign_sides[ccy][1] += famt
        else:
            raise LedgerError(f"Ligne {i} : renseigner un montant au débit OU au crédit.")
        ln["currency_code"] = ccy
        ln["exchange_rate"] = rate
        ln["foreign_amount"] = famt
        non_base_count += 1
        out.append(ln)

    if absorb_rounding and non_base_count == len(out) and len(foreign_sides) == 1:
        ccy, (fd, fc) = next(iter(foreign_sides.items()))
        if fd == fc and fd > 0:
            mad_d = sum((Decimal(str(l.get("debit", 0) or 0)).quantize(CENT) for l in out), ZERO)
            mad_c = sum((Decimal(str(l.get("credit", 0) or 0)).quantize(CENT) for l in out), ZERO)
            gap = mad_d - mad_c
            max_gap = max(Decimal("0.05"), Decimal("0.01") * len(out))
            if gap != 0 and abs(gap) <= max_gap:
                cfg = LedgerSettings.objects.filter(company=company).select_related(
                    "lettering_gain_account", "lettering_loss_account").first()
                target = (cfg.lettering_gain_account if gap > 0 else cfg.lettering_loss_account) if cfg else None
                if target is None:
                    raise LedgerError(
                        f"Écart d'arrondi de conversion de {abs(gap):.2f} MAD ({ccy}) : configurez les comptes d'écart "
                        "(gain / perte) dans les paramètres comptables pour l'absorber automatiquement.")
                rounding_line = {"account": target, "label": f"Arrondi de conversion {ccy}",
                                 "currency_code": base, "exchange_rate": Decimal("1.000000"), "foreign_amount": None}
                if gap > 0:
                    rounding_line["credit"], rounding_line["debit"] = gap, ZERO
                else:
                    rounding_line["debit"], rounding_line["credit"] = -gap, ZERO
                out.append(rounding_line)
    return out


# ------------------------------------------------------------------ year-end revaluation (écarts de conversion)
def _open_fx_lines(company, as_of, *, currency="", include_drafts=False):
    qs = EntryLine.objects.filter(
        company=company, lettering__isnull=True, entry__entry_date__lte=as_of,
        foreign_amount__isnull=False, foreign_amount__gt=0,
    ).exclude(currency_code=company.base_currency).exclude(entry__source_module=Entry.Source.CLOSING)
    qs = qs.filter(account__is_reconcilable=True, account__account_class__in=(3, 4))
    if not include_drafts:
        qs = qs.filter(entry__status=Entry.Status.VALIDATED)
    if currency:
        qs = qs.filter(currency_code=currency.strip().upper())
    return qs.select_related("account", "third_party", "entry").order_by("account__code", "entry__entry_date", "id")


def preview_revaluation(company, fy, *, closing_rates=None):
    """Compute latent conversion differences (écarts de conversion) at fy.end_date for open foreign-currency
    receivables and payables. Returns dict with lines, totals (latent_loss, latent_gain), and rates used."""
    rates_override = {k.strip().upper(): parse_rate(v) for k, v in (closing_rates or {}).items() if v not in (None, "")}
    open_lines = list(_open_fx_lines(company, fy.end_date))
    items = []
    used_rates = {}
    total_loss = total_gain = ZERO

    for l in open_lines:
        ccy = l.currency_code
        rate = rates_override.get(ccy)
        if rate is None:
            rate = rate_for(company, ccy, fy.end_date)
        if rate is None:
            raise LedgerError(f"Aucun taux de change trouvé pour {ccy} au {fy.end_date:%d/%m/%Y}.")
        used_rates[ccy] = rate
        is_receivable = l.debit > 0
        hist = l.debit if is_receivable else l.credit
        reval = convert_to_mad(l.foreign_amount, rate)
        diff = reval - hist
        # Receivable (asset): reval > hist => latent GAIN; reval < hist => latent LOSS
        # Payable (liability): reval > hist => latent LOSS; reval < hist => latent GAIN
        if is_receivable:
            gain = max(diff, ZERO)
            loss = max(-diff, ZERO)
        else:
            loss = max(diff, ZERO)
            gain = max(-diff, ZERO)
        total_loss += loss
        total_gain += gain
        items.append({
            "line_id": str(l.id), "entry_id": str(l.entry_id), "entry_date": l.entry.entry_date,
            "document_ref": l.entry.document_ref, "account": l.account, "third_party": l.third_party,
            "side": "D" if is_receivable else "C", "currency": ccy, "foreign_amount": l.foreign_amount,
            "historical_rate": l.exchange_rate, "closing_rate": rate,
            "historical_mad": hist, "revalued_mad": reval, "latent_loss": loss, "latent_gain": gain,
        })
    existing = Entry.objects.filter(company=company, source_module=Entry.Source.REEVAL,
                                    source_ref=f"REEVAL:{fy.id}").first()
    return {"items": items, "rates": used_rates, "total_loss": total_loss, "total_gain": total_gain,
            "existing_entry": existing}


@transaction.atomic
def post_revaluation(company, fy, *, closing_rates=None, user=None):
    """Post ONE DRAFT revaluation entry (journal OD, source REEVAL, idempotent per fiscal year). Never auto-validates."""
    from .services import create_entry

    user = user or current_user()
    if user is not None and "write" not in permissions_for(user, company):
        raise LedgerError("Droit d'écriture manquant.")
    if fy.status != FiscalYear.Status.OPEN:
        raise LedgerError("L'exercice n'est pas ouvert : impossible de générer la réévaluation.")
    existing = Entry.objects.filter(company=company, source_module=Entry.Source.REEVAL,
                                    source_ref=f"REEVAL:{fy.id}").first()
    if existing:
        return existing
    prev = preview_revaluation(company, fy, closing_rates=closing_rates)
    if prev["total_loss"] == 0 and prev["total_gain"] == 0:
        raise LedgerError("Aucun écart de conversion à comptabiliser pour cet exercice.")
    cfg = LedgerSettings.objects.filter(company=company).select_related(
        "fx_conversion_asset_account", "fx_conversion_liability_account").first()
    asset_acc = cfg.fx_conversion_asset_account if cfg else None
    liab_acc = cfg.fx_conversion_liability_account if cfg else None
    if prev["total_loss"] > 0 and asset_acc is None:
        raise LedgerError("Configurez le compte d'écart de conversion — Actif dans les paramètres comptables.")
    if prev["total_gain"] > 0 and liab_acc is None:
        raise LedgerError("Configurez le compte d'écart de conversion — Passif dans les paramètres comptables.")
    od = Journal.objects.filter(company=company, journal_type=Journal.Type.OD).first()
    if od is None:
        raise LedgerError("Aucun journal d'opérations diverses (OD).")

    lines = []
    for it in prev["items"]:
        lbl = f"Écart de conversion {it['currency']} ({it['document_ref'] or it['account'].code})"
        if it["latent_loss"] > 0:
            lines.append({"account": asset_acc, "debit": it["latent_loss"], "label": lbl})
            lines.append({"account": it["account"], "third_party": it["third_party"],
                          "credit": it["latent_loss"], "label": lbl})
        elif it["latent_gain"] > 0:
            lines.append({"account": it["account"], "third_party": it["third_party"],
                          "debit": it["latent_gain"], "label": lbl})
            lines.append({"account": liab_acc, "credit": it["latent_gain"], "label": lbl})
    return create_entry(company, od, fy.end_date, f"Réévaluation devises clôture {fy.end_date:%d/%m/%Y}",
                        lines, source_module=Entry.Source.REEVAL, source_ref=f"REEVAL:{fy.id}",
                        validate=False, user=user)


# ------------------------------------------------------------------ report: foreign-currency balances by tiers
FX_BAL_COLS = [
    ledger_reports._col("tiers", "Tiers"),
    ledger_reports._col("account", "Compte"),
    ledger_reports._col("currency", "Devise"),
    ledger_reports._col("foreign_bal", "Solde devise", "money"),
    ledger_reports._col("sens", "Sens"),
    ledger_reports._col("mad_hist", "MAD historique", "money"),
    ledger_reports._col("rate", "Taux clôture"),
    ledger_reports._col("mad_equiv", "Équivalent MAD", "money"),
    ledger_reports._col("diff", "Écart latent", "money"),
]


def fx_balances_report(company, fy, *, as_of=None, currency="", include_drafts=False):
    """Foreign-currency open balances grouped by (tiers, account, currency) with MAD equivalent."""
    as_of = as_of or fy.end_date
    open_lines = list(_open_fx_lines(company, as_of, currency=currency, include_drafts=include_drafts))
    buckets = defaultdict(lambda: {"f_net": ZERO, "mad_net": ZERO, "tiers": "", "account": "", "currency": ""})
    for l in open_lines:
        key = (l.third_party.name if l.third_party_id else "(Sans tiers)", l.account.code, l.currency_code)
        b = buckets[key]
        b["tiers"], b["account"], b["currency"] = key
        if l.debit > 0:
            b["f_net"] += l.foreign_amount
            b["mad_net"] += l.debit
        else:
            b["f_net"] -= l.foreign_amount
            b["mad_net"] -= l.credit

    rows = []
    tot_hist = tot_equiv = tot_diff = ZERO
    for key in sorted(buckets):
        b = buckets[key]
        if b["f_net"] == 0 and b["mad_net"] == 0:
            continue
        f_amt, sens = ledger_reports._side(b["f_net"])
        hist = abs(b["mad_net"])
        r = rate_for(company, b["currency"], as_of)
        equiv = convert_to_mad(f_amt, r) if (r is not None and f_amt > 0) else None
        # signed latent impact: positive = latent gain, negative = latent loss
        if equiv is not None:
            diff = (equiv - hist) if sens == "D" else (hist - equiv)
            tot_equiv += equiv
            tot_diff += diff
        else:
            diff = None
        tot_hist += hist
        rows.append({"tiers": b["tiers"], "account": b["account"], "currency": b["currency"],
                     "foreign_bal": f_amt, "sens": sens, "mad_hist": hist,
                     "rate": f"{r:.6f}" if r is not None else "—", "mad_equiv": equiv, "diff": diff})
    return {"title": "Soldes en devises par tiers", "subtitle": f"Arrêtés au {as_of:%d/%m/%Y}",
            "columns": FX_BAL_COLS, "rows": rows,
            "totals": {"mad_hist": tot_hist, "mad_equiv": tot_equiv, "diff": tot_diff}, "meta": {}}
