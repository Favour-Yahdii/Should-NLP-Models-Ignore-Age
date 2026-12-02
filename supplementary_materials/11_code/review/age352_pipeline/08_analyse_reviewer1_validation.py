#!/usr/bin/env python3
"""Analyse completed Reviewer 1 records from the operationalisation workbook."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = (
    PROJECT_ROOT
    / "outputs/age352_pipeline/age352_operationalisation_validation_reviewer1_complete.csv"
)
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "validation/reviewer1_phase1_analysis"


def clean(value: str | None) -> str:
    return str(value or "").strip()


def role_set(value: str | None) -> set[str]:
    text = clean(value)
    if not text or text.casefold() == "none":
        return set()
    return {item.strip() for item in text.split(";") if item.strip()}


def wilson(successes: int, total: int, z: float = 1.959963984540054) -> list[float]:
    if total == 0:
        return [float("nan"), float("nan")]
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = (
        z
        * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
        / denominator
    )
    return [centre - half, centre + half]


def kappa(left: list[str], right: list[str]) -> float | None:
    if len(left) != len(right) or not left:
        return None
    n = len(left)
    observed = sum(a == b for a, b in zip(left, right)) / n
    left_counts = Counter(left)
    right_counts = Counter(right)
    categories = set(left_counts) | set(right_counts)
    expected = sum(
        (left_counts[category] / n) * (right_counts[category] / n)
        for category in categories
    )
    if math.isclose(expected, 1.0):
        return None
    return (observed - expected) / (1 - expected)


def proportion(successes: int, total: int) -> dict:
    low, high = wilson(successes, total)
    return {
        "numerator": successes,
        "denominator": total,
        "proportion": successes / total if total else None,
        "percent": 100 * successes / total if total else None,
        "wilson_95_ci": [low, high],
        "wilson_95_ci_percent": [100 * low, 100 * high],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        all_rows = list(csv.DictReader(handle))
    completed = [row for row in all_rows if clean(row.get("r1_substantive_decision"))]
    if len(completed) != 50:
        raise SystemExit(f"Expected 50 completed Reviewer 1 records; found {len(completed)}.")

    required = [
        "reviewer_1",
        "r1_substantive_decision",
        "r1_primary_role",
        "r1_secondary_roles",
        "r1_evidence_support",
    ]
    incomplete = {
        row["validation_sample_id"]: [field for field in required if not clean(row.get(field))]
        for row in completed
        if any(not clean(row.get(field)) for field in required)
    }
    if incomplete:
        raise SystemExit(f"Completed rows contain missing fields: {incomplete}")

    human_included = [
        row for row in completed if clean(row["r1_substantive_decision"]) == "include"
    ]
    excluded = [
        row for row in completed if clean(row["r1_substantive_decision"]) == "exclude"
    ]

    primary_matches = sum(
        clean(row["model_primary_role"]) == clean(row["r1_primary_role"])
        for row in human_included
    )
    secondary_matches = sum(
        role_set(row["model_secondary_roles"]) == role_set(row["r1_secondary_roles"])
        for row in human_included
    )
    secondary_jaccards = []
    for row in human_included:
        model_roles = role_set(row["model_secondary_roles"])
        human_roles = role_set(row["r1_secondary_roles"])
        union = model_roles | human_roles
        secondary_jaccards.append(
            len(model_roles & human_roles) / len(union) if union else 1.0
        )

    primary_confusion: dict[str, Counter] = defaultdict(Counter)
    for row in human_included:
        primary_confusion[clean(row["model_primary_role"])][
            clean(row["r1_primary_role"])
        ] += 1

    evidence_counts = Counter(clean(row["r1_evidence_support"]) for row in completed)
    model_primary = [clean(row["model_primary_role"]) for row in human_included]
    human_primary = [clean(row["r1_primary_role"]) for row in human_included]

    completed_ids = [row["validation_sample_id"] for row in completed]
    completed_is_full_random_sample = completed_ids == [
        f"VAL-{index:03d}" for index in range(1, 51)
    ]

    summary = {
        "source_file": str(args.input),
        "workbook_population_rows": len(all_rows),
        "completed_reviewer1_rows": len(completed),
        "completed_sample_ids": completed_ids,
        "sampling_caution": (
            "The completed 50 are a user-selected subset of the reproducible "
            "100-paper simple-random sample, not a separately drawn simple-random "
            "sample of 50. Treat confidence intervals as descriptive unless all "
            "100 are completed or a prespecified random phase subset is used."
        ),
        "completed_rows_equal_first_50": completed_is_full_random_sample,
        "substantive_inclusion_agreement": proportion(len(human_included), len(completed)),
        "human_decisions": dict(
            Counter(clean(row["r1_substantive_decision"]) for row in completed)
        ),
        "evidence_support": dict(evidence_counts),
        "fully_supported": proportion(evidence_counts["fully_supported"], len(completed)),
        "primary_exact_agreement_among_human_included": proportion(
            primary_matches, len(human_included)
        ),
        "primary_model_human_kappa_among_human_included": kappa(
            model_primary, human_primary
        ),
        "secondary_exact_set_agreement_among_human_included": proportion(
            secondary_matches, len(human_included)
        ),
        "secondary_mean_jaccard_among_human_included": (
            sum(secondary_jaccards) / len(secondary_jaccards)
            if secondary_jaccards
            else None
        ),
        "model_primary_distribution_completed": dict(
            Counter(clean(row["model_primary_role"]) for row in completed)
        ),
        "human_primary_distribution_included": dict(Counter(human_primary)),
        "primary_confusion_among_human_included": {
            model: dict(human) for model, human in primary_confusion.items()
        },
        "excluded_count": len(excluded),
        "excluded_records": [
            {
                "validation_sample_id": row["validation_sample_id"],
                "candidate_id": row["candidate_id"],
                "title": row["title"],
                "notes": row["r1_notes"],
            }
            for row in excluded
        ],
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = args.output_dir / "reviewer1_phase1_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    corrections_path = args.output_dir / "reviewer1_phase1_corrections.csv"
    correction_fields = [
        "validation_sample_id",
        "candidate_id",
        "title",
        "model_coding_decision",
        "r1_substantive_decision",
        "model_primary_role",
        "r1_primary_role",
        "model_secondary_roles",
        "r1_secondary_roles",
        "r1_evidence_support",
        "r1_notes",
    ]
    with corrections_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=correction_fields)
        writer.writeheader()
        for row in completed:
            changed = (
                clean(row["r1_substantive_decision"]) != "include"
                or clean(row["model_primary_role"]) != clean(row["r1_primary_role"])
                or role_set(row["model_secondary_roles"])
                != role_set(row["r1_secondary_roles"])
                or clean(row["r1_evidence_support"]) != "fully_supported"
            )
            if changed:
                writer.writerow({field: row.get(field, "") for field in correction_fields})

    text_path = args.output_dir / "reviewer1_phase1_summary.txt"
    inc = summary["substantive_inclusion_agreement"]
    pri = summary["primary_exact_agreement_among_human_included"]
    sec = summary["secondary_exact_set_agreement_among_human_included"]
    full = summary["fully_supported"]
    lines = [
        f"Completed Reviewer 1 records: {len(completed)}",
        f"Human include: {len(human_included)}; exclude: {len(excluded)}",
        (
            f"Substantive inclusion agreement: {inc['numerator']}/{inc['denominator']} "
            f"({inc['percent']:.1f}%; Wilson 95% CI "
            f"{inc['wilson_95_ci_percent'][0]:.1f}-{inc['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            f"Fully supported overall coding: {full['numerator']}/{full['denominator']} "
            f"({full['percent']:.1f}%; Wilson 95% CI "
            f"{full['wilson_95_ci_percent'][0]:.1f}-{full['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            f"Primary exact agreement among human-included papers: "
            f"{pri['numerator']}/{pri['denominator']} ({pri['percent']:.1f}%; "
            f"Wilson 95% CI {pri['wilson_95_ci_percent'][0]:.1f}-"
            f"{pri['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            f"Primary model-human kappa among human-included papers: "
            f"{summary['primary_model_human_kappa_among_human_included']:.3f}"
        ),
        (
            f"Secondary exact-set agreement among human-included papers: "
            f"{sec['numerator']}/{sec['denominator']} ({sec['percent']:.1f}%; "
            f"Wilson 95% CI {sec['wilson_95_ci_percent'][0]:.1f}-"
            f"{sec['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            f"Secondary mean Jaccard among human-included papers: "
            f"{summary['secondary_mean_jaccard_among_human_included']:.3f}"
        ),
        "",
        "Important: completed records are not a separately drawn simple-random sample of 50.",
    ]
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(text_path.read_text(encoding="utf-8"))
    print(f"Summary JSON: {summary_path}")
    print(f"Corrections:  {corrections_path}")


if __name__ == "__main__":
    main()
