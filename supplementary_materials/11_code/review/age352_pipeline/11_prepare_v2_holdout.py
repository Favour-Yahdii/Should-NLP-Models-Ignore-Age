#!/usr/bin/env python3
"""Prepare the untouched 50-paper holdout with version-2 model outputs."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMPLETED = (
    PROJECT_ROOT
    / "outputs/age352_pipeline/age352_operationalisation_validation_reviewer1_complete.csv"
)
DEFAULT_SAMPLE = PIPELINE_DIR / "validation/age352_validation_sample.json"
DEFAULT_V2 = PIPELINE_DIR / "results_v2/age352_operationalisation_normalized.json"
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "validation/v2_holdout"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--completed", type=Path, default=DEFAULT_COMPLETED)
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--v2", type=Path, default=DEFAULT_V2)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    with args.completed.open(encoding="utf-8-sig", newline="") as handle:
        workbook_rows = list(csv.DictReader(handle))
    completed_ids = {
        row["candidate_id"]
        for row in workbook_rows
        if str(row.get("r1_substantive_decision") or "").strip()
    }
    if len(completed_ids) != 50:
        raise SystemExit(f"Expected 50 completed development records; found {len(completed_ids)}.")

    sample = json.loads(args.sample.read_text(encoding="utf-8"))
    sample_by_id = {row["candidate_id"]: row for row in sample}
    v2 = json.loads(args.v2.read_text(encoding="utf-8"))
    v2_by_id = {row["candidate_id"]: row for row in v2}

    holdout_ids = [
        row["candidate_id"] for row in sample if row["candidate_id"] not in completed_ids
    ]
    if len(holdout_ids) != 50:
        raise SystemExit(f"Expected 50 untouched holdout records; found {len(holdout_ids)}.")

    holdout = []
    for candidate_id in holdout_ids:
        metadata = sample_by_id[candidate_id]
        result = dict(v2_by_id[candidate_id])
        result.update(
            {
                "validation_sample_id": metadata["validation_sample_id"],
                "title": metadata["title"],
                "year": metadata.get("year", ""),
                "source": metadata.get("source", ""),
                "markdown_path": metadata["markdown_path"],
                "pdf_path": metadata.get("pdf_path", ""),
            }
        )
        holdout.append(result)

    overlap = completed_ids & {row["candidate_id"] for row in holdout}
    if overlap:
        raise SystemExit(f"Development/holdout overlap detected: {sorted(overlap)}")

    holdout.sort(key=lambda row: row["validation_sample_id"])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output_path = args.output_dir / "age352_v2_holdout50.json"
    report_path = args.output_dir / "age352_v2_holdout50_report.json"
    output_path.write_text(
        json.dumps(holdout, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report = {
        "original_random_sample_size": len(sample),
        "development_records_completed": len(completed_ids),
        "untouched_holdout_records": len(holdout),
        "development_holdout_overlap": 0,
        "v2_eligibility_distribution": dict(
            Counter(row.get("wider_corpus_eligibility") for row in holdout)
        ),
        "v2_primary_role_distribution": dict(
            Counter(row.get("age_primary_operationalisation") for row in holdout)
        ),
        "output": str(output_path),
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Development records: {len(completed_ids)}")
    print(f"Holdout records:     {len(holdout)}")
    print(f"Overlap:             {len(overlap)}")
    print(f"Output:              {output_path}")


if __name__ == "__main__":
    main()
