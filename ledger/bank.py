"""Bank statements: configurable import, duplicate detection, matching proposals, N-to-M reconciliation,
draft entries from statement lines, and the reconciliation report.

Conventions
  * a statement line `amount` is signed from the company's side: + = money received (a DEBIT of the bank account);
  * the net of a ledger line is debit - credit; a match is valid only when both sides sum to the same amount;
  * a reconciliation pointer (EntryLine.bank_match) may be set on validated lines of ANY year, even a locked one:
    it never changes an amount. Unreconciled items are therefore carried across years by construction: the report
    reads every year, and the bank account itself stays ONE balance in the à-nouveaux (closing.py).
  * Moroccan banks differ: the column mapping is stored per bank account (BankAccountConfig.column_mapping)."""
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum

from core import audit
from core.context import current_user
from core.models import permissions_for

from .errors import LedgerError
from .master import _norm, read_table
from .models import (Account, BankAccountConfig, BankMatch, BankStatement, BankStatementLine, Entry, EntryLine,
                     FiscalYear, Journal, ThirdParty, ZERO)
from .services import create_entry

MAPPING_KEYS = ("date", "value_date", "label", "reference", "debit", "credit", "amount", "date_format")


# ------------------------------------------------------------------ configuration
def validate_mapping(mapping):
    if not isinstance(mapping, dict):
        raise LedgerError("Correspondance des colonnes invalide.")
    m = {k: str(v).strip() for k, v in mapping.items() if k in MAPPING_KEYS and str(v).strip()}
    if "date" not in m:
        raise LedgerError("Indiquez la colonne de la date.")
    if "amount" not in m and not ("debit" in m and "credit" in m):
        raise LedgerError("Indiquez la colonne « montant » OU les colonnes « débit » et « crédit ».")
    if "amount" in m and ("debit" in m or "credit" in m):
        raise LedgerError("Choisissez soit une colonne montant, soit débit + crédit, pas les deux.")
    if "date_format" in m:
        fmt = m["date_format"]
        try:
            ok = "%d" in fmt and "%m" in fmt and ("%Y" in fmt or "%y" in fmt)
            if ok:
                datetime.strptime(datetime(2026, 1, 31).strftime(fmt), fmt)
        except ValueError:
            ok = False
        if not ok:
            raise LedgerError("Format de date invalide (ex. %d/%m/%Y).")
    return m


@transaction.atomic
def save_config(company, *, config=None, account_code=None, journal_code=None, bank_name=None, mapping=None,
                is_active=None):
    if config is None:
        acc = Account.objects.filter(company=company, code=str(account_code or "").strip()).first()
        if acc is None:
            raise LedgerError("Compte bancaire inconnu.")
        if acc.account_class != 5:
            raise LedgerError("Le compte doit être un compte de trésorerie (classe 5).")
        j = Journal.objects.filter(company=company, code=str(journal_code or "").strip()).first()
        if j is None:
            raise LedgerError("Journal inconnu.")
        if BankAccountConfig.objects.filter(company=company, account=acc).exists():
            raise LedgerError("Ce compte a déjà une configuration bancaire.")
        config = BankAccountConfig(company=company, account=acc, journal=j)
    elif journal_code:
        j = Journal.objects.filter(company=company, code=str(journal_code).strip()).first()
        if j is None:
            raise LedgerError("Journal inconnu.")
        config.journal = j
    if bank_name is not None:
        config.bank_name = str(bank_name).strip()
    if not config.bank_name:
        raise LedgerError("Le nom de la banque est obligatoire.")
    if mapping is not None:
        config.column_mapping = validate_mapping(mapping)
    if is_active is not None:
        config.is_active = bool(is_active)
    config.full_clean()
    config.save()
    return config


# ------------------------------------------------------------------ parsing
def parse_decimal_amount(raw):
    """'1 234,50' '1234.50' '1.234,50' '(100,00)' '-12,5' -> Decimal (2 decimals max). None for empty.
    A lone separator followed by 3 digits ('1,234') is ambiguous and refused instead of guessed."""
    s = str(raw if raw is not None else "").strip().replace(" ", " ").replace(" ", "").replace("'", "")
    if s in ("", "-"):
        return None
    neg = (s.startswith("(") and s.endswith(")")) or s.startswith("-") or s.endswith("-")
    s = s.strip("()+-")
    if not re.fullmatch(r"[0-9.,]+", s):
        raise LedgerError(f"Montant invalide : {raw!r}.")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thousands = "." if dec == "," else ","
        s = s.replace(thousands, "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        if s.count(sep) > 1:
            s = s.replace(sep, "")
        else:
            s = s.replace(sep, ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise LedgerError(f"Montant invalide : {raw!r}.")
    if d.as_tuple().exponent < -2:
        raise LedgerError(f"Montant ambigu ou trop précis : {raw!r}.")
    return -d if neg else d


def _parse_date(raw, fmt):
    s = str(raw or "").strip()
    if not s:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):  # ISO (also what Excel dates become)
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            pass
    for f in ([fmt] if fmt else []) + ["%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"]:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise LedgerError(f"Date invalide : {raw!r}.")


def parse_statement(config, filename, data):
    """-> list of {line, date, value_date, label, reference, amount, error}. Errors are per row."""
    m = validate_mapping(config.column_mapping)
    rows = read_table(filename, data)
    cols = {k: _norm(v) for k, v in m.items() if k != "date_format"}
    missing = [v for k, v in m.items() if k != "date_format" and _norm(v) not in rows[0]]
    if missing:
        raise LedgerError("Colonne(s) introuvable(s) dans le fichier : " + ", ".join(missing) + ".")
    out = []
    for r in rows:
        rec = {"line": r["_line"], "date": None, "value_date": None, "label": r.get(cols.get("label", ""), ""),
               "reference": r.get(cols.get("reference", ""), ""), "amount": None, "error": ""}
        try:
            rec["date"] = _parse_date(r.get(cols["date"]), m.get("date_format"))
            if rec["date"] is None:
                raise LedgerError("Date manquante.")
            if "value_date" in cols:
                rec["value_date"] = _parse_date(r.get(cols["value_date"]), m.get("date_format"))
            if "amount" in cols:
                amt = parse_decimal_amount(r.get(cols["amount"]))
            else:
                deb, cred = parse_decimal_amount(r.get(cols["debit"])), parse_decimal_amount(r.get(cols["credit"]))
                if deb and cred:
                    raise LedgerError("Débit et crédit renseignés sur la même ligne.")
                amt = (abs(cred) if cred else -abs(deb)) if (deb or cred) else None
            if amt is None or amt == 0:
                raise LedgerError("Montant manquant ou nul.")
            rec["amount"] = amt
            rec["label"], rec["reference"] = rec["label"][:255], rec["reference"][:100]
        except LedgerError as e:
            rec["error"] = str(e)
        out.append(rec)
    return out


def _key(r):
    return (r["date"], r["amount"], r["label"], r["reference"])


def plan_import(config, rows):
    """Marks each row new / duplicate / error. Duplicate = same date+amount+label+reference already imported for this
    bank account; identical twins inside one file are legitimate and imported as many times as they occur beyond
    what is already stored, so re-importing the same file adds nothing (idempotent)."""
    existing = Counter((l.date, l.amount, l.label, l.reference) for l in
                       BankStatementLine.objects.filter(config=config).only("date", "amount", "label", "reference"))
    seen = Counter()
    plan = []
    for r in rows:
        if r["error"]:
            plan.append({**r, "action": "error"})
            continue
        k = _key(r)
        seen[k] += 1
        plan.append({**r, "action": "duplicate" if seen[k] <= existing[k] else "new"})
    return plan


def summarize(plan):
    c = Counter(p["action"] for p in plan)
    return {"new": c["new"], "duplicate": c["duplicate"], "error": c["error"], "total": len(plan)}


@transaction.atomic
def apply_import(config, plan, user=None, *, filename="", opening_balance=None, closing_balance=None):
    """All-or-nothing: any error row refuses the file. Returns the statement or None when nothing is new."""
    if any(p["action"] == "error" for p in plan):
        raise LedgerError("Le fichier contient des erreurs : corrigez-le puis réimportez.")
    new = [p for p in plan if p["action"] == "new"]
    if not new:
        return None
    st = BankStatement.objects.create(
        company=config.company, config=config, period_start=min(p["date"] for p in new),
        period_end=max(p["date"] for p in new), opening_balance=opening_balance, closing_balance=closing_balance,
        source_filename=filename[:255], imported_by=user or current_user())
    BankStatementLine.objects.bulk_create([
        BankStatementLine(company=config.company, config=config, statement=st, date=p["date"],
                          value_date=p["value_date"], label=p["label"], reference=p["reference"], amount=p["amount"])
        for p in new])
    audit.log("IMPORT", st, after={"lines": len(new), "file": filename}, company=config.company)
    return st


# ------------------------------------------------------------------ matching
def ledger_candidates(config, as_of=None):
    """Validated, not yet reconciled lines of the bank account. The à-nouveaux line (one aggregated balance) and
    closing entries are never candidates."""
    qs = (EntryLine.objects.filter(company=config.company, account=config.account, bank_match__isnull=True,
                                   entry__status=Entry.Status.VALIDATED)
          .exclude(entry__source_module__in=(Entry.Source.OPENING, Entry.Source.CLOSING))
          .select_related("entry"))
    if as_of:
        qs = qs.filter(entry__entry_date__lte=as_of)
    return qs.order_by("entry__entry_date", "entry__number", "position")


def _net(line):
    return line.debit - line.credit


def _ref_match(stmt, line):
    ref = (line.entry.document_ref or "").strip().lower()
    if len(ref) < 3:
        return False
    return ref in f"{stmt.reference} {stmt.label}".lower()


def propose_matches(config, *, window_days=5):
    """One statement line <-> one ledger line, exact amount, date within the window; reference match first, then the
    closest date. Greedy and one-to-one; the user confirms (N-to-M cases are done by hand)."""
    stmts = list(BankStatementLine.objects.filter(config=config, match__isnull=True))
    lines = list(ledger_candidates(config))
    pairs = []
    for s in stmts:
        for l in lines:
            if _net(l) != s.amount:
                continue
            gap = abs((l.entry.entry_date - s.date).days)
            if gap > window_days:
                continue
            ref = _ref_match(s, l)
            pairs.append((0 if ref else 1, gap, str(s.pk), str(l.pk), s, l, ref))
    pairs.sort(key=lambda p: p[:4])
    used_s, used_l, out = set(), set(), []
    for _, gap, _, _, s, l, ref in pairs:
        if s.pk in used_s or l.pk in used_l:
            continue
        used_s.add(s.pk)
        used_l.add(l.pk)
        out.append({"statement_line": s, "lines": [l], "date_gap": gap,
                    "reasons": ["montant identique", "référence trouvée" if ref else f"écart de {gap} jour(s)"]})
    return out


def _require(user, company, perm):
    user = user or current_user()
    if user is not None and perm not in permissions_for(user, company):
        raise LedgerError("Droit insuffisant.")


@transaction.atomic
def reconcile(config, statement_line_ids, entry_line_ids, user=None):
    """N statement lines <-> M ledger lines, valid only when both sides add up to the same amount."""
    _require(user, config.company, "write")
    stmts = list(BankStatementLine.objects.select_for_update().filter(config=config, pk__in=statement_line_ids))
    lines = list(EntryLine.objects.select_for_update().select_related("entry")
                 .filter(company=config.company, pk__in=entry_line_ids))
    if not stmts or not lines or len(stmts) != len(set(statement_line_ids)) or len(lines) != len(set(entry_line_ids)):
        raise LedgerError("Sélectionnez au moins une ligne de relevé et une ligne comptable valides.")
    if any(s.match_id for s in stmts) or any(l.bank_match_id for l in lines):
        raise LedgerError("Une des lignes est déjà pointée.")
    if any(l.account_id != config.account_id for l in lines):
        raise LedgerError("Les lignes comptables doivent appartenir au compte bancaire.")
    if any(l.entry.status != Entry.Status.VALIDATED for l in lines):
        raise LedgerError("Seules les écritures validées peuvent être pointées (validez le brouillon d'abord).")
    a, b = sum((s.amount for s in stmts), ZERO), sum((_net(l) for l in lines), ZERO)
    if a != b:
        raise LedgerError(f"Montants différents : relevé {a} ≠ comptabilité {b}.")
    match = BankMatch.objects.create(company=config.company, config=config, created_by=user or current_user())
    for s in stmts:
        s.match = match
        s.save(update_fields=["match"])
    for l in lines:
        l.bank_match = match
        l.save(update_fields=["bank_match"])
    return match


@transaction.atomic
def unreconcile(match, user=None):
    _require(user, match.company, "write")
    match = BankMatch.objects.select_for_update().get(pk=match.pk)
    n = 0
    for l in match.lines.select_related("entry"):
        l.bank_match = None
        l.save(update_fields=["bank_match"])
        n += 1
    match.statement_lines.update(match=None)
    audit.log("UNRECONCILE", match, before={"lines": n}, company=match.company)
    match.delete()
    return n


@transaction.atomic
def create_entry_from_statement_line(stmt, counterpart_code, user=None, *, label="", third_party=None):
    """DRAFT entry in the bank journal for an operation seen on the statement only. Idempotent per statement line.
    The user validates it, then it shows up as a match proposal."""
    _require(user, stmt.company, "write")
    if stmt.entry_id:
        return stmt.entry
    if stmt.match_id:
        raise LedgerError("Cette ligne est déjà pointée.")
    cfg = stmt.config
    acc = Account.objects.filter(company=stmt.company, code=str(counterpart_code or "").strip()).first()
    if acc is None:
        raise LedgerError("Compte de contrepartie inconnu.")
    if acc.pk == cfg.account_id:
        raise LedgerError("La contrepartie ne peut pas être le compte bancaire.")
    tp = None
    if third_party:
        tp = ThirdParty.objects.filter(company=stmt.company, pk=third_party).first()
        if tp is None:
            raise LedgerError("Tiers introuvable.")
    text = (label or stmt.label or "Opération bancaire")[:255]
    amt = abs(stmt.amount)
    bank = {"account": cfg.account, "label": text}
    other = {"account": acc, "label": text, "third_party": tp}
    if stmt.amount > 0:
        bank["debit"], other["credit"] = amt, amt
    else:
        bank["credit"], other["debit"] = amt, amt
    entry = create_entry(stmt.company, cfg.journal, stmt.date, text, [bank, other], source_module=Entry.Source.IMPORT,
                         source_ref=f"bank:{stmt.pk}", document_ref=stmt.reference, validate=False, user=user)
    stmt.entry = entry
    stmt.save(update_fields=["entry"])
    return entry


# ------------------------------------------------------------------ reconciliation report
def _col(key, label, typ="text"):
    return {"key": key, "label": label, "type": typ}


def reconciliation_report(config, as_of, statement_balance=None):
    """État de rapprochement. Expected statement balance = book balance - unreconciled book items
    + unreconciled statement items; it is compared with the real statement balance when known."""
    company = config.company
    fy = FiscalYear.objects.filter(company=company, start_date__lte=as_of, end_date__gte=as_of).first()
    if fy is None:
        raise LedgerError("Aucun exercice ne contient cette date.")
    book = (EntryLine.objects.filter(company=company, account=config.account, entry__fiscal_year=fy,
                                     entry__status=Entry.Status.VALIDATED, entry__entry_date__lte=as_of)
            .aggregate(d=Sum("debit"), c=Sum("credit")))
    book_balance = (book["d"] or ZERO) - (book["c"] or ZERO)
    items = list(ledger_candidates(config, as_of))
    stmts = list(BankStatementLine.objects.filter(config=config, match__isnull=True, date__lte=as_of))
    book_unmatched = sum((_net(l) for l in items), ZERO)
    stmt_unmatched = sum((s.amount for s in stmts), ZERO)
    expected = book_balance - book_unmatched + stmt_unmatched
    if statement_balance is None:
        last = (BankStatement.objects.filter(config=config, period_end__lte=as_of, closing_balance__isnull=False)
                .order_by("-period_end", "-imported_at").first())
        statement_balance = last.closing_balance if last else None
    gap = None if statement_balance is None else statement_balance - expected
    rows = [{"_kind": "group", "label": "Synthèse"},
            {"nature": "Solde comptable du compte " + config.account.code, "amount": book_balance},
            {"nature": "- Écritures non pointées en banque", "amount": -book_unmatched},
            {"nature": "+ Opérations bancaires non comptabilisées", "amount": stmt_unmatched},
            {"_kind": "total", "nature": "= Solde bancaire attendu", "amount": expected}]
    if statement_balance is not None:
        rows.append({"nature": "Solde du relevé bancaire", "amount": statement_balance})
        rows.append({"_kind": "total", "nature": "Écart (0 = rapproché)", "amount": gap})
    else:
        rows.append({"nature": "Solde du relevé bancaire", "label": "non renseigné"})
    rows.append({"_kind": "group", "label": f"Écritures non pointées en banque ({len(items)})"})
    for l in items:
        nature = "Paiement émis non débité (chèque / virement en cours)" if _net(l) < 0 else "Encaissement non crédité"
        rows.append({"date": l.entry.entry_date, "nature": nature, "label": l.label or l.entry.description,
                     "reference": l.entry.document_ref, "amount": _net(l), "entry_id": str(l.entry_id)})
    rows.append({"_kind": "group", "label": f"Opérations bancaires non comptabilisées ({len(stmts)})"})
    for s in stmts:
        rows.append({"date": s.date, "nature": "Opération du relevé non pointée", "label": s.label,
                     "reference": s.reference, "amount": s.amount})
    return {"title": f"État de rapprochement bancaire - {config.bank_name} ({config.account.code})",
            "subtitle": f"Arrêté au {as_of:%d/%m/%Y}",
            "columns": [_col("date", "Date", "date"), _col("nature", "Nature"), _col("label", "Libellé"),
                        _col("reference", "Référence"), _col("amount", "Montant", "money")],
            "rows": rows, "totals": None,
            "meta": {"book_balance": book_balance, "expected": expected, "statement_balance": statement_balance,
                     "gap": gap, "reconciled": gap == 0 if gap is not None else None}}
