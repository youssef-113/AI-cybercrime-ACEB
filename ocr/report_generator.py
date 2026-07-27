from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPORTS_DIR = os.getenv("REPORTS_DIR", "data/reports")


def _ensure_reports_dir() -> str:
    os.makedirs(REPORTS_DIR, exist_ok=True)
    return REPORTS_DIR


def generate_report(
    case_id: str,
    filename: str,
    ocr_result: Dict[str, Any],
    relevant_laws: List[Dict[str, Any]],
    verification: Optional[Dict[str, Any]] = None,
    citation_validation: Optional[Dict[str, Any]] = None,
) -> str:
    _ensure_reports_dir()
    pdf_path = os.path.join(REPORTS_DIR, f"report_{case_id}.pdf")

    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        title=f"Evidence Report - {case_id}",
        author="OCR Intelligence System",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"],
        fontSize=18, spaceAfter=12,
    )
    heading_style = ParagraphStyle(
        "SectionHead", parent=styles["Heading2"],
        fontSize=14, spaceAfter=6, spaceBefore=12,
    )
    normal_style = ParagraphStyle(
        "ReportBody", parent=styles["Normal"],
        fontSize=10, leading=14,
    )
    arabic_style = ParagraphStyle(
        "ArabicText", parent=normal_style,
        fontName="Helvetica", fontSize=9,
    )

    elements = []

    elements.append(Paragraph(f"Evidence Analysis Report", title_style))
    elements.append(Paragraph(f"Case ID: {case_id}", normal_style))
    elements.append(Paragraph(f"Source File: {filename}", normal_style))
    elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", normal_style))
    elements.append(Spacer(1, 6 * mm))

    elements.append(Paragraph("1. Document Overview", heading_style))
    overview_data = [
        ["Field", "Value"],
        ["Language", ocr_result.get("document_language", "unknown")],
        ["Crime Type", ocr_result.get("crime_type", "unknown")],
        ["Confidence", f"{ocr_result.get('confidence', 0):.2%}"],
        ["Summary", ocr_result.get("summary", "")[:200]],
    ]
    overview_table = Table(overview_data, colWidths=[120, 360])
    overview_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B5797")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(overview_table)
    elements.append(Spacer(1, 4 * mm))

    elements.append(Paragraph("2. Extracted Entities", heading_style))
    entities = ocr_result.get("entities", {})
    entity_rows = [["Type", "Values"]]
    for key in ["persons", "phones", "emails", "urls", "amounts", "iban", "dates", "ids", "case_numbers"]:
        vals = entities.get(key, [])
        if vals:
            entity_rows.append([key.replace("_", " ").title(), ", ".join(vals[:5])])
    if len(entity_rows) > 1:
        entity_table = Table(entity_rows, colWidths=[120, 360])
        entity_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B5797")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(entity_table)
    else:
        elements.append(Paragraph("No entities extracted.", normal_style))
    elements.append(Spacer(1, 4 * mm))

    if relevant_laws:
        elements.append(Paragraph("3. Relevant Law Articles", heading_style))
        law_rows = [["Article", "Law", "Relevance", "Summary"]]
        for law in relevant_laws[:10]:
            law_rows.append([
                law.get("article_number", "?"),
                law.get("law", "?"),
                f"{law.get('relevance_score', 0):.2f}",
                (law.get("text", "")[:100] + "...") if law.get("text") else "",
            ])
        law_table = Table(law_rows, colWidths=[60, 80, 60, 280])
        law_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B5797")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ]))
        elements.append(law_table)
        elements.append(Spacer(1, 4 * mm))

    if verification:
        elements.append(Paragraph("4. Verification Results", heading_style))
        v = verification
        verif_data = [
            ["Metric", "Value"],
            ["Status", v.get("status", "N/A")],
            ["Rounds", str(v.get("rounds", 0))],
            ["Final Score", f"{v.get('final_score', 0)}/100"],
            ["Grade", v.get("grade", "N/A")],
        ]
        verif_table = Table(verif_data, colWidths=[120, 360])
        verif_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B5797")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(verif_table)
        elements.append(Spacer(1, 3 * mm))

        score = v.get("score_breakdown", {})
        if score and isinstance(score, dict):
            elements.append(Paragraph("Score Breakdown:", heading_style))
            score_rows = [["Factor", "Points"]]
            for k, val in score.items():
                if k != "grade":
                    score_rows.append([k.replace("_", " ").title(), str(val)])
            if len(score_rows) > 1:
                score_table = Table(score_rows, colWidths=[250, 230])
                score_table.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4472C4")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]))
                elements.append(score_table)

    elements.append(Spacer(1, 6 * mm))
    elements.append(Paragraph("5. Raw Evidence Text", heading_style))
    raw = ocr_result.get("clean_text") or ocr_result.get("raw_text", "")
    if raw:
        elements.append(Paragraph(raw[:3000], arabic_style))
    else:
        elements.append(Paragraph("No text available.", normal_style))

    elements.append(Spacer(1, 6 * mm))
    elements.append(Paragraph(
        f"Report generated automatically by OCR Intelligence System | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ParagraphStyle("Footer", parent=normal_style, fontSize=7, textColor=colors.grey),
    ))

    doc.build(elements)
    return pdf_path


def list_reports() -> List[Dict[str, Any]]:
    _ensure_reports_dir()
    reports = []
    for fname in os.listdir(REPORTS_DIR):
        if fname.endswith(".pdf"):
            fpath = os.path.join(REPORTS_DIR, fname)
            reports.append({
                "filename": fname,
                "path": fpath,
                "size_bytes": os.path.getsize(fpath),
                "created": datetime.fromtimestamp(os.path.getctime(fpath)).isoformat(),
            })
    return sorted(reports, key=lambda r: r["created"], reverse=True)


def get_report_path(case_id: str) -> Optional[str]:
    fpath = os.path.join(REPORTS_DIR, f"report_{case_id}.pdf")
    return fpath if os.path.exists(fpath) else None
