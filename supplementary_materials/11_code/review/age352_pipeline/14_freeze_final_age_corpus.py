#!/usr/bin/env python3
"""Apply human decisions and freeze the final age-operationalisation corpus."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path

import openpyxl


PIPELINE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_V2 = PIPELINE_DIR / "results_v2/age352_operationalisation_normalized.json"
DEFAULT_CANDIDATES = PIPELINE_DIR / "data/age_tested_candidates.json"
DEFAULT_DEVELOPMENT = (
    PROJECT_ROOT
    / "outputs/age352_pipeline/age352_operationalisation_validation_reviewer1_complete.csv"
)
DEFAULT_HOLDOUT = PIPELINE_DIR / "age352_v2_holdout_validation_reviewer1_complete.xlsm"
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "final_frozen"

ROLE_ORDER = [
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

ROLE_LABELS = {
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

ROLE_ALIASES = {
    "group_fairness_evauation_variable": "group_fairness_evaluation_variable",
}

# These two human-reviewed records were initially marked include/descriptive_only.
# The user confirmed on 2026-11-23 that both should be excluded because age was
# not substantively operationalised.
POST_VALIDATION_EXCLUSIONS = {
    "A352-0069": (
        "Age appears within broader stereotype-resource content but is not "
        "separately operationalised or analysed."
    ),
    "A352-0281": (
        "Age appears within a broader targeted-group category but is not "
        "separately operationalised or analysed."
    ),
}

# The user explicitly confirmed this record should remain included despite the
# V2 modality gate because the LLM fairness evaluation spans multiple clinical
# datasets.
POST_VALIDATION_INCLUSIONS = {
    "A352-0187": (
        "Retained following human adjudication: the study evaluates LLM fairness "
        "across multiple clinical datasets."
    )
}

# Human-reviewed V2-eligible records judged not to be NLP-fairness papers.
HUMAN_WIDER_SCOPE_EXCLUSIONS = {
    "A352-0162",
    "A352-0194",
}


def clean(value: object) -> str:
    return str(value or "").strip()


def canonical_role(value: object) -> str:
    text = clean(value)
    return ROLE_ALIASES.get(text, text)


def role_list(value: object) -> list[str]:
    if isinstance(value, list):
        raw = value
    else:
        text = clean(value)
        if not text or text.casefold() == "none":
            return []
        raw = text.split(";")
    result = []
    for item in raw:
        role = canonical_role(item)
        if role and role != "none" and role not in result:
            result.append(role)
    return result


def load_development(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    completed = {
        clean(row["candidate_id"]): row
        for row in rows
        if clean(row.get("r1_substantive_decision"))
    }
    if len(completed) != 50:
        raise SystemExit(
            f"Expected 50 completed development records; found {len(completed)}."
        )
    return completed


def load_holdout(path: Path) -> dict[str, dict]:
    workbook = openpyxl.load_workbook(
        path, read_only=False, data_only=False, keep_vba=True
    )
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
        if clean(sheet.cell(row, 2).value)
    ]
    completed = {clean(row["candidate_id"]): row for row in rows}
    if len(completed) != 50:
        raise SystemExit(f"Expected 50 completed holdout records; found {len(completed)}.")
    required = [
        "reviewer",
        "human_eligibility",
        "human_primary_role",
        "human_secondary_roles",
        "evidence_support",
    ]
    missing = {
        candidate_id: [field for field in required if not clean(row.get(field))]
        for candidate_id, row in completed.items()
        if any(not clean(row.get(field)) for field in required)
    }
    if missing:
        raise SystemExit(f"Holdout records contain missing fields: {missing}")
    return completed


def decision_from_review(row: dict, source: str) -> dict:
    if source == "development":
        include = clean(row["r1_substantive_decision"]) == "include"
        primary = canonical_role(row["r1_primary_role"])
        secondary = role_list(row["r1_secondary_roles"])
        evidence_support = clean(row["r1_evidence_support"])
        notes = clean(row["r1_notes"])
        reviewer = clean(row["reviewer_1"])
        corrected_span = clean(row.get("corrected_evidence_span"))
        corrected_location = clean(row.get("corrected_evidence_location"))
    else:
        include = clean(row["human_eligibility"]) == "include"
        primary = canonical_role(row["human_primary_role"])
        secondary = role_list(row["human_secondary_roles"])
        evidence_support = clean(row["evidence_support"])
        notes = clean(row["review_notes"])
        reviewer = clean(row["reviewer"])
        corrected_span = clean(row.get("corrected_evidence_span"))
        corrected_location = clean(row.get("corrected_evidence_location"))
    return {
        "include": include,
        "primary": primary if include else "not_applicable",
        "secondary": secondary if include else [],
        "evidence_support": evidence_support,
        "notes": notes,
        "reviewer": reviewer,
        "corrected_evidence_span": corrected_span,
        "corrected_evidence_location": corrected_location,
    }


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v2", type=Path, default=DEFAULT_V2)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--development", type=Path, default=DEFAULT_DEVELOPMENT)
    parser.add_argument("--holdout", type=Path, default=DEFAULT_HOLDOUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    v2 = json.loads(args.v2.read_text(encoding="utf-8"))
    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    candidate_by_id = {clean(row["candidate_id"]): row for row in candidates}
    development = load_development(args.development)
    holdout = load_holdout(args.holdout)

    if len(v2) != 352 or len(candidate_by_id) != 352:
        raise SystemExit("Expected 352 V2 results and 352 candidate records.")
    if development.keys() & holdout.keys():
        raise SystemExit("Development and holdout records overlap.")

    reviewed_ids = set(development) | set(holdout)
    outstanding_model_exclusions = {
        clean(row["candidate_id"])
        for row in v2
        if clean(row.get("wider_corpus_eligibility")) == "exclude_out_of_scope"
        and clean(row["candidate_id"]) not in reviewed_ids
    }
    if len(outstanding_model_exclusions) != 24:
        raise SystemExit(
            "Expected 24 user-confirmed outstanding model exclusions; found "
            f"{len(outstanding_model_exclusions)}."
        )

    frozen_date = date(2026, 11, 23).isoformat()
    adjudicated = []
    for model_row in v2:
        row = deepcopy(model_row)
        candidate_id = clean(row["candidate_id"])
        metadata = candidate_by_id[candidate_id]
        row["title"] = clean(metadata.get("title"))
        row["year"] = metadata.get("year", "")
        row["source"] = clean(metadata.get("source"))
        row["markdown_path"] = clean(metadata.get("markdown_path"))
        row["pdf_path"] = clean(metadata.get("pdf_path"))

        model_primary = canonical_role(row.get("age_primary_operationalisation"))
        model_secondary = role_list(row.get("age_secondary_operationalisations"))
        model_eligible = clean(row.get("wider_corpus_eligibility")) == "eligible"

        review = None
        if candidate_id in development:
            review = decision_from_review(development[candidate_id], "development")
            include = review["include"]
            primary = review["primary"]
            secondary = review["secondary"]
            decision_source = "human_review_development"
            rationale = review["notes"]
        elif candidate_id in holdout:
            review = decision_from_review(holdout[candidate_id], "holdout")
            include = review["include"]
            primary = review["primary"]
            secondary = review["secondary"]
            decision_source = "human_review_holdout"
            rationale = review["notes"]
        elif candidate_id in outstanding_model_exclusions:
            include = False
            primary = "not_applicable"
            secondary = []
            decision_source = "human_confirmation_outstanding_exclusion"
            rationale = (
                "Human-confirmed exclusion based on the V2 modality/scope reason: "
                f"{clean(row.get('wider_corpus_exclusion_reason'))}."
            )
        else:
            include = model_eligible
            primary = model_primary if include else "not_applicable"
            secondary = model_secondary if include else []
            decision_source = "model_v2_unreviewed"
            rationale = ""

        if candidate_id in POST_VALIDATION_EXCLUSIONS:
            include = False
            primary = "not_applicable"
            secondary = []
            decision_source = "human_adjudication_post_validation"
            rationale = POST_VALIDATION_EXCLUSIONS[candidate_id]
        elif candidate_id in POST_VALIDATION_INCLUSIONS:
            include = True
            if review is None:
                raise SystemExit(
                    f"Post-validation inclusion {candidate_id} has no human role coding."
                )
            primary = review["primary"]
            secondary = review["secondary"]
            decision_source = "human_adjudication_post_validation"
            rationale = POST_VALIDATION_INCLUSIONS[candidate_id]

        mechanical_repairs = []
        if candidate_id == "A352-0275" and include:
            primary = "task_stratification_variable"
            secondary = ["substantive_predictive_variable"]
            mechanical_repairs.append(
                "Set missing coding_decision to include_age_operationalisation; "
                "retained the extracted task-stratification primary role."
            )

        secondary = [role for role in secondary if role != primary]
        if include and primary not in ROLE_ORDER:
            raise SystemExit(
                f"Included record {candidate_id} has invalid primary role {primary!r}."
            )

        if include:
            scope_status = "included_age_operationalisation"
        elif candidate_id in POST_VALIDATION_EXCLUSIONS:
            scope_status = "excluded_no_substantive_age_operationalisation"
        elif candidate_id in HUMAN_WIDER_SCOPE_EXCLUSIONS:
            scope_status = "excluded_out_of_scope_wider"
        elif clean(row.get("wider_corpus_eligibility")) == "exclude_out_of_scope":
            scope_status = "excluded_out_of_scope_wider"
        else:
            scope_status = "excluded_no_substantive_age_operationalisation"

        row.update(
            {
                "model_v2_wider_corpus_eligibility": clean(
                    row.get("wider_corpus_eligibility")
                ),
                "model_v2_wider_corpus_exclusion_reason": clean(
                    row.get("wider_corpus_exclusion_reason")
                ) or None,
                "model_v2_coding_decision": clean(row.get("coding_decision")) or None,
                "model_v2_primary_operationalisation": model_primary,
                "model_v2_secondary_operationalisations": model_secondary,
                "final_scope_status": scope_status,
                "final_age_operationalisation_eligibility": (
                    "include" if include else "exclude"
                ),
                "final_coding_decision": (
                    "include_age_operationalisation"
                    if include
                    else "exclude_no_age_operationalisation"
                ),
                "final_primary_operationalisation": primary,
                "final_secondary_operationalisations": secondary,
                "final_decision_source": decision_source,
                "final_decision_rationale": rationale,
                "human_reviewer": review["reviewer"] if review else None,
                "human_evidence_support": review["evidence_support"] if review else None,
                "human_corrected_evidence_span": (
                    review["corrected_evidence_span"] if review else None
                ),
                "human_corrected_evidence_location": (
                    review["corrected_evidence_location"] if review else None
                ),
                "mechanical_repairs": mechanical_repairs,
                "frozen_date": frozen_date,
                "frozen_version": "age352-v2-human-validated-final",
            }
        )
        adjudicated.append(row)

    adjudicated.sort(key=lambda row: clean(row["candidate_id"]))
    included = [
        row
        for row in adjudicated
        if row["final_age_operationalisation_eligibility"] == "include"
    ]
    excluded = [
        row
        for row in adjudicated
        if row["final_age_operationalisation_eligibility"] == "exclude"
    ]
    wider_scope_exclusions = [
        row for row in adjudicated if row["final_scope_status"] == "excluded_out_of_scope_wider"
    ]
    no_substantive_age = [
        row
        for row in adjudicated
        if row["final_scope_status"]
        == "excluded_no_substantive_age_operationalisation"
    ]

    if len(adjudicated) != 352 or len(included) != 311 or len(excluded) != 41:
        raise SystemExit(
            f"Unexpected final counts: all={len(adjudicated)}, included={len(included)}, "
            f"excluded={len(excluded)}."
        )
    if len(wider_scope_exclusions) != 37 or len(no_substantive_age) != 4:
        raise SystemExit(
            "Unexpected exclusion split: "
            f"wider={len(wider_scope_exclusions)}, no-age={len(no_substantive_age)}."
        )

    primary_counts = Counter(row["final_primary_operationalisation"] for row in included)
    secondary_counts = Counter(
        role
        for row in included
        for role in row["final_secondary_operationalisations"]
    )
    decision_source_counts = Counter(row["final_decision_source"] for row in adjudicated)

    summary = {
        "frozen_version": "age352-v2-human-validated-final",
        "frozen_date": frozen_date,
        "candidate_pool": len(adjudicated),
        "final_included_age_operationalisation": len(included),
        "final_excluded": len(excluded),
        "excluded_out_of_scope_wider": len(wider_scope_exclusions),
        "excluded_no_substantive_age_operationalisation": len(no_substantive_age),
        "human_reviewed_records": len(reviewed_ids),
        "additional_human_confirmed_exclusions": len(outstanding_model_exclusions),
        "model_only_included_records": sum(
            row["final_decision_source"] == "model_v2_unreviewed"
            and row["final_age_operationalisation_eligibility"] == "include"
            for row in adjudicated
        ),
        "decision_source_counts": dict(decision_source_counts),
        "primary_operationalisation_counts": {
            role: primary_counts[role] for role in ROLE_ORDER if primary_counts[role]
        },
        "primary_operationalisation_percent": {
            role: 100 * primary_counts[role] / len(included)
            for role in ROLE_ORDER
            if primary_counts[role]
        },
        "secondary_operationalisation_counts": {
            role: secondary_counts[role] for role in ROLE_ORDER if secondary_counts[role]
        },
        "secondary_operationalisation_percent": {
            role: 100 * secondary_counts[role] / len(included)
            for role in ROLE_ORDER
            if secondary_counts[role]
        },
        "post_validation_exclusions": POST_VALIDATION_EXCLUSIONS,
        "post_validation_inclusions": POST_VALIDATION_INCLUSIONS,
        "mechanical_repairs": {
            "A352-0275": (
                "Missing coding_decision repaired to include_age_operationalisation; "
                "primary role retained as task_stratification_variable."
            )
        },
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    all_json = args.output_dir / "age352_final_adjudicated_all.json"
    included_json = args.output_dir / "age352_final_included.json"
    excluded_json = args.output_dir / "age352_final_excluded.json"
    wider_excluded_json = args.output_dir / "age352_wider_corpus_scope_exclusions.json"
    no_age_json = args.output_dir / "age352_no_substantive_age_operationalisation.json"
    summary_json = args.output_dir / "age352_final_summary.json"
    for path, data in [
        (all_json, adjudicated),
        (included_json, included),
        (excluded_json, excluded),
        (wider_excluded_json, wider_scope_exclusions),
        (no_age_json, no_substantive_age),
        (summary_json, summary),
    ]:
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    csv_fields = [
        "candidate_id",
        "title",
        "year",
        "source",
        "final_scope_status",
        "final_age_operationalisation_eligibility",
        "final_coding_decision",
        "final_primary_operationalisation",
        "final_secondary_operationalisations",
        "final_decision_source",
        "final_decision_rationale",
        "human_reviewer",
        "human_evidence_support",
        "model_v2_wider_corpus_eligibility",
        "model_v2_wider_corpus_exclusion_reason",
        "model_v2_primary_operationalisation",
        "model_v2_secondary_operationalisations",
        "mechanical_repairs",
        "markdown_path",
        "pdf_path",
    ]

    def flatten(rows: list[dict]) -> list[dict]:
        output = []
        for row in rows:
            record = dict(row)
            for field in [
                "final_secondary_operationalisations",
                "model_v2_secondary_operationalisations",
                "mechanical_repairs",
            ]:
                value = record.get(field)
                record[field] = "; ".join(value) if isinstance(value, list) else clean(value)
            output.append(record)
        return output

    write_csv(args.output_dir / "age352_final_adjudicated_all.csv", flatten(adjudicated), csv_fields)
    write_csv(args.output_dir / "age352_final_included.csv", flatten(included), csv_fields)
    write_csv(args.output_dir / "age352_final_excluded.csv", flatten(excluded), csv_fields)

    table_path = args.output_dir / "age352_final_operationalisation_roles_table.tex"
    table_lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\small",
        (
            r"\caption{Primary and secondary operationalisations of age among "
            rf"included papers ($N={len(included)}$). Primary assignments were mutually "
            r"exclusive. Secondary assignments were multi-label and therefore do not "
            r"sum to 100\%.}"
        ),
        r"\label{tab:age_operationalisation_roles}",
        r"\begin{tabular}{lrr}",
        r"\hline",
        "\\textbf{Operationalisation} & \\textbf{Primary, $n$ (\\%)} & "
        "\\textbf{Secondary, $n$ (\\%)} \\\\",
        r"\hline",
    ]
    for role in ROLE_ORDER:
        primary_count = primary_counts[role]
        secondary_count = secondary_counts[role]
        if not primary_count and not secondary_count:
            continue
        label = ROLE_LABELS[role]
        table_lines.append(
            f"{label} & {primary_count} ({100 * primary_count / len(included):.2f}) "
            f"& {secondary_count} ({100 * secondary_count / len(included):.2f}) \\\\" 
        )
    table_lines.extend([r"\hline", r"\end{tabular}", r"\end{table*}"])
    table_path.write_text("\n".join(table_lines) + "\n", encoding="utf-8")

    summary_txt = args.output_dir / "age352_final_summary.txt"
    lines = [
        f"Frozen version: {summary['frozen_version']}",
        f"Candidate pool: {len(adjudicated)}",
        f"Final included age-operationalisation corpus: {len(included)}",
        f"Final excluded: {len(excluded)}",
        f"  Out of scope for wider NLP corpus: {len(wider_scope_exclusions)}",
        f"  Wider-corpus eligible but no substantive age operationalisation: {len(no_substantive_age)}",
        f"Human-reviewed records: {len(reviewed_ids)}",
        f"Additional human-confirmed exclusions: {len(outstanding_model_exclusions)}",
        f"Model-only included records: {summary['model_only_included_records']}",
        "",
        "Primary operationalisations:",
    ]
    for role in ROLE_ORDER:
        if primary_counts[role]:
            lines.append(
                f"  {role}: {primary_counts[role]} "
                f"({100 * primary_counts[role] / len(included):.2f}%)"
            )
    lines.extend(["", "Secondary operationalisations:"])
    for role in ROLE_ORDER:
        if secondary_counts[role]:
            lines.append(
                f"  {role}: {secondary_counts[role]} "
                f"({100 * secondary_counts[role] / len(included):.2f}%)"
            )
    summary_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    manifest_path = args.output_dir / "freeze_manifest.json"
    output_paths = sorted(
        path
        for path in args.output_dir.iterdir()
        if path.is_file() and path.name != manifest_path.name
    )
    manifest = {
        "frozen_version": summary["frozen_version"],
        "frozen_date": frozen_date,
        "inputs": {
            str(path): sha256(path)
            for path in [args.v2, args.candidates, args.development, args.holdout]
        },
        "outputs": {str(path): sha256(path) for path in output_paths},
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(summary_txt.read_text(encoding="utf-8"))
    print(f"Final included JSON: {included_json}")
    print(f"Final excluded JSON: {excluded_json}")
    print(f"Summary JSON:        {summary_json}")
    print(f"LaTeX table:         {table_path}")
    print(f"Freeze manifest:     {manifest_path}")


if __name__ == "__main__":
    main()
