from datetime import timedelta, timezone
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

IST = timezone(timedelta(hours=5, minutes=30), "IST")
INK = colors.HexColor("#142a36")
ACCENT = colors.HexColor("#12625e")
LINE = colors.HexColor("#dae5e8")


def timestamp(value):
    return value.astimezone(IST).strftime("%d %b %Y, %H:%M:%S %Z")


def footer(canvas, doc):
    canvas.setStrokeColor(LINE)
    canvas.line(doc.leftMargin, 45, A4[0] - doc.rightMargin, 45)
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(INK)
    canvas.drawString(doc.leftMargin, 30, "Current | Water monitoring")
    canvas.drawRightString(A4[0] - doc.rightMargin, 30, f"Page {doc.page}")


def render_pdf(reading):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, topMargin=50, bottomMargin=64,
                            title="Water quality assessment")
    defaults = getSampleStyleSheet()
    title = ParagraphStyle("ReportTitle", parent=defaults["Heading1"], textColor=INK, fontSize=22, leading=27)
    heading = ParagraphStyle("ReportHeading", parent=defaults["Heading2"], textColor=ACCENT)
    body = ParagraphStyle("ReportBody", parent=defaults["BodyText"], textColor=INK, leading=15, spaceAfter=6)
    cells = [
        ["Parameter", "Measurement"],
        ["Total dissolved solids (TDS)", f"{reading['tds']} mg/L"],
        ["Turbidity", f"{reading['turbidity']} NTU"],
        ["Temperature", f"{reading['temperature']} °C"],
    ]
    table = Table(cells, colWidths=[doc.width * 0.65, doc.width * 0.35], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#eef5f5"), colors.white]),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    assessment = reading["report"]
    story = [
        Paragraph("Water quality assessment", title),
        Paragraph(f"Measured {timestamp(reading['measured_at'])}<br/>"
                  f"Analysis generated {timestamp(reading['generated_at'])}", body),
        Spacer(1, 12),
        table,
        Spacer(1, 12),
        Paragraph("Summary", heading),
        Paragraph(escape(assessment["summary"]), body),
        Paragraph("Observations", heading),
    ]
    story.extend(Paragraph(escape(item), body, bulletText="•") for item in assessment["observations"])
    story.extend([
        Paragraph("Follow-up", heading),
        Paragraph(escape(assessment["follow_up"]), body),
        Spacer(1, 12),
        Paragraph("These sensor measurements alone cannot establish drinking-water safety.", body),
    ])
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
