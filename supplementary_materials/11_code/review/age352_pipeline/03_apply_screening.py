#!/usr/bin/env python3
"""Validate a completed screening workbook and freeze the eligible corpus.

By default, every candidate must have either an adjudicated decision or two
matching non-uncertain reviewer decisions. The script writes new manifests and
creates a separate symlink staging tree for the operationalisation batch. It
does not change the workbook or any file from the original 85-paper pipeline.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from openpyxl import load_workbook


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CANDIDATES = PIPELINE_DIR / "data/age_tested_candidates.json"
DEFAULT_WORKBOOK = (
    PROJECT_ROOT / "outputs/age352_pipeline/age352_full_text_screening.xlsx"
)
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "screened"
DEFAULT_STAGING_DIR = PIPELINE_DIR / "work/eligible_full_texts"

ELIGIBILITY_VALUES = {"include", "exclude", "uncertain"}
FINAL_VALUES = {"include", "exclude"}


def clean(value) -> str:
    return str(value or "").strip()


def resolve(row: dict, allow_single_reviewer: bool) -> tuple[str, str]:
    adjudicated = clean(row.get("adjudicated_eligibility")).lower()
    reviewer_1 = clean(row.get("reviewer_1_eligibility")).lower()
    reviewer_2 = clean(row.get("reviewer_2_eligibility")).lower()

    for name, value in [
        ("reviewer_1_eligibility", reviewer_1),
        ("reviewer_2_eligibility", reviewer_2),
    ]:
        if value and value not in ELIGIBILITY_VALUES:
            raise ValueError(f"Invalid {name}: {value!r}")
    if adjudicated and adjudicated not in FINAL_VALUES:
        raise ValueError(f"Invalid adjudicated_eligibility: {adjudicated!r}")

    if adjudicated:
        return adjudicated, "adjudicated"
    if reviewer_1 == reviewer_2 and reviewer_1 in FINAL_VALUES:
        return reviewer_1, "reviewer_agreement"
    if allow_single_reviewer:
        usable = [value for value in (reviewer_1, reviewer_2) if value in FINAL_VALUES]
        if len(usable) == 1:
            return usable[0], "single_reviewer"
    return "", "unresolved"


def load_rows(workbook_path: Path) -> list[dict]:
    workbook = load_workbook(workbook_path, read_only=False, data_only=False)
    if "Screening" not in workbook.sheetnames:
        raise ValueError("Workbook does not contain a 'Screening' sheet.")
    sheet = workbook["Screening"]
    headers = [clean(cell.value) for cell in sheet[1]]
    if len(headers) != len(set(headers)):
        raise ValueError("Screening sheet contains duplicate column names.")
    rows = []
    for values in sheet.iter_rows(min_row=2, values_only=True):
        row = dict(zip(headers, values))
        if clean(row.get("candidate_id")):
            rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--staging-dir", type=Path, default=DEFAULT_STAGING_DIR)
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--allow-single-reviewer", action="store_true")
    args = parser.parse_args()

    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    candidate_by_id = {row["candidate_id"]: row for row in candidates}
    workbook_rows = load_rows(args.workbook)

    if len(workbook_rows) != len(candidates):
        raise SystemExit(
            f"Workbook contains {len(workbook_rows)} candidates; expected {len(candidates)}."
        )
    unknown_ids = sorted(
        clean(row.get("candidate_id"))
        for row in workbook_rows
        if clean(row.get("candidate_id")) not in candidate_by_id
    )
    if unknown_ids:
        raise SystemExit(f"Workbook contains unknown candidate IDs: {unknown_ids[:10]}")

    eligible = []
    excluded = []
    unresolved = []

    for workbook_row in workbook_rows:
        candidate_id = clean(workbook_row.get("candidate_id"))
        source = dict(candidate_by_id[candidate_id])
        try:
            decision, basis = resolve(workbook_row, args.allow_single_reviewer)
        except ValueError as error:
            raise SystemExit(f"{candidate_id}: {error}") from error

        adjudicated = clean(workbook_row.get("adjudicated_eligibility")).lower()
        final_reason = clean(workbook_row.get("adjudicated_exclusion_reason"))
        if not final_reason and basis == "reviewer_agreement":
            reason_1 = clean(workbook_row.get("reviewer_1_exclusion_reason"))
            reason_2 = clean(workbook_row.get("reviewer_2_exclusion_reason"))
            final_reason = reason_1 if reason_1 == reason_2 else ""

        source["screening_review"] = {
            "reviewer_1": clean(workbook_row.get("reviewer_1")),
            "reviewer_1_eligibility": clean(
                workbook_row.get("reviewer_1_eligibility")
            ).lower(),
            "reviewer_1_exclusion_reason": clean(
                workbook_row.get("reviewer_1_exclusion_reason")
            ),
            "reviewer_1_notes": clean(workbook_row.get("reviewer_1_notes")),
            "reviewer_2": clean(workbook_row.get("reviewer_2")),
            "reviewer_2_eligibility": clean(
                workbook_row.get("reviewer_2_eligibility")
            ).lower(),
            "reviewer_2_exclusion_reason": clean(
                workbook_row.get("reviewer_2_exclusion_reason")
            ),
            "reviewer_2_notes": clean(workbook_row.get("reviewer_2_notes")),
            "adjudicated_eligibility": adjudicated,
            "adjudicated_exclusion_reason": clean(
                workbook_row.get("adjudicated_exclusion_reason")
            ),
            "adjudication_notes": clean(workbook_row.get("adjudication_notes")),
            "adjudicator": clean(workbook_row.get("adjudicator")),
            "resolved_eligibility": decision,
            "resolution_basis": basis,
            "resolved_exclusion_reason": final_reason,
        }

        if decision == "include":
            eligible.append(source)
        elif decision == "exclude":
            if not final_reason:
                source["screening_review"]["validation_warning"] = (
                    "Excluded record has no resolved exclusion reason."
                )
            excluded.append(source)
        else:
            unresolved.append(source)

    if unresolved and not args.allow_incomplete:
        unresolved_ids = [row["candidate_id"] for row in unresolved]
        raise SystemExit(
            f"{len(unresolved)} candidates remain unresolved. Complete/adjudicate the "
            f"workbook or rerun with --allow-incomplete. First IDs: {unresolved_ids[:10]}"
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    eligible_path = args.output_dir / "eligible_age_corpus.json"
    excluded_path = args.output_dir / "excluded_age_candidates.json"
    unresolved_path = args.output_dir / "unresolved_age_candidates.json"
    summary_path = args.output_dir / "screening_summary.json"

    eligible_path.write_text(
        json.dumps(eligible, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    excluded_path.write_text(
        json.dumps(excluded, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    unresolved_path.write_text(
        json.dumps(unresolved, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    summary = {
        "candidate_count": len(candidates),
        "eligible_count": len(eligible),
        "excluded_count": len(excluded),
        "unresolved_count": len(unresolved),
        "allow_single_reviewer": args.allow_single_reviewer,
        "source_workbook": str(args.workbook),
        "outputs": {
            "eligible": str(eligible_path),
            "excluded": str(excluded_path),
            "unresolved": str(unresolved_path),
        },
        "original_age85_modified": False,
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    if args.staging_dir.exists() and any(args.staging_dir.iterdir()):
        raise SystemExit(
            f"Screening manifests were written, but staging directory is not empty: "
            f"{args.staging_dir}. Use a new --staging-dir to avoid overwriting a prior run."
        )
    args.staging_dir.mkdir(parents=True, exist_ok=True)
    for row in eligible:
        paper_dir = args.staging_dir / row["candidate_id"]
        paper_dir.mkdir(parents=False, exist_ok=False)
        source_path = Path(row["markdown_path"]).resolve()
        link_path = paper_dir / "paper.md"
        os.symlink(source_path, link_path)

    print(f"Eligible:   {len(eligible)}")
    print(f"Excluded:   {len(excluded)}")
    print(f"Unresolved: {len(unresolved)}")
    print(f"Manifest:   {eligible_path}")
    print(f"Staging:    {args.staging_dir}")


if __name__ == "__main__":
    main()
