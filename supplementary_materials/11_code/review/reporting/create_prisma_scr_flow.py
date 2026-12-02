#!/usr/bin/env python3
"""Create the reconciled PRISMA-ScR-adapted study-selection flow figure."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output" / "pdf" / "prisma_scr_reconciled_flow.pdf"

PAGE_WIDTH = 8.30 * inch
PAGE_HEIGHT = 11.70 * inch
FONT = "Helvetica"
BOLD = "Helvetica-Bold"

NAVY = HexColor("#1F4E78")
BLUE = HexColor("#DCEAF7")
PALE_BLUE = HexColor("#EEF5FB")
PALE_GREY = HexColor("#F2F2F2")
MID_GREY = HexColor("#666666")
LINE = HexColor("#555555")


def wrap(text: str, font: str, size: float, max_width: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if stringWidth(candidate, font, size) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def box(
    pdf: canvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    title: str,
    body: list[str] | None = None,
    *,
    fill=white,
    border=LINE,
    title_size: float = 7.7,
    body_size: float = 6.4,
    align: str = "center",
) -> None:
    pdf.setFillColor(fill)
    pdf.setStrokeColor(border)
    pdf.setLineWidth(0.75)
    pdf.rect(x, y, width, height, fill=1, stroke=1)

    title_lines = wrap(title, BOLD, title_size, width - 14)
    body_lines: list[str] = []
    for item in body or []:
        body_lines.extend(wrap(item, FONT, body_size, width - 16))

    title_leading = title_size + 1.35
    body_leading = body_size + 1.3
    total = len(title_lines) * title_leading
    if body_lines:
        total += 3 + len(body_lines) * body_leading
    cursor = y + (height + total) / 2 - title_leading + 0.5

    pdf.setFillColor(black)
    pdf.setFont(BOLD, title_size)
    for line in title_lines:
        pdf.drawCentredString(x + width / 2, cursor, line)
        cursor -= title_leading

    if body_lines:
        cursor -= 1.5
        pdf.setFont(FONT, body_size)
        for line in body_lines:
            if align == "left":
                pdf.drawString(x + 8, cursor, line)
            else:
                pdf.drawCentredString(x + width / 2, cursor, line)
            cursor -= body_leading


def arrow(pdf: canvas.Canvas, x1: float, y1: float, x2: float, y2: float) -> None:
    pdf.setStrokeColor(LINE)
    pdf.setFillColor(LINE)
    pdf.setLineWidth(0.85)
    pdf.line(x1, y1, x2, y2)
    head = 3.6
    if abs(y2 - y1) >= abs(x2 - x1):
        direction = -1 if y2 < y1 else 1
        pdf.line(x2, y2, x2 - head, y2 - direction * head)
        pdf.line(x2, y2, x2 + head, y2 - direction * head)
    else:
        direction = 1 if x2 > x1 else -1
        pdf.line(x2, y2, x2 - direction * head, y2 - head)
        pdf.line(x2, y2, x2 - direction * head, y2 + head)


def paired_row(
    pdf: canvas.Canvas,
    y: float,
    height: float,
    left_title: str,
    left_body: list[str],
    right_title: str,
    right_body: list[str],
    *,
    left_ratio: float = 0.64,
    left_fill=white,
    right_fill=PALE_GREY,
    title_size: float = 7.4,
    right_title_size: float = 7.0,
    body_size: float = 6.2,
    right_body_size: float = 5.9,
) -> tuple[float, float, float, float]:
    margin = 0.34 * inch
    gap = 0.15 * inch
    usable = PAGE_WIDTH - 2 * margin
    left_w = (usable - gap) * left_ratio
    right_w = usable - gap - left_w
    left_x = margin
    right_x = left_x + left_w + gap
    box(
        pdf, left_x, y, left_w, height, left_title, left_body,
        fill=left_fill, title_size=title_size, body_size=body_size,
    )
    box(
        pdf, right_x, y, right_w, height, right_title, right_body,
        fill=right_fill, title_size=right_title_size,
        body_size=right_body_size,
    )
    arrow(pdf, left_x + left_w, y + height / 2, right_x, y + height / 2)
    return left_x + left_w / 2, y, left_x, left_w


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(OUTPUT), pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    pdf.setTitle("PRISMA-ScR-adapted study-selection flow")
    pdf.setAuthor("Anonymous review authors")

    margin = 0.34 * inch
    usable = PAGE_WIDTH - 2 * margin

    pdf.setFillColor(NAVY)
    pdf.setFont(BOLD, 11.2)
    pdf.drawCentredString(
        PAGE_WIDTH / 2,
        PAGE_HEIGHT - 0.32 * inch,
        "PRISMA-ScR-adapted study-selection flow",
    )
    pdf.setFillColor(MID_GREY)
    pdf.setFont(FONT, 6.9)
    pdf.drawCentredString(
        PAGE_WIDTH / 2,
        PAGE_HEIGHT - 0.49 * inch,
        "Wider demographic-fairness corpus with a nested age-operationalisation assessment",
    )

    # Identification sources.
    source_y = PAGE_HEIGHT - 1.39 * inch
    source_h = 0.70 * inch
    gap = 0.12 * inch
    db_w = 0.48 * usable
    other_w = 0.25 * usable
    removed_w = usable - db_w - other_w - 2 * gap
    db_x = margin
    other_x = db_x + db_w + gap
    removed_x = other_x + other_w + gap
    box(
        pdf, db_x, source_y, db_w, source_h,
        "Records identified from databases and registers (n = 57,896)",
        [
            "ACL Anthology: n = 56,479",
            "arXiv, OpenAlex, PubMed and Semantic Scholar: n = 1,417",
        ],
        title_size=7.1, body_size=6.1, align="left",
    )
    box(
        pdf, other_x, source_y, other_w, source_h,
        "Records identified through other methods (n = 766)",
        ["BioNLP and Clinical NLP bibliographies"],
        title_size=6.9, body_size=5.9,
    )
    box(
        pdf, removed_x, source_y, removed_w, source_h,
        "Removed before screening",
        ["Duplicate API records: n = 58"],
        fill=PALE_GREY, title_size=6.8, body_size=5.9,
    )

    pool_y = source_y - 0.67 * inch
    pool_h = 0.47 * inch
    pool_w = 5.35 * inch
    pool_x = (PAGE_WIDTH - pool_w) / 2
    box(
        pdf, pool_x, pool_y, pool_w, pool_h,
        "Records entering model-assisted title/abstract screening (n = 58,604)",
        fill=BLUE, border=NAVY, title_size=7.8,
    )
    join_y = pool_y + pool_h + 0.10 * inch
    for x, width in ((db_x, db_w), (other_x, other_w)):
        centre = x + width / 2
        pdf.setStrokeColor(LINE)
        pdf.line(centre, source_y, centre, join_y)
        pdf.line(centre, join_y, PAGE_WIDTH / 2, join_y)
    arrow(pdf, PAGE_WIDTH / 2, join_y, PAGE_WIDTH / 2, pool_y + pool_h)

    # Title/abstract screening.
    row1_y = pool_y - 1.05 * inch
    row1_h = 0.84 * inch
    centre, bottom, left_x, left_w = paired_row(
        pdf, row1_y, row1_h,
        "Records screened by two independent language models (n = 58,604)",
        [
            "Disagreements underwent third-model arbitration",
            "Unresolved wider-pathway decisions: n = 172 raw records",
        ],
        "Records excluded at title/abstract screening (n = 56,727)",
        ["Unresolved records were not excluded; they advanced to targeted full-text assessment"],
    )
    arrow(pdf, pool_x + pool_w / 2, pool_y, centre, row1_y + row1_h)

    # Targeted full-text assessment.
    row2_y = row1_y - 1.09 * inch
    row2_h = 0.88 * inch
    arrow(pdf, centre, bottom, centre, row2_y + row2_h)
    centre, bottom, left_x, left_w = paired_row(
        pdf, row2_y, row2_h,
        "Unresolved reports assessed by targeted full-text review (n = 166 unique; 172 raw)",
        [
            "Included: n = 149 unique reports (155 raw records)",
            "Reports not retrieved: n = 0",
        ],
        "Reports excluded after targeted review (n = 17)",
        [
            "Topic or attribute: n = 15",
            "Non-text primary modality: n = 1",
            "Publication status: n = 1",
        ],
        body_size=6.0, right_body_size=5.6,
    )

    # Provisional pool, duplicates and retrieval.
    row3_y = row2_y - 0.80 * inch
    row3_h = 0.59 * inch
    arrow(pdf, centre, bottom, centre, row3_y + row3_h)
    centre, bottom, left_x, left_w = paired_row(
        pdf, row3_y, row3_h,
        "Provisionally included after screening (n = 1,860 raw records)",
        ["1,705 direct inclusions + 155 inclusions from targeted review"],
        "Removed after screening (n = 85)",
        ["Withdrawn submission: n = 1", "Cross-source/preprint duplicates: n = 84"],
        left_ratio=0.67, title_size=7.3, right_title_size=6.9,
        body_size=5.9, right_body_size=5.7,
    )

    row4_y = row3_y - 0.70 * inch
    row4_h = 0.49 * inch
    arrow(pdf, centre, bottom, centre, row4_y + row4_h)
    box(
        pdf, left_x, row4_y, left_w, row4_h,
        "Unique full texts retrieved and extracted (n = 1,775; not retrieved n = 0)",
        fill=PALE_BLUE, title_size=7.5,
    )
    bottom = row4_y

    # Post-extraction eligibility verification.
    row5_y = row4_y - 1.19 * inch
    row5_h = 0.98 * inch
    arrow(pdf, centre, bottom, centre, row5_y + row5_h)
    centre, bottom, left_x, left_w = paired_row(
        pdf, row5_y, row5_h,
        "Reports retained after post-extraction eligibility verification (n = 1,716)",
        [
            "Targeted adjudication, latent-age validation and age-candidate scope verification",
            "All 1,716 reports contributed to the final wider-corpus analysis",
        ],
        "Reports excluded after extraction (n = 59)",
        [
            "Prior targeted human eligibility checks: n = 20",
            "Vision-primary studies found in latent-age validation: n = 2",
            "Age-candidate scope verification: n = 37",
            "(non-text n = 30; structured/non-language n = 5; no fairness claim n = 2)",
        ],
        left_ratio=0.61, left_fill=BLUE,
        title_size=7.5, right_title_size=6.8,
        body_size=6.0, right_body_size=5.35,
    )

    # Nested age operationalisation assessment.
    nested_y = row5_y - 0.73 * inch
    nested_h = 0.51 * inch
    nested_w = 4.85 * inch
    nested_x = (PAGE_WIDTH - nested_w) / 2
    arrow(pdf, centre, bottom, centre, nested_y + nested_h)
    box(
        pdf, nested_x, nested_y, nested_w, nested_h,
        "Reports flagged as testing age and advanced to full-text operationalisation assessment (n = 352)",
        fill=PALE_BLUE, border=NAVY, title_size=7.4,
    )

    age_y = nested_y - 1.11 * inch
    age_h = 0.91 * inch
    age_centre, age_bottom, age_left_x, age_left_w = paired_row(
        pdf, age_y, age_h,
        "Reports with a substantively supported age operationalisation (n = 311)",
        [
            "Full-text model extraction; 100-record human validation and adjudication",
            "An additional 24 model-flagged exclusions were human-confirmed",
            "These 311 reports form the age-operationalisation denominator",
        ],
        "Reports excluded from age-operationalisation analysis (n = 41)",
        [
            "Outside wider-corpus scope: n = 37",
            "Age mentioned but not substantively operationalised: n = 4",
        ],
        left_ratio=0.62, left_fill=BLUE,
        title_size=7.5, right_title_size=6.7,
        body_size=5.55, right_body_size=5.6,
    )
    arrow(pdf, nested_x + nested_w / 2, nested_y, age_centre, age_y + age_h)

    # Note.
    note_top = age_y - 0.17 * inch
    pdf.setStrokeColor(HexColor("#BFBFBF"))
    pdf.setLineWidth(0.5)
    pdf.line(margin, note_top, PAGE_WIDTH - margin, note_top)
    note = (
        "Note. Counts refer to records until deduplication and to unique reports thereafter. "
        "Screening was model-assisted: two initial title/abstract screens, third-model arbitration, "
        "and targeted full-text assessment of unresolved wider-corpus decisions. The 352 age candidates "
        "were identified before the final scope verification; consequently, the 37 out-of-scope reports "
        "are counted both among the 59 wider-corpus exclusions and among the 41 exclusions from the nested "
        "age-operationalisation assessment. They are not separate exclusions."
    )
    lines = wrap(note, FONT, 6.15, PAGE_WIDTH - 2 * margin)
    pdf.setFillColor(MID_GREY)
    pdf.setFont(FONT, 6.15)
    cursor = note_top - 0.15 * inch
    for line in lines:
        pdf.drawString(margin, cursor, line)
        cursor -= 7.2
    if cursor < 0.18 * inch:
        raise RuntimeError("Method note overflowed the page margin")

    pdf.showPage()
    pdf.save()
    print(OUTPUT)


if __name__ == "__main__":
    main()
