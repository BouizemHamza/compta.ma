"""Cabinet-wide operational dashboard across all accessible client companies.

Aggregates in O(1) grouped queries (no N+1):
- Pending INEO documents (RECEIVED + IN_TREATMENT)
- Unvalidated accounting draft entries
- Current/upcoming TVA declaration deadline & filing status (monthly or quarterly)
- Current month payroll status (STRICTLY gated by per-company 'payroll' permission)
"""
import calendar
from datetime import date

from django.db.models import Count, Q

from core.models import Company, companies_for, permissions_for
from ineo.models import Document
from ledger.models import Entry
from payroll.models import Employee, PayrollPeriod
from tva.models import TvaDeclaration

DEFAULT_TVA_DUE_DAY = 20  # Moroccan DGI standard filing deadline (20th of the following month; informational)


def current_tva_deadline(periodicity: str, as_of: date, due_day: int = DEFAULT_TVA_DUE_DAY) -> dict:
    """Return the most recently completed TVA period and its indicative filing due date as of `as_of`."""
    if periodicity == Company.TvaPeriodicity.TRIMESTRIEL:
        cur_q = (as_of.month - 1) // 3  # 0..3
        if cur_q == 0:
            py, pq = as_of.year - 1, 4
        else:
            py, pq = as_of.year, cur_q
        m0 = (pq - 1) * 3 + 1
        m_end = m0 + 2
        start = date(py, m0, 1)
        end = date(py, m_end, calendar.monthrange(py, m_end)[1])
        due_y, due_m = (py + 1, 1) if m_end == 12 else (py, m_end + 1)
        due = date(due_y, due_m, min(due_day, calendar.monthrange(due_y, due_m)[1]))
        label = f"T{pq} {py}"
    else:
        if as_of.month == 1:
            py, pm = as_of.year - 1, 12
        else:
            py, pm = as_of.year, as_of.month - 1
        start = date(py, pm, 1)
        end = date(py, pm, calendar.monthrange(py, pm)[1])
        due_y, due_m = (py + 1, 1) if pm == 12 else (py, pm + 1)
        due = date(due_y, due_m, min(due_day, calendar.monthrange(due_y, due_m)[1]))
        label = f"{pm:02d}/{py}"
    return {
        "period_label": label,
        "period_start": start,
        "period_end": end,
        "due_date": due,
        "days_remaining": (due - as_of).days,
    }


def build_cabinet_dashboard(user, as_of: date | None = None) -> dict | None:
    """Build multi-company dashboard for `user`. Returns None when user has no 'read' access anywhere."""
    ref_date = as_of or date.today()
    all_cos = list(companies_for(user).select_related("cabinet").order_by("name"))
    readable = []
    perms_by_cid = {}
    for c in all_cos:
        perms = permissions_for(user, c)
        if "read" in perms:
            readable.append(c)
            perms_by_cid[c.id] = perms

    if not readable:
        return None

    cids = [c.id for c in readable]

    # 1. Pending INEO documents per company (1 query)
    doc_counts = {
        row["company_id"]: row
        for row in Document.objects.filter(
            company_id__in=cids, status__in=[Document.Status.RECEIVED, Document.Status.IN_TREATMENT]
        )
        .values("company_id")
        .annotate(
            received=Count("id", filter=Q(status=Document.Status.RECEIVED)),
            in_treatment=Count("id", filter=Q(status=Document.Status.IN_TREATMENT)),
        )
    }

    # 2. Draft accounting entries per company (1 query)
    draft_counts = {
        row["company_id"]: row["n"]
        for row in Entry.objects.filter(company_id__in=cids, status=Entry.Status.DRAFT)
        .values("company_id")
        .annotate(n=Count("id"))
    }

    # 3. TVA deadline & declaration status per company (1 query)
    deadlines = {c.id: current_tva_deadline(c.tva_periodicity, ref_date) for c in readable}
    needed_starts = {dl["period_start"] for dl in deadlines.values()}
    tva_map = {
        (d.company_id, d.period_start): d
        for d in TvaDeclaration.objects.filter(company_id__in=cids, period_start__in=needed_starts).only(
            "id", "company_id", "period_start", "status", "tva_due", "credit_carried"
        )
    }

    # 4. Payroll status — ONLY for companies where user has 'payroll' permission (2 grouped queries)
    payroll_cids = [c.id for c in readable if "payroll" in perms_by_cid[c.id]]
    emp_counts = (
        {
            row["company_id"]: row["n"]
            for row in Employee.objects.filter(company_id__in=payroll_cids, is_active=True)
            .values("company_id")
            .annotate(n=Count("id"))
        }
        if payroll_cids
        else {}
    )
    period_map = (
        {
            p.company_id: p
            for p in PayrollPeriod.objects.filter(
                company_id__in=payroll_cids, year=ref_date.year, month=ref_date.month
            ).only("id", "company_id", "year", "month", "status")
        }
        if payroll_cids
        else {}
    )
    latest_period_map = {}
    if payroll_cids:
        for p in PayrollPeriod.objects.filter(company_id__in=payroll_cids).order_by("company_id", "-year", "-month").only(
            "id", "company_id", "year", "month", "status"
        ):
            latest_period_map.setdefault(p.company_id, p)

    rows = []
    totals = {
        "companies_count": len(readable),
        "total_pending_docs": 0,
        "total_drafts": 0,
        "tva_overdue": 0,
        "tva_due_soon": 0,
        "tva_pending": 0,
        "payroll_pending": 0,
    }

    for c in readable:
        dc = doc_counts.get(c.id, {})
        rec = dc.get("received", 0)
        tr = dc.get("in_treatment", 0)
        pending_total = rec + tr
        drafts = draft_counts.get(c.id, 0)

        dl = deadlines[c.id]
        decl = tva_map.get((c.id, dl["period_start"]))
        tva_status = decl.status if decl else "NOT_STARTED"
        if tva_status == TvaDeclaration.Status.FILED:
            urgency = "OK"
        elif dl["days_remaining"] < 0:
            urgency = "OVERDUE"
        elif dl["days_remaining"] <= 7:
            urgency = "SOON"
        else:
            urgency = "UPCOMING"

        if urgency == "OVERDUE":
            totals["tva_overdue"] += 1
        elif urgency == "SOON":
            totals["tva_due_soon"] += 1
        if tva_status != TvaDeclaration.Status.FILED:
            totals["tva_pending"] += 1

        if "payroll" in perms_by_cid[c.id]:
            active_emps = emp_counts.get(c.id, 0)
            cur_p = period_map.get(c.id)
            lat_p = latest_period_map.get(c.id)
            if cur_p is not None:
                p_status = cur_p.status
                p_label = f"{cur_p.month:02d}/{cur_p.year}"
            elif active_emps > 0:
                p_status = "NOT_STARTED"
                p_label = f"{ref_date.month:02d}/{ref_date.year}"
            else:
                p_status = "NO_EMPLOYEES"
                p_label = f"{lat_p.month:02d}/{lat_p.year}" if lat_p else ""
            payroll_info = {
                "restricted": False,
                "active_employees": active_emps,
                "period_label": p_label,
                "status": p_status,
                "latest_period_label": f"{lat_p.month:02d}/{lat_p.year}" if lat_p else "",
                "latest_period_status": lat_p.status if lat_p else "",
            }
            if active_emps > 0 and p_status not in (PayrollPeriod.Status.POSTED, "NO_EMPLOYEES"):
                totals["payroll_pending"] += 1
        else:
            payroll_info = {"restricted": True, "active_employees": None, "period_label": "", "status": "RESTRICTED"}

        totals["total_pending_docs"] += pending_total
        totals["total_drafts"] += drafts

        needs_attention = (
            pending_total > 0
            or drafts > 0
            or urgency in ("OVERDUE", "SOON")
            or (not payroll_info["restricted"] and (payroll_info["active_employees"] or 0) > 0 and payroll_info["status"] != PayrollPeriod.Status.POSTED)
        )

        rows.append({
            "id": str(c.id),
            "name": c.name,
            "ice": c.ice,
            "cabinet_name": c.cabinet.name if c.cabinet_id else "",
            "tva_regime": c.tva_regime,
            "tva_periodicity": c.tva_periodicity,
            "tva_only": c.tva_only,
            "pending_docs": {"received": rec, "in_treatment": tr, "total": pending_total},
            "drafts": drafts,
            "tva": {
                "period_label": dl["period_label"],
                "period_start": dl["period_start"].isoformat(),
                "period_end": dl["period_end"].isoformat(),
                "due_date": dl["due_date"].isoformat(),
                "days_remaining": dl["days_remaining"],
                "status": tva_status,
                "urgency": urgency,
                "tva_due": f"{decl.tva_due:.2f}" if decl else None,
            },
            "payroll": payroll_info,
            "needs_attention": needs_attention,
        })

    return {
        "as_of": ref_date.isoformat(),
        "summary": totals,
        "companies": rows,
    }
