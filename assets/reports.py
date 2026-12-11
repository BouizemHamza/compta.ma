"""Fixed-asset reports in the common report format (rendered by ledger.exports)."""
from datetime import timedelta

from ledger.models import ZERO

from .models import Asset

ETAT_COLS = [
    {"key": "code", "label": "Code", "type": "text"},
    {"key": "label", "label": "Désignation", "type": "text"},
    {"key": "in_service", "label": "Mise en service", "type": "date"},
    {"key": "duration", "label": "Durée", "type": "int"},
    {"key": "gross_open", "label": "Valeur brute début", "type": "money"},
    {"key": "acquisitions", "label": "Acquisitions", "type": "money"},
    {"key": "disposals", "label": "Sorties", "type": "money"},
    {"key": "gross_close", "label": "Valeur brute fin", "type": "money"},
    {"key": "dep_open", "label": "Amort. début", "type": "money"},
    {"key": "dotation", "label": "Dotations", "type": "money"},
    {"key": "dep_out", "label": "Amort. sortis", "type": "money"},
    {"key": "dep_close", "label": "Amort. fin", "type": "money"},
    {"key": "nbv", "label": "VNA fin", "type": "money"},
]
TOTAL_KEYS = [c["key"] for c in ETAT_COLS if c["type"] == "money"]


def _dep_until(asset, d):
    """Planned depreciation accumulated at the end of date d (plan lines ending <= d)."""
    return sum((l.amount for l in asset.plan.all() if l.period_end <= d), ZERO)


def etat_immobilisations(company, fy, family=None):
    rows, tot = [], {k: ZERO for k in TOTAL_KEYS}
    qs = Asset.objects.filter(company=company, acquisition_date__lte=fy.end_date).select_related("family").prefetch_related("plan")
    if family:
        qs = qs.filter(family_id=family)
    for a in qs.order_by("code"):
        # Entry into the heritage is dated by the acquisition date; exit by the disposal date.
        out_before = a.disposal_date is not None and a.disposal_date < fy.start_date
        if out_before:
            continue
        acquired_in = a.acquisition_date >= fy.start_date
        out_in = a.disposal_date is not None and a.disposal_date <= fy.end_date
        g_open = ZERO if acquired_in else a.acquisition_value
        acq = a.acquisition_value if acquired_in else ZERO
        disp = a.acquisition_value if out_in else ZERO
        dep_open = _dep_until(a, fy.start_date - timedelta(days=1))
        dep_end = _dep_until(a, fy.end_date)
        dot = sum((l.amount for l in a.plan.all() if fy.start_date <= l.period_end <= fy.end_date), ZERO)
        dep_out = dep_end if out_in else ZERO
        g_close = g_open + acq - disp
        d_close = dep_open + dot - dep_out
        row = {"code": a.code, "label": a.label, "in_service": a.in_service_date, "duration": a.duration_years,
               "gross_open": g_open, "acquisitions": acq, "disposals": disp, "gross_close": g_close,
               "dep_open": dep_open, "dotation": dot, "dep_out": dep_out, "dep_close": d_close, "nbv": g_close - d_close}
        rows.append(row)
        for k in TOTAL_KEYS:
            tot[k] += row[k]
    return {"title": "État des immobilisations", "subtitle": f"Exercice du {fy.start_date:%d/%m/%Y} au {fy.end_date:%d/%m/%Y}",
            "columns": ETAT_COLS, "rows": rows, "totals": tot, "meta": {}}


def tableau_amortissements(company, fy_list, family=None):
    """One row per asset, one column per year of the given fiscal years: planned dotation. Totals included."""
    cols = [{"key": "code", "label": "Code", "type": "text"}, {"key": "label", "label": "Désignation", "type": "text"},
            {"key": "base", "label": "Base amortissable", "type": "money"}]
    cols += [{"key": f"y{i}", "label": f"{fy.end_date:%Y}", "type": "money"} for i, fy in enumerate(fy_list)]
    cols.append({"key": "later", "label": "Ultérieur", "type": "money"})
    rows, tot = [], {c["key"]: ZERO for c in cols if c["type"] == "money"}
    qs = Asset.objects.filter(company=company).prefetch_related("plan")
    if family:
        qs = qs.filter(family_id=family)
    last = fy_list[-1].end_date if fy_list else None
    for a in qs.order_by("code"):
        row = {"code": a.code, "label": a.label, "base": a.depreciable_base, "later": ZERO}
        for i, fy in enumerate(fy_list):
            row[f"y{i}"] = sum((l.amount for l in a.plan.all() if fy.start_date <= l.period_end <= fy.end_date), ZERO)
        if last:
            row["later"] = sum((l.amount for l in a.plan.all() if l.period_end > last), ZERO)
        rows.append(row)
        for k in tot:
            tot[k] += row[k]
    return {"title": "Tableau des amortissements", "subtitle": "Dotations prévues par exercice", "columns": cols,
            "rows": rows, "totals": tot, "meta": {}}
