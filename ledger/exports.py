"""Render a report dict (see ledger.reports) as CSV, XLSX or PDF. No accounting logic here."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone

CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def _visible_rows(report):
    return [r for r in report["rows"] if r.get("_kind") != "group"]


def _cell_text(v, typ, decimal_comma):
    if v is None or v == "":
        return ""
    if isinstance(v, Decimal):
        t = f"{v:.2f}"
        return t.replace(".", ",") if decimal_comma else t
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y")
    return str(v)


def _cols(report, *, export=True):
    """Screen and PDF hide export_only columns (they repeat what the group header rows already show)."""
    return [c for c in report["columns"] if export or not c.get("export_only")]


def to_csv(report, *, decimal_comma=False):
    """';' separator, UTF-8 with BOM (opens correctly in Excel). Group headers become a leading column value."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    cols = _cols(report)
    w.writerow([c["label"] for c in cols])
    for r in _flat_rows(report):
        w.writerow([_cell_text(r.get(c["key"]), c["type"], decimal_comma) for c in cols])
    if report.get("totals"):
        w.writerow(_totals_row(report, lambda v: _cell_text(v, "money", decimal_comma)))
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


def _flat_rows(report):
    """Rows for tabular exports: 'group' header rows are folded into the 'label' column of the next rows
    only for CSV/XLSX readability, so they are dropped, and total/opening rows keep their label."""
    for r in report["rows"]:
        if r.get("_kind") == "group":
            continue
        yield r


def _totals_row(report, fmt, export=True):
    cols = _cols(report, export=export)
    row = [""] * len(cols)
    row[0] = "TOTAL"
    for i, c in enumerate(cols):
        if c["key"] in report["totals"]:
            row[i] = fmt(report["totals"][c["key"]])
    return row


def to_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = report["title"][:31].replace("/", "-")
    cols = _cols(report)
    ws.append([c["label"] for c in cols])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDE6F0")
    ws.freeze_panes = "A2"

    def put(r):
        vals = []
        for c in cols:
            v = r.get(c["key"])
            vals.append(v if v not in ("",) else None)
        ws.append(vals)
        for i, c in enumerate(cols, 1):
            cell = ws.cell(row=ws.max_row, column=i)
            if c["type"] == "money":
                cell.number_format = "#,##0.00"
            elif c["type"] == "date":
                cell.number_format = "DD/MM/YYYY"
            if r.get("_kind") in ("total", "opening"):
                cell.font = Font(bold=r.get("_kind") == "total")

    for r in _flat_rows(report):
        put(r)
    if report.get("totals"):
        ws.append(_totals_row(report, lambda v: v))
        for i, c in enumerate(cols, 1):
            cell = ws.cell(row=ws.max_row, column=i)
            cell.font = Font(bold=True)
            if c["type"] == "money":
                cell.number_format = "#,##0.00"
    for i, c in enumerate(cols, 1):
        longest = max([len(c["label"])] + [len(str(r.get(c["key"]) or "")) for r in report["rows"][:300]])
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(10, longest + 2), 50)
        if c["type"] == "money":
            for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                row[0].alignment = Alignment(horizontal="right")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _money_fr(v):
    s = f"{v:,.2f}"  # 1,234.50 -> 1 234,50
    return s.replace(",", " ").replace(".", ",")


def to_pdf(report, *, company, fiscal_year=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    cols = _cols(report, export=False)
    wide = len(cols) > 6
    pagesize = landscape(A4) if wide else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=24 * mm,
                            bottomMargin=14 * mm, title=report["title"], author="Compta MA")
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=7, leading=8.5)
    edited = timezone.localtime().strftime("%d/%m/%Y %H:%M")
    fy_txt = f"Exercice {fiscal_year.start_date:%d/%m/%Y} - {fiscal_year.end_date:%d/%m/%Y}" if fiscal_year else ""

    def decorate(canvas, d):
        canvas.saveState()
        w, h = pagesize
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(12 * mm, h - 12 * mm, company.name)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(12 * mm, h - 16.5 * mm, f"ICE {company.ice}   {fy_txt}")
        canvas.drawRightString(w - 12 * mm, h - 12 * mm, f"Edité le {edited}")
        canvas.drawRightString(w - 12 * mm, 8 * mm, f"Page {d.page}")
        canvas.restoreState()

    num_idx = {i for i, c in enumerate(cols) if c["type"] in ("money", "int")}

    def txt(r, c):
        v = r.get(c["key"])
        if v is None or v == "":
            return ""
        if isinstance(v, Decimal):
            return "" if (v == 0 and r.get("_kind") not in ("total",) and c["type"] == "money" and c["key"] in ("debit", "credit")) \
                else _money_fr(v)
        if isinstance(v, (date, datetime)):
            return v.strftime("%d/%m/%Y")
        return str(v)

    data = [[Paragraph(f"<b>{c['label']}</b>", small) for c in cols]]
    styles = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE6F0")), ("FONTSIZE", (0, 0), (-1, -1), 7),
              ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for r in report["rows"]:
        kind = r.get("_kind")
        if kind == "group":
            data.append([Paragraph(f"<b>{_esc(r['label'])}</b>", small)] + [""] * (len(cols) - 1))
            styles.append(("SPAN", (0, len(data) - 1), (-1, len(data) - 1)))
            styles.append(("BACKGROUND", (0, len(data) - 1), (-1, len(data) - 1), colors.HexColor("#F1F4F8")))
            continue
        row = []
        for i, c in enumerate(cols):
            t = _esc(txt(r, c))
            if kind in ("total",):
                t = f"<b>{t}</b>"
            row.append(Paragraph(t, small) if i not in num_idx else t)
        if kind == "total" or kind == "opening":
            pass
        data.append(row)
    if report.get("totals"):
        trow = _totals_row(report, _money_fr, export=False)
        data.append([f"TOTAL" if i == 0 else v for i, v in enumerate(trow)])
        styles.append(("FONTNAME", (0, len(data) - 1), (-1, len(data) - 1), "Helvetica-Bold"))
        styles.append(("BACKGROUND", (0, len(data) - 1), (-1, len(data) - 1), colors.HexColor("#EEEEEE")))
    for i in num_idx:
        styles.append(("ALIGN", (i, 1), (i, -1), "RIGHT"))
    avail = pagesize[0] - 24 * mm
    widths = _widths(cols, avail)
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(styles))
    story = [Paragraph(f"<b>{_esc(report['title'])}</b>", st["Heading3"]), Paragraph(_esc(report["subtitle"]), small),
             Spacer(1, 4 * mm), table]
    if report.get("meta", {}).get("note"):
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(_esc(report["meta"]["note"]), small))
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buf.getvalue()


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _widths(cols, avail):
    weight = {"money": 1.0, "int": 0.6, "date": 0.9}
    ws = [weight.get(c["type"], 2.2 if c["key"] in ("label", "name", "account_label") else 1.2) for c in cols]
    tot = sum(ws)
    return [avail * w / tot for w in ws]


def render(report, fmt, *, company, fiscal_year=None, decimal_comma=False):
    """-> (bytes, content_type, extension)"""
    if fmt == "csv":
        return to_csv(report, decimal_comma=decimal_comma), CONTENT_TYPES["csv"], "csv"
    if fmt == "xlsx":
        return to_xlsx(report), CONTENT_TYPES["xlsx"], "xlsx"
    if fmt == "pdf":
        return to_pdf(report, company=company, fiscal_year=fiscal_year), CONTENT_TYPES["pdf"], "pdf"
    raise ValueError(fmt)
