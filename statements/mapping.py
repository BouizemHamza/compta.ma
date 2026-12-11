"""Template management: validation of a set of lines, versioning rules, JSON/CSV import and export.
Business rules live here, never in views."""
import csv
import io
import json
from datetime import date

from django.db import transaction

from core.models import Company
from ledger.errors import LedgerError

from . import formula as fx
from .models import StatementLine, StatementTemplate

FORMAT_ID = "compta-ma-statement-template"
CSV_HEADER = ["code", "label", "order", "parent", "side", "role", "formula"]
SIDES = {c for c, _ in StatementLine.Side.choices}
ROLES = {c for c, _ in StatementLine.Role.choices}
MAX_LINES = 500


def validate_lines(lines):
    """lines: list of dicts {code,label,order,parent,side,role,formula}. Returns the same list with parsed formulas
    checked; raises LedgerError (French message naming the line) for the first problem found. Checks: unique codes,
    code syntax (not a reserved function name), parent exists and no parent cycle, formula parses, every reference
    exists, no circular reference between lines."""
    if len(lines) > MAX_LINES:
        raise LedgerError(f"Trop de lignes ({MAX_LINES} maximum).")
    codes = set()
    for ln in lines:
        code = (ln.get("code") or "").strip()
        if not fx.CODE_RE.match(code) or code in fx.RESERVED:
            raise LedgerError(f"Code de ligne invalide : {code!r} (majuscules, chiffres, _ ; commence par une lettre ; nom de fonction interdit).")
        if code in codes:
            raise LedgerError(f"Code de ligne en double : {code}.")
        codes.add(code)
    graph = {}
    for ln in lines:
        code = ln["code"].strip()
        if not (ln.get("label") or "").strip():
            raise LedgerError(f"Ligne {code} : libellé obligatoire.")
        if (ln.get("side") or "") not in SIDES:
            raise LedgerError(f"Ligne {code} : côté invalide (ACTIF, PASSIF ou vide).")
        if (ln.get("role") or "") not in ROLES:
            raise LedgerError(f"Ligne {code} : rôle invalide.")
        parent = (ln.get("parent") or "").strip()
        if parent and parent not in codes:
            raise LedgerError(f"Ligne {code} : parent inconnu ({parent}).")
        text = (ln.get("formula") or "").strip()
        deps = set()
        if text:
            try:
                deps = fx.refs_of(fx.parse(text))
            except fx.FormulaError as e:
                raise LedgerError(f"Ligne {code} : formule invalide ({e})")
            for d in deps:
                if d not in codes:
                    raise LedgerError(f"Ligne {code} : référence à une ligne inconnue ({d}).")
        graph[code] = deps
    _check_acyclic(graph, "Référence circulaire entre les lignes")
    _check_acyclic({ln["code"].strip(): ({ln["parent"].strip()} if (ln.get("parent") or "").strip() else set()) for ln in lines},
                   "Hiérarchie circulaire (parent)")
    return lines


def _check_acyclic(graph, message):
    state = {}

    def visit(n, path):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            raise LedgerError(f"{message} : {' -> '.join(path + [n])}.")
        state[n] = 1
        for m in graph.get(n, ()):
            visit(m, path + [n])
        state[n] = 2

    for n in graph:
        visit(n, [])


def _overlap_check(company, kind, model, valid_from, valid_to, exclude_id=None):
    qs = StatementTemplate.objects.filter(company=company, kind=kind, accounting_model=model)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    for o in qs:
        a_end = o.valid_to or date.max
        b_end = valid_to or date.max
        if o.valid_from <= b_end and valid_from <= a_end:
            raise LedgerError(
                f"Les dates de validité chevauchent la version « {o.version or o.name} » ({o.valid_from} - {o.valid_to or 'sans fin'}). "
                "Clôturez d'abord l'ancienne version (date de fin).")


def _clean_meta(company, data, exclude_id=None):
    kind = data.get("kind")
    if kind not in {c for c, _ in StatementTemplate.Kind.choices}:
        raise LedgerError("Type d'état invalide.")
    model = data.get("accounting_model") or company.accounting_model
    if model not in {c for c, _ in Company.AccountingModel.choices}:
        raise LedgerError("Modèle comptable invalide (NORMAL ou SIMPLIFIE).")
    try:
        vf = data["valid_from"] if isinstance(data.get("valid_from"), date) else date.fromisoformat(data.get("valid_from") or "")
        vt = data.get("valid_to")
        vt = vt if isinstance(vt, date) or vt in (None, "") else date.fromisoformat(vt)
        vt = vt or None
    except (TypeError, ValueError):
        raise LedgerError("Dates de validité invalides (AAAA-MM-JJ).")
    if vt and vt < vf:
        raise LedgerError("La fin de validité précède le début.")
    name = (data.get("name") or "").strip()
    if not name:
        raise LedgerError("Nom du modèle obligatoire.")
    _overlap_check(company, kind, model, vf, vt, exclude_id)
    return dict(kind=kind, accounting_model=model, name=name, version=(data.get("version") or "").strip()[:20],
                valid_from=vf, valid_to=vt, is_placeholder=bool(data.get("is_placeholder", False)),
                source_note=(data.get("source_note") or "")[:300])


@transaction.atomic
def create_template(company, data, lines=()):
    meta = _clean_meta(company, data)
    lines = validate_lines(list(lines))
    t = StatementTemplate.objects.create(company=company, **meta)
    _write_lines(t, lines)
    return t


@transaction.atomic
def update_template(template, data):
    merged = {"kind": template.kind, "accounting_model": template.accounting_model, "name": template.name,
              "version": template.version, "valid_from": template.valid_from, "valid_to": template.valid_to,
              "is_placeholder": template.is_placeholder, "source_note": template.source_note, **data}
    meta = _clean_meta(template.company, merged, exclude_id=template.pk)
    for k, v in meta.items():
        setattr(template, k, v)
    template.save()
    return template


@transaction.atomic
def replace_lines(template, lines):
    lines = validate_lines(list(lines))
    template.lines.all().delete()
    _write_lines(template, lines)
    return template


def _write_lines(template, lines):
    objs = {}
    for i, ln in enumerate(lines):
        code = ln["code"].strip()
        objs[code] = StatementLine.objects.create(
            company=template.company, template=template, code=code, label=ln["label"].strip(),
            order=int(ln.get("order") if ln.get("order") not in (None, "") else (i + 1) * 10),
            side=ln.get("side") or "", role=ln.get("role") or "", formula=(ln.get("formula") or "").strip())
    for ln in lines:
        parent = (ln.get("parent") or "").strip()
        if parent:
            o = objs[ln["code"].strip()]
            o.parent = objs[parent]
            o.save(update_fields=["parent"])


# --------------------------------------------------------------------------- import / export
def template_to_dict(t):
    lines = list(t.lines.select_related("parent").order_by("order", "code"))
    return {"format": FORMAT_ID, "format_version": 1, "kind": t.kind, "accounting_model": t.accounting_model,
            "name": t.name, "version": t.version, "valid_from": t.valid_from.isoformat(),
            "valid_to": t.valid_to.isoformat() if t.valid_to else None, "is_placeholder": t.is_placeholder,
            "source_note": t.source_note,
            "lines": [{"code": l.code, "label": l.label, "order": l.order, "parent": l.parent.code if l.parent else "",
                       "side": l.side, "role": l.role, "formula": l.formula} for l in lines]}


def template_to_json(t):
    return json.dumps(template_to_dict(t), ensure_ascii=False, indent=2)


def lines_to_csv(t):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(CSV_HEADER)
    for l in template_to_dict(t)["lines"]:
        w.writerow([l[k] for k in CSV_HEADER])
    return "\ufeff" + out.getvalue()


def parse_lines_csv(text):
    text = text.lstrip("\ufeff")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    if not rows and not text.strip():
        raise LedgerError("Fichier CSV vide.")
    first = text.splitlines()[0].split(";") if text.strip() else []
    missing = [h for h in CSV_HEADER if h not in [c.strip() for c in first]]
    if missing:
        raise LedgerError(f"Colonnes manquantes dans le CSV : {', '.join(missing)}.")
    out = []
    for r in rows:
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        try:
            order = int(r["order"]) if r.get("order") else None
        except ValueError:
            raise LedgerError(f"Ordre invalide pour la ligne {r.get('code')}.")
        out.append({**r, "order": order})
    return out


def import_template(company, payload, *, fmt="json", meta=None):
    """All-or-nothing import. fmt='json': payload is the text of an exported template. fmt='csv': payload is the CSV of
    lines and `meta` carries kind/accounting_model/name/version/valid_from/valid_to."""
    if fmt == "csv":
        return create_template(company, meta or {}, parse_lines_csv(payload))
    try:
        data = json.loads(payload)
    except ValueError:
        raise LedgerError("JSON invalide.")
    if not isinstance(data, dict) or data.get("format") != FORMAT_ID:
        raise LedgerError("Ce fichier n'est pas un modèle d'état financier exporté par l'application.")
    if not isinstance(data.get("lines"), list) or not all(isinstance(x, dict) for x in data["lines"]):
        raise LedgerError("Liste de lignes invalide.")
    return create_template(company, data, data["lines"])


def active_template(company, kind, on_date, model=None):
    """Version in force on `on_date` for the company's accounting model (None when nothing is configured)."""
    model = model or company.accounting_model
    return (StatementTemplate.objects.filter(company=company, kind=kind, accounting_model=model, valid_from__lte=on_date)
            .filter(models_q_open(on_date)).order_by("-valid_from").first())


def models_q_open(on_date):
    from django.db.models import Q
    return Q(valid_to__isnull=True) | Q(valid_to__gte=on_date)
