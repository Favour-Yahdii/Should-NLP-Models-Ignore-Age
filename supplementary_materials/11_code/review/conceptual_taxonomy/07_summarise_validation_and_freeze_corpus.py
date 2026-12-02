#!/usr/bin/env python3
"""Summarise the completed validation and freeze the 311-paper taxonomy."""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
RESULTS_DIR = SCRIPT_DIR / "results"
NORMALIZED_PATH = RESULTS_DIR / "conceptual_taxonomy_normalized.json"
VERIFIED_PATH = RESULTS_DIR / "conceptual_taxonomy_validation_verified.json"
SELECTION_PATH = SCRIPT_DIR / "work" / "conceptual_taxonomy_validation_sample.json"

CORPUS_JSON = RESULTS_DIR / "conceptual_taxonomy_final_311.json"
CORPUS_CSV = RESULTS_DIR / "conceptual_taxonomy_final_311.csv"
SUMMARY_JSON = RESULTS_DIR / "conceptual_taxonomy_validation_summary.json"
SUMMARY_CSV = RESULTS_DIR / "conceptual_taxonomy_category_summary.csv"
REPORT_MD = RESULTS_DIR / "conceptual_taxonomy_validation_report.md"

FINAL_TO_MODEL = {
    "final_context_type": "context_type",
    "final_age_representation_form": "age_representation_form",
    "final_conceptual_case_type": "conceptual_case_type",
    "final_paper_position_on_age": "paper_position_on_age",
    "final_correct_output_relationship": "correct_output_relationship",
    "final_justification_basis": "justification_basis",
    "final_age_relevance": "age_relevance",
    "final_primary_risk_if_preserved": "primary_risk_if_preserved",
    "final_primary_risk_if_removed": "primary_risk_if_removed",
    "final_provisional_conceptual_category": "provisional_conceptual_category",
    "final_practical_recommendation": "practical_recommendation",
}


def wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if total == 0:
        return (math.nan, math.nan)
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = proportion + z * z / (2 * total)
    margin = z * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total))
    return ((centre - margin) / denominator, (centre + margin) / denominator)


def percentage(count: int, total: int) -> float:
    return round(100 * count / total, 2) if total else math.nan


def main() -> None:
    normalized = json.loads(NORMALIZED_PATH.read_text(encoding="utf-8"))
    verified = json.loads(VERIFIED_PATH.read_text(encoding="utf-8"))
    selection = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))

    if len(normalized) != 311:
        raise SystemExit(f"Expected 311 normalized records; found {len(normalized)}.")
    if len(verified) != 60:
        raise SystemExit(f"Expected 60 verified records; found {len(verified)}.")

    verified_by_id = {row["candidate_id"]: row for row in verified}
    if len(verified_by_id) != len(verified):
        raise SystemExit("Duplicate candidate IDs in verified sample.")

    final_records = []
    for model_record in normalized:
        record = dict(model_record)
        human = verified_by_id.get(record["candidate_id"])
        if human:
            for final_field, model_field in FINAL_TO_MODEL.items():
                record[model_field] = human.get(final_field, record.get(model_field, ""))
            record["validation_status"] = "human_verified"
            record["human_overall_agreement"] = human.get("overall_agreement", "")
            record["human_evidence_verified"] = human.get("evidence_verified", "")
            record["human_reviewer_confidence"] = human.get("reviewer_confidence", "")
            record["human_reviewer"] = human.get("reviewer", "")
        else:
            record["validation_status"] = "model_coded_not_human_verified"
            record["human_overall_agreement"] = ""
            record["human_evidence_verified"] = ""
            record["human_reviewer_confidence"] = ""
            record["human_reviewer"] = ""
        final_records.append(record)

    complete = sum(row.get("review_status") == "complete" for row in verified)
    full_agreement = sum(row.get("overall_agreement") == "fully_agree" for row in verified)
    evidence_verified = sum(row.get("evidence_verified") == "yes" for row in verified)
    corrections = sum(
        any(
            str(row.get(field, "")).strip()
            for field in (
                "corrected_context_type",
                "corrected_age_representation_form",
                "corrected_conceptual_case_type",
                "corrected_paper_position_on_age",
                "corrected_correct_output_relationship",
                "corrected_justification_basis",
                "corrected_age_relevance",
                "corrected_primary_risk_if_preserved",
                "corrected_primary_risk_if_removed",
                "corrected_provisional_conceptual_category",
                "corrected_practical_recommendation",
            )
        )
        for row in verified
    )
    confidence_counts = Counter(row.get("reviewer_confidence", "") for row in verified)
    agreement_ci = wilson_interval(full_agreement, len(verified))
    evidence_ci = wilson_interval(evidence_verified, len(verified))

    logical_ids = {
        item["candidate_id"]
        for item in selection
        if item.get("logical_consistency_flags")
    }
    low_confidence_ids = {
        item["candidate_id"]
        for item in selection
        if "low model confidence" in item.get("selection_reasons", [])
    }
    rare_ids = {
        item["candidate_id"]
        for item in selection
        if any(str(reason).startswith("rare conceptual category:") for reason in item.get("selection_reasons", []))
    }
    original_ids = {
        item["candidate_id"]
        for item in selection
        if "original purposive sample" in item.get("selection_reasons", [])
    }

    category_counts = Counter(row["provisional_conceptual_category"] for row in final_records)
    position_counts = Counter(row["paper_position_on_age"] for row in final_records)
    recommendation_counts = Counter(row["practical_recommendation"] for row in final_records)

    summary = {
        "corpus_size": len(final_records),
        "human_validated_sample_size": len(verified),
        "model_coded_not_human_verified": len(final_records) - len(verified),
        "review_complete": complete,
        "fully_agree": full_agreement,
        "fully_agree_percent": percentage(full_agreement, len(verified)),
        "fully_agree_wilson_95_ci_percent": [
            round(100 * agreement_ci[0], 2),
            round(100 * agreement_ci[1], 2),
        ],
        "evidence_verified": evidence_verified,
        "evidence_verified_percent": percentage(evidence_verified, len(verified)),
        "evidence_verified_wilson_95_ci_percent": [
            round(100 * evidence_ci[0], 2),
            round(100 * evidence_ci[1], 2),
        ],
        "records_with_corrections": corrections,
        "reviewer_confidence_counts": dict(sorted(confidence_counts.items())),
        "sample_components_nonexclusive": {
            "original_purposive_sample": len(original_ids),
            "logical_consistency_cases": len(logical_ids),
            "low_model_confidence_cases": len(low_confidence_ids),
            "rare_category_cases": len(rare_ids),
        },
        "conceptual_category_counts": dict(category_counts.most_common()),
        "paper_position_counts": dict(position_counts.most_common()),
        "practical_recommendation_counts": dict(recommendation_counts.most_common()),
        "important_limitation": (
            "The 60-paper sample was purposively selected and reviewed by one reviewer. "
            "The 100% agreement rate is a validation result for this targeted sample, not an "
            "unbiased estimate of error across all 311 papers or an inter-rater reliability statistic."
        ),
    }

    CORPUS_JSON.write_text(json.dumps(final_records, indent=2), encoding="utf-8")
    fieldnames = list(final_records[0].keys())
    with CORPUS_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in final_records:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value for key, value in row.items()})

    with SUMMARY_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["conceptual_category", "n", "percent_of_311"])
        for category, count in category_counts.most_common():
            writer.writerow([category, count, f"{percentage(count, len(final_records)):.2f}"])

    SUMMARY_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    report = f"""# Conceptual taxonomy validation summary

The targeted human-validation sample contained {len(verified)} papers. All {complete} records were completed. The reviewer fully agreed with the model coding for {full_agreement}/{len(verified)} papers ({percentage(full_agreement, len(verified)):.1f}%; Wilson 95% CI {100 * agreement_ci[0]:.1f}--{100 * agreement_ci[1]:.1f}%) and verified the supporting evidence for {evidence_verified}/{len(verified)} ({percentage(evidence_verified, len(verified)):.1f}%; Wilson 95% CI {100 * evidence_ci[0]:.1f}--{100 * evidence_ci[1]:.1f}%). No records required correction. Reviewer confidence was high for {confidence_counts.get('high', 0)} papers and medium for {confidence_counts.get('medium', 0)}.

The sample was purposively constructed, retaining 39 papers from the original purposive sample and including all 12 logical-consistency cases, both low-confidence cases, and all 12 rare-category cases; these components overlap. Because a single reviewer assessed a targeted sample, the agreement rate should not be described as inter-rater reliability or as an unbiased estimate of error across all 311 papers.

## Corpus-wide conceptual categories

| Category | n | % of 311 |
|---|---:|---:|
"""
    for category, count in category_counts.most_common():
        report += f"| {category} | {count} | {percentage(count, len(final_records)):.2f} |\n"
    REPORT_MD.write_text(report, encoding="utf-8")

    print(json.dumps(summary, indent=2))
    print(f"\nFinal corpus: {CORPUS_JSON}")
    print(f"Validation report: {REPORT_MD}")


if __name__ == "__main__":
    main()
