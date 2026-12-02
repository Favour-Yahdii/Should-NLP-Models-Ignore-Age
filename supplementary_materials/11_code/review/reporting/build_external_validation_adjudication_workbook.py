#!/usr/bin/env python3
"""Build the compact adjudication workbook for external validation results."""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


ROOT = Path("[LOCAL_PATH_REMOVED]")
SYNTHESIS = ROOT / "outputs/annotator_validation_workbooks_2026-11-23/synthesis"
INPUT = SYNTHESIS / "adjudication_required.json"
OUTPUT = SYNTHESIS / "external_validation_adjudication_workbook.xlsx"

NAVY = "1F4E78"
BLUE = "DDEBF7"
PALE_RED = "FCE8E6"
WHITE = "FFFFFF"
GREY = "D9E1F2"
GRID = Side(style="thin", color="D9E1F2")
THIN_BORDER = Border(left=GRID, right=GRID, top=GRID, bottom=GRID)


def style_header(ws, row: int, start: int, end: int) -> None:
    for col in range(start, end + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(name="Helvetica Neue", color=WHITE, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER


def style_body(ws, min_row: int, max_row: int, min_col: int, max_col: int) -> None:
    for row in ws.iter_rows(
        min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col
    ):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = THIN_BORDER


def reviewer_code(annotation: dict, code_order: list[str]) -> str:
    return " | ".join(str(annotation.get(code, "")) for code in code_order)


def evidence(annotation: dict) -> str:
    return "\n".join(
        str(annotation.get(field, "")).strip()
        for field in ("evidence_spans", "evidence_locations", "notes")
        if str(annotation.get(field, "")).strip()
    )


def main() -> None:
    data = json.loads(INPUT.read_text(encoding="utf-8"))

    wb = Workbook()
    instructions = wb.active
    instructions.title = "Instructions"
    full_text = wb.create_sheet("Full-text adjudication")
    exclusions = wb.create_sheet("Exclusion follow-up")

    instruction_rows = [
        ["External Validation Adjudication", ""],
        [
            "Purpose",
            "Resolve only the cases identified by the six-annotator synthesis. "
            "Preserve both reviewers' judgments; enter a final adjudicated decision "
            "in the blue columns.",
        ],
        [
            "Design",
            "24 unique full-text papers (19 double-coded) and 200 unique sampled "
            "model-excluded records (64 double-coded).",
        ],
        ["Follow-up required", "10 full-text papers and 19 title/abstract exclusions."],
        [
            "Full-text decisions",
            "Enter all seven final yes/no judgments and a concise rationale. Use the "
            "provided evidence and notes, and consult the paper wherever needed.",
        ],
        [
            "Exclusion decisions",
            "Enter a final include/exclude decision. If the title and abstract remain "
            "unclear, inspect the full text before making the final binary decision.",
        ],
        [
            "Important",
            "Do not report the pre-adjudication exclusion-confirmation rate as final. "
            "Rerun the synthesis after these decisions are incorporated.",
        ],
        [
            "Coding reminder",
            "Mention = explicit named axis or an unambiguous group in substantive paper "
            "content. Tested = used in data, methods, evaluation or results to analyse "
            "bias/fairness, compare subgroups, assess stereotypes or mitigation, evaluate "
            "model behaviour, or determine a task-relevant demographic effect.",
        ],
        [
            "Modality reminder",
            "Vision-primary or vision-language work is ineligible unless text/NLP analysis "
            "is primary or substantively separable under the review protocol.",
        ],
    ]
    for row in instruction_rows:
        instructions.append(row)
    instructions.merge_cells("A1:H1")
    instructions["A1"].fill = PatternFill("solid", fgColor=NAVY)
    instructions["A1"].font = Font(
        name="Helvetica Neue", color=WHITE, bold=True, size=16
    )
    instructions["A1"].alignment = Alignment(vertical="center")
    for row in range(2, 10):
        instructions.cell(row, 1).font = Font(
            name="Helvetica Neue", color=NAVY, bold=True
        )
        instructions.merge_cells(start_row=row, start_column=2, end_row=row, end_column=8)
    style_body(instructions, 2, 9, 1, 8)
    instructions.column_dimensions["A"].width = 24
    for col in range(2, 9):
        instructions.column_dimensions[get_column_letter(col)].width = 16
    for row in range(2, 10):
        instructions.row_dimensions[row].height = 52
    instructions.sheet_view.showGridLines = False

    code_order = [
        "wider_eligible",
        "age_mentioned",
        "age_tested",
        "race_ethnicity_mentioned",
        "race_ethnicity_tested",
        "gender_sex_mentioned",
        "gender_sex_tested",
    ]
    code_labels = [
        "Eligible",
        "Age mention",
        "Age tested",
        "Race mention",
        "Race tested",
        "Gender mention",
        "Gender tested",
    ]
    full_headers = [
        "Item ID",
        "Title",
        "Adjudication reason",
        "Model codes (age mention | age tested | race mention | race tested | gender mention | gender tested)",
        "Reviewer 1",
        "Reviewer 1 codes (eligible | age mention | age tested | race mention | race tested | gender mention | gender tested)",
        "Reviewer 1 evidence / notes",
        "Reviewer 2",
        "Reviewer 2 codes (eligible | age mention | age tested | race mention | race tested | gender mention | gender tested)",
        "Reviewer 2 evidence / notes",
        *[f"FINAL {label}" for label in code_labels],
        "Final rationale",
    ]
    full_text.append(full_headers)
    for item in data["full_text"]:
        annotations = item["annotations"]
        first = annotations[0]
        second = annotations[1] if len(annotations) > 1 else {}
        model = " | ".join(
            str(item.get("model_codes", {}).get(code, "")) for code in code_order[1:]
        )
        full_text.append(
            [
                item["item_id"],
                item["title"],
                "; ".join(item["adjudication_reasons"]),
                model,
                first.get("annotator", ""),
                reviewer_code(first, code_order),
                evidence(first),
                second.get("annotator", ""),
                reviewer_code(second, code_order) if second else "",
                evidence(second) if second else "",
                *([""] * 7),
                "",
            ]
        )
    full_last = full_text.max_row
    style_header(full_text, 1, 1, 18)
    style_body(full_text, 2, full_last, 1, 18)
    yes_no = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    full_text.add_data_validation(yes_no)
    yes_no.add(f"K2:Q{full_last}")
    for row in full_text.iter_rows(min_row=2, max_row=full_last, min_col=11, max_col=17):
        for cell in row:
            cell.fill = PatternFill("solid", fgColor=BLUE)
            cell.font = Font(name="Helvetica Neue", bold=True)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    full_text.conditional_formatting.add(
        f"K2:Q{full_last}",
        FormulaRule(formula=["ISBLANK(K2)"], fill=PatternFill("solid", fgColor=PALE_RED)),
    )
    widths = [11, 42, 26, 36, 14, 39, 52, 14, 39, 52] + [15] * 7 + [45]
    for col, width in enumerate(widths, 1):
        full_text.column_dimensions[get_column_letter(col)].width = width
    full_text.freeze_panes = "C2"
    full_text.auto_filter.ref = f"A1:R{full_last}"
    full_text.row_dimensions[1].height = 62
    full_text.sheet_view.showGridLines = False

    exclusion_headers = [
        "Item ID",
        "Title",
        "Adjudication reason",
        "Reviewer 1",
        "Reviewer 1 decision",
        "Reviewer 1 reason",
        "Reviewer 1 full text?",
        "Reviewer 1 confidence",
        "Reviewer 2",
        "Reviewer 2 decision",
        "Reviewer 2 reason",
        "Reviewer 2 full text?",
        "Reviewer 2 confidence",
        "FINAL decision",
        "FINAL principal reason",
        "FINAL full text consulted?",
        "Final rationale / evidence",
    ]
    exclusions.append(exclusion_headers)
    for item in data["exclusion_audit"]:
        annotations = item["annotations"]
        first = annotations[0]
        second = annotations[1] if len(annotations) > 1 else {}
        exclusions.append(
            [
                item["item_id"],
                item["title"],
                "; ".join(item["adjudication_reasons"]),
                first.get("annotator", ""),
                first.get("decision", ""),
                first.get("principal_reason", ""),
                first.get("full_text_needed", ""),
                first.get("confidence", ""),
                second.get("annotator", ""),
                second.get("decision", ""),
                second.get("principal_reason", ""),
                second.get("full_text_needed", ""),
                second.get("confidence", ""),
                "",
                "",
                "",
                "",
            ]
        )
    exclusion_last = exclusions.max_row
    style_header(exclusions, 1, 1, 17)
    style_body(exclusions, 2, exclusion_last, 1, 17)
    include_exclude = DataValidation(
        type="list", formula1='"include,exclude"', allow_blank=True
    )
    yes_no_exclusion = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    exclusions.add_data_validation(include_exclude)
    exclusions.add_data_validation(yes_no_exclusion)
    include_exclude.add(f"N2:N{exclusion_last}")
    yes_no_exclusion.add(f"P2:P{exclusion_last}")
    for row in exclusions.iter_rows(
        min_row=2, max_row=exclusion_last, min_col=14, max_col=17
    ):
        for cell in row:
            cell.fill = PatternFill("solid", fgColor=BLUE)
            cell.font = Font(name="Helvetica Neue", bold=True)
    widths = [11, 48, 28, 14, 16, 34, 16, 16, 14, 16, 34, 16, 16, 17, 34, 22, 48]
    for col, width in enumerate(widths, 1):
        exclusions.column_dimensions[get_column_letter(col)].width = width
    exclusions.freeze_panes = "C2"
    exclusions.auto_filter.ref = f"A1:Q{exclusion_last}"
    exclusions.row_dimensions[1].height = 62
    exclusions.sheet_view.showGridLines = False

    wb.save(OUTPUT)
    print(
        json.dumps(
            {
                "output": str(OUTPUT),
                "full_text_rows": len(data["full_text"]),
                "exclusion_rows": len(data["exclusion_audit"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
