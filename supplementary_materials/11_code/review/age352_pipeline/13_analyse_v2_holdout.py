#!/usr/bin/env python3
"""Analyse the completed version-2 age-352 holdout validation."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl


PIPELINE_DIR = Path(__file__).resolve().parent
DEFAULT_INPUT = PIPELINE_DIR / "age352_v2_holdout_validation_reviewer1_complete.xlsm"
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "validation/v2_holdout_analysis"

ROLE_ALIASES = {
    "group_fairness_evauation_variable": "group_fairness_evaluation_variable",
}

ADJUDICATION_RESOLUTIONS = {
    "VAL-055": {
        "final_eligibility": "include",
        "resolution_date": "2026-11-23",
        "resolution": (
            "Retain as included following human adjudication. The study evaluates "
            "LLMs and age-related fairness across multiple clinical datasets."
        ),
    }
}


def clean(value: object) -> str:
    return str(value or "").strip()


def canonical_role(value: object) -> str:
    text = clean(value)
    return ROLE_ALIASES.get(text, text)


def role_set(value: object) -> set[str]:
    text = clean(value)
    if not text or text.casefold() == "none":
        return set()
    return {
        canonical_role(item)
        for item in text.split(";")
        if canonical_role(item)
    }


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


def read_validation_rows(path: Path) -> list[dict]:
    workbook = openpyxl.load_workbook(
        path, read_only=False, data_only=False, keep_vba=True
    )
    if "Validation" not in workbook.sheetnames:
        raise SystemExit("The workbook has no Validation sheet.")
    sheet = workbook["Validation"]
    headers = [sheet.cell(1, column).value for column in range(1, 26)]
    rows = [
        dict(
            zip(
                headers,
                [sheet.cell(row, column).value for column in range(1, 26)],
            )
        )
        for row in range(2, sheet.max_row + 1)
        if clean(sheet.cell(row, 1).value)
    ]
    return rows


def model_eligibility(row: dict) -> str:
    return "include" if clean(row["v2_eligibility"]) == "eligible" else "exclude"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    rows = read_validation_rows(args.input)
    if len(rows) != 50:
        raise SystemExit(f"Expected 50 holdout rows; found {len(rows)}.")
    if len({clean(row["candidate_id"]) for row in rows}) != 50:
        raise SystemExit("Candidate IDs are not unique.")

    required = [
        "reviewer",
        "human_eligibility",
        "human_primary_role",
        "human_secondary_roles",
        "evidence_support",
    ]
    incomplete = {
        clean(row["validation_sample_id"]): [
            field for field in required if not clean(row.get(field))
        ]
        for row in rows
        if any(not clean(row.get(field)) for field in required)
    }
    if incomplete:
        raise SystemExit(f"Rows contain missing required fields: {incomplete}")

    model_eligibility_values = [model_eligibility(row) for row in rows]
    human_eligibility_values = [clean(row["human_eligibility"]) for row in rows]
    eligibility_matches = sum(
        model == human
        for model, human in zip(model_eligibility_values, human_eligibility_values)
    )
    eligibility_confusion = Counter(
        zip(model_eligibility_values, human_eligibility_values)
    )

    human_included = [row for row in rows if clean(row["human_eligibility"]) == "include"]
    jointly_included = [
        row
        for row in human_included
        if model_eligibility(row) == "include"
    ]

    def role_metrics(subset: list[dict]) -> dict:
        model_primary = [canonical_role(row["v2_primary_role"]) for row in subset]
        human_primary = [canonical_role(row["human_primary_role"]) for row in subset]
        primary_matches = sum(
            model == human for model, human in zip(model_primary, human_primary)
        )
        secondary_matches = sum(
            role_set(row["v2_secondary_roles"])
            == role_set(row["human_secondary_roles"])
            for row in subset
        )
        jaccards = []
        for row in subset:
            model_roles = role_set(row["v2_secondary_roles"])
            human_roles = role_set(row["human_secondary_roles"])
            union = model_roles | human_roles
            jaccards.append(
                len(model_roles & human_roles) / len(union) if union else 1.0
            )
        return {
            "count": len(subset),
            "primary_exact_agreement": proportion(primary_matches, len(subset)),
            "primary_kappa": kappa(model_primary, human_primary),
            "secondary_exact_set_agreement": proportion(
                secondary_matches, len(subset)
            ),
            "secondary_mean_jaccard": (
                sum(jaccards) / len(jaccards) if jaccards else None
            ),
        }

    eligibility_disagreements = []
    primary_disagreements = []
    secondary_disagreements = []
    direct_disagreement_despite_full_support = []
    typo_rows = []

    for row in rows:
        sample_id = clean(row["validation_sample_id"])
        if "group_fairness_evauation_variable" in clean(row["human_secondary_roles"]):
            typo_rows.append(sample_id)

        eligibility_differs = model_eligibility(row) != clean(row["human_eligibility"])
        primary_differs = False
        secondary_differs = False
        if clean(row["human_eligibility"]) == "include":
            primary_differs = canonical_role(row["v2_primary_role"]) != canonical_role(
                row["human_primary_role"]
            )
            secondary_differs = role_set(row["v2_secondary_roles"]) != role_set(
                row["human_secondary_roles"]
            )

        base = {
            "validation_sample_id": sample_id,
            "candidate_id": clean(row["candidate_id"]),
            "title": clean(row["title"]),
            "model_eligibility": model_eligibility(row),
            "human_eligibility": clean(row["human_eligibility"]),
            "model_primary_role": canonical_role(row["v2_primary_role"]),
            "human_primary_role": canonical_role(row["human_primary_role"]),
            "model_secondary_roles": "; ".join(sorted(role_set(row["v2_secondary_roles"]))) or "none",
            "human_secondary_roles": "; ".join(sorted(role_set(row["human_secondary_roles"]))) or "none",
            "evidence_support": clean(row["evidence_support"]),
            "review_notes": clean(row["review_notes"]),
        }
        if eligibility_differs:
            eligibility_disagreements.append(base)
        if primary_differs:
            primary_disagreements.append(base)
        if secondary_differs:
            secondary_disagreements.append(base)
        if (
            clean(row["evidence_support"]) == "fully_supported"
            and (eligibility_differs or primary_differs or secondary_differs)
        ):
            direct_disagreement_despite_full_support.append(sample_id)

    evidence_counts = Counter(clean(row["evidence_support"]) for row in rows)
    model_eligible = sum(value == "include" for value in model_eligibility_values)
    human_includes = sum(value == "include" for value in human_eligibility_values)
    model_eligible_human_include = eligibility_confusion[("include", "include")]

    human_primary_distribution = Counter(
        canonical_role(row["human_primary_role"]) for row in human_included
    )
    primary_confusion: dict[str, Counter] = defaultdict(Counter)
    for row in human_included:
        primary_confusion[canonical_role(row["v2_primary_role"])][
            canonical_role(row["human_primary_role"])
        ] += 1

    summary = {
        "source_file": str(args.input),
        "sample_design": {
            "population": 352,
            "original_simple_random_sample": 100,
            "development_records": 50,
            "untouched_v2_holdout_records": 50,
            "development_holdout_overlap": 0,
            "caution": (
                "The holdout was the unreviewed half of the original 100-paper "
                "simple-random sample, not a newly drawn 50-paper simple-random "
                "sample. Confidence intervals are therefore reported as descriptive."
            ),
        },
        "completed_rows": len(rows),
        "human_decisions": dict(Counter(human_eligibility_values)),
        "model_decisions": dict(Counter(model_eligibility_values)),
        "eligibility_exact_agreement": proportion(eligibility_matches, len(rows)),
        "eligibility_kappa": kappa(
            model_eligibility_values, human_eligibility_values
        ),
        "eligibility_confusion_model_by_human": {
            f"model_{model}__human_{human}": count
            for (model, human), count in sorted(eligibility_confusion.items())
        },
        "model_eligible_positive_agreement": proportion(
            model_eligible_human_include, model_eligible
        ),
        "human_include_detection": proportion(
            model_eligible_human_include, human_includes
        ),
        "roles_among_human_included": role_metrics(human_included),
        "roles_among_jointly_included": role_metrics(jointly_included),
        "human_primary_distribution": dict(human_primary_distribution),
        "primary_confusion_among_human_included": {
            model: dict(human) for model, human in primary_confusion.items()
        },
        "reviewer_entered_evidence_support": dict(evidence_counts),
        "fully_supported_rating": proportion(evidence_counts["fully_supported"], len(rows)),
        "eligibility_disagreements": eligibility_disagreements,
        "post_validation_adjudication_resolutions": ADJUDICATION_RESOLUTIONS,
        "primary_disagreements": primary_disagreements,
        "secondary_disagreements": secondary_disagreements,
        "normalized_label_typo_rows": typo_rows,
        "full_support_rows_with_direct_coding_disagreement": (
            direct_disagreement_despite_full_support
        ),
        "evidence_support_interpretation_note": (
            "Because several rows marked fully_supported still contain different "
            "model and human roles, direct model-versus-human fields are used for "
            "agreement statistics. The evidence_support field is reported only as "
            "a reviewer-entered evidence rating."
        ),
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary_json = args.output_dir / "v2_holdout_summary.json"
    summary_json.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    disagreement_csv = args.output_dir / "v2_holdout_disagreements.csv"
    fields = [
        "disagreement_types",
        "validation_sample_id",
        "candidate_id",
        "title",
        "model_eligibility",
        "human_eligibility",
        "model_primary_role",
        "human_primary_role",
        "model_secondary_roles",
        "human_secondary_roles",
        "evidence_support",
        "review_notes",
    ]
    disagreement_by_id: dict[str, dict] = {}
    for kind, records in [
        ("eligibility", eligibility_disagreements),
        ("primary", primary_disagreements),
        ("secondary", secondary_disagreements),
    ]:
        for record in records:
            sample_id = record["validation_sample_id"]
            if sample_id not in disagreement_by_id:
                disagreement_by_id[sample_id] = {
                    **record,
                    "disagreement_types": [],
                }
            disagreement_by_id[sample_id]["disagreement_types"].append(kind)
    with disagreement_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for sample_id in sorted(disagreement_by_id):
            record = dict(disagreement_by_id[sample_id])
            record["disagreement_types"] = "; ".join(record["disagreement_types"])
            writer.writerow({field: record.get(field, "") for field in fields})

    corrected_labels_csv = args.output_dir / "v2_holdout_human_labels.csv"
    label_fields = [
        "validation_sample_id",
        "candidate_id",
        "title",
        "human_eligibility",
        "human_primary_role",
        "human_secondary_roles",
        "evidence_support",
        "review_notes",
    ]
    with corrected_labels_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=label_fields)
        writer.writeheader()
        for row in rows:
            human_eligibility = clean(row["human_eligibility"])
            writer.writerow(
                {
                    "validation_sample_id": clean(row["validation_sample_id"]),
                    "candidate_id": clean(row["candidate_id"]),
                    "title": clean(row["title"]),
                    "human_eligibility": human_eligibility,
                    "human_primary_role": (
                        canonical_role(row["human_primary_role"])
                        if human_eligibility == "include"
                        else "not_applicable"
                    ),
                    "human_secondary_roles": (
                        "; ".join(sorted(role_set(row["human_secondary_roles"]))) or "none"
                        if human_eligibility == "include"
                        else "none"
                    ),
                    "evidence_support": clean(row["evidence_support"]),
                    "review_notes": clean(row["review_notes"]),
                }
            )

    eligibility = summary["eligibility_exact_agreement"]
    primary = summary["roles_among_jointly_included"]["primary_exact_agreement"]
    secondary = summary["roles_among_jointly_included"]["secondary_exact_set_agreement"]
    lines = [
        f"Completed untouched holdout records: {len(rows)}",
        f"Human include: {human_includes}; exclude: {len(rows) - human_includes}",
        (
            f"Eligibility exact agreement: {eligibility['numerator']}/{eligibility['denominator']} "
            f"({eligibility['percent']:.1f}%; Wilson 95% CI "
            f"{eligibility['wilson_95_ci_percent'][0]:.1f}-"
            f"{eligibility['wilson_95_ci_percent'][1]:.1f})"
        ),
        f"Eligibility Cohen's kappa: {summary['eligibility_kappa']:.3f}",
        (
            f"Primary-role exact agreement among jointly included papers: "
            f"{primary['numerator']}/{primary['denominator']} "
            f"({primary['percent']:.1f}%; Wilson 95% CI "
            f"{primary['wilson_95_ci_percent'][0]:.1f}-"
            f"{primary['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            "Primary-role Cohen's kappa among jointly included papers: "
            f"{summary['roles_among_jointly_included']['primary_kappa']:.3f}"
        ),
        (
            f"Secondary-role exact-set agreement among jointly included papers: "
            f"{secondary['numerator']}/{secondary['denominator']} "
            f"({secondary['percent']:.1f}%; Wilson 95% CI "
            f"{secondary['wilson_95_ci_percent'][0]:.1f}-"
            f"{secondary['wilson_95_ci_percent'][1]:.1f})"
        ),
        (
            "Secondary-role mean Jaccard among jointly included papers: "
            f"{summary['roles_among_jointly_included']['secondary_mean_jaccard']:.3f}"
        ),
        f"Eligibility disagreements resolved by human labels: {len(eligibility_disagreements)}",
        "VAL-055 final adjudicated decision: include",
        f"Normalized secondary-label spelling error: {', '.join(typo_rows) or 'none'}",
        "",
        summary["sample_design"]["caution"],
        summary["evidence_support_interpretation_note"],
    ]
    summary_txt = args.output_dir / "v2_holdout_summary.txt"
    summary_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(summary_txt.read_text(encoding="utf-8"))
    print(f"Summary JSON:       {summary_json}")
    print(f"Disagreements CSV:  {disagreement_csv}")
    print(f"Human labels CSV:   {corrected_labels_csv}")


if __name__ == "__main__":
    main()
