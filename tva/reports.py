"""TVA reports in the common format (rendered by ledger.exports)."""
from ledger.models import ZERO
from ledger.reports import _col

DECL_COLS = [_col("rate", "Taux", "text"), _col("kind", "Nature"), _col("base", "Base HT", "money"),
            _col("tva", "TVA", "money")]
KIND_LABEL = {"COLLECTEE": "TVA collectée", "DEDUCTIBLE_CHARGES": "TVA déductible / charges",
             "DEDUCTIBLE_IMMOS": "TVA déductible / immobilisations"}

DETAIL_COLS = [_col("date", "Date", "date"), _col("sens", "Sens"), _col("piece", "Pièce"), _col("tiers", "Tiers"),
              _col("ice", "ICE"), _col("if_", "IF"), _col("rate", "Taux", "text"), _col("base", "Base HT", "money"),
              _col("tva", "TVA", "money"), _col("fraction", "Part retenue", "text")]


def declaration_report(declaration):
    rows, tot = [], {}
    for kind in ("COLLECTEE", "DEDUCTIBLE_CHARGES", "DEDUCTIBLE_IMMOS"):
        items = declaration.items.filter(kind=kind).order_by("rate")
        by_rate = {}
        for it in items:
            e = by_rate.setdefault(it.rate, {"base": ZERO, "tva": ZERO})
            e["base"] += it.base
            e["tva"] += it.tva_amount
        for rate, e in sorted(by_rate.items()):
            rows.append({"rate": f"{rate}%", "kind": KIND_LABEL[kind], "base": e["base"], "tva": e["tva"]})
    tot["base"] = sum((r["base"] for r in rows), ZERO)
    tot["tva"] = sum((r["tva"] for r in rows), ZERO)
    meta = {"regime": declaration.get_regime_display(), "periode": f"{declaration.period_start:%d/%m/%Y} - {declaration.period_end:%d/%m/%Y}",
           "collectee": str(declaration.collectee), "deductible_charges": str(declaration.deductible_charges),
           "deductible_immos": str(declaration.deductible_immos), "credit_reporte": str(declaration.credit_reported),
           "tva_due": str(declaration.tva_due), "credit_a_reporter": str(declaration.credit_carried),
           "statut": declaration.get_status_display()}
    return {"title": "Déclaration de TVA", "subtitle": meta["periode"], "columns": DECL_COLS, "rows": rows,
            "totals": tot, "meta": meta}


def detail_par_ice(declaration):
    rows = []
    for it in declaration.items.order_by("document_date"):
        rows.append({"date": it.document_date, "sens": KIND_LABEL.get(it.kind, it.kind), "piece": it.document_ref,
                    "tiers": it.third_party_name, "ice": it.third_party_ice or "⚠ manquant",
                    "if_": it.third_party_if, "rate": f"{it.rate}%", "base": it.base, "tva": it.tva_amount,
                    "fraction": f"{it.fraction * 100:.0f}%"})
    tot = {"base": sum((r["base"] for r in rows), ZERO), "tva": sum((r["tva"] for r in rows), ZERO)}
    return {"title": "Détail par ICE", "subtitle": f"{declaration.period_start:%d/%m/%Y} - {declaration.period_end:%d/%m/%Y}",
            "columns": DETAIL_COLS, "rows": rows, "totals": tot, "meta": {}}
