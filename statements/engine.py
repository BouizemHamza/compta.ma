"""Statement computation from the ledger, with comparative N-1 and ALL the checks reported (a failure is never hidden).

Data source: validated entry lines of the fiscal year, CLOSING entries excluded (same rule as CPC/ESG/liasse
everywhere in the app), so the figures do not change after the closing entry is posted.

Documented limits: the coverage check detects an account that NO line maps; it cannot detect an account counted by two
lines (the balance check catches most such errors). N-1 is computed with the SAME template as N."""
import decimal
from decimal import Decimal

from django.db.models import Sum

from ledger import reports as ledger_reports
from ledger.closing import year_result
from ledger.models import FiscalYear, ZERO

from . import formula as fx
from .mapping import active_template
from .models import StatementLine, StatementTemplate

COVERAGE_CLASSES = {"BILAN": (1, 2, 3, 4, 5), "CPC": (6, 7), "ESG": (6, 7)}
RESULT_KINDS = ("CPC", "ESG")


class Balances:
    """Per-account debit/credit totals of one fiscal year (closing entries excluded)."""

    def __init__(self, company, fy):
        qs = (ledger_reports._lines(company, fy)
              .values("account__code", "account__label").annotate(d=Sum("debit"), c=Sum("credit")))
        self.rows = {r["account__code"]: {"label": r["account__label"], "d": r["d"] or ZERO, "c": r["c"] or ZERO} for r in qs}

    def total(self):
        return (sum((r["d"] for r in self.rows.values()), ZERO), sum((r["c"] for r in self.rows.values()), ZERO))

    def matching(self, specs):
        return {code: r for code, r in self.rows.items() if any(fx.spec_matches(s, code) for s in specs)}

    def value(self, func, specs):
        total = ZERO
        for r in self.matching(specs).values():
            net = r["d"] - r["c"]
            if func == "SOLDE_D":
                total += max(net, ZERO)
            elif func == "SOLDE_C":
                total += max(-net, ZERO)
            elif func == "SOLDE":
                total += net
            elif func == "MVT_D":
                total += r["d"]
            else:
                total += r["c"]
        return total


def evaluate_lines(lines, balances):
    """lines: iterable of StatementLine. Returns {code: (value|None, error|None)}. A line with an empty formula is a
    title (value None). A parse/eval error, a division by zero or a circular reference marks THAT line as an error."""
    by_code = {l.code: l for l in lines}
    parsed, results, visiting = {}, {}, set()

    def get(code):
        if code in results:
            return results[code]
        line = by_code[code]
        if not line.formula.strip():
            results[code] = (None, None)
            return results[code]
        if code in visiting:
            raise fx.FormulaError(f"Référence circulaire sur {code}.")
        visiting.add(code)
        try:
            if code not in parsed:
                parsed[code] = fx.parse(line.formula)

            def ref(name):
                if name not in by_code:
                    raise fx.FormulaError(f"Ligne inconnue : {name}.")
                v, err = get(name)
                if err:
                    raise fx.FormulaError(f"{name} est en erreur.")
                if v is None:
                    raise fx.FormulaError(f"{name} est une ligne de titre (sans formule).")
                return v
            try:
                val = fx.round_cents(fx.evaluate(parsed[code], resolve_ref=ref, account_value=balances.value)) + ZERO  # + ZERO turns -0.00 into 0.00
                results[code] = (val, None)
            except (fx.FormulaError, ArithmeticError, decimal.DecimalException) as e:
                results[code] = (None, str(e) or "Erreur de calcul.")
        finally:
            visiting.discard(code)
        return results[code]

    for code in by_code:
        try:
            get(code)
        except fx.FormulaError as e:
            results[code] = (None, str(e))
    return results


def previous_year(fy):
    return (FiscalYear.objects.filter(company=fy.company, end_date__lt=fy.start_date).order_by("-end_date").first())


def _levels(lines):
    parent = {l.code: (l.parent.code if l.parent_id else None) for l in lines}
    out = {}
    for code in parent:
        lvl, cur, seen = 0, parent[code], {code}
        while cur and cur not in seen:
            lvl += 1
            seen.add(cur)
            cur = parent.get(cur)
        out[code] = lvl
    return out


def _result_line_value(company, fy, kind, on_date):
    """Value of the RESULT-role line of the active template of `kind`, or None when absent."""
    t = active_template(company, kind, on_date)
    if t is None:
        return None
    lines = list(t.lines.select_related("parent"))
    res = evaluate_lines(lines, Balances(company, fy))
    for l in lines:
        if l.role == StatementLine.Role.RESULT:
            return res[l.code][0]
    return None


def _used_specs(lines):
    specs = []
    for l in lines:
        if l.formula.strip():
            try:
                specs.extend(s for _, s in fx.account_specs_of(fx.parse(l.formula)))
            except fx.FormulaError:
                pass
    return specs


def _check(code, label, ok, detail, expected=None, actual=None):
    return {"code": code, "label": label, "ok": bool(ok), "detail": detail,
            "expected": None if expected is None else f"{expected:.2f}",
            "actual": None if actual is None else f"{actual:.2f}"}


def compute(company, fy, kind, *, template=None):
    template = template or active_template(company, kind, fy.end_date)
    base = {"kind": kind, "fiscal_year": {"id": str(fy.id), "start_date": fy.start_date.isoformat(), "end_date": fy.end_date.isoformat()}}
    if template is None:
        return {**base, "template": None, "previous_year": None, "lines": [], "checks": [], "ok": None,
                "message": "Aucun modèle actif pour cet état à la date de clôture de l'exercice : importez ou créez le modèle (Paramètres > Modèles d'états)."}
    lines = list(template.lines.select_related("parent").order_by("order", "code"))
    bal = Balances(company, fy)
    res = evaluate_lines(lines, bal)
    prev = previous_year(fy)
    res_prev = evaluate_lines(lines, Balances(company, prev)) if prev else None
    lvl = _levels(lines)
    out_lines = []
    for l in lines:
        v, err = res[l.code]
        v1 = res_prev[l.code][0] if res_prev else None
        out_lines.append({"code": l.code, "label": l.label, "order": l.order, "parent": l.parent.code if l.parent_id else "",
                          "level": lvl[l.code], "side": l.side, "role": l.role, "formula": l.formula,
                          "n": None if v is None else f"{v:.2f}", "n1": None if v1 is None else f"{v1:.2f}", "error": err})

    checks = []
    errors = [f"{l['code']}: {l['error']}" for l in out_lines if l["error"]]
    checks.append(_check("FORMULAS", "Formules du modèle", not errors,
                         "Toutes les formules sont calculables." if not errors else "Lignes en erreur : " + " ; ".join(errors)))
    d, c = bal.total()
    checks.append(_check("LEDGER_BALANCED", "Grand livre équilibré (total débit = total crédit)", d == c,
                         "Débit et crédit égaux." if d == c else f"Écart de {d - c:.2f} entre débit ({d:.2f}) et crédit ({c:.2f}) : écritures corrompues, corrigez avant d'éditer l'état.",
                         d, c))
    val = {l.code: res[l.code][0] for l in lines}
    roles = {}
    for l in lines:
        if l.role:
            roles.setdefault(l.role, []).append(l.code)
    if kind == "BILAN":
        ta, tp = roles.get("TOTAL_ACTIF"), roles.get("TOTAL_PASSIF")
        if not ta or not tp:
            checks.append(_check("BALANCE_SHEET", "Actif = Passif", False, "Le modèle n'a pas de ligne au rôle TOTAL_ACTIF et TOTAL_PASSIF : contrôle impossible."))
        else:
            a, p = val[ta[0]], val[tp[0]]
            ok = a is not None and p is not None and a == p
            checks.append(_check("BALANCE_SHEET", "Actif = Passif", ok,
                                 "Total actif égal au total passif." if ok else (
                                     f"Écart actif - passif : {(a or ZERO) - (p or ZERO):.2f}." if a is not None and p is not None else "Total non calculable."),
                                 a, p))
    if kind in RESULT_KINDS:
        rl = roles.get("RESULT")
        ledger_result = year_result(company, fy)
        if not rl:
            checks.append(_check("RESULT", "Résultat de l'état = résultat du grand livre", False, "Le modèle n'a pas de ligne au rôle RESULT : contrôle impossible."))
        else:
            r = val[rl[0]]
            ok = r is not None and r == ledger_result
            checks.append(_check("RESULT", "Résultat de l'état = résultat du grand livre", ok,
                                 "Résultat identique au grand livre." if ok else f"Écart avec le résultat du grand livre ({ledger_result:.2f}).",
                                 ledger_result, r))
        if kind == "ESG":
            cpc = _result_line_value(company, fy, "CPC", fy.end_date)
            r = val[rl[0]] if rl else None
            if cpc is None:
                checks.append(_check("ESG_CPC", "Résultat ESG = résultat CPC", False, "Pas de CPC actif exploitable pour comparer."))
            else:
                ok = r is not None and r == cpc
                checks.append(_check("ESG_CPC", "Résultat ESG = résultat CPC", ok, "ESG et CPC concordent." if ok else "ESG et CPC divergent.", cpc, r))
    classes = COVERAGE_CLASSES.get(kind)
    if classes:
        specs = _used_specs(lines)
        missing = []
        for code, r in sorted(bal.rows.items()):
            if not code[:1].isdigit() or int(code[0]) not in classes:
                continue
            moved = (r["d"] - r["c"] != 0) if kind == "BILAN" else (r["d"] != 0 or r["c"] != 0)
            if moved and not any(fx.spec_matches(s, code) for s in specs):
                missing.append(f"{code} {r['label']}")
        checks.append(_check("COVERAGE", "Tous les comptes mouvementés sont repris par le modèle", not missing,
                             "Aucun compte oublié." if not missing else "Comptes non repris : " + " ; ".join(missing)))
    return {**base, "template": {"id": str(template.id), "name": template.name, "version": template.version,
                                  "valid_from": template.valid_from.isoformat(),
                                  "valid_to": template.valid_to.isoformat() if template.valid_to else None,
                                  "accounting_model": template.accounting_model, "is_placeholder": template.is_placeholder,
                                  "source_note": template.source_note},
            "previous_year": ({"id": str(prev.id), "start_date": prev.start_date.isoformat(), "end_date": prev.end_date.isoformat()} if prev else None),
            "lines": out_lines, "checks": checks, "ok": all(ch["ok"] for ch in checks), "message": ""}


def line_accounts(company, fy, template, code):
    """Drill-down: accounts used by the formula of one line, with their balances, and the lines it refers to."""
    line = template.lines.filter(code=code).first()
    if line is None:
        return None
    node = fx.parse(line.formula) if line.formula.strip() else None
    bal = Balances(company, fy)
    seen, accounts = set(), []
    if node is not None:
        for func, spec in fx.account_specs_of(node):
            for acc, r in sorted(bal.matching([spec]).items()):
                if (func, acc) in seen:
                    continue
                seen.add((func, acc))
                accounts.append({"function": func, "code": acc, "label": r["label"], "debit": f"{r['d']:.2f}",
                                 "credit": f"{r['c']:.2f}", "net": f"{r['d'] - r['c']:.2f}"})
    return {"code": line.code, "label": line.label, "formula": line.formula,
            "refs": sorted(fx.refs_of(node)) if node is not None else [], "accounts": accounts}


def report_dict(result):
    """Adapter to the shared export helpers (ledger.exports): same dict shape as ledger.reports."""
    kind_label = dict(StatementTemplate.Kind.choices).get(result["kind"], result["kind"])
    cols = [{"key": "code", "label": "Code", "type": "text"}, {"key": "label", "label": "Libellé", "type": "text"},
            {"key": "n", "label": "Exercice N", "type": "money"}, {"key": "n1", "label": "Exercice N-1", "type": "money"}]
    rows = []
    for l in result["lines"]:
        rows.append({"code": l["code"], "label": ("   " * l["level"]) + l["label"] + ("  [ERREUR: " + l["error"] + "]" if l["error"] else ""),
                     "n": Decimal(l["n"]) if l["n"] is not None else None, "n1": Decimal(l["n1"]) if l["n1"] is not None else None})
    for ch in result["checks"]:
        rows.append({"code": "CONTRÔLE", "label": f"{ch['label']} : {'OK' if ch['ok'] else 'ÉCHEC'} - {ch['detail']}", "n": None, "n1": None})
    t = result["template"] or {}
    sub = f"Exercice du {result['fiscal_year']['start_date']} au {result['fiscal_year']['end_date']}"
    if t.get("is_placeholder"):
        sub += " - MODÈLE FICTIF (PLACEHOLDER), ne pas utiliser pour une liasse réelle"
    return {"title": kind_label, "subtitle": sub, "columns": cols, "rows": rows, "totals": None, "meta": {}}
