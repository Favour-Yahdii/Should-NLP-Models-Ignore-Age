#!/usr/bin/env python3
"""Draw a reproducible simple-random validation sample from the 352 outputs."""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
DEFAULT_RESULTS = PIPELINE_DIR / "results/age352_operationalisation_normalized.json"
DEFAULT_CANDIDATES = PIPELINE_DIR / "data/age_tested_candidates.json"
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "validation"
DEFAULT_SAMPLE_SIZE = 100
DEFAULT_SEED = 20261120


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--sample-size", type=int, default=DEFAULT_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    results = json.loads(args.results.read_text(encoding="utf-8"))
    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    candidate_by_id = {row["candidate_id"]: row for row in candidates}

    if len(results) != 352 or len(candidate_by_id) != 352:
        raise SystemExit(
            f"Expected 352 results and candidates; found {len(results)} and "
            f"{len(candidate_by_id)}."
        )
    if not 1 <= args.sample_size <= len(results):
        raise SystemExit("Sample size must be between 1 and 352.")

    rng = random.Random(args.seed)
    sampled = rng.sample(results, args.sample_size)
    sampled.sort(key=lambda row: row["candidate_id"])

    joined = []
    for index, result in enumerate(sampled, start=1):
        candidate = candidate_by_id[result["candidate_id"]]
        row = dict(result)
        row.update(
            {
                "validation_sample_id": f"VAL-{index:03d}",
                "title": candidate["title"],
                "year": candidate.get("year", ""),
                "source": candidate.get("source", ""),
                "abstract": candidate.get("abstract", ""),
                "markdown_path": candidate["markdown_path"],
                "pdf_path": candidate.get("pdf_path", ""),
            }
        )
        joined.append(row)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "age352_validation_sample.json"
    csv_path = args.output_dir / "age352_validation_sample_index.csv"
    rare_path = args.output_dir / "age352_rare_role_audit.json"
    report_path = args.output_dir / "age352_validation_sample_report.json"

    json_path.write_text(
        json.dumps(joined, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "validation_sample_id",
                "candidate_id",
                "title",
                "year",
                "source",
                "age_primary_operationalisation",
                "coding_decision",
                "has_validation_warning",
            ],
        )
        writer.writeheader()
        for row in joined:
            writer.writerow(
                {
                    "validation_sample_id": row["validation_sample_id"],
                    "candidate_id": row["candidate_id"],
                    "title": row["title"],
                    "year": row["year"],
                    "source": row["source"],
                    "age_primary_operationalisation": row[
                        "age_primary_operationalisation"
                    ],
                    "coding_decision": row["coding_decision"],
                    "has_validation_warning": bool(row.get("_validation_warnings")),
                }
            )

    sampled_ids = {row["candidate_id"] for row in joined}
    rare_audit = []
    for result in results:
        if (
            result.get("age_primary_operationalisation")
            == "task_stratification_variable"
            and result["candidate_id"] not in sampled_ids
        ):
            candidate = candidate_by_id[result["candidate_id"]]
            row = dict(result)
            row.update(
                {
                    "validation_sample_id": f"RARE-{len(rare_audit) + 1:03d}",
                    "title": candidate["title"],
                    "year": candidate.get("year", ""),
                    "source": candidate.get("source", ""),
                    "abstract": candidate.get("abstract", ""),
                    "markdown_path": candidate["markdown_path"],
                    "pdf_path": candidate.get("pdf_path", ""),
                }
            )
            rare_audit.append(row)
    rare_path.write_text(
        json.dumps(rare_audit, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    report = {
        "sampling_method": "simple random sample without replacement",
        "population_size": len(results),
        "sample_size": args.sample_size,
        "seed": args.seed,
        "primary_role_distribution": dict(
            Counter(row["age_primary_operationalisation"] for row in joined)
        ),
        "coding_decision_distribution": dict(
            Counter(row["coding_decision"] for row in joined)
        ),
        "records_with_any_mechanical_warning": sum(
            bool(row.get("_validation_warnings")) for row in joined
        ),
        "records_with_long_quote_warning": sum(
            any("too long" in warning for warning in row.get("_validation_warnings", []))
            for row in joined
        ),
        "records_with_fairness_label_warning": sum(
            any("fairness_logic" in warning for warning in row.get("_validation_warnings", []))
            for row in joined
        ),
        "supplemental_rare_role_audit_count": len(rare_audit),
        "supplemental_rare_role_audit_note": (
            "All task-stratification primary-role records not selected in the "
            "simple random sample. These records are a qualitative class audit "
            "and must not be included in unweighted overall agreement estimates."
        ),
        "outputs": {
            "json": str(json_path),
            "csv": str(csv_path),
            "rare_role_audit_json": str(rare_path),
        },
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Population: {len(results)}")
    print(f"Sample:     {len(joined)}")
    print(f"Seed:       {args.seed}")
    print(f"JSON:       {json_path}")
    print(f"Report:     {report_path}")


if __name__ == "__main__":
    main()
