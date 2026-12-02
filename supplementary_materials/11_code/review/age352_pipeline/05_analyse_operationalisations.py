#!/usr/bin/env python3
"""Normalize the new extraction and generate reproducible result tables."""

from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
DEFAULT_RAW = PIPELINE_DIR / "results/age352_operationalisation_raw.json"
DEFAULT_CANDIDATES = PIPELINE_DIR / "data/age_tested_candidates.json"
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "results"

CATEGORY_ORDER = [
    "protected_fairness_attribute",
    "invariance_or_removal_target",
    "group_fairness_evaluation_variable",
    "stereotype_or_association_target",
    "substantive_predictive_variable",
    "task_stratification_variable",
    "descriptive_only",
    "mentioned_without_operational_role",
    "unclear",
]
CATEGORY_LABELS = {
    "protected_fairness_attribute": "Protected fairness attribute",
    "invariance_or_removal_target": "Invariance or removal target",
    "group_fairness_evaluation_variable": "Group-fairness evaluation variable",
    "stereotype_or_association_target": "Stereotype or association target",
    "substantive_predictive_variable": "Substantive predictive variable",
    "task_stratification_variable": "Task-stratification variable",
    "descriptive_only": "Descriptive only",
    "mentioned_without_operational_role": "Mentioned without an operational role",
    "unclear": "Unclear",
}
FAIRNESS_LOGIC_MAP = {
    "invariance/removal": "invariance_or_removal",
    "invariance removal": "invariance_or_removal",
    "invariance_removal": "invariance_or_removal",
    "equalised/comparable group performance": "equalised_or_comparable_group_performance",
    "equalised/comparable performance": "equalised_or_comparable_group_performance",
    "equalised comparable group performance": "equalised_or_comparable_group_performance",
    "equalised_comparable_group_performance": "equalised_or_comparable_group_performance",
    "preservation/use of task-relevant age information": "preservation_or_use_of_task_relevant_age_information",
    "preservation/use_of_task-relevant_age_information": "preservation_or_use_of_task_relevant_age_information",
    "preservation_use_of_task_relevant_age_information": "preservation_or_use_of_task_relevant_age_information",
    "preservation_or_use_of_task-relevant_age_information": "preservation_or_use_of_task_relevant_age_information",
    "preservation or use of task-relevant age information": "preservation_or_use_of_task_relevant_age_information",
    "descriptive only": "descriptive_only",
    "not applicable": "not_applicable",
}
CODING_DECISION_MAP = {
    "include_age_operationalisation": "include_age_operationalisation",
    "include_age_mention_only": "include_age_mention_only",
    "exclude_no_age_operationalisation": "exclude_no_age_operationalisation",
    "exclude_age_not_operationalised": "exclude_no_age_operationalisation",
    "exclude_no_age": "exclude_no_age",
}


def normalize_title(value: str | None) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def normalize_list(values, mapping: dict[str, str]) -> list:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    result = [mapping.get(str(value), str(value)) for value in values]
    return list(dict.fromkeys(result))


def percent(count: int, denominator: int) -> float:
    return 100 * count / denominator if denominator else 0.0


def latex_escape(value: str) -> str:
    return (
        value.replace("&", r"\&")
        .replace("%", r"\%")
        .replace("_", r"\_")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    raw = json.loads(args.raw.read_text(encoding="utf-8"))
    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    candidates_by_title = {
        normalize_title(record["title"]): record for record in candidates
    }

    normalized = []
    unknown_titles = []
    seen = set()
    for record in raw:
        current = dict(record)
        title_key = normalize_title(record.get("doc_id"))
        source = candidates_by_title.get(title_key)
        if source is None:
            unknown_titles.append(record.get("doc_id"))
            continue
        seen.add(title_key)

        current["candidate_id"] = source["candidate_id"]
        current["screening_key"] = source["screening_key"]
        current["screening_review"] = source.get("screening_review", {})
        current["model_fairness_logic"] = record.get("fairness_logic", [])
        current["model_coding_decision"] = record.get("coding_decision")
        current["model_age_primary_operationalisation"] = record.get(
            "age_primary_operationalisation"
        )
        current["model_age_secondary_operationalisations"] = record.get(
            "age_secondary_operationalisations", []
        )
        current["fairness_logic"] = normalize_list(
            record.get("fairness_logic", []), FAIRNESS_LOGIC_MAP
        )
        current["coding_decision"] = CODING_DECISION_MAP.get(
            record.get("coding_decision"), record.get("coding_decision")
        )
        current["age_secondary_operationalisations"] = list(
            dict.fromkeys(record.get("age_secondary_operationalisations") or [])
        )

        warnings = list(record.get("_validation_warnings") or [])
        primary = current.get("age_primary_operationalisation")
        secondary = current.get("age_secondary_operationalisations", [])
        if primary not in CATEGORY_ORDER:
            warnings.append(f"Unrecognized primary operationalisation: {primary!r}")
        invalid_secondary = sorted(set(secondary) - set(CATEGORY_ORDER))
        if invalid_secondary:
            warnings.append(
                f"Unrecognized secondary operationalisations: {invalid_secondary}"
            )
        if primary in secondary:
            warnings.append("Primary operationalisation repeated as secondary")
        if current.get("coding_decision") not in set(CODING_DECISION_MAP.values()):
            warnings.append(
                f"Unrecognized coding decision: {current.get('coding_decision')!r}"
            )
        if warnings:
            current["_validation_warnings"] = list(dict.fromkeys(warnings))
        normalized.append(current)

    missing_results = [
        record["title"]
        for key, record in candidates_by_title.items()
        if key not in seen
    ]
    if unknown_titles or missing_results:
        raise SystemExit(
            "Extraction/candidate manifest mismatch:\n"
            + json.dumps(
                {
                    "unknown_result_titles": unknown_titles,
                    "candidate_titles_without_results": missing_results,
                },
                indent=2,
            )
        )

    normalized.sort(key=lambda record: record["candidate_id"])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    normalized_path = args.output_dir / "age352_operationalisation_normalized.json"
    normalized_path.write_text(
        json.dumps(normalized, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    substantive = [
        record
        for record in normalized
        if record.get("coding_decision") == "include_age_operationalisation"
    ]
    denominator = len(substantive)
    primary_counts = Counter(
        record.get("age_primary_operationalisation", "MISSING")
        for record in substantive
    )
    secondary_counts = Counter(
        role
        for record in substantive
        for role in record.get("age_secondary_operationalisations", [])
    )
    any_role_counts = Counter()
    for record in substantive:
        roles = {
            record.get("age_primary_operationalisation"),
            *record.get("age_secondary_operationalisations", []),
        }
        for role in roles:
            if role:
                any_role_counts[role] += 1

    summary = {
        "age_tested_candidate_pool": len(candidates),
        "extraction_results": len(normalized),
        "coding_decisions": dict(Counter(r.get("coding_decision") for r in normalized)),
        "substantive_operationalisation_denominator": denominator,
        "primary_operationalisations": {
            role: {
                "count": primary_counts[role],
                "percent": percent(primary_counts[role], denominator),
            }
            for role in CATEGORY_ORDER
        },
        "secondary_operationalisations": {
            role: {
                "count": secondary_counts[role],
                "percent": percent(secondary_counts[role], denominator),
            }
            for role in CATEGORY_ORDER
        },
        "any_role_derived": {
            role: {
                "count": any_role_counts[role],
                "percent": percent(any_role_counts[role], denominator),
            }
            for role in CATEGORY_ORDER
        },
        "papers_with_secondary_roles": sum(
            bool(record.get("age_secondary_operationalisations"))
            for record in substantive
        ),
        "total_secondary_assignments": sum(secondary_counts.values()),
        "boolean_descriptives_among_candidates": {
            field: {
                "count_true": sum(record.get(field) is True for record in normalized),
                "percent_true": percent(
                    sum(record.get(field) is True for record in normalized),
                    len(normalized),
                ),
            }
            for field in [
                "age_analysed_in_study",
                "age_used_in_model_or_task",
                "age_used_as_evaluation_subgroup",
                "age_used_as_dataset_or_sample_descriptor",
            ]
        },
        "records_with_validation_warnings": sum(
            bool(record.get("_validation_warnings")) for record in normalized
        ),
        "note": (
            "Any-role values are derived unions for audit use; the manuscript table "
            "reports the directly coded primary and secondary fields only."
        ),
    }
    summary_path = args.output_dir / "age352_operationalisation_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    table_lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\small",
        (
            r"\caption{Primary and secondary operationalisations of age among "
            rf"papers that substantively operationalised age ($N={denominator}$). "
            r"The primary role was the single category that best characterised a "
            r"paper's main treatment of age; secondary roles were additional "
            r"substantively supported treatments not selected as primary. Primary "
            r"assignments were mutually exclusive, whereas secondary assignments "
            r"were multi-label and therefore do not sum to 100\%.}"
        ),
        r"\label{tab:age_operationalisation_roles_updated}",
        r"\begin{tabular}{lrr}",
        r"\hline",
        r"\textbf{Operationalisation} & \textbf{Primary, $n$ (\%)} & \textbf{Secondary, $n$ (\%)} \\",
        r"\hline",
    ]
    for role in CATEGORY_ORDER:
        table_lines.append(
            f"{latex_escape(CATEGORY_LABELS[role])} & "
            f"{primary_counts[role]} ({percent(primary_counts[role], denominator):.2f}) & "
            f"{secondary_counts[role]} ({percent(secondary_counts[role], denominator):.2f}) "
            r"\\"
        )
    table_lines += [r"\hline", r"\end{tabular}", r"\end{table*}", ""]
    table_path = args.output_dir / "age352_operationalisation_roles_table.tex"
    table_path.write_text("\n".join(table_lines), encoding="utf-8")

    text_lines = [
        f"Age-tested candidate pool: {len(candidates)}",
        f"Extraction results: {len(normalized)}",
        f"Substantive operationalisation denominator: {denominator}",
        "",
        "Primary operationalisations:",
    ]
    for role in CATEGORY_ORDER:
        text_lines.append(
            f"  {CATEGORY_LABELS[role]}: {primary_counts[role]} "
            f"({percent(primary_counts[role], denominator):.2f}%)"
        )
    text_lines += ["", "Secondary operationalisations:"]
    for role in CATEGORY_ORDER:
        text_lines.append(
            f"  {CATEGORY_LABELS[role]}: {secondary_counts[role]} "
            f"({percent(secondary_counts[role], denominator):.2f}%)"
        )
    text_path = args.output_dir / "age352_operationalisation_summary.txt"
    text_path.write_text("\n".join(text_lines) + "\n", encoding="utf-8")

    print(f"Normalized records: {normalized_path}")
    print(f"Summary:            {summary_path}")
    print(f"LaTeX table:        {table_path}")
    print(f"Substantive N:      {denominator}")


if __name__ == "__main__":
    main()
