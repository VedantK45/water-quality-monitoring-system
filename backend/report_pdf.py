from datetime import timezone, timedelta
from io import BytesIO
from xml.sax.saxutils import escape
import unicodedata

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# India Standard Time (UTC+05:30)
IST = timezone(timedelta(hours=5, minutes=30), "IST")

INK = colors.HexColor("#142a36")
ACCENT = colors.HexColor("#12625e")
LINE = colors.HexColor("#dae5e8")
PALE = colors.HexColor("#eef5f5")
MUTED = colors.HexColor("#5b7078")


def timestamp(value):
    """Format a timezone-aware datetime in IST."""
    if value is None:
        return "Not available"

    # PostgreSQL timestamptz values should be timezone-aware.
    # Treat a naive value as UTC rather than using the server's local timezone.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(IST).strftime("%d %b %Y, %I:%M:%S %p %Z")


def safe_text(value):
    """Normalize AI-generated Unicode text for ReportLab Helvetica."""
    if value is None:
        return "Not available"

    text = str(value)

    replacements = {
        "\u2010": "-",       # Hyphen
        "\u2011": "-",       # Non-breaking hyphen
        "\u2012": "-",       # Figure dash
        "\u2013": "-",       # En dash
        "\u2014": "-",       # Em dash
        "\u2015": "-",       # Horizontal bar
        "\u2212": "-",       # Mathematical minus
        "\u25a0": "-",       # Black square
        "\u25aa": "-",       # Small black square
        "\u25cf": "-",       # Black circle
        "\u2022": "-",       # Bullet
        "\u2248": "approximately ",
        "\u2192": " to ",
        "\u00b0": " degrees ",
        "\u00b5": "micro",
        "\u03bc": "micro",
        "\u00a0": " ",
        "\u200b": "",        # Zero-width space
        "\ufeff": "",        # BOM
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    # Normalize Unicode and remove any remaining unsupported characters.
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", errors="replace").decode("ascii")

    # Remove unwanted control characters.
    text = "".join(
        char if char.isprintable() or char == "\n" else " "
        for char in text
    )

    return escape(text).replace("\n", "<br/>")

def format_number(value, suffix=""):
    if value is None:
        return "N/A"
    try:
        return f"{float(value):,.2f}{suffix}"
    except (TypeError, ValueError):
        return f"{safe_text(value)}{suffix}"


def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.7)
    canvas.line(doc.leftMargin, 16 * mm, A4[0] - doc.rightMargin, 16 * mm)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 10 * mm, "Water Quality Monitoring System")
    canvas.drawRightString(
        A4[0] - doc.rightMargin,
        10 * mm,
        f"Page {doc.page}",
    )
    canvas.restoreState()


def _statistics_table(statistics, doc):
    """Build a table from the hourly report's stored statistics JSON."""
    labels = {
        "tds": "Total dissolved solids (TDS) — mg/L",
        "turbidity": "Turbidity — NTU",
        "temperature": "Temperature — °C",
    }

    rows = [[
        "Parameter",
        "Average",
        "Minimum",
        "Maximum",
        "Std. deviation",
    ]]

    for key in ("tds", "turbidity", "temperature"):
        values = statistics.get(key) or {}
        rows.append([
            labels[key],
            format_number(values.get("average")),
            format_number(values.get("minimum")),
            format_number(values.get("maximum")),
            format_number(values.get("standard_deviation")),
        ])

    table = Table(
        rows,
        colWidths=[
            doc.width * 0.34,
            doc.width * 0.165,
            doc.width * 0.165,
            doc.width * 0.165,
            doc.width * 0.165,
        ],
        repeatRows=1,
        hAlign="LEFT",
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PALE, colors.white]),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return table


def render_hourly_pdf(hourly_report):
    """
    Generate a PDF for one minute report.

    Expected dictionary fields:
      window_start, window_end, generated_at, sample_count,
      statistics (JSON object), report (JSON object), model (optional).
    Returns the PDF as bytes.
    """
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=24 * mm,
        title="One Minute Water Quality Analysis Report",
        author="Water Quality Monitoring System",
    )

    defaults = getSampleStyleSheet()

    title = ParagraphStyle(
        "HourlyReportTitle",
        parent=defaults["Heading1"],
        textColor=INK,
        fontSize=21,
        leading=26,
        spaceAfter=8,
    )
    subtitle = ParagraphStyle(
        "HourlyReportSubtitle",
        parent=defaults["BodyText"],
        textColor=MUTED,
        fontSize=9,
        leading=14,
    )
    heading = ParagraphStyle(
        "HourlyReportHeading",
        parent=defaults["Heading2"],
        textColor=ACCENT,
        fontSize=13,
        leading=17,
        spaceBefore=10,
        spaceAfter=6,
    )
    body = ParagraphStyle(
        "HourlyReportBody",
        parent=defaults["BodyText"],
        textColor=INK,
        fontSize=9.5,
        leading=15,
        spaceAfter=6,
        alignment=TA_LEFT,
    )
    small = ParagraphStyle(
        "HourlyReportSmall",
        parent=body,
        textColor=MUTED,
        fontSize=8,
        leading=12,
    )

    # The hourly worker stores JSONB objects in these fields.
    statistics = hourly_report.get("statistics") or {}
    assessment = hourly_report.get("report") or {}

    window_start = hourly_report.get("window_start")
    window_end = hourly_report.get("window_end")
    generated_at = hourly_report.get("generated_at")

    sample_count = hourly_report.get("sample_count", 0)
    model = hourly_report.get("model")

    story = [
        Paragraph("One Minute Water Quality Analysis Report", title),
        Paragraph(
            f"<b>Reporting period:</b> {safe_text(timestamp(window_start))}"
            f" to {safe_text(timestamp(window_end))}<br/>"
            f"<b>Report generated:</b> {safe_text(timestamp(generated_at))}<br/>"
            f"<b>Sensor readings analyzed:</b> {safe_text(sample_count)}",
            subtitle,
        ),
        Spacer(1, 8),
        Paragraph("Minute Statistical Analysis", heading),
    ]

    if statistics:
        story.append(_statistics_table(statistics, doc))
    else:
        story.append(Paragraph(
            "Statistical data is not available for this report.",
            body,
        ))

    story.extend([
        Spacer(1, 8),
        Paragraph("Executive Summary", heading),
        Paragraph(
            safe_text(assessment.get("summary", "No summary available.")),
            body,
        ),
        Paragraph("Observations", heading),
    ])

    observations = assessment.get("observations") or []
    if observations:
        for item in observations:
            story.append(
                Paragraph(safe_text(item), body, bulletText="•")
            )
    else:
        story.append(Paragraph("No observations available.", body))

        story.extend([
        Paragraph("Executive Summary", heading),
        Paragraph(
            safe_text(assessment.get("summary", "No summary available.")),
            body,
        ),
        Paragraph("Observations", heading),
    ])

    observations = assessment.get("observations") or []
    if observations:
        for item in observations:
            story.append(
                Paragraph(safe_text(item), body, bulletText="•")
            )
    else:
        story.append(Paragraph("No observations available.", body))

    story.append(Paragraph("Recommendations", heading))

    recommendations = assessment.get("recommendations") or []
    if recommendations:
        for item in recommendations:
            story.append(
                Paragraph(safe_text(item), body, bulletText="•")
            )
    else:
        story.append(
            Paragraph("No recommendations available.", body)
        )

    story.extend([
        Paragraph("Follow-up for Next Monitoring Period", heading),
        Paragraph(
            safe_text(
                assessment.get(
                    "follow_up",
                    "No follow-up information available.",
                )
            ),
            body,
        ),
        Spacer(1, 8),
        Paragraph(
            "Interpretation is based only on the sensor parameters and "
            "readings available for this reporting period. TDS, turbidity "
            "and temperature measurements alone cannot establish "
            "drinking-water safety or regulatory compliance.",
            small,
        ),
    ])

    if model:
        story.extend([
            Spacer(1, 4),
            Paragraph(f"AI model: {safe_text(model)}", small),
        ])

    doc.build(story, onFirstPage=footer, onLaterPages=footer)

    return output.getvalue()
