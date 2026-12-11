"""Fixed-asset rules: plan generation, yearly dotations, disposal. Views never contain these rules.

Plan periods
  * period 0 starts at the in-service date and ends at the end of the fiscal year containing it;
    every following period is the next 12 months (a month-end stays a month-end). Posting a fiscal year takes the
    plan lines whose period_end falls inside it.
  * annual amount = (acquisition value - residual value) / duration. The first period is prorated by the company
    convention (FULL_YEAR, MONTHS_12, DAYS_365); with a prorata the plan has duration + 1 periods.
  * every period is rounded to the cent (ROUND_HALF_UP) and the LAST period is the remainder, so the sum of the plan
    equals the depreciable base to the cent.
Posting: one DRAFT entry per asset and fiscal year (journal OD, source IMMO, source_ref '<asset>:<fy>'), idempotent;
the user validates it. A plan can be regenerated only while no dotation is validated and no period is in a closed
year. Disposal posts one DRAFT entry and stops all later dotations."""
import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from core import audit
from core.models import permissions_for
from core.context import current_user
from ledger.errors import LedgerError
from ledger.models import Account, Entry, EntryLine, FiscalYear, Journal, ZERO
from ledger.services import create_entry, delete_draft_entry, fiscal_year_for

from .models import Asset, AssetFamily, AssetSettings, DepreciationLine

CENT = Decimal("0.01")


def q(x):
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def settings_for(company):
    return AssetSettings.objects.get_or_create(company=company)[0]


# ------------------------------------------------------------------ pure plan computation
def add_year(d):
    """Same day next year; a month-end stays a month-end; 29 Feb -> 28 Feb."""
    y = d.year + 1
    if d.day == calendar.monthrange(d.year, d.month)[1]:
        return date(y, d.month, calendar.monthrange(y, d.month)[1])
    try:
        return d.replace(year=y)
    except ValueError:
        return date(y, d.month, 28)


def first_period_fraction(start, end, convention):
    if convention == AssetSettings.Prorata.FULL_YEAR:
        return Decimal(1)
    if convention == AssetSettings.Prorata.MONTHS_12:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        return min(Decimal(months) / Decimal(12), Decimal(1))
    if convention == AssetSettings.Prorata.DAYS_365:
        return min(Decimal((end - start).days + 1) / Decimal(365), Decimal(1))
    raise LedgerError("Convention de prorata inconnue.")


def compute_plan(base, duration, in_service, first_end, convention):
    """-> [(period_start, period_end, amount)]. Sum of amounts == base exactly."""
    if base <= 0:
        raise LedgerError("La base amortissable doit être positive.")
    if duration < 1:
        raise LedgerError("La durée doit être d'au moins 1 an.")
    f0 = first_period_fraction(in_service, first_end, convention)
    n = duration if f0 == 1 else duration + 1
    annual = Decimal(base) / Decimal(duration)
    out, start, end, total = [], in_service, first_end, ZERO
    for i in range(n):
        if i == n - 1:
            amount = Decimal(base) - total
        else:
            amount = q(annual * (f0 if i == 0 else 1))
        out.append((start, end, q(amount)))
        total += q(amount)
        start, end = end + timedelta(days=1), add_year(end)
    if any(a < 0 for _, _, a in out):
        raise LedgerError("Plan incohérent (montant négatif) : vérifiez durée et valeurs.")
    return out


# ------------------------------------------------------------------ helpers
def _require(user, company, perm):
    user = user or current_user()
    if user is not None and perm not in permissions_for(user, company):
        raise LedgerError("Droit insuffisant.")


def _validated(line):
    return line.entry_id is not None and line.entry.status == Entry.Status.VALIDATED


def _renumber(asset):
    cum = ZERO
    for l in asset.plan.order_by("year_index"):
        cum += l.amount
        if l.cumulative != cum:
            l.cumulative = cum
            l.save(update_fields=["cumulative"])


def _account(company, code, what):
    a = Account.objects.filter(company=company, code=str(code or "").strip()).first()
    if a is None:
        raise LedgerError(f"Compte {what} introuvable : {code}.")
    return a


def _od_journal(company):
    j = Journal.objects.filter(company=company, journal_type=Journal.Type.OD).first()
    if j is None:
        raise LedgerError("Aucun journal d'opérations diverses (OD).")
    return j


# ------------------------------------------------------------------ settings and families
@transaction.atomic
def update_settings(company, *, prorata_convention=None, proceeds=None, nbv=None, receivable=None, fields=()):
    s = settings_for(company)
    if prorata_convention is not None:
        if prorata_convention not in AssetSettings.Prorata.values:
            raise LedgerError("Convention de prorata invalide.")
        s.prorata_convention = prorata_convention
    for name, code, attr in (("disposal_proceeds_account", proceeds, "disposal_proceeds_account"),
                             ("disposal_nbv_account", nbv, "disposal_nbv_account"),
                             ("disposal_receivable_account", receivable, "disposal_receivable_account")):
        if name in fields:
            setattr(s, attr, _account(company, code, "de cession") if str(code or "").strip() else None)
    s.full_clean()
    s.save()
    return s


@transaction.atomic
def save_family(company, *, family=None, code=None, label=None, default_method=None, default_duration_years=None,
                asset_account=None, depreciation_account=None, expense_account=None, valid_from=None, valid_to=None,
                is_active=None, fields=()):
    new = family is None
    if new:
        family = AssetFamily(company=company)
        if not str(code or "").strip():
            raise LedgerError("Le code de la famille est obligatoire.")
        family.code = str(code).strip()
    elif code is not None and str(code).strip() != family.code and family.assets.exists():
        raise LedgerError("Cette famille est utilisée : son code n'est plus modifiable.")
    elif code is not None:
        family.code = str(code).strip()
    if label is not None:
        family.label = str(label).strip()
    if not family.label:
        raise LedgerError("L'intitulé est obligatoire.")
    if default_method is not None:
        if default_method not in AssetFamily.Method.values:
            raise LedgerError("Méthode invalide.")
        family.default_method = default_method
    if "default_duration_years" in fields:
        family.default_duration_years = int(default_duration_years) if default_duration_years not in (None, "") else None
    for name, val in (("asset_account", asset_account), ("depreciation_account", depreciation_account),
                      ("expense_account", expense_account)):
        if name in fields:
            setattr(family, name, _account(company, val, name) if str(val or "").strip() else None)
    if valid_from is not None:
        family.valid_from = valid_from
    if "valid_to" in fields:
        family.valid_to = valid_to
    if is_active is not None:
        family.is_active = bool(is_active)
    if family.valid_from is None:
        raise LedgerError("La date de début est obligatoire.")
    if AssetFamily.objects.filter(company=company, code=family.code, valid_from=family.valid_from).exclude(pk=family.pk).exists():
        raise LedgerError("Cette version de famille existe déjà (même code et même date de début).")
    family.full_clean()
    family.save()
    return family


@transaction.atomic
def delete_family(family):
    if family.assets.exists():
        raise LedgerError("Cette famille est utilisée par des immobilisations : désactivez-la plutôt.")
    family.delete()


# ------------------------------------------------------------------ assets
PLAN_FIELDS = {"acquisition_value", "residual_value", "duration_years", "in_service_date", "method"}


def _check_method(method):
    if method != AssetFamily.Method.LINEAIRE:
        raise LedgerError("Le mode dégressif n'est pas disponible : les coefficients légaux n'ont pas été fournis "
                          "(voir OPEN_QUESTIONS).")


def _first_end(company, in_service):
    try:
        return fiscal_year_for(company, in_service).end_date
    except LedgerError:
        raise LedgerError("Aucun exercice ne couvre la date de mise en service : créez l'exercice d'abord.")


@transaction.atomic
def create_asset(company, *, code, label, family, acquisition_date, in_service_date, acquisition_value,
                 residual_value=ZERO, duration_years=None, method=None, asset_account=None, depreciation_account=None,
                 expense_account=None, purchase_line=None, notes="", user=None):
    _require(user, company, "write")
    code = str(code or "").strip()
    if not code:
        raise LedgerError("Le code est obligatoire.")
    if Asset.objects.filter(company=company, code=code).exists():
        raise LedgerError(f"Le code {code} existe déjà.")
    if family.company_id != company.id:
        raise LedgerError("Famille d'une autre société.")
    if not family.is_active:
        raise LedgerError("Cette famille est inactive.")
    if not (family.valid_from <= in_service_date and (family.valid_to is None or in_service_date <= family.valid_to)):
        raise LedgerError("Cette version de famille n'est pas valable à la date de mise en service.")
    method = method or family.default_method
    _check_method(method)
    duration = int(duration_years or family.default_duration_years or 0)
    if duration < 1:
        raise LedgerError("Indiquez la durée d'amortissement (ans) : la famille n'en propose pas.")
    acc = {}
    for key, given, fam in (("asset_account", asset_account, family.asset_account),
                            ("depreciation_account", depreciation_account, family.depreciation_account),
                            ("expense_account", expense_account, family.expense_account)):
        a = given if isinstance(given, Account) else (_account(company, given, key) if str(given or "").strip() else fam)
        if a is None:
            raise LedgerError(f"Compte manquant ({key}) : ni la fiche ni la famille ne le définissent.")
        acc[key] = a
    if purchase_line is not None:
        if purchase_line.company_id != company.id:
            raise LedgerError("Ligne d'écriture d'une autre société.")
        if Asset.objects.filter(purchase_line=purchase_line).exists():
            raise LedgerError("Une fiche existe déjà pour cette ligne d'écriture.")
        if purchase_line.entry.status != Entry.Status.VALIDATED or purchase_line.debit <= 0 or purchase_line.account.account_class != 2:
            raise LedgerError("La ligne doit être un débit validé sur un compte de classe 2.")
    asset = Asset(company=company, code=code, label=str(label or "").strip(), family=family,
                  acquisition_date=acquisition_date, in_service_date=in_service_date,
                  acquisition_value=q(acquisition_value), residual_value=q(residual_value or 0), method=method,
                  duration_years=duration, purchase_line=purchase_line,
                  purchase_entry=purchase_line.entry if purchase_line else None, notes=notes, **acc)
    if not asset.label:
        raise LedgerError("Le libellé est obligatoire.")
    asset.full_clean()
    asset.save()
    _build_plan(asset)
    audit.log("PLAN_GENERATE", asset, after={"periods": asset.plan.count()}, company=company)
    return asset


def _build_plan(asset):
    conv = settings_for(asset.company).prorata_convention
    plan = compute_plan(asset.depreciable_base, asset.duration_years, asset.in_service_date,
                        _first_end(asset.company, asset.in_service_date), conv)
    asset.plan.all().delete()
    cum = ZERO
    for i, (s, e, a) in enumerate(plan):
        cum += a
        DepreciationLine.objects.create(asset=asset, year_index=i, period_start=s, period_end=e, amount=a, cumulative=cum)


def _plan_lock_check(asset):
    lines = list(asset.plan.select_related("entry"))
    if any(_validated(l) for l in lines):
        raise LedgerError("Une dotation est déjà validée : le plan ne peut plus être régénéré.")
    for l in lines:
        if l.entry_id:
            fy = FiscalYear.objects.filter(company=asset.company, start_date__lte=l.period_end, end_date__gte=l.period_end).first()
            if fy is not None and fy.status != FiscalYear.Status.OPEN:
                raise LedgerError("Un exercice clôturé contient une dotation de cette fiche : plan non modifiable.")
    return lines


@transaction.atomic
def regenerate_plan(asset, user=None):
    _require(user, asset.company, "write")
    asset = Asset.objects.select_for_update().get(pk=asset.pk)
    if asset.status != Asset.Status.ACTIF:
        raise LedgerError("Cette immobilisation est sortie du patrimoine.")
    lines = _plan_lock_check(asset)
    for l in lines:                      # draft dotations are stale once the plan changes
        if l.entry_id:
            delete_draft_entry(l.entry, user=user)
    _build_plan(asset)
    audit.log("PLAN_GENERATE", asset, after={"periods": asset.plan.count()}, company=asset.company)
    return asset


@transaction.atomic
def update_asset(asset, *, user=None, **changes):
    _require(user, asset.company, "write")
    asset = Asset.objects.select_for_update().get(pk=asset.pk)
    posted = any(_validated(l) for l in asset.plan.select_related("entry"))
    editable_always = {"label", "notes"}
    touched = set()
    for k, v in changes.items():
        if k in ("label", "notes", "residual_value", "acquisition_value", "duration_years", "in_service_date", "method",
                 "acquisition_date"):
            if k in ("acquisition_value", "residual_value"):
                v = q(v)
            if k == "duration_years":
                v = int(v)
            if getattr(asset, k) != v:
                touched.add(k)
            setattr(asset, k, v)
        else:
            raise LedgerError(f"Champ non modifiable : {k}.")
    if posted and (touched - editable_always):
        raise LedgerError("Des dotations sont validées : seuls le libellé et les notes sont modifiables.")
    if asset.status != Asset.Status.ACTIF and (touched - editable_always):
        raise LedgerError("Cette immobilisation est sortie du patrimoine.")
    if "method" in touched:
        _check_method(asset.method)
    asset.full_clean()
    asset.save()
    if touched & (PLAN_FIELDS):
        regenerate_plan(asset, user=user)
    return asset


@transaction.atomic
def delete_asset(asset, user=None):
    _require(user, asset.company, "write")
    if asset.plan.filter(entry__isnull=False).exists() or asset.status != Asset.Status.ACTIF:
        raise LedgerError("Cette fiche a des écritures ou est sortie du patrimoine : elle ne peut pas être supprimée.")
    asset.delete()


# ------------------------------------------------------------------ yearly dotations
def dotation_rows(company, fy, asset_ids=None):
    """Preview: one row per ACTIF asset having a plan period ending in the fiscal year."""
    qs = (DepreciationLine.objects.filter(asset__company=company, asset__status=Asset.Status.ACTIF,
                                          period_end__gte=fy.start_date, period_end__lte=fy.end_date)
          .select_related("asset", "entry").order_by("asset__code"))
    if asset_ids:
        qs = qs.filter(asset_id__in=asset_ids)
    rows = []
    for l in qs:
        earlier = l.asset.plan.filter(period_end__lt=fy.start_date)
        missing = any(not _validated(x) for x in earlier.select_related("entry"))
        status = "VALIDATED" if _validated(l) else ("DRAFT" if l.entry_id else "TODO")
        rows.append({"line": l, "asset": l.asset, "amount": l.amount, "status": status, "earlier_unposted": missing})
    return rows


@transaction.atomic
def generate_year_dotations(company, fy, user=None, asset_ids=None):
    """Create (or reuse) the DRAFT dotation entry of each asset for the fiscal year. Idempotent."""
    _require(user, company, "write")
    if fy.company_id != company.id:
        raise LedgerError("Exercice d'une autre société.")
    if fy.status != FiscalYear.Status.OPEN:
        raise LedgerError("L'exercice n'est pas ouvert : les dotations ne peuvent plus être comptabilisées.")
    journal = _od_journal(company)
    created = reused = 0
    for r in dotation_rows(company, fy, asset_ids):
        line, asset = r["line"], r["asset"]
        if line.amount <= 0:
            continue
        ref = f"{asset.id}:{fy.id}"
        had = Entry.objects.filter(company=company, source_module=Entry.Source.IMMO, source_ref=ref).exists()
        label = f"Dotation {asset.code} {fy.end_date:%Y}"
        e = create_entry(company, journal, min(max(line.period_end, fy.start_date), fy.end_date),
                         f"Dotation aux amortissements - {asset.code} {asset.label}",
                         [{"account": asset.expense_account, "debit": line.amount, "label": label},
                          {"account": asset.depreciation_account, "credit": line.amount, "label": label}],
                         source_module=Entry.Source.IMMO, source_ref=ref, document_ref=asset.code, user=user)
        if line.entry_id != e.pk:
            line.entry = e
            line.save(update_fields=["entry"])
        created, reused = (created, reused + 1) if had else (created + 1, reused)
    audit.log("DOTATIONS_POST", company, after={"fiscal_year": str(fy.pk), "created": created, "reused": reused}, company=company)
    return {"created": created, "reused": reused}


# ------------------------------------------------------------------ disposal
@transaction.atomic
def dispose_asset(asset, *, disposal_date, price=ZERO, kind="CESSION", user=None):
    """Sell (CESSION) or scrap (REBUT) an asset: complementary dotation up to the date (pro rata of days in the
    period), exit of the gross value and accumulated depreciation, VNA, and the sale. ONE draft OD entry."""
    _require(user, asset.company, "write")
    asset = Asset.objects.select_for_update().get(pk=asset.pk)
    company = asset.company
    if asset.status != Asset.Status.ACTIF:
        raise LedgerError("Cette immobilisation est déjà sortie du patrimoine.")
    if kind not in ("CESSION", "REBUT"):
        raise LedgerError("Type de sortie invalide.")
    price = q(price or 0)
    if price < 0 or (kind == "REBUT" and price != 0):
        raise LedgerError("Prix de cession invalide (une mise au rebut n'a pas de prix).")
    if disposal_date < asset.in_service_date:
        raise LedgerError("La sortie précède la mise en service.")
    cfg = settings_for(company)
    lines = list(asset.plan.select_related("entry").order_by("year_index"))
    cur = next((l for l in lines if l.period_start <= disposal_date <= l.period_end), None)
    prior = [l for l in lines if l.period_end < disposal_date and l is not cur]
    if any(not _validated(l) for l in prior):
        raise LedgerError("Comptabilisez et validez d'abord les dotations des périodes précédentes.")
    if cur is not None and cur.entry_id:
        raise LedgerError("La dotation de la période de sortie est déjà comptabilisée : supprimez ce brouillon "
                          "(ou contre-passez-la) avant de comptabiliser la sortie.")
    comp = ZERO
    if cur is not None:
        total_days = (cur.period_end - cur.period_start).days + 1
        done = (disposal_date - cur.period_start).days + 1
        comp = cur.amount if disposal_date == cur.period_end else q(cur.amount * Decimal(done) / Decimal(total_days))
    accumulated = sum((l.amount for l in prior), ZERO) + comp
    value = asset.acquisition_value
    nbv = value - accumulated
    if nbv > 0 and cfg.disposal_nbv_account is None:
        raise LedgerError("Choisissez le compte de valeur nette d'amortissement (paramètres des immobilisations).")
    if price > 0 and (cfg.disposal_proceeds_account is None or cfg.disposal_receivable_account is None):
        raise LedgerError("Choisissez les comptes produit de cession et créances sur cessions (paramètres des immobilisations).")
    txt = f"Sortie {asset.code} {asset.label}"
    out = []
    if comp > 0:
        out += [{"account": asset.expense_account, "debit": comp, "label": f"Dotation complémentaire {asset.code}"},
                {"account": asset.depreciation_account, "credit": comp, "label": f"Dotation complémentaire {asset.code}"}]
    if accumulated > 0:
        out.append({"account": asset.depreciation_account, "debit": accumulated, "label": f"Amortissements cumulés {asset.code}"})
    if nbv > 0:
        out.append({"account": cfg.disposal_nbv_account, "debit": nbv, "label": f"VNA {asset.code}"})
    out.append({"account": asset.asset_account, "credit": value, "label": f"Sortie de l'immobilisation {asset.code}"})
    if price > 0:
        out += [{"account": cfg.disposal_receivable_account, "debit": price, "label": f"Prix de cession {asset.code}"},
                {"account": cfg.disposal_proceeds_account, "credit": price, "label": f"Produit de cession {asset.code}"}]
    entry = create_entry(company, _od_journal(company), disposal_date, txt, out, source_module=Entry.Source.IMMO,
                         source_ref=f"{asset.id}:disposal", document_ref=asset.code, user=user)
    asset.status = Asset.Status.CEDE if kind == "CESSION" else Asset.Status.REFORME
    asset.disposal_date, asset.disposal_price = disposal_date, price
    asset.save()
    for l in lines:                       # no dotation after the disposal date
        if l.period_start > disposal_date:
            l.delete()
    if cur is not None:
        if comp > 0:
            cur.amount, cur.period_end, cur.entry = comp, disposal_date, entry
            cur.save()
        else:
            cur.delete()
    _renumber(asset)
    audit.log("DISPOSAL", asset, after={"date": str(disposal_date), "price": str(price), "complement": str(comp),
                                        "accumulated": str(accumulated), "nbv": str(nbv)}, company=company)
    return entry
