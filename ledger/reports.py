"""Accounting reports (read-only queries). Every report returns the same structure so that the screen,
CSV, Excel and PDF exports all render the same data:

    {"title", "subtitle", "columns": [{"key","label","type"}], "rows": [dict], "totals": dict|None, "meta": dict}

column type: text | date | money | int.  Money values are Decimal.  A row may carry "_kind" in
{"opening", "total", "group"} (styling) and "entry_id" (drill-down).

Rules shared by all reports (documented once, tested):
  * only VALIDATED entries unless include_drafts=True;
  * CLOSING entries (zeroing of classes 6/7) are excluded unless include_closing=True ("après clôture");
  * the signed balance is debit - credit; it is shown as an absolute value plus a side D/C."""
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncMonth

from .errors import LedgerError
from .models import Entry, EntryLine, FiscalYear, Journal, ThirdParty, ZERO

MAX_EDGES = 5


# ------------------------------------------------------------------ helpers
def _lines(company, fy=None, *, include_drafts=False, include_closing=False):
    qs = EntryLine.objects.filter(company=company)
    if fy is not None:
        qs = qs.filter(entry__fiscal_year=fy)
    if not include_drafts:
        qs = qs.filter(entry__status=Entry.Status.VALIDATED)
    if not include_closing:
        qs = qs.exclude(entry__source_module=Entry.Source.CLOSING)
    return qs


def _period(fy, date_from, date_to):
    df, dt = date_from or fy.start_date, date_to or fy.end_date
    if df > dt:
        raise LedgerError("La date de début suit la date de fin.")
    return df, dt


def _side(net):
    """net = debit - credit -> (absolute amount, 'D'|'C'|'')."""
    if net > 0:
        return net, "D"
    if net < 0:
        return -net, "C"
    return ZERO, ""


def _account_range(qs, account_from, account_to):
    if account_from:
        qs = qs.filter(account__code__gte=account_from)
    if account_to:
        qs = qs.filter(account__code__lte=account_to.ljust(10, "9"))
    return qs


def _fmt(d):
    return d.strftime("%d/%m/%Y")


def _subtitle(fy, df, dt):
    return f"Du {_fmt(df)} au {_fmt(dt)}"


def _col(key, label, typ="text"):
    return {"key": key, "label": label, "type": typ}


# ------------------------------------------------------------------ grand livre
# "group" is only for flat exports (csv/xlsx): the screen and the PDF already show group header rows.
LEDGER_COLS = [{**_col("group", "Compte / Tiers"), "export_only": True}, _col("date", "Date", "date"), _col("journal", "Jnl"), _col("number", "N°"), _col("piece", "Pièce"),
               _col("account", "Compte"), _col("label", "Libellé"), _col("debit", "Débit", "money"),
               _col("credit", "Crédit", "money"), _col("solde", "Solde", "money"), _col("sens", "Sens")]


def general_ledger(company, fy, *, date_from=None, date_to=None, account_from="", account_to="",
                   third_party=None, group="account", kind="", include_drafts=False, include_closing=False):
    """Grand livre général (group='account') or auxiliaire (group='third_party': lines that carry a tiers).
    Opening = every line of the fiscal year dated BEFORE date_from (à-nouveaux included)."""
    df, dt = _period(fy, date_from, date_to)
    base = _lines(company, fy, include_drafts=include_drafts, include_closing=include_closing)
    base = _account_range(base, account_from, account_to)
    if group == "third_party":
        base = base.filter(third_party__isnull=False)
        if kind:
            base = base.filter(third_party__kind=kind)
        if third_party:
            base = base.filter(third_party_id=third_party)
        key_fields = ("third_party_id", "third_party__name")
    else:
        key_fields = ("account_id", "account__label")

    def gkey(r):
        return r[0]

    openings = {}
    if df > fy.start_date:
        for r in base.filter(entry__entry_date__lt=df).values(*key_fields).annotate(d=Sum("debit"), c=Sum("credit")):
            openings[r[key_fields[0]]] = ((r["d"] or ZERO) - (r["c"] or ZERO), r[key_fields[1]])
    rows_q = (base.filter(entry__entry_date__gte=df, entry__entry_date__lte=dt)
              .select_related(None)
              .order_by("entry__entry_date", "entry__journal__code", F("entry__number").asc(nulls_last=True),
                        "entry__created_at", "position")
              .values_list(key_fields[0], key_fields[1], "account__code", "entry__entry_date",
                           "entry__journal__code", "entry__number", "entry__document_ref", "label",
                           "entry__description", "debit", "credit", "entry_id"))
    groups = {}
    for gid, glabel, acode, d, jc, num, ref, lab, desc, deb, cred, eid in rows_q.iterator(chunk_size=5000):
        groups.setdefault(gid, {"label": glabel, "code": acode, "lines": []})["lines"].append(
            (acode, d, jc, num, ref, lab or desc, deb, cred, eid))
    for gid, (net, glabel) in openings.items():
        groups.setdefault(gid, {"label": glabel, "code": None, "lines": []})
    if group == "third_party":  # order by tiers name
        ordered = sorted(groups.items(), key=lambda kv: (kv[1]["label"] or "", str(kv[0])))
    else:
        codes = dict(company.accounts.filter(pk__in=[g for g in groups]).values_list("pk", "code"))
        ordered = sorted(groups.items(), key=lambda kv: codes.get(kv[0], ""))
        for gid, g in ordered:
            g["code"] = codes.get(gid, g["code"])
    rows, tot_d, tot_c = [], ZERO, ZERO
    for gid, g in ordered:
        opening = openings.get(gid, (ZERO, None))[0]
        if not g["lines"] and opening == 0:
            continue
        head = f'{g["code"] or ""} {g["label"]}'.strip() if group == "account" else g["label"]
        rows.append({"_kind": "group", "label": head})
        gname = head
        bal = opening
        if opening != 0:
            a, sd = _side(opening)
            rows.append({"_kind": "opening", "group": gname, "label": "Solde antérieur / à-nouveaux", "solde": a, "sens": sd,
                         "debit": max(opening, ZERO), "credit": max(-opening, ZERO)})
        gd = gc = ZERO
        for acode, d, jc, num, ref, lab, deb, cred, eid in g["lines"]:
            bal += deb - cred
            gd += deb
            gc += cred
            a, sd = _side(bal)
            rows.append({"group": gname, "date": d, "journal": jc, "number": num if num is not None else "brouillon",
                         "piece": ref, "account": acode, "label": lab, "debit": deb, "credit": cred, "solde": a, "sens": sd,
                         "entry_id": str(eid)})
        a, sd = _side(bal)
        rows.append({"_kind": "total", "group": gname, "label": "Total " + (g["code"] or g["label"] or ""), "debit": gd, "credit": gc,
                     "solde": a, "sens": sd})
        tot_d += gd
        tot_c += gc
    title = "Grand livre auxiliaire" if group == "third_party" else "Grand livre général"
    return {"title": title, "subtitle": _subtitle(fy, df, dt), "columns": LEDGER_COLS, "rows": rows,
            "totals": {"debit": tot_d, "credit": tot_c}, "meta": {}}


# ------------------------------------------------------------------ journaux
JOURNAL_COLS = [_col("date", "Date", "date"), _col("number", "N°"), _col("piece", "Pièce"), _col("account", "Compte"),
                _col("account_label", "Intitulé"), _col("label", "Libellé"), _col("debit", "Débit", "money"),
                _col("credit", "Crédit", "money")]


def journal_report(company, fy, *, journal_id, date_from=None, date_to=None, include_drafts=False):
    df, dt = _period(fy, date_from, date_to)
    j = Journal.objects.filter(company=company, pk=journal_id).first()
    if j is None:
        raise LedgerError("Journal introuvable.")
    qs = (_lines(company, fy, include_drafts=include_drafts, include_closing=True)
          .filter(entry__journal=j, entry__entry_date__gte=df, entry__entry_date__lte=dt)
          .order_by("entry__entry_date", F("entry__number").asc(nulls_last=True), "entry__created_at", "position")
          .values_list("entry__entry_date", "entry__number", "entry__document_ref", "account__code",
                       "account__label", "label", "entry__description", "debit", "credit", "entry_id"))
    rows, td, tc = [], ZERO, ZERO
    for d, num, ref, ac, al, lab, desc, deb, cred, eid in qs.iterator(chunk_size=5000):
        rows.append({"date": d, "number": num if num is not None else "brouillon", "piece": ref, "account": ac,
                     "account_label": al, "label": lab or desc, "debit": deb, "credit": cred, "entry_id": str(eid)})
        td += deb
        tc += cred
    return {"title": f"Journal {j.code} - {j.name}", "subtitle": _subtitle(fy, df, dt), "columns": JOURNAL_COLS,
            "rows": rows, "totals": {"debit": td, "credit": tc}, "meta": {}}


CENTRAL_COLS = [_col("journal", "Journal"), _col("journal_name", "Intitulé"), _col("month", "Mois"),
                _col("entries", "Écritures", "int"), _col("debit", "Débit", "money"), _col("credit", "Crédit", "money")]


def journal_centralisateur(company, fy, *, date_from=None, date_to=None, include_drafts=False):
    """Monthly totals per journal (closing entries included: it is a journal report)."""
    df, dt = _period(fy, date_from, date_to)
    qs = (_lines(company, fy, include_drafts=include_drafts, include_closing=True)
          .filter(entry__entry_date__gte=df, entry__entry_date__lte=dt)
          .annotate(m=TruncMonth("entry__entry_date"))
          .values("entry__journal__code", "entry__journal__name", "m")
          .annotate(d=Sum("debit"), c=Sum("credit"), n=Count("entry_id", distinct=True))
          .order_by("entry__journal__code", "m"))
    rows, td, tc = [], ZERO, ZERO
    for r in qs:
        rows.append({"journal": r["entry__journal__code"], "journal_name": r["entry__journal__name"],
                     "month": r["m"].strftime("%Y-%m"), "entries": r["n"], "debit": r["d"] or ZERO,
                     "credit": r["c"] or ZERO})
        td += r["d"] or ZERO
        tc += r["c"] or ZERO
    return {"title": "Journal centralisateur", "subtitle": _subtitle(fy, df, dt), "columns": CENTRAL_COLS,
            "rows": rows, "totals": {"debit": td, "credit": tc}, "meta": {}}


# ------------------------------------------------------------------ balance
BALANCE_COLS = [_col("code", "Compte"), _col("label", "Intitulé"), _col("open_d", "Solde début D", "money"),
                _col("open_c", "Solde début C", "money"), _col("debit", "Mouvements D", "money"),
                _col("credit", "Mouvements C", "money"), _col("close_d", "Solde fin D", "money"),
                _col("close_c", "Solde fin C", "money")]


def balance(company, fy, *, date_from=None, date_to=None, classes=(), only_moved=False, group="account", kind="",
            include_drafts=False, include_closing=False):
    """Balance générale (group='account') or balance des tiers (group='third_party').
    Opening = lines dated before date_from; movements = within the period; closing = opening + movements."""
    df, dt = _period(fy, date_from, date_to)
    base = _lines(company, fy, include_drafts=include_drafts, include_closing=include_closing)
    if classes:
        base = base.filter(account__account_class__in=[int(c) for c in classes])
    if group == "third_party":
        base = base.filter(third_party__isnull=False)
        if kind:
            base = base.filter(third_party__kind=kind)
        keys = ("third_party_id", "third_party__name", "third_party__account__code")
    else:
        keys = ("account_id", "account__label", "account__code")
    data = {}
    if df > fy.start_date:
        for r in base.filter(entry__entry_date__lt=df).values(*keys).annotate(d=Sum("debit"), c=Sum("credit")):
            data[r[keys[0]]] = {"label": r[keys[1]], "code": r[keys[2]] or "", "open": (r["d"] or ZERO) - (r["c"] or ZERO),
                                "d": ZERO, "c": ZERO}
    for r in base.filter(entry__entry_date__gte=df, entry__entry_date__lte=dt).values(*keys).annotate(
            d=Sum("debit"), c=Sum("credit")):
        e = data.setdefault(r[keys[0]], {"label": r[keys[1]], "code": r[keys[2]] or "", "open": ZERO, "d": ZERO, "c": ZERO})
        e["d"], e["c"] = r["d"] or ZERO, r["c"] or ZERO
    rows = []
    tot = {k: ZERO for k in ("open_d", "open_c", "debit", "credit", "close_d", "close_c")}
    for e in sorted(data.values(), key=lambda e: (e["code"], e["label"] or "")):
        if only_moved and e["d"] == 0 and e["c"] == 0:
            continue
        close = e["open"] + e["d"] - e["c"]
        od, oc = max(e["open"], ZERO), max(-e["open"], ZERO)
        cd, cc = max(close, ZERO), max(-close, ZERO)
        if not only_moved and e["d"] == 0 and e["c"] == 0 and e["open"] == 0:
            continue
        row = {"code": e["code"], "label": e["label"], "open_d": od, "open_c": oc, "debit": e["d"], "credit": e["c"],
               "close_d": cd, "close_c": cc}
        rows.append(row)
        for k in tot:
            tot[k] += row[k]
    title = "Balance des tiers" if group == "third_party" else "Balance générale"
    return {"title": title, "subtitle": _subtitle(fy, df, dt), "columns": BALANCE_COLS, "rows": rows,
            "totals": tot, "meta": {}}


# ------------------------------------------------------------------ open items (balance âgée, justificatif)
def _open_items(company, *, as_of, types=None, account_code=None, third_party=None, include_drafts=False):
    """Unlettered lines dated <= as_of. Carry-over rule: when the next fiscal year already holds an à-nouveaux entry
    dated <= as_of, the unlettered lines of the previous year are represented by their à-nouveaux copies, so the
    originals are excluded (no double counting across years)."""
    qs = _lines(company, None, include_drafts=include_drafts, include_closing=False)
    qs = qs.filter(lettering__isnull=True, entry__entry_date__lte=as_of)
    carried = []
    for fy in FiscalYear.objects.filter(company=company, end_date__lt=as_of):
        nxt = FiscalYear.objects.filter(company=company, start_date=fy.end_date + timedelta(days=1)).first()
        if nxt and Entry.objects.filter(company=company, fiscal_year=nxt, source_module=Entry.Source.OPENING,
                                        status=Entry.Status.VALIDATED, entry_date__lte=as_of).exists():
            carried.append(fy.pk)
    if carried:
        qs = qs.exclude(entry__fiscal_year_id__in=carried)
    if types:
        qs = qs.filter(account__account_type__in=types)
    if account_code:
        qs = qs.filter(account__code=account_code)
    if third_party:
        qs = qs.filter(third_party_id=third_party)
    return qs


def _bucket_labels(edges):
    labels = ["Non échu"]
    prev = 0
    for i, e in enumerate(edges):
        labels.append(f"{prev if i == 0 else prev + 1}-{e} j")
        prev = e
    labels.append(f"> {edges[-1]} j")
    return labels


def check_edges(edges):
    edges = [int(e) for e in edges]
    if not edges or len(edges) > MAX_EDGES or edges != sorted(set(edges)) or edges[0] <= 0:
        raise LedgerError("Tranches invalides : entiers positifs strictement croissants (5 au plus).")
    return edges


def aged_balance(company, *, kind, as_of, edges=(30, 60, 90), third_party=None, include_drafts=False):
    """Balance âgée. kind CLIENT (receivables, debit-credit) or FOURNISSEUR (payables, credit-debit).
    Age = days overdue = as_of - due_date (entry date when the line has no due date).
    Non échu: age < 0; then [0..e1], [e1+1..e2], ..., > last edge. A credit line (unallocated payment) is a
    negative amount in the bucket of its own date."""
    if kind not in ("CLIENT", "FOURNISSEUR"):
        raise LedgerError("Type de tiers invalide (CLIENT ou FOURNISSEUR).")
    edges = check_edges(edges)
    acc_type = "TIERS_CLIENT" if kind == "CLIENT" else "TIERS_FOURNISSEUR"
    qs = _open_items(company, as_of=as_of, types=[acc_type], third_party=third_party, include_drafts=include_drafts)
    labels = _bucket_labels(edges)
    nb = len(labels)
    groups = {}
    for tp, tname, acode, deb, cred, due, ed in qs.values_list(
            "third_party_id", "third_party__name", "account__code", "debit", "credit", "due_date",
            "entry__entry_date"):
        amount = (deb - cred) if kind == "CLIENT" else (cred - deb)
        age = (as_of - (due or ed)).days
        idx = 0 if age < 0 else nb - 1
        if age >= 0:
            for i, e in enumerate(edges):
                if age <= e:
                    idx = i + 1
                    break
        key = tp or acode
        g = groups.setdefault(key, {"name": tname or f"Sans tiers ({acode})", "code": acode, "b": [ZERO] * nb})
        g["b"][idx] += amount
    columns = [_col("name", "Tiers"), _col("account", "Compte")] + [_col(f"b{i}", l, "money") for i, l in enumerate(labels)] \
        + [_col("total", "Total", "money")]
    rows, tots = [], [ZERO] * nb
    for g in sorted(groups.values(), key=lambda g: g["name"]):
        total = sum(g["b"], ZERO)
        if total == 0 and all(x == 0 for x in g["b"]):
            continue
        row = {"name": g["name"], "account": g["code"], "total": total}
        for i, v in enumerate(g["b"]):
            row[f"b{i}"] = v
            tots[i] += v
        rows.append(row)
    totals = {f"b{i}": v for i, v in enumerate(tots)}
    totals["total"] = sum(tots, ZERO)
    label = "clients" if kind == "CLIENT" else "fournisseurs"
    return {"title": f"Balance âgée {label}", "subtitle": f"Arrêtée au {_fmt(as_of)}", "columns": columns, "rows": rows,
            "totals": totals, "meta": {"buckets": labels}}


JUSTIF_COLS = [_col("date", "Date", "date"), _col("journal", "Jnl"), _col("number", "N°"), _col("piece", "Pièce"),
               _col("label", "Libellé"), _col("due", "Échéance", "date"), _col("debit", "Débit", "money"),
               _col("credit", "Crédit", "money")]


def justificatif(company, *, as_of, account_code="", third_party=None, include_drafts=False):
    """Justificatif de solde: the unlettered lines that make up the balance of an account or of a tiers."""
    if not account_code and not third_party:
        raise LedgerError("Indiquez un compte ou un tiers.")
    qs = _open_items(company, as_of=as_of, account_code=account_code or None, third_party=third_party,
                     include_drafts=include_drafts)
    rows, td, tc = [], ZERO, ZERO
    for d, jc, num, ref, lab, desc, due, deb, cred, eid in qs.order_by("entry__entry_date", "entry__created_at", "position") \
            .values_list("entry__entry_date", "entry__journal__code", "entry__number", "entry__document_ref", "label",
                         "entry__description", "due_date", "debit", "credit", "entry_id"):
        rows.append({"date": d, "journal": jc, "number": num if num is not None else "brouillon", "piece": ref,
                     "label": lab or desc, "due": due, "debit": deb, "credit": cred, "entry_id": str(eid)})
        td += deb
        tc += cred
    what = account_code
    if third_party:
        tp = ThirdParty.objects.filter(company=company, pk=third_party).first()
        what = tp.name if tp else str(third_party)
    net = td - tc
    a, sd = _side(net)
    return {"title": f"Justificatif de solde - {what}", "subtitle": f"Arrêté au {_fmt(as_of)}", "columns": JUSTIF_COLS,
            "rows": rows, "totals": {"debit": td, "credit": tc}, "meta": {"solde": a, "sens": sd}}


# ------------------------------------------------------------------ FEC-style export (UNVERIFIED columns)
def fec_columns():
    path = Path(__file__).parent / "data" / "fec_columns.json"
    return json.loads(path.read_text(encoding="utf-8"))


def fec_export(company, fy):
    """Validated lines of the fiscal year, FEC-like layout. The column list comes from data/fec_columns.json whose
    status is UNVERIFIED (official Moroccan format not provided)."""
    spec = fec_columns()
    qs = (_lines(company, fy, include_closing=True)
          .order_by("entry__entry_date", "entry__journal__code", "entry__number", "position")
          .values_list("entry__journal__code", "entry__journal__name", "entry__number", "entry__entry_date",
                       "account__code", "account__label", "third_party__account__code", "third_party__name",
                       "entry__document_ref", "entry__description", "debit", "credit", "lettering__code",
                       "entry__validated_at"))
    rows = []
    keys = [c["key"] for c in spec["columns"]]
    for rec in qs.iterator(chunk_size=5000):
        r = dict(zip(keys, rec))
        r["number"] = str(r["number"])
        r["validated"] = r["validated"].date() if r["validated"] else None
        r["lettering"] = r["lettering"] or ""
        rows.append(r)
    return {"title": "Export de type FEC (non vérifié)", "subtitle": f"Exercice {fy.start_date:%d/%m/%Y} - {fy.end_date:%d/%m/%Y}",
            "columns": spec["columns"], "rows": rows, "totals": None,
            "meta": {"status": spec["status"], "note": spec["note"]}}
