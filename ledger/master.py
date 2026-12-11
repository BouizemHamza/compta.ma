"""Master-data rules: accounts, chart import, tiers, journals, TVA codes, accounting settings.
Business rules live here (not in views). Permissions are checked by the caller (API)."""
import csv
import io
import re
import unicodedata
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from .errors import LedgerError
from .models import (Account, Entry, EntryLine, Journal, LedgerSettings, TaxCode, ThirdParty, ZERO)

CODE_RE = re.compile(r"^\d{4,10}$")
TYPE_ALIASES = {
    "general": Account.Type.GENERAL, "generale": Account.Type.GENERAL, "": Account.Type.GENERAL,
    "client": Account.Type.TIERS_CLIENT, "tiers_client": Account.Type.TIERS_CLIENT,
    "fournisseur": Account.Type.TIERS_FOURNISSEUR, "tiers_fournisseur": Account.Type.TIERS_FOURNISSEUR,
    "banque": Account.Type.BANQUE, "caisse": Account.Type.CAISSE,
}
TRUE = {"1", "oui", "o", "true", "vrai", "x", "yes", "y"}
FALSE = {"0", "non", "n", "false", "faux", "", "no"}


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().strip()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def account_is_used(account):
    from django.db.models import Q
    from assets.models import Asset, AssetFamily, AssetSettings
    if (Asset.objects.filter(Q(asset_account=account) | Q(depreciation_account=account) | Q(expense_account=account)).exists()
            or AssetFamily.objects.filter(Q(asset_account=account) | Q(depreciation_account=account) | Q(expense_account=account)).exists()
            or AssetSettings.objects.filter(Q(disposal_proceeds_account=account) | Q(disposal_nbv_account=account)
                                            | Q(disposal_receivable_account=account)).exists()):
        return True
    return (EntryLine.objects.filter(account=account).exists() or ThirdParty.objects.filter(account=account).exists()
            or LedgerSettings.objects.filter(result_profit_account=account).exists()
            or LedgerSettings.objects.filter(result_loss_account=account).exists())


def account_balance(account):
    """Debit - credit over validated lines (all years)."""
    a = EntryLine.objects.filter(account=account, entry__status=Entry.Status.VALIDATED).aggregate(d=Sum("debit"), c=Sum("credit"))
    return (a["d"] or ZERO) - (a["c"] or ZERO)


# ------------------------------------------------------------------ accounts
@transaction.atomic
def create_account(company, code, label, account_type=Account.Type.GENERAL, is_reconcilable=False):
    code = str(code).strip()
    label = str(label).strip()
    if not label:
        raise LedgerError("L'intitulé est obligatoire.")
    if Account.objects.filter(company=company, code=code).exists():
        raise LedgerError(f"Le compte {code} existe déjà.")
    acc = Account(company=company, code=code, label=label, account_type=account_type, is_reconcilable=bool(is_reconcilable))
    acc.account_class = int(code[0]) if code[:1].isdigit() else 0
    acc.full_clean(exclude=["account_class"])
    acc.save()
    return acc


@transaction.atomic
def update_account(account, *, code=None, label=None, account_type=None, is_reconcilable=None, is_active=None,
                   default_analytic_section_id=None, set_default_section=False):
    account = Account.objects.select_for_update().get(pk=account.pk)
    used = account_is_used(account)
    if code is not None and str(code).strip() != account.code:
        if used:
            raise LedgerError("Ce compte est utilisé (écritures, tiers ou paramètres) : son numéro n'est plus modifiable.")
        if Account.objects.filter(company=account.company, code=str(code).strip()).exists():
            raise LedgerError(f"Le compte {code} existe déjà.")
        account.code = str(code).strip()
    if account_type is not None and account_type != account.account_type:
        if used:
            raise LedgerError("Ce compte est utilisé : son type n'est plus modifiable.")
        account.account_type = account_type
    if label is not None:
        if not str(label).strip():
            raise LedgerError("L'intitulé est obligatoire.")
        account.label = str(label).strip()
    if is_reconcilable is not None:
        account.is_reconcilable = bool(is_reconcilable)
    if is_active is not None and bool(is_active) != account.is_active:
        if not is_active and account_balance(account) != 0:
            raise LedgerError("Impossible de désactiver un compte dont le solde n'est pas nul.")
        account.is_active = bool(is_active)
    if set_default_section:
        if not default_analytic_section_id:
            account.default_analytic_section = None
        else:
            from .models import AnalyticSection
            sec = AnalyticSection.objects.filter(company=account.company, pk=default_analytic_section_id).first()
            if sec is None:
                raise LedgerError("Section analytique introuvable.")
            account.default_analytic_section = sec
    account.full_clean(exclude=["account_class"])
    account.save()
    return account


# --------------------------------------------------------------- chart import
def _decode(data):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise LedgerError("Encodage du fichier non reconnu (utilisez UTF-8).")


def read_table(filename, data):
    """CSV (',' ';' or tab) or XLSX -> list of dicts keyed by normalised header. Raises LedgerError."""
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        try:
            from openpyxl import load_workbook
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
            rows = [["" if c is None else (str(int(c)) if isinstance(c, float) and c.is_integer() else str(c)) for c in r]
                    for r in ws.iter_rows(values_only=True)]
        except Exception:
            raise LedgerError("Fichier Excel illisible.")
    elif name.endswith((".csv", ".txt")):
        text = _decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
    else:
        raise LedgerError("Format non supporté : utilisez un fichier .csv ou .xlsx.")
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if len(rows) < 2:
        raise LedgerError("Le fichier ne contient aucune ligne de données.")
    if len(rows) > 20001:
        raise LedgerError("Fichier trop volumineux (20 000 lignes maximum).")
    header = [_norm(h) for h in rows[0]]
    return [{**{header[i]: str(c).strip() for i, c in enumerate(r) if i < len(header)}, "_line": n}
            for n, r in enumerate(rows[1:], start=2)]


def _pick(row, *names):
    for n in names:
        if n in row:
            return row[n]
    return ""


def parse_chart_rows(filename, data):
    out = []
    for r in read_table(filename, data):
        out.append({"line": r["_line"], "code": re.sub(r"\s", "", _pick(r, "code", "compte", "numero", "n_compte", "numero_de_compte")),
                    "label": _pick(r, "label", "libelle", "intitule", "designation"),
                    "type": _pick(r, "type", "nature"),
                    "reconcilable": _pick(r, "reconcilable", "lettrable", "lettrage")})
    if out and not any(r["code"] for r in out):
        raise LedgerError("Colonne du numéro de compte introuvable (attendu : code, compte ou numero).")
    return out


def plan_chart_import(company, rows):
    """Dry run. Each item: line, code, label, action in create/update/unchanged/error, message, changes."""
    existing = {a.code: a for a in Account.objects.filter(company=company)}
    used = set(EntryLine.objects.filter(company=company).values_list("account__code", flat=True).distinct()) | \
        set(ThirdParty.objects.filter(company=company).values_list("account__code", flat=True))
    seen, plan = set(), []
    for r in rows:
        item = {"line": r["line"], "code": r["code"], "label": r["label"].strip(), "action": "", "message": "", "changes": []}
        t = TYPE_ALIASES.get(_norm(r["type"]))
        rec_raw = _norm(r["reconcilable"])
        if not CODE_RE.match(r["code"]):
            item.update(action="error", message="Code invalide (4 à 10 chiffres).")
        elif r["code"] in seen:
            item.update(action="error", message="Code en double dans le fichier.")
        elif not item["label"]:
            item.update(action="error", message="Intitulé manquant.")
        elif len(item["label"]) > 255:
            item.update(action="error", message="Intitulé trop long (255 caractères).")
        elif t is None:
            item.update(action="error", message=f"Type inconnu « {r['type']} » (general, client, fournisseur, banque, caisse).")
        elif rec_raw not in TRUE | FALSE:
            item.update(action="error", message=f"Valeur « lettrable » inconnue : {r['reconcilable']}.")
        else:
            rec = rec_raw in TRUE
            item.update(type=t, reconcilable=rec)
            acc = existing.get(r["code"])
            if acc is None:
                item["action"] = "create"
            else:
                ch = []
                if acc.label != item["label"]:
                    ch.append("intitulé")
                if acc.account_type != t:
                    ch.append("type")
                if acc.is_reconcilable != rec:
                    ch.append("lettrable")
                if "type" in ch and r["code"] in used:
                    item.update(action="error", message="Compte utilisé : type non modifiable.")
                elif ch:
                    item.update(action="update", changes=ch)
                else:
                    item["action"] = "unchanged"
        seen.add(r["code"])
        plan.append(item)
    return plan


def summarize(plan):
    c = {"create": 0, "update": 0, "unchanged": 0, "error": 0}
    for p in plan:
        c[p["action"]] += 1
    return c


@transaction.atomic
def apply_chart_import(company, rows):
    """All-or-nothing, idempotent: running the same file twice changes nothing the second time."""
    plan = plan_chart_import(company, rows)
    if any(p["action"] == "error" for p in plan):
        raise LedgerError("Le fichier contient des erreurs : corrigez-les puis réessayez (rien n'a été importé).")
    for p in plan:
        if p["action"] == "create":
            create_account(company, p["code"], p["label"], p["type"], p["reconcilable"])
        elif p["action"] == "update":
            acc = Account.objects.get(company=company, code=p["code"])
            update_account(acc, label=p["label"], account_type=p["type"], is_reconcilable=p["reconcilable"])
    return summarize(plan)


# ----------------------------------------------------------------- settings
def get_settings(company):
    s, _ = LedgerSettings.objects.get_or_create(company=company)
    return s


@transaction.atomic
def update_settings(company, *, result_profit_account=None, result_loss_account=None, client_account_prefix=None,
                    supplier_account_prefix=None, tiers_suffix_width=None, lettering_tolerance=None,
                    lettering_gain_account=None, lettering_loss_account=None,
                    fx_conversion_asset_account=None, fx_conversion_liability_account=None, fields=()):
    s = get_settings(company)

    def acc(code):
        if not code:
            return None
        a = Account.objects.filter(company=company, code=str(code).strip()).first()
        if a is None:
            raise LedgerError(f"Compte inconnu : {code}.")
        return a
    if "result_profit_account" in fields:
        s.result_profit_account = acc(result_profit_account)
    if "result_loss_account" in fields:
        s.result_loss_account = acc(result_loss_account)
    if "lettering_gain_account" in fields:
        s.lettering_gain_account = acc(lettering_gain_account)
    if "lettering_loss_account" in fields:
        s.lettering_loss_account = acc(lettering_loss_account)
    if "fx_conversion_asset_account" in fields:
        s.fx_conversion_asset_account = acc(fx_conversion_asset_account)
    if "fx_conversion_liability_account" in fields:
        s.fx_conversion_liability_account = acc(fx_conversion_liability_account)
    if lettering_tolerance is not None:
        try:
            s.lettering_tolerance = Decimal(str(lettering_tolerance).replace(",", "."))
        except Exception:
            raise LedgerError("Tolérance de lettrage invalide.")
    if client_account_prefix is not None:
        s.client_account_prefix = str(client_account_prefix).strip()
    if supplier_account_prefix is not None:
        s.supplier_account_prefix = str(supplier_account_prefix).strip()
    if tiers_suffix_width is not None:
        s.tiers_suffix_width = int(tiers_suffix_width)
    s.full_clean()
    s.save()
    return s


# -------------------------------------------------------------------- tiers
def next_tier_account_code(company, kind):
    s = get_settings(company)
    prefix = s.client_account_prefix if kind == ThirdParty.Kind.CLIENT else s.supplier_account_prefix
    width = s.tiers_suffix_width
    n = 0
    for code in Account.objects.filter(company=company, code__startswith=prefix).values_list("code", flat=True):
        if len(code) == len(prefix) + width and code[len(prefix):].isdigit():
            n = max(n, int(code[len(prefix):]))
    if n + 1 >= 10 ** width:
        raise LedgerError("Plage de numéros de tiers épuisée : augmentez le nombre de chiffres dans les paramètres comptables.")
    return f"{prefix}{n + 1:0{width}d}"


@transaction.atomic
def create_third_party(company, kind, name, *, ice="", identifiant_fiscal="", payment_term_days=60, account_code=None):
    name = str(name).strip()
    if kind not in ThirdParty.Kind.values:
        raise LedgerError("Type de tiers invalide (CLIENT ou FOURNISSEUR).")
    if not name:
        raise LedgerError("Le nom est obligatoire.")
    ice = str(ice or "").strip()
    if ice and ThirdParty.objects.filter(company=company, kind=kind, ice=ice).exists():
        raise LedgerError(f"Un tiers de ce type existe déjà avec l'ICE {ice}.")
    if ThirdParty.objects.filter(company=company, kind=kind, name__iexact=name).exists():
        raise LedgerError(f"Un tiers « {name} » existe déjà.")
    a_type = Account.Type.TIERS_CLIENT if kind == ThirdParty.Kind.CLIENT else Account.Type.TIERS_FOURNISSEUR
    if account_code:
        account = Account.objects.filter(company=company, code=str(account_code).strip()).first()
        if account is None:
            raise LedgerError(f"Compte inconnu : {account_code}.")
        if ThirdParty.objects.filter(account=account).exists():
            raise LedgerError("Ce compte auxiliaire est déjà attribué à un autre tiers.")
    else:
        account = create_account(company, next_tier_account_code(company, kind), name[:255], a_type, True)
    tp = ThirdParty(company=company, kind=kind, name=name, ice=ice, identifiant_fiscal=str(identifiant_fiscal or "").strip(),
                    payment_term_days=int(payment_term_days), account=account)
    tp.full_clean()
    tp.save()
    return tp


@transaction.atomic
def update_third_party(tp, *, name=None, ice=None, identifiant_fiscal=None, payment_term_days=None, is_active=None):
    tp = ThirdParty.objects.select_for_update().get(pk=tp.pk)
    if name is not None:
        if not str(name).strip():
            raise LedgerError("Le nom est obligatoire.")
        if ThirdParty.objects.filter(company=tp.company, kind=tp.kind, name__iexact=str(name).strip()).exclude(pk=tp.pk).exists():
            raise LedgerError(f"Un tiers « {name} » existe déjà.")
        tp.name = str(name).strip()
    if ice is not None:
        ice = str(ice).strip()
        if ice and ThirdParty.objects.filter(company=tp.company, kind=tp.kind, ice=ice).exclude(pk=tp.pk).exists():
            raise LedgerError(f"Un tiers de ce type existe déjà avec l'ICE {ice}.")
        tp.ice = ice
    if identifiant_fiscal is not None:
        tp.identifiant_fiscal = str(identifiant_fiscal).strip()
    if payment_term_days is not None:
        tp.payment_term_days = int(payment_term_days)
    if is_active is not None:
        tp.is_active = bool(is_active)
    tp.full_clean()
    tp.save()
    if name is not None and tp.account.label != tp.name:  # keep the auxiliary account label in step with the name
        tp.account.label = tp.name[:255]
        tp.account.save()
    return tp


def parse_tiers_rows(filename, data):
    out = []
    for r in read_table(filename, data):
        out.append({"line": r["_line"], "kind": _pick(r, "kind", "type", "nature"),
                    "name": _pick(r, "name", "nom", "raison_sociale", "designation"),
                    "ice": re.sub(r"\s", "", _pick(r, "ice")),
                    "if": _pick(r, "if", "identifiant_fiscal"),
                    "term": _pick(r, "payment_term_days", "delai", "delai_de_paiement", "delai_paiement")})
    return out


KIND_ALIASES = {"client": "CLIENT", "clients": "CLIENT", "c": "CLIENT", "fournisseur": "FOURNISSEUR",
                "fournisseurs": "FOURNISSEUR", "f": "FOURNISSEUR"}


def plan_tiers_import(company, rows):
    existing = {(t.kind, t.name.lower()) for t in ThirdParty.objects.filter(company=company)}
    existing_ice = {(t.kind, t.ice) for t in ThirdParty.objects.filter(company=company) if t.ice}
    plan, seen = [], set()
    for r in rows:
        kind = KIND_ALIASES.get(_norm(r["kind"]))
        item = {"line": r["line"], "kind": kind, "name": r["name"].strip(), "ice": r["ice"], "if": r["if"], "action": "create", "message": ""}
        try:
            term = int(r["term"]) if r["term"] else 60
        except ValueError:
            term = None
        item["term"] = term
        if kind is None:
            item.update(action="error", message="Type de tiers inconnu (client / fournisseur).")
        elif not item["name"]:
            item.update(action="error", message="Nom manquant.")
        elif r["ice"] and not re.match(r"^\d{15}$", r["ice"]):
            item.update(action="error", message="ICE invalide (15 chiffres).")
        elif term is None or not 0 <= term <= 999:
            item.update(action="error", message="Délai de paiement invalide.")
        elif (kind, item["name"].lower()) in existing or (r["ice"] and (kind, r["ice"]) in existing_ice):
            item.update(action="unchanged", message="Existe déjà (ignoré).")
        elif (kind, item["name"].lower()) in seen:
            item.update(action="error", message="Doublon dans le fichier.")
        seen.add((kind, item["name"].lower()))
        plan.append(item)
    return plan


@transaction.atomic
def apply_tiers_import(company, rows):
    plan = plan_tiers_import(company, rows)
    if any(p["action"] == "error" for p in plan):
        raise LedgerError("Le fichier contient des erreurs : corrigez-les puis réessayez (rien n'a été importé).")
    for p in plan:
        if p["action"] == "create":
            create_third_party(company, p["kind"], p["name"], ice=p["ice"], identifiant_fiscal=p["if"], payment_term_days=p["term"])
    return summarize(plan)


# ----------------------------------------------------------------- journals
@transaction.atomic
def save_journal(company, *, journal=None, code=None, name=None, journal_type=None, counterpart_code=None, set_counterpart=False):
    creating = journal is None
    j = Journal(company=company) if creating else Journal.objects.select_for_update().get(pk=journal.pk)
    if creating:
        code = str(code or "").strip().upper()
        if not re.match(r"^[A-Z0-9]{1,10}$", code):
            raise LedgerError("Code journal : 1 à 10 lettres ou chiffres.")
        if Journal.objects.filter(company=company, code=code).exists():
            raise LedgerError(f"Le journal {code} existe déjà.")
        if journal_type not in Journal.Type.values:
            raise LedgerError("Type de journal invalide.")
        j.code, j.journal_type = code, journal_type
    else:
        used = Entry.objects.filter(journal=j).exists()
        if code is not None and str(code).strip().upper() != j.code:
            if used:
                raise LedgerError("Ce journal contient des écritures : son code n'est plus modifiable.")
            j.code = str(code).strip().upper()
        if journal_type is not None and journal_type != j.journal_type:
            if used:
                raise LedgerError("Ce journal contient des écritures : son type n'est plus modifiable.")
            if journal_type not in Journal.Type.values:
                raise LedgerError("Type de journal invalide.")
            j.journal_type = journal_type
    if name is not None:
        j.name = str(name).strip()
    if not j.name:
        raise LedgerError("Le nom du journal est obligatoire.")
    if set_counterpart:
        if counterpart_code:
            acc = Account.objects.filter(company=company, code=str(counterpart_code).strip()).first()
            if acc is None:
                raise LedgerError(f"Compte de contrepartie inconnu : {counterpart_code}.")
            j.counterpart_account = acc
        else:
            j.counterpart_account = None
    j.full_clean()
    j.save()
    return j


@transaction.atomic
def delete_journal(journal):
    if Entry.objects.filter(journal=journal).exists():
        raise LedgerError("Ce journal contient des écritures : suppression impossible.")
    if journal.journal_type in (Journal.Type.OD, Journal.Type.A_NOUVEAUX):
        raise LedgerError("Les journaux OD et à-nouveaux sont nécessaires à la clôture : suppression impossible.")
    journal.delete()


# ---------------------------------------------------------------- tax codes
@transaction.atomic
def save_tax_code(company, *, tax_code=None, code=None, label=None, rate=None, kind=None, account_code=None,
                  set_account=False, valid_from=None, valid_to=None, set_dates=False, is_active=None):
    creating = tax_code is None
    t = TaxCode(company=company) if creating else TaxCode.objects.select_for_update().get(pk=tax_code.pk)
    used = (not creating) and EntryLine.objects.filter(tax_code=t).exists()
    if creating:
        code = str(code or "").strip().upper()
        if not code or len(code) > 20:
            raise LedgerError("Code TVA : 1 à 20 caractères.")
        if TaxCode.objects.filter(company=company, code=code).exists():
            raise LedgerError(f"Le code {code} existe déjà.")
        t.code = code
    elif code is not None and str(code).strip().upper() != t.code:
        raise LedgerError("Le code d'un code TVA n'est pas modifiable : créez un nouveau code.")
    if label is not None:
        t.label = str(label).strip()
    if rate is not None:
        new_rate = Decimal(str(rate))
        if used and new_rate != t.rate:
            raise LedgerError("Ce code est utilisé : le taux n'est plus modifiable. Fermez-le (fin de validité) et créez un nouveau code.")
        t.rate = new_rate
    if kind is not None:
        if used and kind != t.kind:
            raise LedgerError("Ce code est utilisé : sa nature n'est plus modifiable.")
        if kind not in TaxCode.Kind.values:
            raise LedgerError("Nature de code TVA invalide.")
        t.kind = kind
    if set_account:
        if account_code:
            acc = Account.objects.filter(company=company, code=str(account_code).strip()).first()
            if acc is None:
                raise LedgerError(f"Compte inconnu : {account_code}.")
            t.account = acc
        else:
            t.account = None
    if set_dates:
        t.valid_from, t.valid_to = valid_from, valid_to
    if is_active is not None:
        t.is_active = bool(is_active)
    if not t.label or t.rate is None or not t.kind:
        raise LedgerError("Libellé, taux et nature sont obligatoires.")
    t.full_clean()
    t.save()
    return t


@transaction.atomic
def delete_tax_code(tax_code):
    if EntryLine.objects.filter(tax_code=tax_code).exists():
        raise LedgerError("Ce code est utilisé par des écritures : désactivez-le ou fermez sa validité.")
    tax_code.delete()


def validation_messages(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
