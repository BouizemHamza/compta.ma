"""Résultat fiscal (capture): accounting result + réintégrations - déductions, typed by the user.

No official form is produced here: the DGI liasse / Simpl-IS format was not provided (see exporter.py). The tax
treatment of each item (and the deficit carry-forward) is the expert's decision: we only store and add up."""
from decimal import Decimal, InvalidOperation

from ledger.closing import year_result
from ledger.errors import LedgerError
from ledger.models import FiscalYear, ZERO

from .models import FiscalResultItem


def _amount(value):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise LedgerError("Montant invalide.")
    if not d.is_finite() or d <= 0:
        raise LedgerError("Le montant doit être strictement positif.")
    if d != d.quantize(Decimal("0.01")):
        raise LedgerError("Le montant doit avoir au plus 2 décimales.")
    return d.quantize(Decimal("0.01"))


def _writable(fy):
    if fy.status == FiscalYear.Status.LOCKED:
        raise LedgerError("Exercice verrouillé : le résultat fiscal ne peut plus être modifié.")


def _kind(kind):
    if kind not in {c for c, _ in FiscalResultItem.Kind.choices}:
        raise LedgerError("Nature invalide (REINTEGRATION ou DEDUCTION).")
    return kind


def add_item(company, fy, kind, label, amount, note=""):
    _writable(fy)
    label = (label or "").strip()
    if not label:
        raise LedgerError("Libellé obligatoire.")
    return FiscalResultItem.objects.create(company=company, fiscal_year=fy, kind=_kind(kind), label=label[:200],
                                           amount=_amount(amount), note=(note or "")[:300])


def update_item(item, **data):
    _writable(item.fiscal_year)
    if "kind" in data:
        item.kind = _kind(data["kind"])
    if "label" in data:
        if not (data["label"] or "").strip():
            raise LedgerError("Libellé obligatoire.")
        item.label = data["label"].strip()[:200]
    if "amount" in data:
        item.amount = _amount(data["amount"])
    if "note" in data:
        item.note = (data["note"] or "")[:300]
    item.save()
    return item


def delete_item(item):
    _writable(item.fiscal_year)
    item.delete()


def summary(company, fy):
    items = list(FiscalResultItem.objects.filter(company=company, fiscal_year=fy))
    reint = sum((i.amount for i in items if i.kind == FiscalResultItem.Kind.REINTEGRATION), ZERO)
    ded = sum((i.amount for i in items if i.kind == FiscalResultItem.Kind.DEDUCTION), ZERO)
    acc = year_result(company, fy)
    fiscal = acc + reint - ded
    return {"accounting_result": acc, "reintegrations": reint, "deductions": ded, "fiscal_result": fiscal,
            "is_deficit": fiscal < 0, "items": items}


def report_dict(company, fy):
    s = summary(company, fy)
    cols = [{"key": "nature", "label": "Nature", "type": "text"}, {"key": "label", "label": "Libellé", "type": "text"},
            {"key": "amount", "label": "Montant", "type": "money"}]
    rows = [{"nature": "Résultat comptable", "label": "Résultat net du grand livre (avant écritures de clôture)", "amount": s["accounting_result"]}]
    for i in s["items"]:
        rows.append({"nature": i.get_kind_display(), "label": i.label, "amount": i.amount if i.kind == "REINTEGRATION" else -i.amount})
    rows.append({"nature": "Résultat fiscal", "label": "Déficit fiscal" if s["is_deficit"] else "Bénéfice fiscal", "amount": s["fiscal_result"], "_kind": "total"})
    return {"title": "Résultat fiscal", "subtitle": f"Exercice du {fy.start_date:%d/%m/%Y} au {fy.end_date:%d/%m/%Y}",
            "columns": cols, "rows": rows, "totals": None, "meta": {}}


def ice_summary_report(company, fy, kind="VENTES"):
    """Annual summary of sales or purchases grouped by tiers/ICE, reusing step 6 TVA engine."""
    from tva import services as tva_svc

    if kind not in ("VENTES", "ACHATS"):
        raise LedgerError("Type invalide (VENTES ou ACHATS).")
    data = tva_svc.compute(company, fy.start_date, fy.end_date)
    want = ("COLLECTEE",) if kind == "VENTES" else ("DEDUCTIBLE_CHARGES", "DEDUCTIBLE_IMMOS")
    grouped = {}
    for it in data["items"]:
        if it["kind"] not in want:
            continue
        key = (it["third_party_name"] or "(Sans tiers)", it["third_party_ice"] or "", it["third_party_if"] or "")
        row = grouped.setdefault(key, {"tiers": key[0], "ice": key[1] or "⚠ manquant", "if_": key[2],
                                       "count": 0, "ht": ZERO, "tva": ZERO, "ttc": ZERO})
        row["count"] += 1
        row["ht"] += it["base"]
        row["tva"] += it["tva_amount"]
        row["ttc"] += it["base"] + it["tva_amount"]
    rows = [grouped[k] for k in sorted(grouped)]
    cols = [{"key": "tiers", "label": "Tiers", "type": "text"}, {"key": "ice", "label": "ICE", "type": "text"},
            {"key": "if_", "label": "IF", "type": "text"}, {"key": "count", "label": "Pièces", "type": "int"},
            {"key": "ht", "label": "Total HT", "type": "money"}, {"key": "tva", "label": "Total TVA", "type": "money"},
            {"key": "ttc", "label": "Total TTC", "type": "money"}]
    totals = {"count": sum(r["count"] for r in rows), "ht": sum((r["ht"] for r in rows), ZERO),
              "tva": sum((r["tva"] for r in rows), ZERO), "ttc": sum((r["ttc"] for r in rows), ZERO)}
    title = "État des ventes par ICE" if kind == "VENTES" else "État des achats par ICE"
    sub = f"Exercice du {fy.start_date:%d/%m/%Y} au {fy.end_date:%d/%m/%Y} — régime {company.get_tva_regime_display()}"
    return {"title": title, "subtitle": sub, "columns": cols, "rows": rows, "totals": totals, "meta": {}}

