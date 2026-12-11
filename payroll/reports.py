"""Payroll reports (Step 3 format -> CSV/XLSX/PDF via ledger.exports) and Bulletin de paie PDF."""
import io
from decimal import Decimal

from ledger.models import ZERO
from ledger.reports import _col

from . import services as svc


def journal_de_paie(company, period):
    cols = [
        _col("matricule", "Matricule"), _col("employee", "Salarié"),
        _col("gross", "Brut", "money"), _col("cnss", "CNSS sal.", "money"),
        _col("amo", "AMO sal.", "money"), _col("cimr", "CIMR sal.", "money"),
        _col("net_taxable", "Net imposable", "money"), _col("ir", "IR", "money"),
        _col("advances", "Avances", "money"), _col("net", "Net à payer", "money"),
        _col("employer_cost", "Coût employeur", "money"),
    ]
    rows = []
    tots = {k: ZERO for k in ("gross", "cnss", "amo", "cimr", "net_taxable", "ir", "advances", "net", "employer_cost")}
    for s in period.payslips.select_related("employee").order_by("employee__last_name", "employee__first_name"):
        r = {"matricule": s.employee.matricule, "employee": s.employee.full_name,
             "gross": s.gross_salary, "cnss": s.cnss_employee, "amo": s.amo_employee, "cimr": s.cimr_employee,
             "net_taxable": s.net_taxable, "ir": s.ir_net, "advances": s.advances_deducted,
             "net": s.net_to_pay, "employer_cost": s.employer_cost}
        rows.append(r)
        for k in tots:
            tots[k] += r[k]
    return {"title": f"Journal de paie — {period.month:02d}/{period.year}",
            "subtitle": f"Période du {period.start_date:%d/%m/%Y} au {period.end_date:%d/%m/%Y}",
            "columns": cols, "rows": rows, "totals": tots, "meta": {}}


def etat_recapitulatif(company, period):
    slips = list(period.payslips.all())
    tot = lambda attr: sum((getattr(s, attr) for s in slips), ZERO)
    cnss_e, cnss_p, af_p = tot("cnss_employee"), tot("cnss_employer"), tot("af_employer")
    amo_e, amo_p, tfp_p = tot("amo_employee"), tot("amo_employer"), tot("tfp_employer")
    cimr_e, cimr_p = tot("cimr_employee"), tot("cimr_employer")
    cols = [_col("item", "Rubrique"), _col("employee", "Part salariale", "money"),
            _col("employer", "Part patronale", "money"), _col("total", "Total", "money")]
    rows = [
        {"item": "Salaires bruts globaux", "employee": tot("gross_salary"), "employer": ZERO, "total": tot("gross_salary")},
        {"item": "CNSS (Prestations sociales)", "employee": cnss_e, "employer": cnss_p, "total": cnss_e + cnss_p},
        {"item": "Allocations familiales", "employee": ZERO, "employer": af_p, "total": af_p},
        {"item": "AMO", "employee": amo_e, "employer": amo_p, "total": amo_e + amo_p},
        {"item": "TFP", "employee": ZERO, "employer": tfp_p, "total": tfp_p},
        {"item": "CIMR", "employee": cimr_e, "employer": cimr_p, "total": cimr_e + cimr_p},
        {"item": "Impôt sur le revenu (IR)", "employee": tot("ir_net"), "employer": ZERO, "total": tot("ir_net")},
        {"item": "Avances & retenues", "employee": tot("advances_deducted"), "employer": ZERO, "total": tot("advances_deducted")},
        {"item": "Net à payer aux salariés", "employee": tot("net_to_pay"), "employer": ZERO, "total": tot("net_to_pay"), "_kind": "total"},
        {"item": "Coût total employeur", "employee": ZERO, "employer": tot("employer_cost"), "total": tot("employer_cost"), "_kind": "total"},
    ]
    return {"title": f"État récapitulatif de paie — {period.month:02d}/{period.year}",
            "subtitle": f"{len(slips)} bulletin(s)", "columns": cols, "rows": rows, "totals": None, "meta": {}}


def ordre_de_virement(company, period):
    cols = [_col("matricule", "Matricule"), _col("employee", "Bénéficiaire"), _col("cin", "CIN"),
            _col("bank", "Banque"), _col("rib", "RIB"), _col("net", "Montant net (MAD)", "money")]
    rows = []
    tot = ZERO
    for s in period.payslips.select_related("employee").order_by("employee__last_name", "employee__first_name"):
        if s.net_to_pay <= 0:
            continue
        rows.append({"matricule": s.employee.matricule, "employee": s.employee.full_name, "cin": s.employee.cin,
                     "bank": s.employee.bank_name, "rib": s.employee.rib or "⚠ RIB manquant", "net": s.net_to_pay})
        tot += s.net_to_pay
    return {"title": f"Ordre de virement salaires — {period.month:02d}/{period.year}",
            "subtitle": f"Donneur d'ordre : {company.name}", "columns": cols, "rows": rows,
            "totals": {"net": tot}, "meta": {}}


def ir_monthly_summary(company, period):
    cols = [_col("matricule", "Matricule"), _col("employee", "Salarié"), _col("cin", "CIN"),
            _col("sbi", "Brut imposable", "money"), _col("fp", "Frais pro", "money"),
            _col("sni", "Net imposable", "money"), _col("ir_gross", "IR brut", "money"),
            _col("fam", "Déd. famille", "money"), _col("ir_net", "IR net", "money")]
    rows = []
    tots = {k: ZERO for k in ("sbi", "fp", "sni", "ir_gross", "fam", "ir_net")}
    for s in period.payslips.select_related("employee").order_by("employee__last_name", "employee__first_name"):
        r = {"matricule": s.employee.matricule, "employee": s.employee.full_name, "cin": s.employee.cin,
             "sbi": s.gross_taxable, "fp": s.frais_pro, "sni": s.net_taxable,
             "ir_gross": s.ir_gross, "fam": s.family_deduction, "ir_net": s.ir_net}
        rows.append(r)
        for k in tots:
            tots[k] += r[k]
    return {"title": f"État mensuel IR — {period.month:02d}/{period.year}",
            "subtitle": f"Période du {period.start_date:%d/%m/%Y} au {period.end_date:%d/%m/%Y}",
            "columns": cols, "rows": rows, "totals": tots, "meta": {}}


def _m(v: Decimal | None) -> str:
    if v is None:
        return ""
    return f"{v:,.2f}".replace(",", " ").replace(".", ",")


def bulletin_pdf(payslip) -> bytes:
    """Clear A4 Bulletin de paie PDF: employer, employee, rubrics, cotisations, net imposable, IR, net à payer, YTD."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    co = payslip.company
    emp = payslip.employee
    per = payslip.period
    ytd = svc.ytd_totals(payslip)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Bulletin de paie {emp.full_name} {per.month:02d}/{per.year}")
    st = getSampleStyleSheet()
    norm = st["BodyText"].clone("n", fontSize=8.5, leading=11)
    small = st["BodyText"].clone("s", fontSize=7.5, leading=9.5)
    head = st["Heading2"].clone("h", fontSize=13, spaceAfter=4)

    story = [Paragraph(f"BULLETIN DE PAIE — {per.month:02d}/{per.year}", head)]
    if payslip.parameter_set.status != "CONFIRMED":
        story.append(Paragraph(
            f"<b>ATTENTION :</b> calculé avec des paramètres au statut « {payslip.parameter_set.get_status_display()} ».", small))
        story.append(Spacer(1, 2 * mm))

    info = Table([
        [Paragraph(f"<b>EMPLOYEUR</b><br/>{co.name}<br/>ICE : {co.ice}<br/>CNSS : {co.numero_cnss or '—'}<br/>{co.address} {co.city}", norm),
         Paragraph(f"<b>SALARIÉ</b><br/>{emp.full_name} (Mat. {emp.matricule})<br/>CIN : {emp.cin or '—'} · CNSS : {emp.cnss_number or '—'}<br/>"
                   f"Embauche : {emp.hire_date:%d/%m/%Y} ({emp.contract_type}) · Pers. à charge : {emp.dependents_count}<br/>"
                   f"Période : {per.start_date:%d/%m/%Y} au {per.end_date:%d/%m/%Y}", norm)],
    ], colWidths=[90 * mm, 92 * mm])
    info.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#99A8B8")),
                              ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D0D7DE")),
                              ("VALIGN", (0, 0), (-1, -1), "TOP"), ("PADDING", (0, 0), (-1, -1), 5)]))
    story.extend([info, Spacer(1, 4 * mm)])

    rows = [["Code", "Libellé", "Base", "Taux %", "Part salariale", "Part patronale"]]
    for ln in payslip.lines.all():
        sign = ""
        if ln.category in ("COTISATION_SAL", "IMPOT", "RETENUE") and ln.employee_amount > 0:
            sign = "-"
        emp_txt = f"{sign}{_m(ln.employee_amount)}" if ln.employee_amount != 0 else ""
        pat_txt = _m(ln.employer_amount) if ln.employer_amount != 0 else ""
        rows.append([ln.code, ln.label, _m(ln.base) if ln.base is not None else "",
                     f"{ln.rate:.2f}" if ln.rate is not None else "", emp_txt, pat_txt])

    tbl = Table(rows, colWidths=[22 * mm, 76 * mm, 24 * mm, 14 * mm, 23 * mm, 23 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE6F0")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([tbl, Spacer(1, 4 * mm)])

    summary = Table([
        ["Salaire brut global", _m(payslip.gross_salary), "Frais professionnels", _m(payslip.frais_pro)],
        ["Salaire brut imposable", _m(payslip.gross_taxable), "Salaire net imposable", _m(payslip.net_taxable)],
        ["IR brut / Déd. famille", f"{_m(payslip.ir_gross)} / -{_m(payslip.family_deduction)}", "IR net retenu", _m(payslip.ir_net)],
        ["Coût total employeur", _m(payslip.employer_cost), "NET À PAYER (MAD)", _m(payslip.net_to_pay)],
    ], colWidths=[45 * mm, 46 * mm, 45 * mm, 46 * mm])
    summary.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("ALIGN", (3, 0), (3, -1), "RIGHT"),
        ("BACKGROUND", (2, 3), (3, 3), colors.HexColor("#E8F5E9")),
        ("FONTNAME", (2, 3), (3, 3), "Helvetica-Bold"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([summary, Spacer(1, 4 * mm)])

    story.append(Paragraph(f"<b>Cumuls annuels {per.year} (YTD)</b>", norm))
    ytd_tbl = Table([
        ["Brut imposable YTD", "CNSS sal. YTD", "AMO sal. YTD", "Net imposable YTD", "IR net YTD", "Net à payer YTD"],
        [_m(ytd["gross_taxable"]), _m(ytd["cnss_employee"]), _m(ytd["amo_employee"]),
         _m(ytd["net_taxable"]), _m(ytd["ir_net"]), _m(ytd["net_to_pay"])],
    ], colWidths=[30.3 * mm] * 6)
    ytd_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF1F6")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")),
        ("ALIGN", (0, 1), (-1, 1), "RIGHT"), ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(ytd_tbl)
    doc.build(story)
    return buf.getvalue()
