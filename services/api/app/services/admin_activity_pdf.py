from datetime import timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.services.admin_activity_reports import ActivityReport


BRAND = colors.HexColor("#244A7C")
LIGHT_BLUE = colors.HexColor("#EAF1F8")
BORDER = colors.HexColor("#CBD5E1")
TEXT_MUTED = colors.HexColor("#475569")


@lru_cache(maxsize=1)
def _font_names() -> tuple[str, str]:
    """
    Use bundled Noto Sans fonts when present. Fall back to ReportLab's built-in
    Helvetica so the report remains functional during initial development.
    """

    font_directory = (
        Path(__file__).resolve().parents[1]
        / "assets"
        / "fonts"
    )
    regular_file = font_directory / "NotoSans-Regular.ttf"
    bold_file = font_directory / "NotoSans-Bold.ttf"

    if not regular_file.exists() or not bold_file.exists():
        return "Helvetica", "Helvetica-Bold"

    pdfmetrics.registerFont(
        TTFont("NotoSans", str(regular_file))
    )
    pdfmetrics.registerFont(
        TTFont("NotoSans-Bold", str(bold_file))
    )
    pdfmetrics.registerFontFamily(
        "NotoSans",
        normal="NotoSans",
        bold="NotoSans-Bold",
        italic="NotoSans",
        boldItalic="NotoSans-Bold",
    )

    return "NotoSans", "NotoSans-Bold"


def _event_label(event_value: str) -> str:
    category, event_name = event_value.split(".", maxsplit=1)
    label = (
        f"{category.replace('_', ' ').title()}: "
        f"{event_name.replace('_', ' ').title()}"
    )
    return label.replace("Ai ", "AI ")


def render_activity_report(report: ActivityReport) -> bytes:
    regular_font, bold_font = _font_names()

    try:
        report_timezone = ZoneInfo(report.timezone_name)
    except ZoneInfoNotFoundError:
        report_timezone = timezone.utc

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ReportTitle",
            parent=styles["Title"],
            fontName=bold_font,
            fontSize=22,
            leading=26,
            textColor=BRAND,
            spaceAfter=5 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReportHeading",
            parent=styles["Heading2"],
            fontName=bold_font,
            fontSize=13,
            leading=16,
            textColor=BRAND,
            spaceBefore=5 * mm,
            spaceAfter=2.5 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReportBody",
            parent=styles["BodyText"],
            fontName=regular_font,
            fontSize=9,
            leading=12,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReportMeta",
            parent=styles["BodyText"],
            fontName=regular_font,
            fontSize=8,
            leading=11,
            textColor=TEXT_MUTED,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Metric",
            parent=styles["BodyText"],
            fontName=regular_font,
            fontSize=8,
            leading=11,
            alignment=TA_CENTER,
            textColor=TEXT_MUTED,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReportTableHeader",
            parent=styles["BodyText"],
            fontName=bold_font,
            fontSize=8,
            leading=11,
            textColor=colors.white,
        )
    )

    def paragraph(text: object, style_name: str = "ReportBody") -> Paragraph:
        return Paragraph(escape(str(text)), styles[style_name])

    def table_header(text: object) -> Paragraph:
        return paragraph(text, "ReportTableHeader")

    def format_time(value) -> str:
        return value.astimezone(report_timezone).strftime(
            "%d %b %Y %H:%M %Z"
        )

    def metric(value: object, label: str) -> Paragraph:
        return Paragraph(
            (
                f'<font name="{bold_font}" size="16" color="#244A7C">'
                f"{escape(str(value))}"
                "</font><br/>"
                f"{escape(label)}"
            ),
            styles["Metric"],
        )

    def styled_table(
        data: list[list],
        widths: list,
        *,
        repeat_rows: int = 1,
    ) -> LongTable:
        table = LongTable(
            data,
            colWidths=widths,
            repeatRows=repeat_rows,
            hAlign="LEFT",
        )
        commands = [
            ("BACKGROUND", (0, 0), (-1, 0), BRAND),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), bold_font),
            ("FONTNAME", (0, 1), (-1, -1), regular_font),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("LEADING", (0, 0), (-1, -1), 11),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]

        for row_index in range(1, len(data)):
            if row_index % 2 == 0:
                commands.append(
                    (
                        "BACKGROUND",
                        (0, row_index),
                        (-1, row_index),
                        LIGHT_BLUE,
                    )
                )

        table.setStyle(TableStyle(commands))
        return table

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="ELA Pro Admin Activity Report",
        author=report.generated_by,
        subject="Aggregated platform audit activity",
    )

    story = [
        Paragraph("Admin Activity Report", styles["ReportTitle"]),
        paragraph(
            (
                f"Generated {format_time(report.generated_at)} by "
                f"{report.generated_by}. Classification version "
                f"{report.classification_version}."
            ),
            "ReportMeta",
        ),
        Spacer(1, 5 * mm),
    ]

    start_text = (
        format_time(report.filters.since)
        if report.filters.since is not None
        else "Beginning of audit history"
    )
    end_text = format_time(report.effective_until)

    filter_rows = [
        [paragraph("Period start"), paragraph(start_text)],
        [paragraph("Period end, exclusive"), paragraph(end_text)],
        [
            paragraph("Table"),
            paragraph(
                report.filters.table.value
                if report.filters.table is not None
                else "All audited tables"
            ),
        ],
        [
            paragraph("Actor"),
            paragraph(
                f"User #{report.filters.actor_id}"
                if report.filters.actor_id is not None
                else "All actors"
            ),
        ],
        [
            paragraph("System events"),
            paragraph(
                "Included"
                if report.filters.include_system
                else "Excluded"
            ),
        ],
        [paragraph("Report timezone"), paragraph(report.timezone_name)],
    ]

    filter_table = Table(
        filter_rows,
        colWidths=[42 * mm, 132 * mm],
        hAlign="LEFT",
    )
    filter_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), LIGHT_BLUE),
                ("FONTNAME", (0, 0), (0, -1), bold_font),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )

    story.extend(
        [
            Paragraph("Report scope", styles["ReportHeading"]),
            filter_table,
            Paragraph("Overview", styles["ReportHeading"]),
        ]
    )

    metrics = Table(
        [
            [
                metric(report.total_events, "Total events"),
                metric(report.unique_actors, "Unique actors"),
                metric(report.unique_subjects, "Unique subjects"),
                metric(len(report.day_counts), "Active days"),
            ]
        ],
        colWidths=[43.5 * mm] * 4,
        hAlign="LEFT",
    )
    metrics.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(metrics)

    source_rows = [
        [
            table_header("Source"),
            table_header("Count"),
            table_header("Share"),
        ],
        [
            paragraph("Attributed to a user"),
            paragraph(report.attributed_events),
            paragraph(
                f"{report.attributed_events / report.total_events * 100:.1f}%"
                if report.total_events
                else "0.0%"
            ),
        ],
        [
            paragraph("System or background worker"),
            paragraph(report.system_events),
            paragraph(
                f"{report.system_events / report.total_events * 100:.1f}%"
                if report.total_events
                else "0.0%"
            ),
        ],
    ]

    story.extend(
        [
            Paragraph("Activity source", styles["ReportHeading"]),
            styled_table(
                source_rows,
                [96 * mm, 35 * mm, 43 * mm],
            ),
            Paragraph("Event frequency", styles["ReportHeading"]),
        ]
    )

    if report.event_counts:
        event_rows = [
            [
                table_header("Event"),
                table_header("Count"),
                table_header("Share"),
            ]
        ]
        event_rows.extend(
            [
                paragraph(_event_label(group.event.value)),
                paragraph(group.count),
                paragraph(f"{group.percentage:.1f}%"),
            ]
            for group in report.event_counts
        )
        story.append(
            styled_table(
                event_rows,
                [116 * mm, 28 * mm, 30 * mm],
            )
        )
    else:
        story.append(
            paragraph("No audit events matched the selected filters.")
        )

    if report.day_counts:
        busiest_days = sorted(
            report.day_counts,
            key=lambda item: (-item.count, item.day),
        )[:10]

        day_rows = [
            [
                table_header("Local date"),
                table_header("Events"),
                table_header("Share"),
            ]
        ]
        day_rows.extend(
            [
                paragraph(item.day.strftime("%d %b %Y")),
                paragraph(item.count),
                paragraph(
                    f"{item.count / report.total_events * 100:.1f}%"
                ),
            ]
            for item in busiest_days
        )

        story.extend(
            [
                Paragraph("Most active days", styles["ReportHeading"]),
                styled_table(
                    day_rows,
                    [96 * mm, 35 * mm, 43 * mm],
                ),
            ]
        )

    if report.top_actors:
        actor_rows = [
            [
                table_header("Actor"),
                table_header("User ID"),
                table_header("Events"),
            ]
        ]
        actor_rows.extend(
            [
                paragraph(actor.name),
                paragraph(actor.actor_id),
                paragraph(actor.count),
            ]
            for actor in report.top_actors
        )

        story.extend(
            [
                Paragraph("Most active actors", styles["ReportHeading"]),
                styled_table(
                    actor_rows,
                    [96 * mm, 35 * mm, 43 * mm],
                ),
            ]
        )

    story.extend(
        [
            Paragraph("Methodology", styles["ReportHeading"]),
            paragraph(
                "Each audit row is classified as one primary activity event "
                "using the same classification used by the admin activity "
                "feed. The period start is inclusive and the period end is "
                "exclusive. Percentages may not total exactly 100.0% because "
                "of rounding."
            ),
        ]
    )

    def draw_footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setStrokeColor(BORDER)
        canvas.line(
            doc.leftMargin,
            14 * mm,
            A4[0] - doc.rightMargin,
            14 * mm,
        )
        canvas.setFont(regular_font, 7)
        canvas.setFillColor(TEXT_MUTED)
        canvas.drawString(
            doc.leftMargin,
            9.5 * mm,
            "ELA Pro - Admin Activity Report",
        )
        canvas.drawRightString(
            A4[0] - doc.rightMargin,
            9.5 * mm,
            f"Page {doc.page}",
        )
        canvas.restoreState()

    document.build(
        story,
        onFirstPage=draw_footer,
        onLaterPages=draw_footer,
    )

    return output.getvalue()
